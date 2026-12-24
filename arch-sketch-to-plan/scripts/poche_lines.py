# -*- coding: utf-8 -*-
"""只有「牆線」沒有牆體的 DXF（Revit 匯出、別人給的 CAD）→ 剖切面塗黑；並檢查塗黑有沒有溢到牆外。

自己用 cadkit.walls() 畫的牆不需要這支（牆體本身就是多邊形）。

    python poche_lines.py fill  in.dxf out.dxf --unit 1000           # 產生 A-POCHE（不改原檔）
    python poche_lines.py check in.dxf --unit 1000                   # 列出疑似外溢的塗黑（> 0.004 m²）

做法：封閉的細長面（牆線圍起來的）＋「平行兩條牆線的重疊段」四邊形＋轉角補塊（兩道不平行牆往外延伸後的交集）。
P1 的教訓：舊做法把每道牆的四邊形兩端各多延伸一個牆厚，牆的自由端就多出一塊，看起來像柱子；
這裡改成只在跟另一道牆交會的地方補角。
"""
import argparse
import math
import ezdxf
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union, polygonize


def segments(doc, pred, snap):
    out = []
    def snapped(p):
        return (round(p[0] / snap) * snap, round(p[1] / snap) * snap)
    def add(e):
        t = e.dxftype()
        try:
            if t == "LINE":
                a, b = snapped(e.dxf.start), snapped(e.dxf.end)
                if a != b: out.append(LineString([a, b]))
            elif t in ("ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
                pts = [snapped((v.x, v.y)) for v in e.flattening(snap * 2)]
                if len(pts) >= 2: out.append(LineString(pts))
            elif t == "LWPOLYLINE":
                pts = [snapped(p[:2]) for p in e.get_points("xy")]
                if e.closed: pts.append(pts[0])
                if len(pts) >= 2: out.append(LineString(pts))
        except Exception:
            pass
    for e in doc.modelspace():
        if not pred(e):
            continue
        if e.dxftype() == "INSERT":
            try:
                for v in e.virtual_entities(): add(v)
            except Exception:
                pass
        else:
            add(e)
    return out


def quads(segs, dmin, dmax, minlen, ang_tol=1.0):
    """平行、距離 dmin～dmax 的兩條直線 → (重疊段四邊形, 兩端各延伸一個牆厚的四邊形)"""
    lines = [g for g in segs if len(g.coords) == 2 and g.length > minlen]
    st = math.sin(math.radians(ang_tol)); exact, ext = [], []
    for i, a in enumerate(lines):
        (x0, y0), (x1, y1) = a.coords; L = a.length
        ux, uy = (x1 - x0) / L, (y1 - y0) / L; nx, ny = -uy, ux
        for b in lines[i + 1:]:
            (bx0, by0), (bx1, by1) = b.coords
            if abs(ux * (by1 - by0) - uy * (bx1 - bx0)) / b.length > st: continue
            d = (bx0 - x0) * nx + (by0 - y0) * ny
            if not (dmin <= abs(d) <= dmax): continue
            t0 = (bx0 - x0) * ux + (by0 - y0) * uy; t1 = (bx1 - x0) * ux + (by1 - y0) * uy
            lo, hi = max(0.0, min(t0, t1)), min(L, max(t0, t1))
            if hi - lo < minlen: continue
            P = lambda t, o: (x0 + ux * t + nx * o, y0 + uy * t + ny * o)
            exact.append((Polygon([P(lo, 0), P(hi, 0), P(hi, d), P(lo, d)]), (ux, uy)))
            w = abs(d)
            ext.append(Polygon([P(lo - w, 0), P(hi + w, 0), P(hi + w, d), P(lo - w, d)]))
    return exact, ext


def wall_region(doc, unit=1000.0, layers=("A-WALL", "A-WALL-PRTN", "A-WALL-PRTN-ADD"), min_lw=25):
    snap = 0.003 * unit
    def pred(e):
        L = e.dxf.layer
        if L == "A-WALL": return e.dxf.get("lineweight", -1) >= min_lw or e.dxf.get("lineweight", -1) < 0
        return L in layers or (L == "S-COLS" and e.dxftype() in ("INSERT", "ARC", "CIRCLE", "LINE", "LWPOLYLINE"))
    segs = segments(doc, pred, snap)
    thin = 0.19 * unit
    faces = [f for f in polygonize(unary_union(segs)) if f.buffer(-thin).is_empty and f.area > 0.002 * unit * unit]
    wsegs = [s for s in segs]
    exact, ext = quads(wsegs, 0.05 * unit, 0.36 * unit, 0.03 * unit)
    corners = []
    for i in range(len(exact)):
        for j in range(i + 1, len(exact)):
            ui, uj = exact[i][1], exact[j][1]
            if abs(ui[0] * uj[1] - ui[1] * uj[0]) < 0.2:            # 平行的不算轉角
                continue
            g = ext[i].intersection(ext[j])
            if not g.is_empty and g.area > 0:
                corners.append(g)
    return unary_union([f.buffer(0) for f in faces] + [q.buffer(0) for q, _ in exact] + corners)


def fill(doc, unit=1000.0, layer="A-POCHE"):
    g = wall_region(doc, unit)
    if layer not in doc.layers:
        doc.layers.add(layer, color=7)
    msp = doc.modelspace(); n = 0
    for p in ([g] if g.geom_type == "Polygon" else list(g.geoms)):
        if p.area < 1.0: continue
        h = msp.add_hatch(color=7, dxfattribs={"layer": layer})
        h.paths.add_polyline_path(list(p.exterior.coords)[:-1], is_closed=True)
        for r in p.interiors:
            h.paths.add_polyline_path(list(r.coords)[:-1], is_closed=True)
        n += 1
    return n


def spills(doc, unit=1000.0, min_area=0.004):
    """已存在的 A-POCHE 中，超出牆身（含轉角）15 mm 以外、面積 > min_area m² 的部分"""
    ok = wall_region(doc, unit).buffer(0.015 * unit)
    out = []
    for e in doc.modelspace().query("HATCH[layer=='A-POCHE']"):
        g = None
        for p in e.paths:
            try:
                q = Polygon([tuple(v[:2]) for v in p.vertices]).buffer(0)
            except AttributeError:
                continue
            g = q if g is None else g.symmetric_difference(q)
        if g is None: continue
        sp = g.difference(ok)
        for q in ([sp] if sp.geom_type == "Polygon" else list(getattr(sp, "geoms", []))):
            if q.area > min_area * unit * unit:
                out.append((e.dxf.handle, q.area / unit / unit, q.centroid.x, q.centroid.y))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fill", "check"]); ap.add_argument("src"); ap.add_argument("dst", nargs="?")
    ap.add_argument("--unit", type=float, default=1000.0)
    a = ap.parse_args()
    doc = ezdxf.readfile(a.src)
    if a.cmd == "fill":
        print("塗黑 %d 塊" % fill(doc, a.unit)); doc.saveas(a.dst or a.src.replace(".dxf", "_poche.dxf"))
    else:
        sp = spills(doc, a.unit)
        print("沒有外溢" if not sp else "\n".join("外溢 %s %.3f m² 於世界座標 (%.0f, %.0f)（柱的塗黑若被列出可忽略）" % s for s in sp))
