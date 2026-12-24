# -*- coding: utf-8 -*-
"""從平立剖 DXF 讀出拆件需要的數字（全部換成局部座標 m）。

座標轉換（擇一）：
  --project plan_work/project.json   用 arch-sketch-to-plan 的局部座標框架
  --unit 1000 --tx X --ty Y          local = (world − T) / unit（P1：Revit 匯出 T = (−60067, 30995)、mm）
  （都不給 = 世界座標 / 1000）

子命令：
  layers  <dxf>                                 各圖層的圖元種類與數量（先看這個決定讀哪些層）
  faces   <dxf> --layers A-WALL [--min 0.25]    牆面線（> min m），依位置排序：拿來定外皮線與牆厚
  rects   <dxf> --layers A-POCHE,S-COLS         塗黑／柱 hatch → 最小外接矩形（中心、長、厚、角度、兩端）
  dump    <dxf> --layers A-FLOR,A-ROOF          線、聚合線、弧、圓、圖塊外框的座標
  blocks  <dxf> --layers A-DOOR,A-GLAZ          門窗等圖塊的外框（寬度、位置）
  polar   <dxf> --center x,y [--rmin --rmax]    以圓心看的徑向線與弧（弧形牆、旋轉梯）
  plot    <dxf> --layers ... --out a.png [--grid 1] [--win x0,y0,x1,y1]   帶座標格線的圖，肉眼對照
  elev    <dxf> --out a.png --win s0,z0,s1,z1 [--shift dx] [--flip]       立面／剖面（視圖座標，m）＋格線；玻璃青、牆黑、屋頂綠
  region  <dxf> --win s0,z0,s1,z1 [--shift dx] [--flip]                   框內各圖層的線數（判斷某面是玻璃還是牆）

座標有負號時用等號寫法：--win=-3,-24,29,1、--center=14.689,-23.023（否則 argparse 會當成選項）。

立面座標：Revit 匯出的立面是「視圖座標」，要用已知特徵（柱心、屋簷端點）求 shift／flip 換回平面座標，
並在 model_log.md 記下換算式與檢查點。
"""
import argparse, collections, json, math, os, sys
import ezdxf
from ezdxf import path as zpath
from ezdxf import bbox


def transform(a):
    if a.project:
        with open(a.project, encoding="utf-8") as f:
            fr = json.load(f)["frame"]
        sys.path.insert(0, os.path.expanduser("~/.claude/skills/arch-sketch-to-plan/scripts"))
        from frame import Frame
        F = Frame.from_dict(fr)
        return F.to_local
    u, tx, ty = a.unit, a.tx, a.ty
    return lambda p: ((p[0] - tx) / u, (p[1] - ty) / u)


def entities(msp, layers=None):
    for e in msp:
        es = [e]
        if e.dxftype() == "INSERT":
            try: es = list(e.virtual_entities())
            except Exception: continue
        for v in es:
            if layers and v.dxf.layer not in layers and e.dxf.layer not in layers: continue
            yield e, v


def pts_of(v, L, seg=10):
    try:
        if v.dxftype() == "HATCH":
            out = []
            for bp in v.paths:
                out.append([L((q.x, q.y)) for q in zpath.from_hatch_boundary_path(bp).flattening(seg)])
            return out
        return [[L((q.x, q.y)) for q in zpath.make_path(v).flattening(seg)]]
    except Exception:
        return []


def cmd_layers(a, msp, L):
    c = collections.Counter((e.dxf.layer, e.dxftype()) for e in msp)
    for (ly, t), n in sorted(c.items()): print("%-28s %-12s %d" % (ly, t, n))


def cmd_faces(a, msp, L):
    rows = []
    for e, v in entities(msp, a.layers):
        if v.dxftype() != "LINE": continue
        p, q = L(v.dxf.start), L(v.dxf.end); d = math.dist(p, q)
        if d >= a.min: rows.append((round(-max(p[1], q[1]), 0), min(p[0], q[0]), "%s (%.3f,%.3f)-(%.3f,%.3f) L=%.2f" % (v.dxf.layer, *p, *q, d)))
    for r in sorted(rows): print(r[2])


