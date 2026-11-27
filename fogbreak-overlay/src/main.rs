#![forbid(unsafe_code)]

#[cfg(target_arch = "wasm32")]
mod host_bridge;
#[cfg(target_arch = "wasm32")]
mod theme;

#[cfg(not(target_arch = "wasm32"))]
fn main() {
    eprintln!("fogbreak-material only runs on wasm32-unknown-unknown");
}

#[cfg(target_arch = "wasm32")]
fn main() {
    web_app::start();
}

#[cfg(target_arch = "wasm32")]
mod web_app {
    use std::cell::RefCell;
    use std::collections::VecDeque;
    use std::rc::Rc;
    use std::sync::mpsc::{Receiver, Sender};

    use base64::Engine as _;
    use eframe::egui;
    use js_sys::Function;
    use materialcraft_engine::{ExportRequest, file_cmds};
    use materialcraft_ui_egui::MaterialCraftApp;
    use materialcraft_ui_egui::control::ControlRequest;
    use materialcraft_ui_egui::theme::{Accent, Brightness};
    use serde_json::{Value, json};
    use wasm_bindgen::JsCast as _;
    use wasm_bindgen::closure::Closure;

    use crate::host_bridge::{
        self, ActionKind, ActionQueue, HostContext, build_ready_detail, dispatch_host_event,
        encode_b64, export_slug, install_host_rpc, mime_for_format, reject_err, resolve_ok,
    };
    use crate::theme::{self, ThemeMode};

    const CANVAS_ID: &str = "fogbreak_canvas";
    const LIBRARY_URL: &str = "sbs";
    const LIBRARY_DOWNLOAD_TIMEOUT_MS: i32 = 120_000;

    struct PendingControlReply {
        rx: Receiver<Value>,
        resolve: Function,
        reject: Function,
    }

    struct FogbreakMaterialOverlay {
        app: MaterialCraftApp,
        queue: ActionQueue,
        control_tx: Sender<ControlRequest>,
        pending_replies: Vec<PendingControlReply>,
        host_ctx: HostContext,
        applied_style: Option<(ThemeMode, Brightness, Accent)>,
        ready_emitted: bool,
        last_dirty: bool,
    }

    impl FogbreakMaterialOverlay {
        fn new(cc: &eframe::CreationContext<'_>, session: materialcraft_engine::Session) -> Self {
            materialcraft_ui_egui::framework::install_headless(&cc.egui_ctx);
            let mode = theme::initial_theme_mode();
            theme::sync_dom_theme(mode);

            let mut app = MaterialCraftApp::new(cc, session);
            app.ui.prefs.preview_size = app.ui.prefs.preview_size.clamp(128, 256);
            app.ui.prefs.brightness = mode.to_brightness();

            let (control_tx, control_rx) = std::sync::mpsc::channel();
            app.control = Some(control_rx);

            let queue: ActionQueue = Rc::new(RefCell::new(VecDeque::new()));
            install_host_rpc(Rc::clone(&queue), cc.egui_ctx.clone());

            let host_ctx = HostContext {
                app_title: "Fogbreak Material".to_owned(),
                theme: mode,
                dirty: app.session.modified,
            };

            Self {
                app,
                queue,
                control_tx,
                pending_replies: Vec::new(),
                host_ctx,
                applied_style: None,
                ready_emitted: false,
                last_dirty: false,
            }
        }

        fn send_control(&mut self, method: &str, params: Value, resolve: Function, reject: Function, ctx: &egui::Context) {
            let (req, rx) = ControlRequest::new(method.to_owned(), params);
            if self.control_tx.send(req).is_err() {
                reject_err(&reject, "control channel closed");
                return;
            }
            self.pending_replies.push(PendingControlReply { rx, resolve, reject });
            ctx.request_repaint();
        }

