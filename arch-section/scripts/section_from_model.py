# -*- coding: utf-8 -*-
"""不經過 Revit：arch-plan-to-revit 的 model.json（＋windows.json）→ sect_<名稱>.json，格式同 rv_section_extract。
用途：還沒開 Revit 就想試剖切位置；或測試。使用者在 Revit 手改過之後，一律改用 rv_section_extract（模型才是現況）。
    python -B -X utf8 section_from_model.py A B          （在 project.json、model.json 所在的資料夾跑，或加 --dir 路徑）
"""
import json
import math
import os
import sys

from shapely.geometry import LineString, Point, Polygon

VIEW = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
WAIST = 0.15                                                            # 同 rv_build


def segments(c):
    """剖線 → (看的方向, [(剖切面位置, [u0, u1])])；規則同 rv_section_extract"""
    D = VIEW[c["look"]] if isinstance(c["look"], str) else c["look"]
    n = math.hypot(*D)
    D = (D[0] / n, D[1] / n)
    dep, u = lambda p: p[0] * D[0] + p[1] * D[1], lambda p: p[0] * D[1] - p[1] * D[0]
    legs = [(a, b) for a, b in zip(c["line"], c["line"][1:]) if abs(u(a) - u(b)) > 0.01]
    assert legs, "剖線要跟看的方向垂直：look 是看的方向，不是剖線的走向"
    for a, b in legs:
        assert abs(dep(a) - dep(b)) < 0.01, "剖線的每一段要跟看的方向垂直（轉折處的短線跟看的方向平行）"
    out = sorted([[dep(a), sorted((u(a), u(b)))] for a, b in legs], key=lambda s: s[1][0])
    out[0][1][0], out[-1][1][1] = -1e4, 1e4
    return D, out


