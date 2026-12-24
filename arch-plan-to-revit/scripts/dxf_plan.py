# -*- coding: utf-8 -*-
"""一般 DXF 平面（不是 arch-sketch-to-plan 的 generator 畫的）→ 牆中心線、柱、開口候選。
    python -B -X utf8 dxf_plan.py 1F.dxf --list                    先看圖層、圖元數、範圍，跟使用者確認哪層是牆、柱、單位
    python -B -X utf8 dxf_plan.py 1F.dxf --walls A-WALL --cols S-COLS --t 0.2,0.12 --unit 1000 --origin 0,0 --rot 0 --out plan_1F.json
build_model.py 裡：
    import dxf_plan; gaps = dxf_plan.load(m, "1F", "plan_1F.json")       # 牆、柱進模型；gaps = 開口候選，確認過再 m.door()
牆 = 兩條平行線，間距等於使用者給的牆厚之一。推出來的是「讀圖結果」：一定要看疊圖 PNG（紅＝中心線，黃＝開口候選，灰＝原圖），漏的、多的列給使用者看。
"""
import argparse
import collections
import json
import math

import ezdxf
from ezdxf import path as epath


def entities(doc):
    def walk(es, parent=None):
        for e in es:
            if e.dxftype() == "INSERT":
                for v in walk(e.virtual_entities(), e.dxf.layer):
                    yield v
            else:
                yield (parent if parent and e.dxf.layer == "0" else e.dxf.layer), e
    return walk(doc.modelspace())


def pts_of(e, unit):
    try:
        return [(v.x, v.y) for v in epath.make_path(e).flattening(0.005 * unit)]
    except Exception:
        return []


def read(a):
    doc = ezdxf.readfile(a.dxf)
    ox, oy = [float(v) for v in a.origin.split(",")]
    c, s = math.cos(-math.radians(a.rot)), math.sin(-math.radians(a.rot))
    T = lambda p: ((p[0] - ox) / a.unit * c - (p[1] - oy) / a.unit * s, (p[0] - ox) / a.unit * s + (p[1] - oy) / a.unit * c)
    out = collections.defaultdict(list)
    for lay, e in entities(doc):
        q = [T(p) for p in pts_of(e, a.unit)]
        if len(q) > 1:
            out[lay].append(q)
    return doc, out


def centerlines(segs, ts, tol=0.006, lap=0.15):
    """平行、間距＝牆厚、重疊 ≥ lap 的兩條線 → 中心線；同一條線上相接的合併"""
    S = []
    for a, b in segs:
        L = math.dist(a, b)
        if L >= 0.05:
            ang = math.atan2(b[1] - a[1], b[0] - a[0]) % math.pi
            ang = 0.0 if math.pi - ang < 1e-4 else ang
            u = (math.cos(ang), math.sin(ang))
            k = sorted(p[0] * u[0] + p[1] * u[1] for p in (a, b))
            S.append((round(ang, 3), -a[0] * u[1] + a[1] * u[0], k[0], k[1], u))
    S.sort(key=lambda s: (s[0], s[1]))
    raw = collections.defaultdict(list)
    for i, p in enumerate(S):
        for q in S[i + 1:]:
            if q[0] - p[0] > 0.002 or q[1] - p[1] > max(ts) + tol:
                break
            t = next((t for t in ts if abs(q[1] - p[1] - t) <= tol), None)
            lo, hi = max(p[2], q[2]), min(p[3], q[3])
            if t and hi - lo >= lap:
                raw[(p[0], round((p[1] + q[1]) / 2, 2), t)].append((lo, hi, p[4], (p[1] + q[1]) / 2))
    walls, gaps = [], []
    for (ang, _, t), iv in raw.items():
        iv.sort()
        run = [list(iv[0][:2])]
        for lo, hi, _, _ in iv[1:]:
            if lo <= run[-1][1] + 0.02:
                run[-1][1] = max(run[-1][1], hi)
            else:
                run.append([lo, hi])
        u, off = iv[0][2], iv[0][3]
        P = lambda k: [round(k * u[0] - off * u[1], 4), round(k * u[1] + off * u[0], 4)]
        walls += [{"a": P(lo), "b": P(hi), "t": t} for lo, hi in run]
        for (_, a), (b, _) in zip(run, run[1:]):
            if 0.6 <= b - a <= 4.0:
                gaps.append({"a": P(a), "b": P(b), "c": P((a + b) / 2), "w": round(b - a, 3), "t": t})
    ends = [(w, k) for w in walls for k in ("a", "b")]                    # 牆角：線只畫到內角 → 端點延伸到另一道牆的中心線
    new = []
    for w, k in ends:
        p, q = w[k], w["b" if k == "a" else "a"]
        L = math.dist(p, q)
        u = ((p[0] - q[0]) / L, (p[1] - q[1]) / L)
        for o in walls:
            v = (o["b"][0] - o["a"][0], o["b"][1] - o["a"][1])
            den = u[0] * v[1] - u[1] * v[0]
            if o is w or abs(den) < 1e-6:
                continue
            r = (o["a"][0] - p[0], o["a"][1] - p[1])
            s, t = (r[0] * v[1] - r[1] * v[0]) / den, (r[0] * u[1] - r[1] * u[0]) / den
            m = (max(ts) / 2 + 0.02) / math.hypot(*v)
            if 0 < s <= o["t"] / 2 + 0.02 and -m <= t <= 1 + m:
                new.append((w, k, [round(p[0] + u[0] * s, 4), round(p[1] + u[1] * s, 4)]))
                break
    for w, k, p in new:
        w[k] = p
    return walls, gaps


