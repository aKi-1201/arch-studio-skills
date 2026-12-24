# -*- coding: utf-8 -*-
"""不經過 Revit：arch-plan-to-revit 的 model.json → elev_<side>.json（格式同 rv_elev_extract）。
用途：還沒開 Revit 就想先看量體立面；或測試。使用者在 Revit 手改過之後，一律改用 rv_elev_extract（模型才是現況）。
    python -B -X utf8 elev_from_model.py model.json S W E N
"""
import json
import math
import os
import sys

from shapely.geometry import LineString, Polygon

VIEW = {"S": (0, 1), "N": (0, -1), "W": (1, 0), "E": (-1, 0)}


def convert(M, side, slab_t=0.18, rail_h=1.10):
    DX, DY = VIEW[side]
    D = lambda p: p[0] * DX + p[1] * DY
    U = lambda p: p[0] * DY - p[1] * DX
    els = []

    def prism(rings, z0, z1, cat, kind="mass", glassrail=False):
        """垂直柱體：每條朝向觀者的邊 → 一片面"""
        fs = []
        for r in rings:
            ccw = Polygon(r).exterior.is_ccw
            outer = r is rings[0]
            for a, b in zip(r, r[1:] + r[:1]):
                n = (b[1] - a[1], a[0] - b[0]) if ccw == outer else (a[1] - b[1], b[0] - a[0])
                L = math.hypot(*n)
                if L < 1e-6 or (n[0] * DX + n[1] * DY) / L > -0.02:
                    continue
                f = {"d": min(D(a), D(b)), "d1": max(D(a), D(b)), "loops": [[(U(a), z0), (U(b), z0), (U(b), z1), (U(a), z1)]]}
                if glassrail:
                    f["glassrail"] = True
                fs.append(f)
        if fs:
            els.append({"id": len(els), "cat": cat, "kind": kind, "tag": "", "faces": fs, "edges": []})

    band = lambda a, b, w: [list(p) for p in list(LineString([a, b]).buffer(w / 2, cap_style=2).exterior.coords)[:-1]]
    for w in M["walls"]:
        prism([band(w["a"], w["b"], w["t"])], w["zb"], w["zt"], "OST_Walls")
    for c in M["columns"]:
        (x, y), a, b = c["c"], c["w"] / 2, c["d"] / 2
        prism([[[x - a, y - b], [x + a, y - b], [x + a, y + b], [x - a, y + b]]], c["zb"], c["zt"], "OST_StructuralColumns")
    for f in M["floors"]:
        prism([f["outer"]] + f["holes"], f["z"] - f["t"], f["z"], "OST_Floors")
    for b in M["beams"]:
        prism([band(b["a"], b["b"], b["w"])], b["z"] - b["d"], b["z"], "OST_StructuralFraming")
    for l in M["landings"]:
        prism([l["pts"]], l["z"] - slab_t, l["z"], "OST_Stairs")
    E = lambda p, q: {"d": min(D(p), D(q)), "pts": [(U(p), p[2]), (U(q), q[2])]}
    for f in M["flights"]:
        u, v, h = f["dir"], (-f["dir"][1], f["dir"][0]), f["width"] / 2
        P = lambda s, k: [f["start"][0] + u[0] * s + v[0] * k, f["start"][1] + u[1] * s + v[1] * k]
        for k in range(f["n"]):
            s0, s1, z = k * f["tread"], (k + 1) * f["tread"] if k < f["n"] - 1 else k * f["tread"] + 0.05, f["z0"] + (k + 1) * f["rh"]
            prism([[P(s0, -h), P(s1, -h), P(s1, h), P(s0, h)]], max(f["z0"], z - f["rh"] - 0.17), z, "OST_Stairs")
        run, es = (f["n"] - 1) * f["tread"], []
        for sd in f.get("rails", ""):
            k = (h - 0.04) * (1 if sd == "L" else -1)
            n = max(1, round(run / 0.12))
            z = lambda s: f["z0"] + f["rh"] + s / f["tread"] * f["rh"]
            es += [E(P(0, k) + [z(0) + t], P(run, k) + [z(run) + t]) for t in (rail_h, rail_h - 0.05)]
            es += [E(P(run * i / n, k) + [z(run * i / n)], P(run * i / n, k) + [z(run * i / n) + rail_h - 0.05]) for i in range(n + 1)]
        if es:
            els.append({"id": len(els), "cat": "OST_StairsRailing", "kind": "rail", "tag": "", "faces": [], "edges": es})
    for r in M["rails"]:
        es = []
        for a, b in zip(r["pts"], r["pts"][1:]):
            L = math.dist(a, b)
            if L < 0.05:
                continue
            P = lambda s: [a[0] + (b[0] - a[0]) * s / L, a[1] + (b[1] - a[1]) * s / L]
            es += [E(P(0) + [r["z"] + t], P(L) + [r["z"] + t]) for t in (rail_h, rail_h - 0.04)]
            if r["style"] == "glass":
                n = math.ceil(L / 1.2)
                for k in range(n):
                    prism([band(P(L * k / n + 0.01), P(L * (k + 1) / n - 0.01), 0.012)], r["z"] + 0.08, r["z"] + rail_h - 0.06, "OST_StairsRailing", "mass", True)
            else:
                n = max(1, round(L / 0.12))
                es += [E(P(L * k / n) + [r["z"]], P(L * k / n) + [r["z"] + rail_h - 0.04]) for k in range(n + 1)]
        els.append({"id": len(els), "cat": "OST_StairsRailing", "kind": "rail", "tag": "", "faces": [], "edges": es})
    return {"side": side, "source": "model.json", "elements": els}


if __name__ == "__main__":
    M = json.load(open(sys.argv[1], encoding="utf-8"))
    for s in sys.argv[2:] or "SWEN":
        out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "elev_%s.json" % s)
        d = convert(M, s)
        json.dump(d, open(out, "w", encoding="utf-8"))
        print("saved", out, len(d["elements"]), "elements")