def solids(M, W, rail_h=1.10, slab_t=0.18, det=None):
    """模型 → [(類別, kind, [面])]；面 = [外環, 洞…]，點是 3D"""
    out = []
    lift = lambda r, z: [(p[0], p[1], z) for p in r]

    def prism(rings, z0, z1, cat, kind="mass"):
        fs = [[lift(r, z0) for r in rings], [lift(r, z1) for r in rings]]
        for r in rings:
            fs += [[[(*a[:2], z0), (*b[:2], z0), (*b[:2], z1), (*a[:2], z1)]] for a, b in zip(r, list(r[1:]) + [r[0]]) if math.dist(a[:2], b[:2]) > 1e-6]
        out.append((cat, kind, fs))

    def band(a, b, w):
        return [tuple(p) for p in list(LineString([a, b]).buffer(w / 2, cap_style=2).exterior.coords)[:-1]]
    det = det or {}
    holes = []
    for o in M["openings"]:
        ws = [w for w in M["walls"] if LineString([w["a"], w["b"]]).distance(Point(o["c"])) < w["t"] / 2 + 0.03 and w["zb"] < o["zb"] + o["sill"] + 0.1 < w["zt"]]
        for w in ws:
            s = LineString([w["a"], w["b"]]).project(Point(o["c"]))
            holes.append((id(w), s - o["w"] / 2, s + o["w"] / 2, o["zb"] + o["sill"], o["zb"] + o["sill"] + o["h"]))
    for q in W:                                                          # 立面的窗：最外面那道平行的牆
        ax, sg = {"S": (0, 1), "N": (0, -1), "W": (1, 1), "E": (1, -1)}[q["side"]]
        ws = [w for w in M["walls"] if abs(w["a"][1 - ax] - w["b"][1 - ax]) < 0.01 and w["zb"] < q["z1"] - 0.05 and w["zt"] > q["z0"] + 0.05
              and min(max(w["a"][ax], w["b"][ax]), q["b"]) - max(min(w["a"][ax], w["b"][ax]), q["a"]) > 0.05
              and (q.get("ray0") is None or (w["a"][1 - ax] - q["ray0"]) * sg > 0)]
        if not ws:
            continue
        c = min(sg * w["a"][1 - ax] for w in ws)
        for w in [w for w in ws if abs(sg * w["a"][1 - ax] - c) < 0.05]:
            s = sorted(abs(k - w["a"][ax]) for k in (q["a"], q["b"])) if w["a"][ax] <= min(q["a"], q["b"]) or w["a"][ax] >= max(q["a"], q["b"]) else [0, abs((q["b"] if w["b"][ax] > w["a"][ax] else q["a"]) - w["a"][ax])]
            holes.append((id(w), s[0], s[1], q["z0"], q["z1"]))
        t = ws[0]["t"]
        P = lambda s, k: (s, k) if ax == 0 else (k, s)                      # (沿牆, 法線) → 平面
        k0 = sg * (c - t / 2 + det.get("reveal", 0.10))                     # 窗框外緣
        k1 = k0 + sg * det.get("depth", 0.07)
        fr, mu = det.get("frame", 0.05), det.get("mullion", 0.05)
        rc = lambda a, b, x, y: [P(a, x), P(b, x), P(b, y), P(a, y)]
        km = (k0 + k1) / 2
        prism([rc(q["a"] + fr, q["b"] - fr, km - .006, km + .006)], q["z0"] + fr, q["z1"] - fr, "OST_Windows", "winglass")
        for a, b in [(q["a"], q["a"] + fr), (q["b"] - fr, q["b"])] + [(v - mu / 2, v + mu / 2) for v in q.get("vs", [])]:
            prism([rc(a, b, k0, k1)], q["z0"], q["z1"], "OST_Windows", "win")
        for a, b in [(q["z0"], q["z0"] + fr), (q["z1"] - fr, q["z1"])] + [(v - mu / 2, v + mu / 2) for v in q.get("hs", [])]:
            prism([rc(q["a"] + fr, q["b"] - fr, k0, k1)], a, b, "OST_Windows", "win")
    for w in M["walls"]:
        L = math.dist(w["a"], w["b"])
        P = lambda s: (w["a"][0] + (w["b"][0] - w["a"][0]) * s / L, w["a"][1] + (w["b"][1] - w["a"][1]) * s / L)
        hs = [h for h in holes if h[0] == id(w)]
        cuts = sorted(set([0, L] + [min(max(v, 0), L) for h in hs for v in h[1:3]]))
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 1e-4:
                continue
            z = w["zb"]
            for h in sorted((h for h in hs if h[1] < (a + b) / 2 < h[2]), key=lambda h: h[3]):
                if h[3] > z + 1e-4:
                    prism([band(P(a), P(b), w["t"])], z, h[3], "OST_Walls")
                z = max(z, h[4])
            if w["zt"] > z + 1e-4:
                prism([band(P(a), P(b), w["t"])], z, w["zt"], "OST_Walls")
    for c in M["columns"]:
        (x, y), a, b = c["c"], c["w"] / 2, c["d"] / 2
        prism([[(x - a, y - b), (x + a, y - b), (x + a, y + b), (x - a, y + b)]], c["zb"], c["zt"], "OST_StructuralColumns")
    for f in M["floors"]:
        prism([f["outer"]] + f["holes"], f["z"] - f["t"], f["z"], "OST_Floors")
    for b in M["beams"]:
        prism([band(b["a"], b["b"], b["w"])], b["z"] - b["d"], b["z"], "OST_StructuralFraming")
    for l in M["landings"]:
        prism([l["pts"]], l["z"] - slab_t, l["z"], "OST_Stairs")
    bars = []
    for f in M["flights"]:
        n, t, rh, z0, u, v, h = f["n"], f["tread"], f["rh"], f["z0"], f["dir"], (-f["dir"][1], f["dir"][0]), f["width"] / 2
        P = lambda s, k, z: (f["start"][0] + u[0] * s + v[0] * k, f["start"][1] + u[1] * s + v[1] * k, z)
        prof = [(0, z0)]
        for k in range(n):
            prof += [(k * t, z0 + (k + 1) * rh)] + ([((k + 1) * t, z0 + (k + 1) * rh)] if k < n - 1 else [])
        d, e = WAIST * math.sqrt(1 + (rh / t) ** 2) + rh, (n - 1) * t + 0.05
        prof += [(e, z0 + n * rh), (e, z0)] if n * rh - d < 0.02 else [(e, z0 + n * rh), (e, z0 + n * rh - d), ((d - rh) * t / rh, z0)]
        fs = [[[P(s, -h, z) for s, z in prof]], [[P(s, h, z) for s, z in prof]]]
        fs += [[[P(a[0], -h, a[1]), P(b[0], -h, b[1]), P(b[0], h, b[1]), P(a[0], h, a[1])]] for a, b in zip(prof, prof[1:] + prof[:1])]
        out.append(("OST_Stairs", "mass", fs))
        run = (n - 1) * t
        for sd in f.get("rails", ""):
            k = (h - 0.04) * (1 if sd == "L" else -1)
            m, z = max(1, round(run / 0.12)), lambda s: z0 + rh + s / t * rh
            bars.append([(P(0, k, z(0) + q), P(run, k, z(run) + q)) for q in (rail_h, rail_h - 0.05)] + [(P(run * i / m, k, z(run * i / m)), P(run * i / m, k, z(run * i / m) + rail_h - 0.05)) for i in range(m + 1)])
    for r in M["rails"]:
        es = []
        for a, b in zip(r["pts"], r["pts"][1:]):
            L = math.dist(a, b)
            if L < 0.05:
                continue
            P = lambda s, z: (a[0] + (b[0] - a[0]) * s / L, a[1] + (b[1] - a[1]) * s / L, r["z"] + z)
            es += [(P(0, q), P(L, q)) for q in (rail_h, rail_h - 0.04)]
            if r["style"] == "glass":
                n = math.ceil(L / 1.2)
                for k in range(n):
                    prism([band(P(L * k / n + .01, 0)[:2], P(L * (k + 1) / n - .01, 0)[:2], 0.012)], r["z"] + .08, r["z"] + rail_h - .06, "OST_StairsRailing", "glassrail")
            else:
                n = max(1, round(L / 0.12))
                es += [(P(L * k / n, 0), P(L * k / n, rail_h - .04)) for k in range(n + 1)]
        bars.append(es)
    return out, bars


