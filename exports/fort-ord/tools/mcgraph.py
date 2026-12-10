"""Tiny driver that builds MaterialCraft node graphs through `materialcraft-cli batch`.

Every node is added with an engine command (graph.node.add / library.add / graph.node.param /
graph.connect), so the saved .sbs is an ordinary MaterialCraft graph that the CLI or the app can
re-open, re-cook and edit. Node ids are assigned sequentially from 1 in an empty graph.
"""

import json
import os
import subprocess
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CLI = os.environ.get("MATERIALCRAFT_CLI", os.path.join(REPO, "target", "release", "materialcraft-cli"))

USAGE = {"basecolor": 0, "normal": 1, "roughness": 2, "metallic": 3, "height": 4, "ambientocclusion": 5}


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hexrgb(h, a=1.0):
    """sRGB '#rrggbb' -> the linear RGBA the graph works in (exports encode basecolor back to sRGB)"""
    h = h.lstrip("#")
    return [round(_lin(int(h[i:i + 2], 16) / 255.0), 6) for i in (0, 2, 4)] + [a]


def run(args, check=True):
    r = subprocess.run([CLI] + args, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"materialcraft-cli {' '.join(args)} failed:\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r


class Graph:
    def __init__(self, name, size=1024):
        self.name = name
        self.size = size
        self.steps = []
        self.n = 0
        self.x = 0

    # -- raw commands -------------------------------------------------------------------------
    def _pos(self):
        self.x += 1
        return [((self.x - 1) % 12) * 200.0, ((self.x - 1) // 12) * 200.0]

    def node(self, definition, **params):
        self.steps.append({"id": "graph.node.add", "params": {"def": definition, "at": self._pos()}})
        self.n += 1
        nid = self.n
        for k, v in params.items():
            self.param(nid, k, v)
        return nid

    def lib(self, entry, **params):
        self.steps.append({"id": "library.add", "params": {"entry": entry, "at": self._pos()}})
        self.n += 1
        nid = self.n
        for k, v in params.items():
            self.param(nid, k, v)
        return nid

    def param(self, nid, name, value):
        self.steps.append({"id": "graph.node.param", "params": {"id": nid, "param": name, "value": value}})

    def base(self, nid, name, value):
        self.steps.append({"id": "graph.node.base", "params": {"id": nid, "param": name, "value": value}})

    def link(self, src, dst, to_port, from_port=None):
        p = {"from": src, "to": dst, "toPort": to_port}
        if from_port:
            p["fromPort"] = from_port
        self.steps.append({"id": "graph.connect", "params": p})
        return dst

    # -- helpers ------------------------------------------------------------------------------
    def gray(self, v):
        return self.node("uniform", color_mode=False, color=[v, v, v, 1.0])

    def color(self, h):
        return self.node("uniform", color_mode=True, color=hexrgb(h))

    def levels(self, src, in_low=0.0, in_high=1.0, out_low=0.0, out_high=1.0, mid=0.5):
        f4 = lambda v: v if isinstance(v, list) else [v, v, v, v]
        n = self.node("levels", in_low=f4(in_low), in_high=f4(in_high), out_low=f4(out_low), out_high=f4(out_high), in_mid=f4(mid))
        return self.link(src, n, "input")

    BLEND = {"copy": 0, "add": 1, "sub": 2, "mul": 3, "addsub": 4, "max": 5, "min": 6, "switch": 7,
             "divide": 8, "overlay": 9, "screen": 10, "softlight": 11, "difference": 12}

    def blend(self, fg, bg, mode="copy", opacity=1.0, mask=None):
        n = self.node("blend", mode=self.BLEND[mode], opacity=opacity)
        self.link(fg, n, "foreground")
        self.link(bg, n, "background")
        if mask is not None:
            self.link(mask, n, "mask")
        return n

    def gmap(self, src, keys):
        """keys: [(position, '#rrggbb'), ...] -> colour image from a grayscale one"""
        n = self.node("gradient_map", color_mode=True)
        self.steps.append({"id": "graph.node.param", "params": {"id": n, "param": "gradient", "value": [[float(p), hexrgb(c)] for p, c in keys]}})
        return self.link(src, n, "input")

    def blur(self, src, intensity):
        return self.link(src, self.node("blur", intensity=intensity), "input")

    def dblur(self, src, intensity, angle=0.0):
        return self.link(src, self.node("directional_blur", intensity=intensity, angle=angle), "input")

    def warp(self, src, grad, intensity):
        n = self.node("warp", intensity=intensity)
        self.link(src, n, "input")
        return self.link(grad, n, "gradient")

    def dwarp(self, src, by, intensity, angle=0.0):
        n = self.node("directional_warp", intensity=intensity, angle=angle)
        self.link(src, n, "input")
        return self.link(by, n, "intensity_input")

    def xform(self, src, sx=1.0, sy=1.0, ox=0.0, oy=0.0):
        n = self.node("transformation", matrix=[sx, 0.0, 0.0, sy], offset=[ox, oy])
        return self.link(src, n, "input")

    def gconv(self, src):
        return self.link(src, self.node("grayscale_conversion"), "input")

    def normal(self, height, intensity):
        n = self.node("normal", intensity=intensity, opengl=True, height_alpha=False)
        return self.link(height, n, "input")

    def orm(self, ao, rough, metal):
        s1 = self.node("channels_shuffle", red=0, green=4, blue=0, alpha=3)
        self.link(ao, s1, "input1")
        self.link(rough, s1, "input2")
        s2 = self.node("channels_shuffle", red=0, green=1, blue=4, alpha=3)
        self.link(s1, s2, "input1")
        self.link(metal, s2, "input2")
        s3 = self.node("channels_shuffle", red=0, green=1, blue=2, alpha=4)  # opaque alpha
        self.link(s2, s3, "input1")
        self.link(self.gray(1.0), s3, "input2")
        return s3

    def output(self, src, identifier, usage=None, bits=8):
        """an output node; `bits` sets its own file depth (output format 0 = U8, 1 = U16)"""
        u = USAGE.get(identifier, 0) if usage is None else usage
        n = self.node("output", identifier=identifier, usage=u)
        self.base(n, "format", {8: 0, 16: 1}[bits])
        return self.link(src, n, "input")

    # -- build --------------------------------------------------------------------------------
    def save(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="mcg_")
        empty = os.path.join(tmp, "empty.sbs")
        run(["new", "empty", empty, "--name", self.name, "--size", str(self.size)])
        script = {"open": empty, "steps": self.steps, "save": os.path.abspath(path)}
        sp = os.path.join(tmp, "script.json")
        with open(sp, "w") as f:
            json.dump(script, f)
        r = run(["batch", sp], check=False)
        if r.returncode != 0:
            raise RuntimeError(f"batch for {self.name} failed: {r.stdout[-2000:]} {r.stderr[-2000:]}")
        return path


def export(sbs, outdir, outputs, depth=None, size=1024, color_spaces=None):
    """cook once and write the outputs; depth None keeps each output node's own format"""
    os.makedirs(outdir, exist_ok=True)
    for o in outputs:  # file.export never overwrites
        f = os.path.join(outdir, o + ".png")
        if os.path.exists(f):
            os.remove(f)
    params = {"dir": os.path.abspath(outdir), "format": "png", "pattern": "$(identifier)", "size": size, "outputs": outputs}
    r = run(["run", sbs, "file.export", json.dumps(params)])
    return json.loads(r.stdout)