def load(m, storey, path, bridge=True, max_gap=4.0):
    """牆、柱放進 modelkit.Model。bridge：開口候選處把牆接起來（門洞之後由 m.door() 開）；回傳開口候選清單"""
    d = json.load(open(path, encoding="utf-8"))
    for w in d["walls"]:
        m.wall(w["a"], w["b"], w["t"], storey, kind=w.get("kind", "rc"))
    for c in d["columns"]:
        m.column(c["c"], c["w"], c["d"], storey)
    if bridge:
        for g in d["gaps"]:
            if g["w"] <= max_gap:
                m.wall(g["a"], g["b"], g["t"], storey)
    return d["gaps"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dxf"); ap.add_argument("--list", action="store_true")
    ap.add_argument("--walls", default=""); ap.add_argument("--cols", default=""); ap.add_argument("--t", default="0.2,0.15,0.12")
    ap.add_argument("--unit", type=float, default=1000.0, help="每公尺幾個 CAD 單位"); ap.add_argument("--origin", default="0,0", help="當原點的角（CAD 座標）")
    ap.add_argument("--rot", type=float, default=0.0, help="局部 x 軸在 CAD 裡的方位（度）"); ap.add_argument("--out", default="plan.json")
    a = ap.parse_args()
    doc, L = read(a)
    if a.list:
        print("INSUNITS =", doc.header.get("$INSUNITS"), "（4 = mm、5 = cm、6 = m；很多圖沒設對，用已知尺寸核對）")
        for k, v in sorted(L.items(), key=lambda t: -len(t[1])):
            xs, ys = [p[0] for q in v for p in q], [p[1] for q in v for p in q]
            print("  %-26s %5d  x %.2f…%.2f  y %.2f…%.2f" % (k, len(v), min(xs), max(xs), min(ys), max(ys)))
        raise SystemExit
    segs = [(q[i], q[i + 1]) for k in a.walls.split(",") for q in L.get(k.strip(), []) for i in range(len(q) - 1)]
    walls, gaps = centerlines(segs, sorted(float(t) for t in a.t.split(",")))
    cols = []
    for k in a.cols.split(","):
        for q in L.get(k.strip(), []):
            xs, ys = [p[0] for p in q], [p[1] for p in q]
            w, d = max(xs) - min(xs), max(ys) - min(ys)
            c = [round((max(xs) + min(xs)) / 2, 4), round((max(ys) + min(ys)) / 2, 4)]
            if 0.15 <= w <= 2.0 and 0.15 <= d <= 2.0 and not any(math.dist(c, o["c"]) < 0.05 for o in cols):
                cols.append({"c": c, "w": round(w, 3), "d": round(d, 3)})
    json.dump({"walls": walls, "columns": cols, "gaps": gaps}, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(14, 10))
    for v in L.values():
        for q in v:
            ax.plot(*zip(*q), color="#b0b0b0", lw=.5)
    for w in walls:
        ax.plot(*zip(w["a"], w["b"]), color="red", lw=1.4)
    for g in gaps:
        ax.plot(*zip(g["a"], g["b"]), color="#e0a000", lw=3); ax.text(*g["c"], "%.2f" % g["w"], fontsize=7)
    for c in cols:
        ax.plot(*c["c"], "s", color="blue", ms=4)
    ax.set_aspect("equal"); fig.savefig(a.out.replace(".json", "_check.png"), dpi=130)
    # 牆圖層裡沒有配到對的線：漏讀的牆多半在這裡
    import shapely.geometry as sg
    from shapely.ops import unary_union
    cover = unary_union([sg.LineString([w["a"], w["b"]]).buffer(w["t"] / 2 + 0.03) for w in walls] + [sg.Point(c["c"]).buffer(max(c["w"], c["d"])) for c in cols] or [sg.Point(0, 0)])
    lost = sum(sg.LineString(s).difference(cover).length for s in segs if math.dist(*s) > 0.01)
    print("牆 %d、柱 %d、開口候選 %d；牆圖層上沒配到對的線共 %.1f m → 看 %s" % (len(walls), len(cols), len(gaps), lost, a.out.replace(".json", "_check.png")))