        fn drain_actions(&mut self, ctx: &egui::Context) {
            let actions: Vec<_> = self.queue.borrow_mut().drain(..).collect();
            for action in actions {
                match action.kind {
                    ActionKind::ExecuteCommand { cmd, params } => {
                        self.send_control(
                            "command.run",
                            json!({ "id": cmd, "params": params }),
                            action.resolve,
                            action.reject,
                            ctx,
                        );
                    }
                    ActionKind::ExecuteRaw { method, params } => match method.as_str() {
                        "doc.inspect" => {
                            self.send_control("session.inspect", json!({}), action.resolve, action.reject, ctx);
                        }
                        "theme.set" => {
                            let mode_str = params.get("theme").or_else(|| params.get("mode")).and_then(Value::as_str).unwrap_or("dark");
                            match ThemeMode::from_str_opt(mode_str) {
                                Some(mode) => {
                                    self.apply_theme_mode(ctx, mode);
                                    resolve_ok(&action.resolve, &json!({ "theme": mode.as_str() }));
                                }
                                None => reject_err(&action.reject, "theme must be 'light' or 'dark'"),
                            }
                        }
                        "io.import" => {
                            if let Some(b64) = params.get("base64").or_else(|| params.get("data")).and_then(Value::as_str) {
                                let clean = b64.split(',').next_back().unwrap_or(b64).trim();
                                match base64::engine::general_purpose::STANDARD.decode(clean) {
                                    Ok(bytes) => {
                                        let name = params.get("name").and_then(Value::as_str).map(str::to_owned);
                                        self.handle_open(bytes, name, &action.resolve, &action.reject);
                                    }
                                    Err(e) => reject_err(&action.reject, &format!("invalid base64: {e}")),
                                }
                            } else {
                                reject_err(&action.reject, "missing `data` or `base64`");
                            }
                        }
                        "io.export" => {
                            let format = params
                                .get("format")
                                .and_then(Value::as_str)
                                .unwrap_or("sbs")
                                .trim_start_matches('.')
                                .to_ascii_lowercase();
                            self.handle_export(&format, &params, &action.resolve, &action.reject);
                        }
                        "screenshot" => {
                            let view = params.get("view").and_then(Value::as_str);
                            match view {
                                Some(v @ ("2d" | "3d")) => {
                                    self.send_control("view.screenshot", json!({ "view": v }), action.resolve, action.reject, ctx);
                                }
                                _ => {
                                    self.send_control("ui.screenshot", json!({}), action.resolve, action.reject, ctx);
                                }
                            }
                        }
                        _ => {
                            self.send_control(&method, params, action.resolve, action.reject, ctx);
                        }
                    },
                    ActionKind::OpenDocument { bytes, name } => {
                        self.handle_open(bytes, name, &action.resolve, &action.reject);
                    }
                    ActionKind::ExportDocument { format, params } => {
                        self.handle_export(&format, &params, &action.resolve, &action.reject);
                    }
                    ActionKind::Screenshot { view } => match view.as_deref() {
                        Some(v @ ("2d" | "3d")) => {
                            self.send_control("view.screenshot", json!({ "view": v }), action.resolve, action.reject, ctx);
                        }
                        _ => {
                            self.send_control("ui.screenshot", json!({}), action.resolve, action.reject, ctx);
                        }
                    },
                    ActionKind::SetTheme { mode } => {
                        self.apply_theme_mode(ctx, mode);
                        resolve_ok(&action.resolve, &json!({ "theme": mode.as_str() }));
                    }
                    ActionKind::InspectDoc => {
                        self.send_control("session.inspect", json!({}), action.resolve, action.reject, ctx);
                    }
                    ActionKind::InspectUi => {
                        self.send_control("ui.inspect", json!({}), action.resolve, action.reject, ctx);
                    }
                }
            }
        }

        fn apply_theme_mode(&mut self, ctx: &egui::Context, mode: ThemeMode) {
            self.host_ctx.theme = mode;
            self.app.ui.prefs.brightness = mode.to_brightness();
            self.applied_style = None;
            theme::sync_dom_theme(mode);
            theme::apply_theme(ctx, mode);
            dispatch_host_event("theme", &json!({ "theme": mode.as_str() }));
            ctx.request_repaint();
        }

        fn handle_open(&mut self, bytes: Vec<u8>, name: Option<String>, resolve: &Function, reject: &Function) {
            match file_cmds::open_bytes(&mut self.app.session, &bytes, name.clone()) {
                Ok(()) => {
                    self.app.session.modified = false;
                    self.app.ui.windows.home = false;
                    let result = json!({
                        "ok": true,
                        "name": self.app.session.pkg.name,
                        "graphs": self.app.session.pkg.graphs.len(),
                        "path": self.app.session.path,
                        "warnings": self.app.session.load_warnings,
                    });
                    dispatch_host_event("open", &result);
                    resolve_ok(resolve, &result);
                }
                Err(e) => reject_err(reject, &e.to_string()),
            }
        }

