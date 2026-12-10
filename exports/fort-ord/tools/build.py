"""Build, export and check the Fort Ord material library with materialcraft-cli.

usage: python3 build.py [name-substring ...]
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from mcgraph import Graph, export  # noqa: E402
import materials  # noqa: E402

ROOT = os.environ.get("FORTORD_ROOT", os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
SIZE = int(os.environ.get("FORTORD_SIZE", "1024"))


def build(m):
    g = Graph(m["name"], SIZE)
    intensity = m["recipe"](g)
    sbs = os.path.join(ROOT, "graphs", m["name"] + ".sbs")
    g.save(sbs)
    out = os.path.join(ROOT, m["name"])
    export(sbs, out, ["basecolor", "normal", "orm", "height"], None, SIZE,
           {"basecolor": "srgb", "normal": "raw", "orm": "raw", "height": "raw"})
    return {"normal_intensity": round(intensity, 3), "nodes": g.n}


if __name__ == "__main__":
    want = sys.argv[1:]
    for m in materials.MATERIALS:
        if want and not any(w in m["name"] for w in want):
            continue
        t = time.time()
        try:
            info = build(m)
        except Exception as e:  # keep going: report the failure
            print(f"{m['name']:34s} FAILED: {str(e)[-400:]}", flush=True)
            continue
        print(f"{m['name']:34s} {time.time() - t:6.1f}s nodes={info['nodes']} normal={info['normal_intensity']}", flush=True)
        with open(os.path.join(ROOT, m["name"], ".build.json"), "w") as f:
            json.dump(info, f)