def cmd_rects(a, msp, L):
    from shapely.geometry import Polygon, MultiPolygon
    from shapely.ops import unary_union
    polys = []
    for e, v in entities(msp, a.layers):
        if v.dxftype() != "HATCH": continue
        for pts in pts_of(v, L):
            if len(pts) > 2:
                g = Polygon(pts).buffer(0)
                if g.area > 1e-4: polys.append(g)
    u = unary_union([p.buffer(0.01) for p in polys]).buffer(-0.01)
    parts = list(u.geoms) if isinstance(u, MultiPolygon) else [u]
    for p in sorted(parts, key=lambda p: (-round(p.centroid.y), p.centroid.x)):
        r = p.minimum_rotated_rectangle; c = list(r.exterior.coords)[:4]
        e1, e2 = math.dist(c[0], c[1]), math.dist(c[1], c[2])
        a0, b0, Ln, T = (c[0], c[1], e1, e2) if e1 >= e2 else (c[1], c[2], e2, e1)
        ang = math.degrees(math.atan2(b0[1] - a0[1], b0[0] - a0[0])) % 180
        cx, cy = p.centroid.x, p.centroid.y; ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        print("c=(%.2f,%.2f) L=%.2f T=%.2f ang=%.1f fill=%.2f ends=(%.2f,%.2f)-(%.2f,%.2f)%s" % (
            cx, cy, Ln, T, ang, p.area / r.area, cx - ux * Ln / 2, cy - uy * Ln / 2, cx + ux * Ln / 2, cy + uy * Ln / 2,
            "   ← 填充率低＝好幾道牆黏在一起，改用 faces 讀" if p.area / r.area < 0.6 else ""))


def cmd_dump(a, msp, L):
    for e, v in entities(msp, a.layers):
        t = v.dxftype(); ly = v.dxf.layer
        if t == "LINE": print(ly, "L", "(%.3f,%.3f)-(%.3f,%.3f)" % (*L(v.dxf.start), *L(v.dxf.end)))
        elif t == "LWPOLYLINE": print(ly, "P", "closed" if v.closed else "", " ".join("(%.3f,%.3f)" % L(p[:2]) for p in v.get_points()))
        elif t in ("ARC", "CIRCLE"):
            c = L(v.dxf.center); r = v.dxf.radius / (a.unit if not a.project else 1000.0)
            print(ly, t[0], "c=(%.3f,%.3f) r=%.3f" % (*c, r), "%.1f→%.1f°" % (v.dxf.start_angle, v.dxf.end_angle) if t == "ARC" else "")


def cmd_blocks(a, msp, L):
    for e in msp:
        if e.dxftype() != "INSERT" or (a.layers and e.dxf.layer not in a.layers): continue
        b = bbox.extents([e])
        if not b.has_data: continue
        p, q = L((b.extmin.x, b.extmin.y)), L((b.extmax.x, b.extmax.y))
        print("%-14s %-34s x %.2f–%.2f  y %.2f–%.2f" % (e.dxf.layer, e.dxf.name[-34:], min(p[0], q[0]), max(p[0], q[0]), min(p[1], q[1]), max(p[1], q[1])))


def cmd_polar(a, msp, L):
    C = tuple(float(x) for x in a.center.split(","))
    pol = lambda p: (math.hypot(p[0] - C[0], p[1] - C[1]), math.degrees(math.atan2(p[1] - C[1], p[0] - C[0])))
    arcs, rad = set(), set()
    for e, v in entities(msp, a.layers):
        if v.dxftype() == "ARC":
            c = L(v.dxf.center)
            if math.dist(c, C) < 0.3: arcs.add((v.dxf.layer, round(v.dxf.radius / (a.unit if not a.project else 1000.0), 3), round(v.dxf.start_angle, 1), round(v.dxf.end_angle, 1)))
        elif v.dxftype() == "LINE":
            p, q = L(v.dxf.start), L(v.dxf.end); (r1, t1), (r2, t2) = pol(p), pol(q)
            if a.rmin < min(r1, r2) and max(r1, r2) < a.rmax and abs(t1 - t2) < 1.5 and abs(r1 - r2) > 0.2:
                rad.add((v.dxf.layer, round((t1 + t2) / 2, 1), round(min(r1, r2), 2), round(max(r1, r2), 2)))
    for x in sorted(arcs): print("ARC   %-16s r=%.3f  %.1f→%.1f°" % x)
    for x in sorted(rad, key=lambda r: (r[0], r[1])): print("RADIAL %-15s θ=%.1f°  r %.2f→%.2f" % x)


