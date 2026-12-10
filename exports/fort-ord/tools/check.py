"""Check, preview and catalogue the exported Fort Ord materials.

  python3 check.py            # all materials that have been exported

For every material:
  * repack the PNGs losslessly (drop an alpha channel that is fully opaque; pixel values unchanged);
  * albedo check on basecolor (sRGB 8-bit): flags pure black/white and reports percentiles;
  * seam check: tiles each map 2x2 and compares the step across the wrap (last column -> first,
    last row -> first) with the ordinary pixel-to-pixel step inside the image;
  * lit preview: `materialcraft-cli render --scene sphere --hq` of the graph;
then writes manifest.json and contact-sheet.png.
"""
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(__file__))
from mcgraph import CLI  # noqa: E402
import materials  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MAPS = ["basecolor", "normal", "orm", "height"]
LICENCE = "original procedural output, CC0 1.0"


def load(path):
    im = Image.open(path)
    if im.mode in ("I;16", "I;16B", "I"):
        return np.asarray(im, dtype=np.float64) / 65535.0, im
    return np.asarray(im, dtype=np.float64) / 255.0, im


def repack(path):
    im = Image.open(path)
    if im.mode == "RGBA":
        a = np.asarray(im)
        if (a[..., 3] == 255).all():
            im = im.convert("RGB")
    tmp = path + ".tmp"
    im.save(tmp, format="PNG", optimize=True)
    os.replace(tmp, path)  # never leave a half-written map behind
    return im.mode


def seam(arr):
    """Compare the step across each wrap edge with the steps between neighbouring columns (rows) inside the
    map, per channel. Ratio = wrap step / largest inner column (row) step: <= 1 means the edge is no harder
    than an edge that is already inside the tile (e.g. a joint that happens to sit on the border)."""
    if arr.ndim == 2:
        arr = arr[..., None]
    arr = arr[..., :3] if arr.shape[-1] >= 3 else arr
    cols = np.abs(np.diff(arr, axis=1)).mean(axis=0)  # (w-1, c): mean step at each inner column boundary
    rows_ = np.abs(np.diff(arr, axis=0)).mean(axis=1)  # (h-1, c)
    wrap_x = np.abs(arr[:, 0] - arr[:, -1]).mean(axis=0)
    wrap_y = np.abs(arr[0] - arr[-1]).mean(axis=0)
    eps = 1e-3
    rx = float(np.max((wrap_x + eps) / (cols.max(axis=0) + eps)))
    ry = float(np.max((wrap_y + eps) / (rows_.max(axis=0) + eps)))
    return round(rx, 3), round(ry, 3), float(np.max(wrap_x)), float(np.max(wrap_y))


def albedo(path):
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64)
    lum = a.mean(axis=2)
    return {
        "mean_srgb": [round(float(v), 1) for v in a.reshape(-1, 3).mean(0)],
        "luma_p0_5": round(float(np.percentile(lum, 0.5)), 1),
        "luma_p50": round(float(np.percentile(lum, 50)), 1),
        "luma_p99_5": round(float(np.percentile(lum, 99.5)), 1),
        "min": int(a.min()),
        "max": int(a.max()),
    }


def preview(name):
    sbs = os.path.join(ROOT, "graphs", name + ".sbs")
    out = os.path.join(ROOT, name, "preview.png")
    if os.path.exists(out):
        os.remove(out)
    r = subprocess.run([CLI, "render", sbs, out, "--scene", "sphere", "--size", "384x384", "--hq", "--displacement", "0.01",
                        "--yaw", "30", "--pitch", "20"], capture_output=True, text=True)
    return out if r.returncode == 0 and os.path.exists(out) else None