def convert(M, W, cfg, name):
    c = cfg["section"]["cuts"][name]
    D, segs = segments(c)
    depth = c.get("depth", 8.0)
    sol, bars = solids(M, W, cfg.get("rail_h", 1.10), cfg.get("slab_t", 0.18), cfg.get("window_detail"))
    uz = lambda p: (round(p[0] * D[1] - p[1] * D[0], 4), round(p[2], 4))
    data = []
    for at, ur in segs:
        dd, els = lambda p: p[0] * D[0] + p[1] * D[1] - at - 1e-6, []
        for cat, kind, fs in sol:
            ds = [dd(p) for f in fs for r in f for p in r]
            if max(ds) < 1e-3 or min(ds) > depth:
                continue
            glass = kind in ("winglass", "glassrail")
            e = {"id": len(els), "cat": cat, "kind": {"winglass": "win", "glassrail": "rail"}.get(kind, kind), "tag": "", "glass": glass, "cut": [], "segs": [], "faces": [], "edges": []}
            mid = [sum(p[i] for r in fs[0] + fs[1] for p in r) / sum(len(r) for r in fs[0] + fs[1]) for i in range(3)]
            for f in fs:
                hit = []
                for r in f:
                    for a, b in zip(r, r[1:] + r[:1]):
                        da, db = dd(a), dd(b)
                        if (da >= 0) != (db >= 0):
                            k = da / (da - db)
                            hit.append(uz([a[i] + (b[i] - a[i]) * k for i in range(3)]))
                hit.sort()
                e["segs"] += [[p, q] for p, q in zip(hit[::2], hit[1::2]) if p != q]
                n = [0.0, 0.0, 0.0]                                          # Newell 法線，方向用「背離實體中心」決定；凹的輪廓兩面都留，遮擋會處理
                for a, b in zip(f[0], f[0][1:] + f[0][:1]):
                    n[0] += (a[1] - b[1]) * (a[2] + b[2]); n[1] += (a[2] - b[2]) * (a[0] + b[0]); n[2] += (a[0] - b[0]) * (a[1] + b[1])
                L = math.hypot(*n)
                if L < 1e-9 or abs(n[0] * D[0] + n[1] * D[1]) / L < 0.02:
                    continue
                if len(f[0]) == 4 and cat != "OST_Floors" and cat != "OST_Stairs":
                    out_ = sum((f[0][0][i] - mid[i]) * n[i] for i in range(3))
                    if (n[0] * D[0] + n[1] * D[1]) * out_ > 0:
                        continue
                if max(dd(p) for r in f for p in r) > 1e-4:
                    e["faces"].append({"loops": [[uz(p) for p in r] for r in f], "dv": [[round(dd(p), 3) for p in r] for r in f], "glass": glass})
            if e["segs"] or e["faces"]:
                if glass:
                    e["segglass"] = True
                els.append(e)
        for b in bars:
            es = []
            for p, q in b:
                da, db = dd(p), dd(q)
                if max(da, db) < 0 or min(da, db) > depth:
                    continue
                if min(da, db) < 0:
                    k = da / (da - db)
                    m = [p[i] + (q[i] - p[i]) * k for i in range(3)]
                    p, q = (m, q) if da < 0 else (p, m)
                if uz(p) != uz(q):
                    es.append({"d": round(max(0.0, min(dd(p), dd(q))), 3), "cut": False, "pts": [uz(p), uz(q)]})
            if es:
                els.append({"id": len(els), "cat": "OST_StairsRailing", "kind": "rail", "tag": "", "cut": [], "segs": [], "faces": [], "edges": es})
        data.append({"at": at, "u": ur, "elements": els})
    return {"name": name, "d": list(D), "depth": depth, "line": c["line"], "source": "model.json", "segs": data}


if __name__ == "__main__":
    av, d = sys.argv[1:], "."
    if "--dir" in av:
        i = av.index("--dir"); d = av[i + 1]; del av[i:i + 2]
    rd = lambda n: json.load(open(os.path.join(d, n), encoding="utf-8")) if os.path.exists(os.path.join(d, n)) else []
    cfg, M, W = rd("project.json"), rd("model.json"), rd("windows.json")
    for s in av or list(cfg["section"]["cuts"]):
        g = convert(M, W, cfg, s)
        json.dump(g, open(os.path.join(d, "sect_%s.json" % s), "w", encoding="utf-8"))
        print("saved sect_%s.json" % s, sum(len(q["elements"]) for q in g["segs"]), "elements")
