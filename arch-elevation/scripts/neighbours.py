# -*- coding: utf-8 -*-
"""基地 CAD 的鄰房輪廓＋樓層標註（台灣地形圖的「4R」= 4 層 RC、「1B」= 1 層磚）→ neighbours.json（立面的鄰房剪影）
    python -B -X utf8 neighbours.py 基地.dxf --bldg 5 --text 5 --unit 1000 --origin X,Y --rot 0 --site "0,0 30,0 30,20 0,20" [--floor-h 3.3]
unit／origin／rot 跟平面 generator 的 frame 相同，座標才會對上。--site = 基地界線（局部座標 m）。
沒有標註的當 1 層並列出來 → 問使用者或請他看街景；估的高度要跟使用者說是估的。看 neighbours_check.png 核對。
"""
import argparse
import json
import math
import re

import ezdxf
from ezdxf import path as epath
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

ap = argparse.ArgumentParser()
ap.add_argument("dxf"); ap.add_argument("--bldg", required=True); ap.add_argument("--text", default="")
ap.add_argument("--unit", type=float, default=1000.0); ap.add_argument("--origin", default="0,0"); ap.add_argument("--rot", type=float, default=0.0)
ap.add_argument("--site", required=True); ap.add_argument("--floor-h", type=float, default=3.3); ap.add_argument("--reach", type=float, default=60.0)
ap.add_argument("--out", default="neighbours.json")
a = ap.parse_args()
ox, oy = [float(v) for v in a.origin.split(",")]
c, s = math.cos(-math.radians(a.rot)), math.sin(-math.radians(a.rot))
T = lambda x, y: ((x - ox) / a.unit * c - (y - oy) / a.unit * s, (x - ox) / a.unit * s + (y - oy) / a.unit * c)
site = [[float(v) for v in p.split(",")] for p in a.site.split()]
near = Polygon(site).buffer(a.reach)
lb, lt = a.bldg.split(","), (a.text or a.bldg).split(",")
lines, labels = [], []


def walk(es):
    for e in es:
        if e.dxftype() == "INSERT":
            yield from walk(e.virtual_entities())
        else:
            yield e


for e in walk(ezdxf.readfile(a.dxf).modelspace()):
    if e.dxftype() in ("TEXT", "MTEXT") and e.dxf.layer in lt:
        m = re.fullmatch(r"(\d+)\s*([A-Z]?)", (e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()).strip())
        if m:
            labels.append((Point(T(e.dxf.insert.x, e.dxf.insert.y)), int(m.group(1)), m.group(2)))
    elif e.dxf.layer in lb:
        try:
            es = list(e.virtual_entities()) if e.dxftype() == "POLYLINE" and not e.is_2d_polyline else [e]
            for k in es:
                q = [T(p.x, p.y) for p in epath.make_path(k).flattening(0.02 * a.unit)]
                if len(q) > 1 and LineString(q).length > 0.05:
                    lines.append(LineString(q))
        except Exception:
            pass
lines = [l for l in lines if l.intersects(near)]
B = [p for p in polygonize(unary_union(lines)) if p.area > 6 and p.intersection(Polygon(site)).area < 0.5 * p.area]
out = []
for p in B:
    hit = [(n, k) for q, n, k in labels if p.buffer(0.3).contains(q)]
    n, k = max(hit) if hit else (1, "?")
    out.append({"poly": [[round(x, 3), round(y, 3)] for x, y in list(p.exterior.coords)[:-1]], "floors": n, "kind": k, "h": round(n * a.floor_h, 2), "labelled": bool(hit)})
json.dump({"floor_h": a.floor_h, "site": site, "buildings": out}, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
print("鄰房 %d 棟，有樓層標註 %d；沒標註的先當 1 層，請確認" % (len(out), sum(b["labelled"] for b in out)))
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(10, 10))
for b in out:
    ax.fill(*zip(*b["poly"]), fc="#9db" if b["labelled"] else "#fb8", ec="k", lw=.4)
    q = Polygon(b["poly"]).representative_point(); ax.text(q.x, q.y, "%d%s" % (b["floors"], b["kind"]), fontsize=7, ha="center")
ax.fill(*zip(*site), fc="none", ec="red"); ax.set_aspect("equal"); fig.savefig(a.out.replace(".json", "_check.png"), dpi=110)