        fn handle_export(&mut self, format: &str, params: &Value, resolve: &Function, reject: &Function) {
            let stem = export_slug(&self.app.session.pkg.name);
            let res: Result<(String, &'static str, Vec<u8>), String> = match format {
                "sbs" => file_cmds::save_bytes(&self.app.session)
                    .map(|bytes| (format!("{stem}.sbs"), "application/xml", bytes))
                    .map_err(|e| e.to_string()),
                "mcraft" | "zip" => {
                    let filename = format!("{stem}.mcraft");
                    file_cmds::save_files_at(&self.app.session, &filename)
                        .and_then(|files| Ok(files.zip()?))
                        .map(|bytes| (filename, "application/zip", bytes))
                        .map_err(|e| e.to_string())
                }
                fmt => {
                    let mut export_params = params.clone();
                    if let Some(obj) = export_params.as_object_mut()
                        && !obj.contains_key("format")
                    {
                        obj.insert("format".to_owned(), Value::String(fmt.to_owned()));
                    }
                    ExportRequest::from_params(&self.app.session, &export_params)
                        .and_then(|request| {
                            let files = file_cmds::export_outputs(&self.app.session, &request)?;
                            let graph = self.app.session.pkg.graph(request.graph)?.name.clone();
                            Ok((graph, files))
                        })
                        .map_err(|e| e.to_string())
                        .and_then(|(graph, files)| {
                            let pairs: Vec<(String, Vec<u8>)> = files.into_iter().map(|f| (f.file, f.bytes)).collect();
                            match pairs.as_slice() {
                                [] => Err("graph has no connected outputs to export".to_owned()),
                                [(filename, bytes)] => {
                                    let ext = filename.rsplit('.').next().unwrap_or(fmt);
                                    Ok((filename.clone(), mime_for_format(ext), bytes.clone()))
                                }
                                _ => {
                                    let archive = materialcraft_ui_egui::web_files::zip_files(&pairs)?;
                                    Ok((format!("{}_outputs.zip", export_slug(&graph)), "application/zip", archive))
                                }
                            }
                        })
                }
            };

            match res {
                Ok((filename, mime, bytes)) => {
                    let out = json!({
                        "filename": filename,
                        "mimeType": mime,
                        "byteLength": bytes.len(),
                        "data": encode_b64(&bytes),
                    });
                    dispatch_host_event("save", &json!({ "filename": filename, "byteLength": bytes.len() }));
                    resolve_ok(resolve, &out);
                }
                Err(e) => reject_err(reject, &e),
            }
        }

        fn flush_control_replies(&mut self) {
            let mut remaining = Vec::with_capacity(self.pending_replies.len());
            for pending in self.pending_replies.drain(..) {
                match pending.rx.try_recv() {
                    Ok(reply) => {
                        if reply.get("ok").and_then(Value::as_bool) == Some(true) {
                            let result = reply.get("result").cloned().unwrap_or(Value::Null);
                            resolve_ok(&pending.resolve, &result);
                        } else {
                            let msg = reply
                                .get("error")
                                .and_then(Value::as_str)
                                .unwrap_or("control request failed");
                            reject_err(&pending.reject, msg);
                        }
                    }
                    Err(std::sync::mpsc::TryRecvError::Empty) => remaining.push(pending),
                    Err(std::sync::mpsc::TryRecvError::Disconnected) => {
                        reject_err(&pending.reject, "control reply channel disconnected");
                    }
                }
            }
            self.pending_replies = remaining;
        }
    }

    impl eframe::App for FogbreakMaterialOverlay {
        fn raw_input_hook(&mut self, ctx: &egui::Context, raw: &mut egui::RawInput) {
            self.app.before_input(ctx);
            materialcraft_ui_egui::control::feed_input(&mut self.app, raw);
        }

        fn logic(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
            self.drain_actions(ctx);
            self.app.step(ctx);
            self.app.close_path(ctx);
            self.flush_control_replies();

            let style_key = (self.host_ctx.theme, self.app.ui.prefs.brightness, self.app.ui.prefs.accent);
            if self.applied_style != Some(style_key) {
                theme::apply_theme(ctx, self.host_ctx.theme);
                self.applied_style = Some(style_key);
            }

            if self.app.session.modified != self.last_dirty {
                self.last_dirty = self.app.session.modified;
                self.host_ctx.dirty = self.last_dirty;
                dispatch_host_event("dirty", &json!({ "dirty": self.last_dirty }));
            }

            if !self.ready_emitted {
                self.ready_emitted = true;
                dispatch_host_event("ready", &build_ready_detail(&self.host_ctx));
            }
        }

        fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
            self.app.draw(ui);
        }

        fn save(&mut self, storage: &mut dyn eframe::Storage) {
            eframe::App::save(&mut self.app, storage);
        }