def main():
    entries, problems = [], []
    for m in materials.MATERIALS:
        name = m["name"]
        d = os.path.join(ROOT, name)
        if not all(os.path.exists(os.path.join(d, f + ".png")) for f in MAPS):
            problems.append(f"{name}: not exported")
            continue
        files, seams = [], {}
        for f in MAPS:
            p = os.path.join(d, f + ".png")
            mode = repack(p)
            arr, im = load(p)
            rx, ry, wx, wy = seam(arr)
            ok = (rx <= 1.1 or wx < 0.004) and (ry <= 1.1 or wy < 0.004)
            seams[f] = {"ratio_x": rx, "ratio_y": ry, "ok": bool(ok)}
            if not ok:
                problems.append(f"{name}/{f}: possible seam (x {rx}, y {ry})")
            desc = {"basecolor": "sRGB 8-bit" + (" RGBA (alpha = coverage)" if mode == "RGBA" else " RGB"),
                    "normal": "tangent-space normal, OpenGL convention (+Y up), 8-bit RGB",
                    "orm": "R ambient occlusion, G roughness, B metalness; linear 8-bit RGB",
                    "height": "16-bit grayscale, 0 = lowest, 1 = highest (see height_depth_m)"}[f]
            files.append({"file": f"{name}/{f}.png", "map": f, "size": list(im.size), "mode": mode, "description": desc})
        alb = albedo(os.path.join(d, "basecolor.png"))
        if alb["luma_p0_5"] < 12 or alb["luma_p99_5"] > 243:
            problems.append(f"{name}: basecolor near pure black/white {alb}")
        build = {}
        bj = os.path.join(d, ".build.json")
        if os.path.exists(bj):
            build = json.load(open(bj))
        pv = preview(name)
        if pv:
            files.append({"file": f"{name}/preview.png", "map": "preview", "size": [384, 384], "mode": "RGB",
                          "description": "lit preview from materialcraft-cli render --scene sphere --hq (not a texture)"})
        else:
            problems.append(f"{name}: preview render failed")
        entries.append({
            "name": name,
            "category": m["category"],
            "era": m["era"],
            "meters_per_tile": m["meters_per_tile"],
            "tile_size_px": 1024,
            "height_depth_m": m["height_depth_m"],
            "normal_intensity": build.get("normal_intensity"),
            "description": m["notes"],
            "files": files,
            "graph": f"graphs/{name}.sbs",
            "graph_nodes": build.get("nodes"),
            "licence": LICENCE,
            "checks": {"albedo": alb, "seams_2x2": seams},
        })
        print(f"{name:34s} albedo p50={alb['luma_p50']:6.1f} [{alb['luma_p0_5']}, {alb['luma_p99_5']}] "
              f"seams {'ok' if all(s['ok'] for s in seams.values()) else 'CHECK'}", flush=True)

    manifest = {
        "library": "Fort Ord Through Time: PBR surface materials",
        "generator": "materialcraft-cli (fogbreak-platform/materialcraft fork); graphs built by exports/fort-ord/tools",
        "licence": LICENCE,
        "licence_note": "Every map is original procedural output of the graphs in graphs/, made only from MaterialCraft "
                        "atomic nodes and its bundled node library (MIT OR Apache-2.0); no photos, scans, bitmaps or AI "
                        "image generators. Dedicated to the public domain under CC0 1.0.",
        "conventions": {
            "basecolor": "sRGB, 8-bit; RGBA only where alpha carries coverage",
            "normal": "OpenGL / three.js convention: +X right, +Y up (green up)",
            "orm": "R = ambient occlusion, G = roughness, B = metalness (glTF / three.js aoMap + roughnessMap + metalnessMap)",
            "height": "16-bit grayscale; multiply by height_depth_m for metres of relief",
            "tiling": "every map tiles seamlessly; meters_per_tile is the real-world width (and height) of one tile",
            "three_js": "set texture.wrapS = texture.wrapT = RepeatWrapping and repeat = surface_size_m / meters_per_tile; "
                        "basecolor.colorSpace = SRGBColorSpace, the others NoColorSpace",
        },
        "checks": {
            "seams_2x2": "for each map and channel, the mean step across the right/left and top/bottom wrap edges divided by "
                         "the largest mean step between neighbouring inner columns (rows); ok when <= 1.1 (the wrap is no "
                         "harder than an edge already inside the tile, e.g. a joint on the border) or under 1/255",
            "albedo": "luma percentiles of basecolor in sRGB 0-255; flagged below 12 or above 243",
        },
        "count": len(entries),
        "materials": entries,
        "problems": problems,
    }
    with open(os.path.join(ROOT, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    contact_sheet(entries)
    for e in entries:  # build notes are folded into the manifest; drop them only once it is written
        bj = os.path.join(ROOT, e["name"], ".build.json")
        if os.path.exists(bj):
            os.remove(bj)
    print("problems:", json.dumps(problems, indent=1))


def contact_sheet(entries):
    cols, cell, pad, label = 6, 256, 8, 30
    rows = (len(entries) + cols - 1) // cols
    W = cols * (cell * 2 + pad) + pad
    H = rows * (cell + label + pad) + pad + 40
    sheet = Image.new("RGB", (W, H), (236, 234, 228))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 13)
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
    except OSError:
        font = big = ImageFont.load_default()
    d.text((pad, 10), f"Fort Ord Through Time: {len(entries)} procedural PBR materials (basecolor 2x2-tiled | lit preview). "
                      "MaterialCraft, CC0 1.0", fill=(30, 30, 30), font=big)
    for i, e in enumerate(entries):
        x = pad + (i % cols) * (cell * 2 + pad)
        y = 40 + pad + (i // cols) * (cell + label + pad)
        b = Image.open(os.path.join(ROOT, e["name"], "basecolor.png")).convert("RGB").resize((cell // 2, cell // 2), Image.LANCZOS)
        for a in (0, 1):
            for c in (0, 1):
                sheet.paste(b, (x + a * cell // 2, y + label + c * cell // 2))
        pv = os.path.join(ROOT, e["name"], "preview.png")
        if os.path.exists(pv):
            sheet.paste(Image.open(pv).convert("RGB").resize((cell, cell), Image.LANCZOS), (x + cell, y + label))
        d.text((x, y + 2), e["name"], fill=(20, 20, 20), font=font)
        d.text((x, y + 16), f"{e['era']} | {e['meters_per_tile']} m/tile", fill=(90, 90, 90), font=font)
    sheet.save(os.path.join(ROOT, "contact-sheet.png"), optimize=True)


if __name__ == "__main__":
    main()