LAYC = {"WALL": "k", "GLAZ": "c", "CWMG": "c", "CURT": "c", "FLOR": "b", "ROOF": "g", "COLS": "r", "BEAM": "m", "DOOR": "orange", "POCHE": "k"}


def _col(ly):
    for k, c in LAYC.items():
        if k in ly: return c
    return "0.6"


def _plot(a, segs, out, xlab="x", ylab="y", aspect=True):
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt, numpy as np
    x0, y0, x1, y1 = [float(t) for t in a.win.split(",")] if a.win else (None,) * 4
    if x0 is None:
        xs = [p[0] for _, s in segs for p in s]; ys = [p[1] for _, s in segs for p in s]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    fig, ax = plt.subplots(figsize=(min(60, (x1 - x0) * a.zoom + 1), min(60, (y1 - y0) * a.zoom + 1)))
    for ly, s in segs:
        xs, ys = zip(*s); ax.plot(xs, ys, color=_col(ly), lw=0.6)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    if aspect: ax.set_aspect("equal")
    ax.set_xticks(np.arange(math.floor(x0), x1 + 1e-6, a.grid)); ax.set_yticks(np.arange(math.floor(y0), y1 + 1e-6, a.grid))
    ax.grid(lw=0.3); ax.tick_params(labelsize=7); plt.xticks(rotation=90)
    fig.savefig(out, dpi=a.dpi, bbox_inches="tight"); print("saved", out)


def cmd_plot(a, msp, L):
    segs = [(v.dxf.layer, s) for e, v in entities(msp, a.layers) if v.dxftype() not in ("TEXT", "MTEXT", "DIMENSION") for s in pts_of(v, L) if len(s) > 1]
    _plot(a, segs, a.out)


def _view(a):
    sh, fl = a.shift, -1 if a.flip else 1
    return lambda p: (fl * p[0] / 1000.0 + sh, p[1] / 1000.0)


def cmd_elev(a, msp, L):
    V = _view(a)
    segs = [(v.dxf.layer, [V((q[0] * 1000, q[1] * 1000)) for q in s]) for e, v in entities(msp, a.layers)
            if v.dxftype() not in ("TEXT", "MTEXT", "HATCH", "DIMENSION") for s in pts_of(v, lambda p: (p[0] / 1000, p[1] / 1000)) if len(s) > 1]
    _plot(a, segs, a.out)


def cmd_region(a, msp, L):
    V = _view(a); x0, z0, x1, z1 = [float(t) for t in a.win.split(",")]
    c = collections.Counter()
    for e, v in entities(msp, a.layers):
        if v.dxftype() not in ("LINE", "LWPOLYLINE", "ARC"): continue
        b = bbox.extents([v])
        if not b.has_data: continue
        p, q = V((b.extmin.x, b.extmin.y)), V((b.extmax.x, b.extmax.y))
        if min(p[0], q[0]) >= x0 and max(p[0], q[0]) <= x1 and min(p[1], q[1]) >= z0 and max(p[1], q[1]) <= z1:
            c[v.dxf.layer] += 1
    for ly, n in c.most_common(): print("%-24s %d" % (ly, n))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd"); ap.add_argument("dxf")
    ap.add_argument("--layers", type=lambda s: set(s.split(",")), default=None)
    ap.add_argument("--project"); ap.add_argument("--unit", type=float, default=1000.0)
    ap.add_argument("--tx", type=float, default=0.0); ap.add_argument("--ty", type=float, default=0.0)
    ap.add_argument("--min", type=float, default=0.25); ap.add_argument("--center", default="0,0")
    ap.add_argument("--rmin", type=float, default=0.5); ap.add_argument("--rmax", type=float, default=50.0)
    ap.add_argument("--out", default="inspect.png"); ap.add_argument("--win"); ap.add_argument("--grid", type=float, default=1.0)
    ap.add_argument("--zoom", type=float, default=1.0); ap.add_argument("--dpi", type=int, default=60)
    ap.add_argument("--shift", type=float, default=0.0); ap.add_argument("--flip", action="store_true")
    a = ap.parse_args()
    msp = ezdxf.readfile(a.dxf).modelspace(); L = transform(a)
    {"layers": cmd_layers, "faces": cmd_faces, "rects": cmd_rects, "dump": cmd_dump, "blocks": cmd_blocks,
     "polar": cmd_polar, "plot": cmd_plot, "elev": cmd_elev, "region": cmd_region}[a.cmd](a, msp, L)


if __name__ == "__main__":
    main()