        fn auto_save_interval(&self) -> std::time::Duration {
            eframe::App::auto_save_interval(&self.app)
        }
    }

    pub fn start() {
        eframe::WebLogger::init(log::LevelFilter::Info).ok();
        capture_app_shortcuts();
        wasm_bindgen_futures::spawn_local(async {
            let Some(document) = web_sys::window().and_then(|w| w.document()) else {
                log::error!("no document");
                return;
            };
            let result = match document
                .get_element_by_id(CANVAS_ID)
                .and_then(|e| e.dyn_into::<web_sys::HtmlCanvasElement>().ok())
            {
                Some(canvas) => run(canvas).await,
                None => Err(format!("missing <canvas id=\"{CANVAS_ID}\">")),
            };
            if let Err(message) = result {
                log::error!("Fogbreak Material failed to start: {message}");
                dispatch_host_event("failed", &json!({ "message": message }));
            }
        });
    }

    async fn run(canvas: web_sys::HtmlCanvasElement) -> Result<(), String> {
        download_library().await;
        let session = materialcraft_engine::new_session();
        let mut options = eframe::WebOptions::default();
        if query().contains("webgl")
            && let eframe::egui_wgpu::WgpuSetup::CreateNew(create) = &mut options.wgpu_options.wgpu_setup
        {
            create.instance_descriptor.backends = eframe::wgpu::Backends::GL;
        }
        eframe::WebRunner::new()
            .start(
                canvas,
                options,
                Box::new(|cc| Ok(Box::new(FogbreakMaterialOverlay::new(cc, session)))),
            )
            .await
            .map_err(|e| e.as_string().unwrap_or_else(|| format!("{e:?}")))
    }

    async fn download_library() {
        use materialcraft_formats::sbs::library;
        let Some(window) = web_sys::window() else { return };
        let controller = web_sys::AbortController::new().ok();
        let init = web_sys::RequestInit::new();
        init.set_signal(controller.as_ref().map(|c| c.signal()).as_ref());
        let abort = controller.map(|c| Closure::<dyn FnMut()>::new(move || c.abort()));
        let timer = abort.as_ref().and_then(|abort| {
            window
                .set_timeout_with_callback_and_timeout_and_arguments_0(
                    abort.as_ref().unchecked_ref(),
                    LIBRARY_DOWNLOAD_TIMEOUT_MS,
                )
                .ok()
        });

        let requests: Vec<_> = library::external_assets()
            .iter()
            .map(|relative| {
                let url = String::from(js_sys::encode_uri(&format!("{LIBRARY_URL}/{relative}")));
                (*relative, wasm_bindgen_futures::JsFuture::from(window.fetch_with_str_and_init(&url, &init)))
            })
            .collect();
        for (relative, request) in requests {
            if let Err(e) = fetch_bytes(request).await.and_then(|bytes| library::install(relative, bytes)) {
                log::warn!("couldn't download sbs://{relative}: {e}");
            }
        }

        if let Some(timer) = timer {
            window.clear_timeout_with_handle(timer);
        }
        drop(abort);
    }

    async fn fetch_bytes(request: wasm_bindgen_futures::JsFuture) -> Result<Vec<u8>, String> {
        let response: web_sys::Response = request.await.and_then(|r| r.dyn_into()).map_err(|e| format!("{e:?}"))?;
        if !response.ok() {
            return Err(format!("HTTP {}", response.status()));
        }
        let buffer = response.array_buffer().map_err(|e| format!("{e:?}"))?;
        let buffer = wasm_bindgen_futures::JsFuture::from(buffer).await.map_err(|e| format!("{e:?}"))?;
        Ok(js_sys::Uint8Array::new(&buffer).to_vec())
    }

    fn capture_app_shortcuts() {
        let Some(window) = web_sys::window() else { return };
        let on_key = Closure::<dyn FnMut(web_sys::KeyboardEvent)>::new(|e: web_sys::KeyboardEvent| {
            let ctrl = e.ctrl_key() || e.meta_key();
            let k = e.key().to_ascii_lowercase();
            let taken = (ctrl && ["s", "o", "d", "a", "z", "y", "e"].contains(&k.as_str())) || k == "f5" || (k == " " && !ctrl);
            if taken {
                e.prevent_default();
            }
        });
        let options = web_sys::AddEventListenerOptions::new();
        options.set_capture(true);
        if let Err(e) = window.add_event_listener_with_callback_and_add_event_listener_options("keydown", on_key.as_ref().unchecked_ref(), &options) {
            log::warn!("couldn't capture shortcuts: {e:?}");
        }
        on_key.forget();
    }

    fn query() -> String {
        web_sys::window().and_then(|w| w.location().search().ok()).unwrap_or_default()
    }
}
