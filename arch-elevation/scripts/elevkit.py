# -*- coding: utf-8 -*-
"""elev_<side>.json ＋ windows.json ＋ project.json → 立面的線、面、陰影（elev_<side>_geom.json）＋ DXF（mm，1:1）
    python -B -X utf8 elevkit.py S W           （在 project.json 所在的資料夾跑，或加 --dir 路徑）
之後 elev_render.py 出 PDF。畫法的理由見 references/drawing.md；每面的例外寫在 project.json 的 elevation.sides.<S>。

流程：合併同一深度的面 → 依深度由近到遠畫、被擋住的刪掉 → 窗當成貼在牆上的一層 → 依深度分線寬、分三層輪廓 → 依深度差投短陰影 → 鄰房、植栽、標註。
"""
import hashlib
import json
import math
import os
import random
import sys

from shapely.affinity import translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

VIEW = {"S": (0, 1), "N": (0, -1), "W": (1, 0), "E": (-1, 0)}
ENDS = {"S": ("W", "E"), "N": ("E", "W"), "W": ("N", "S"), "E": ("S", "N")}
NAME = {"S": "SOUTH", "N": "NORTH", "W": "WEST", "E": "EAST"}
CLOSE, MIN_LINE, FW, MW = 0.004, 0.04, 0.05, 0.05
LAYERS = {"E-GRND": (7, 50), "E-OUT1": (7, 35), "E-OUT2": (7, 25), "E-OUT3": (8, 15), "E-NEAR": (7, 13), "E-MID": (8, 9), "E-FAR": (8, 5), "E-GLAZ": (8, 5), "E-WIN": (7, 9),
          "E-WIN-P": (8, 5), "E-WIN-FAR": (8, 5), "E-WIN-P-FAR": (8, 5), "E-GRAIL": (8, 5), "E-GRAIL-FAR": (8, 5), "E-RAIL": (8, 5), "E-RAIL-FAR": (8, 5), "E-NB": (8, 9),
          "E-PLNT": (8, 5), "E-TREE": (8, 5), "E-LEVL": (7, 13), "E-DIMS": (7, 9), "E-GRID": (8, 5), "E-TEXT": (7, 13),
          "E-FILL-GLASS": (254, 0), "E-FILL-GLASS-D": (253, 0), "E-FILL-SHADOW": (8, 0), "E-FILL-NB": (254, 0)}


def polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]


def lines_of(g):
    if g.is_empty:
        return []
    if g.geom_type in ("LineString", "LinearRing"):
        return [g]
    return [l for h in getattr(g, "geoms", []) for l in lines_of(h)]


def rings_of(p):
    return [[(round(x, 4), round(y, 4)) for x, y in r.coords] for r in [p.exterior] + list(p.interiors)]


def bounds_lines(g):
    return unary_union([LineString(r.coords) for p in polys(g) for r in [p.exterior] + list(p.interiors)]) if not g.is_empty else LineString()


def closed_union(gs):
    return unary_union([g.buffer(CLOSE, join_style=2) for g in gs]).buffer(-CLOSE, join_style=2)


def sweep(g, dx, dy):
    """往左下（或右下）掃過的範圍 = 本體 ∪ 平移後 ∪ 每條邊掃出的平行四邊形"""
    out = [g, translate(g, dx, dy)]
    for p in polys(g):
        for r in [p.exterior] + list(p.interiors):
            c = list(r.coords)
            out += [Polygon([a, b, (b[0] + dx, b[1] + dy), (a[0] + dx, a[1] + dy)]).buffer(1e-6) for a, b in zip(c, c[1:]) if math.dist(a, b) > 1e-3]
    return unary_union(out)


class Elevation:
    def __init__(self, folder, side):
        self.dir, self.side = folder, side
        rd = lambda n: json.load(open(os.path.join(folder, n), encoding="utf-8"))
        self.cfg = rd("project.json")
        self.E = self.cfg.get("elevation", {})
        self.S = self.E.get("sides", {}).get(side, {})
        self.data = rd("elev_%s.json" % side)
        self.wins = [w for w in rd("windows.json") if w["side"] == side] if os.path.exists(os.path.join(folder, "windows.json")) else []
        self.nb = rd("neighbours.json") if os.path.exists(os.path.join(folder, "neighbours.json")) else None
        self.dx, self.dy = VIEW[side]
        self.tol = self.S.get("merge_tol", 0.205)                 # 深度差這麼近當同一面（0.205：剛好差 0.20 的不會被浮點誤差拆開）
        self.OUT = {}
        self.panes, self.shade, self.grail, self.glass_fill = [], [], [], []

    def u(self, s):
        """沿牆的世界座標（S/N：x，W/E：y）→ 圖上 u"""
        return s * (self.dy if self.side in "SN" else -self.dx)

    def dep(self, p):
        return p[0] * self.dx + p[1] * self.dy

    def add(self, layer, g):
        for l in lines_of(g):
            if l.length >= MIN_LINE:
                self.OUT.setdefault(layer, []).append([(round(x, 4), round(y, 4)) for x, y in l.coords])

    # -------------------------------------------------------- 收集與合併
    def collect(self):
        above = box(-1e4, 0.0, 1e4, 1e4)
        mass, glass, self.groups, self.rails, gr = [], [], [], [], []
        for e in self.data["elements"]:
            if e["kind"] == "win":                                  # 已建進 Revit 的窗：補回一片牆，窗由 windows.json 畫（圖和開窗前一樣完整）
                us = [q[0] for f in e["faces"] for lp in f.get("loops", []) for q in lp]
                zs = [q[1] for f in e["faces"] for lp in f.get("loops", []) for q in lp]
                if us and max(us) - min(us) > 0.3:
                    near = (":win:%s:" % self.side) in e["tag"]
                    rv = self.cfg.get("window_detail", {}).get("reveal", 0.10)
                    mass.append((min(f["d"] for f in e["faces"]) - (rv if near else 0.0), box(min(us), min(zs), max(us), max(zs))))
                continue
            for ed in e["edges"]:
                for l in lines_of(LineString(ed["pts"]).intersection(above)):
                    if l.length > 0.005:
                        self.rails.append((ed["d"], l))
            whole = []
            for f in e["faces"]:
                if "tri" in f:
                    g = closed_union([Polygon(t).buffer(0) for t in f["tri"] if Polygon(t).area > 1e-7] or [Polygon()])
                else:
                    g = Polygon()
                    for lp in f["loops"]:
                        if len(lp) >= 3:
                            g = g.symmetric_difference(Polygon(lp).buffer(0))
                g = g.intersection(above)
                if g.is_empty or g.area < 1e-4:
                    continue
                if f.get("glassrail"):
                    if g.area > 0.03:                               # 夾具、螺栓的小面不畫
                        gr.append((f["d"], g))
                elif e["cat"] in ("OST_Doors", "OST_Windows"):
                    whole.append((f["d"], g))
                elif e["kind"] == "glass":
                    glass.append((f["d"], g))
                elif f["d1"] - f["d"] <= 0.01:
                    mass.append((f["d"], g))
                else:                                               # 斜面、曲面自己一組
                    self.groups.append({"d": f["d"], "poly": g, "occ": True, "kind": "mass"})
            if whole:                                               # 門、原生窗：整個元件合成一塊；側看的只剩門厚、門把 → 不畫
                g = closed_union([q for _, q in whole])
                if not g.is_empty and g.bounds[2] - g.bounds[0] > 0.3:
                    self.groups.append({"d": min(d for d, _ in whole), "poly": g, "occ": True, "kind": "glass"})
        for faces, kind in ((mass, "mass"), (glass, "glass")):
            faces.sort(key=lambda t: t[0])
            i = 0
            while i < len(faces):
                j = i
                while j < len(faces) and faces[j][0] <= faces[i][0] + self.tol:
                    j += 1
                g = closed_union([q for _, q in faces[i:j]])
                if not g.is_empty:
                    self.groups.append({"d": faces[i][0], "poly": g, "occ": True, "kind": kind})
                i = j
        self.groups += [{"d": d, "poly": g, "occ": False, "kind": "glassrail"} for d, g in gr]
        occ = [g for g in self.groups if g["occ"]]
        dmin = min(g["d"] for g in occ)
        cand = [g for g in occ if g["kind"] == "mass" and g["d"] < dmin + self.S.get("main_search", 4.0)]
        self.main = self.S.get("main_depth")
        if self.main is None:
            self.main = max(cand, key=lambda g: g["poly"].area)["d"]
        self.sil = closed_union([g["poly"] for g in occ])
        print("[%s] 面 %d 組  最近 %.2f  主立面深度 %.2f  外框 u %.2f…%.2f  z …%.2f" % ((self.side, len(occ), dmin, self.main) + (self.sil.bounds[0], self.sil.bounds[2], self.sil.bounds[3])))

    def band(self, d):
        near, mid = self.S.get("bands", [0.6, 12.0])
        return "E-NEAR" if d <= self.main + near else "E-MID" if d <= self.main + mid else "E-FAR"

    # -------------------------------------------------------- 窗
    def place_windows(self):
        """窗、帷幕分割 → 貼在宿主面前 2 mm 的一層。宿主 = 由近到遠第一片蓋住窗 90% 的面（ray0 之前的不算）"""
        occ = sorted([g for g in self.groups if g["occ"]], key=lambda g: g["d"])
        jobs = [dict(w, glz=False) for w in self.wins] + [dict(g, glz=True, name=g.get("name", "帷幕"), shade=g.get("shade", False)) for g in self.S.get("glazing", [])]
        verts = {}
        for g in occ:
            for r in ([list(p.exterior.coords) for p in polys(g["poly"])]):
                for a, b in zip(r, r[1:]):
                    if abs(a[0] - b[0]) < 1e-3 and abs(a[1] - b[1]) > 0.5:
                        verts.setdefault(round(a[0], 2), []).append(sorted((a[1], b[1])) + [g["d"]])
        self.items = []
        for w in jobs:
            u0, u1 = sorted((self.u(w["a"]), self.u(w["b"])))
            r = box(u0, w["z0"], u1, w["z1"])
            d0 = -1e9
            if w.get("ray0") is not None:
                d0 = w["ray0"] * (self.dy if self.side in "SN" else self.dx)
            host = next((g for g in occ if g["d"] >= d0 - 1e-6 and g["poly"].intersection(r).area >= 0.9 * r.area), None)
            if host is None:
                best = max((g for g in occ if g["d"] >= d0 - 1e-6), key=lambda g: g["poly"].intersection(r).area, default=None)
                c = best["poly"].intersection(r).area / r.area if best else 0
                print("  ! 窗 %s %s（a %.2f z %.2f）沒有整片牆可以開，最多只蓋住 %d%% → 檢查位置" % (w["side"] if "side" in w else self.side, w["name"], w["a"], w["z0"], c * 100))
                if c < 0.2:
                    continue
                host = best
            if not w["glz"]:
                for e, sg in ((u0, -1), (u1, 1)):                    # 窗邊離柱線、牆線很近但沒貼齊 → 提醒，由使用者決定要不要改窗清單
                    near = [v for v, iv in verts.items() if 0.02 < (v - e) * sg < 0.25 and any(lo <= w["z0"] + 0.1 and hi >= w["z1"] - 0.1 and d <= host["d"] + 0.01 for lo, hi, d in iv)]
                    if near:
                        print("  · 窗 %s z %.2f 的邊離垂直線 %.2f 只差 %.2f m，要不要貼齊？" % (w["name"], w["z0"], near[0], abs(near[0] - e)))
            self.items.append({"d": host["d"] - 0.002, "poly": r, "occ": True, "kind": "window", "w": dict(w, u0=u0, u1=u1, us=sorted(self.u(v) for v in w.get("vs", [])))})

    def _tone(self, u, v):
        """玻璃格深淺：固定的偽隨機，重跑結果一樣"""
        return "D" if (int(round(u * 3.1)) * 7 + int(round(v * 2.3)) * 13) % 5 == 0 else "L"

    def draw_window(self, it, clip):
        w, far = it["w"], self.band(it["d"]) == "E-FAR"
        sfx = "-FAR" if far else ""
        u0, u1, v0, v1 = w["u0"], w["u1"], w["z0"], w["z1"]
        full = clip.area > 0.999 * it["poly"].area
        cp = lambda g: g if full else g.intersection(clip.buffer(0.003))
        self.add("E-WIN" + sfx, cp(LineString(box(u0, v0, u1, v1).exterior.coords)))
        us = [u0 + FW] + [x for u in w["us"] for x in (u - MW / 2, u + MW / 2)] + [u1 - FW]
        vs = [v0 + FW] + [x for v in sorted(w.get("hs", [])) for x in (v - MW / 2, v + MW / 2)] + [v1 - FW]
        doors = [dict(d, u0=min(self.u(d["a"]), self.u(d["b"])), u1=max(self.u(d["a"]), self.u(d["b"]))) for d in w.get("doors", [])]
        cut = unary_union([box(d["u0"], v0, d["u1"], d["z1"]) for d in doors]) if doors else None
        for i in range(0, len(us), 2):
            for j in range(0, len(vs), 2):
                c = box(us[i], vs[j], us[i + 1], vs[j + 1])
                c = cp(c.difference(cut) if cut is not None else c)
                for q in polys(c):
                    if q.area > 1e-3:
                        self.panes.append((rings_of(q), self._tone((us[i] + us[i + 1]) / 2, (vs[j] + vs[j + 1]) / 2), far))
                        self.add("E-WIN-P" + sfx, LineString(q.exterior.coords))
        for d in doors:                                               # 帷幕裡的門：框、門扇玻璃、把手（一扇或兩扇；不畫開啟虛線）
            a, b, um = d["u0"], d["u1"], (d["u0"] + d["u1"]) / 2
            self.add("E-WIN" + sfx, cp(LineString([(a, v0), (a, d["z1"]), (b, d["z1"]), (b, v0)])))
            two = d.get("leaves", 2 if b - a > 1.3 else 1) == 2
            for s0, s1 in ([(a + FW, um - MW / 2), (um + MW / 2, b - FW)] if two else [(a + FW, b - FW)]):
                q = cp(box(s0, v0, s1, d["z1"] - FW))
                for p in polys(q):
                    self.panes.append((rings_of(p), "L", far))
                    self.add("E-WIN-P" + sfx, LineString(p.exterior.coords))
            for hu in ([um - 0.10, um + 0.10] if two else [b - 0.13]):
                self.add("E-WIN" + sfx, cp(LineString([(hu, v0 + 0.95), (hu, v0 + 1.15)])))
        if w.get("shade", True):                                       # 開口內上緣、背光側的 10 cm 陰影 = 窗退縮
            sh = self.cfg.get("window_detail", {}).get("reveal", 0.10)
            side = box(u0, v0, u0 + sh, v1) if self.E.get("light", "right") == "right" else box(u1 - sh, v0, u1, v1)
            for q in polys(cp(unary_union([box(u0, v1 - sh, u1, v1), side]))):
                self.shade.append((rings_of(q), far))

    # -------------------------------------------------------- 遮擋、線寬、輪廓
    def hidden_lines(self):
        occ = [g for g in self.groups if g["occ"]]
        front = [g["poly"] for g in occ if g["d"] < self.main - 1.0 and g["poly"].area > 3.0]
        B1 = bounds_lines(closed_union(front)).buffer(0.012) if front else Polygon()                       # 突出量體
        B2 = bounds_lines(closed_union([g["poly"] for g in occ if g["d"] <= self.main + 0.6])).buffer(0.012)  # 主樓
        B3 = bounds_lines(self.sil).buffer(0.012)                                                             # 整體天際線
        erase = [(box(*e[:4]), e[4] if len(e) > 4 else "") for e in self.S.get("erase", [])]
        items = self.groups + self.items + [{"d": d, "poly": None, "occ": False, "kind": "rail", "ln": l} for d, l in self.rails]
        items.sort(key=lambda i: i["d"])
        covered, self.vis = Polygon(), []
        for it in items:
            b = self.band(it["d"])
            far = "-FAR" if b == "E-FAR" else ""
            if it["kind"] == "rail":
                self.add("E-RAIL" + far, it["ln"].difference(covered))
                continue
            if it["kind"] == "glassrail":
                v = it["poly"].difference(covered)
                self.grail += [(rings_of(p), bool(far)) for p in polys(v) if p.area > 0.01]
                self.add("E-GRAIL" + far, bounds_lines(it["poly"]).difference(covered))
                continue
            v = it["poly"].difference(covered)
            if it["kind"] == "window":
                if v.area > 0.02:
                    self.draw_window(it, v)
            else:
                ln = bounds_lines(it["poly"]).difference(covered).difference(box(-1e4, -0.01, 1e4, 0.01))
                for z, o in erase:
                    keep = []
                    for l in lines_of(ln):
                        for a, c in zip(l.coords, list(l.coords)[1:]):
                            s = LineString([a, c])
                            hit = o == "" or (o == "v" and abs(a[0] - c[0]) < 1e-3) or (o == "h" and abs(a[1] - c[1]) < 1e-3)
                            keep.append(s.difference(z) if hit else s)
                    ln = unary_union(keep)
                if it["kind"] == "glass":
                    self.glass_fill += [(rings_of(p), bool(far)) for p in polys(v) if p.area > 0.02]
                    self.add("E-GLAZ", ln)
                else:
                    if it["d"] < self.main - 1.0:
                        self.add("E-OUT1", ln.intersection(B1)); ln = ln.difference(B1)
                    if it["d"] <= self.main + 0.6:
                        self.add("E-OUT2", ln.intersection(B2)); ln = ln.difference(B2)
                    self.add("E-OUT3", ln.intersection(B3)); ln = ln.difference(B3)
                    self.add(b, ln)
            if v.area > 0.003:
                self.vis.append((it["d"], v, bool(far)))
            covered = unary_union([covered, it["poly"]])

    # -------------------------------------------------------- 陰影
    def shadows(self):
        """深度差 → 短影：dx = 0.17 × 深度差，限制在 0.15–0.70 m；往下加倍。不照真實 45°：真影太長會蓋掉窗。"""
        c = dict({"k": 0.17, "min": 0.15, "max": 0.70, "from": 0.25, "to": 8.0, "drop": 2.0, "recess": False}, **self.E.get("shadow", {}))
        self.cast = []
        if self.E.get("shadow") is False or self.S.get("shadow") is False:
            return
        sg = -1 if self.E.get("light", "right") == "right" else 1       # 光從右上來 → 影子往左下
        skip = unary_union([box(*q) for q in self.S.get("shadow_skip", [])] or [Polygon()])
        caster = [g for g in self.groups if g["occ"] and g["poly"].area > 0.15]
        fill = {}
        for g in caster:                                                # 凹進去的框、柱間空隙預設不投影（洞補滿、2 m 以內的缺口補平）：影子只落在量體外側，圖面才乾淨
            q = g["poly"]
            fill[id(g)] = q if c["recess"] else unary_union([Polygon(p.exterior) for p in polys(q.buffer(1.0, join_style=2).buffer(-1.0, join_style=2))] + [q])
        for d, vis, far in self.vis:
            sh = []
            for g in caster:
                diff = d - g["d"]
                if not c["from"] <= diff <= c["to"]:
                    continue
                dx = min(max(c["k"] * diff, c["min"]), c["max"])
                gb, vb = g["poly"].bounds, vis.bounds
                if gb[0] - dx > vb[2] or gb[2] + dx < vb[0] or gb[1] - c["drop"] * dx > vb[3] or gb[3] < vb[1]:
                    continue
                sh.append(sweep(g["poly"], sg * dx, -c["drop"] * dx).difference(fill[id(g)]))
            if sh:
                s = unary_union(sh).intersection(vis).difference(skip).buffer(-0.004).buffer(0.004)
                self.cast += [(rings_of(p), far) for p in polys(s) if p.area > 0.01]

    # -------------------------------------------------------- 鄰房、植栽
    def context(self):
        self.nb_fill, self.plants = [], []
        U = lambda p: p[0] * self.dy - p[1] * self.dx
        x0, _, x1, _ = self.sil.bounds
        self.ext = [x0, x1]
        if self.nb and self.S.get("neighbours", True):
            wide = self.E.get("neighbour_width", 18.0)
            back = max(g["d"] for g in self.groups) + 6.0
            front = self.S.get("neighbour_front", min(self.dep(p) for p in self.nb["site"]) - 0.5 if self.nb.get("site") else self.main - 1.0)
            win = box(x0 - wide, 0, x1 + wide, 1e3)
            seen = self.sil
            for d, b in sorted(((min(self.dep(p) for p in b["poly"]), b) for b in self.nb["buildings"]), key=lambda t: t[0]):
                if not front <= d <= back:                                # 對面街廓（比基地還前面）的不畫，會擋住主角
                    continue
                us = [U(p) for p in b["poly"]]
                r = box(min(us), 0, max(us), b["h"]).intersection(win)
                v = r.difference(seen)
                seen = unary_union([seen, r])
                for q in polys(v):
                    if q.area < 1.0 or q.bounds[2] - q.bounds[0] < 1.2:
                        continue
                    self.nb_fill.append(rings_of(q))
                    edge = LineString(q.exterior.coords).difference(unary_union([LineString([(k, -1), (k, 1e3)]).buffer(0.02) for k in (win.bounds[0], win.bounds[2])] + [box(-1e4, -.02, 1e4, .02)]))
                    self.add("E-NB", edge.difference(bounds_lines(self.sil).buffer(0.015)))
                    self.ext = [min(self.ext[0], q.bounds[0]), max(self.ext[1], q.bounds[2])]
        pl = self.S.get("planting", self.E.get("planting", []))
        if pl:
            self._plants(pl, U)

    def _plants(self, spec, U):
        import ezdxf
        from ezdxf import path as epath
        docs, stamps, jobs, rng = {}, {}, [], random.Random(7)

        def stamp(dxf, blk):
            """素材圖塊 → 寬 1、底邊中點為原點的線段"""
            if (dxf, blk) not in stamps:
                f = os.path.join(self.dir, dxf)
                if not os.path.exists(f):
                    print("  ! 植栽素材不在：%s → 這種植栽不畫（先問使用者要不要下載，不要用自己畫的符號頂替）" % f)
                    stamps[(dxf, blk)] = None
                    return None
                doc = docs.setdefault(f, ezdxf.readfile(f))
                S = []

                def walk(es):
                    for e in es:
                        if e.dxftype() == "INSERT":
                            walk(e.virtual_entities())
                        else:
                            try:
                                S.append([(q.x, q.y) for q in epath.make_path(e).flattening(0.01)])
                            except Exception:
                                pass
                walk(doc.blocks.get(blk) if blk in doc.blocks else doc.modelspace())
                S = [s for s in S if len(s) > 1]
                xs, ys = [p[0] for s in S for p in s], [p[1] for s in S for p in s]
                k, cx, y0 = max(xs) - min(xs), (max(xs) + min(xs)) / 2, min(ys)
                stamps[(dxf, blk)] = ([[((x - cx) / k, (y - y0) / k) for x, y in s] for s in S], (max(ys) - y0) / k)
            return stamps[(dxf, blk)]
        for s in spec:
            if "row" in s:                                                 # 花圃：沿線隨機排（固定種子）
                (a, b), L, t = s["row"], math.dist(*s["row"]), 0.0
                while t < L:
                    w = rng.uniform(*s["w"])
                    q = (t + w / 2) / L
                    if q > 1:
                        break
                    jobs.append(([a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q], w, s.get("h"), s["dxf"], rng.choice(s["blocks"]), "E-PLNT", 1.0))
                    t += w * rng.uniform(*s.get("gap", [0.85, 1.25]))
            else:
                jobs.append((s["at"], s["w"], s.get("h"), s["dxf"], s["block"], "E-TREE", 0.78))
        for p, w, h, dxf, blk, layer, alpha in sorted(jobs, key=lambda j: -self.dep(j[0])):
            st = stamp(dxf, blk)
            if st is None:
                continue
            d, sy = self.dep(p), (h / st[1] if h else w)
            hide = unary_union([g["poly"] for g in self.groups if g["occ"] and g["d"] < d] or [Polygon()])
            L = unary_union([LineString([(U(p) + x * w, y * sy) for x, y in s]) for s in st[0]])
            m = L.buffer(0.06 * max(w / 3, 0.4), join_style=2)
            m = unary_union([Polygon(q.exterior) for q in polys(m)]).buffer(-0.02).difference(hide)
            ln = [[(round(x, 3), round(y, 3)) for x, y in l.coords] for l in lines_of(L.difference(hide)) if l.length > 0.01]
            if ln:
                self.plants.append([[rings_of(q) for q in polys(m)], alpha, ln, layer])        # 白遮罩（樹半透明）＋線；遠的先畫

    # -------------------------------------------------------- 標註
    def annotate(self):
        A, T = [], []
        lv = self.E.get("levels") or [k for k, v in sorted(self.cfg["levels"].items(), key=lambda t: t[1] if isinstance(t[1], (int, float)) else 0) if isinstance(v, (int, float)) and v > -0.01]
        lv = [(k, float(self.cfg["levels"][k])) for k in lv]
        ut = self.ext[0] - 2.6
        for n, v in lv:
            A += [["E-LEVL", [(ut, v), (ut - 3.2, v)]], ["E-LEVL", [(ut - 3.02, v + .29), (ut - 2.68, v + .29), (ut - 2.85, v), (ut - 3.02, v + .29)]]]
            T += [[ut - 2.5, v + .10, n, 2.4, "left", 1], [ut - 1.1, v + .10, "FL " + ("%+.2f" % v if abs(v) > 1e-6 else "±0.00"), 2.0, "left", 0]]
        T.append([ut - 4.0, lv[-1][1] + .7, "%d" % round((lv[-1][1] - lv[0][1]) * 1000), 1.9, "center", 0])      # 總高
        tick = lambda x, y: [["E-DIMS", [(x - .18, y - .18), (x + .18, y + .18)]]]
        ud = ut - 4.0
        A.append(["E-DIMS", [(ud, lv[0][1]), (ud, lv[-1][1])]])
        for _, v in lv:
            A += [["E-DIMS", [(ud - .25, v), (ud + .25, v)]]] + tick(ud, v)
        for (_, a), (_, b) in zip(lv, lv[1:]):
            T.append([ud - .25, (a + b) / 2, "%d" % round((b - a) * 1000), 1.9, "vert", 0])
        gd = self.S.get("grid", {})
        rows = gd if isinstance(gd, list) else [gd]                        # 可以兩排：主樓、前面那棟各一排
        for k, g in enumerate(r for r in rows if r):
            gs = sorted((self.u(v), n) for n, v in g.items() if not n.startswith("_"))
            y = -2.2 - 2.0 * k
            if g.get("_name"):
                T.append([self.sil.bounds[0] - 4.4, y - .2, g["_name"], 1.9, "center", 0])
            A.append(["E-DIMS", [(gs[0][0], y), (gs[-1][0], y)]])
            for x, n in gs:
                A += [["E-DIMS", [(x, y - .25), (x, y + .25)]], ["E-GRID", [(x, y + .4), (x, -.6 if k == 0 else y + .8)]]] + tick(x, y)
                T.append([x, y - 1.05, n, 2.0, "center", 1])
            for (a, _), (b, _) in zip(gs, gs[1:]):
                T.append([(a + b) / 2, y + .15, "%d" % round((b - a) * 1000), 1.9, "center", 0])
        e = ENDS[self.side]
        T += [[self.sil.bounds[0] - 1.6, -2.45, e[0], 2.4, "center", 1], [self.sil.bounds[2] + 1.6, -2.45, e[1], 2.4, "center", 1]]
        self.anno, self.texts = A, T
        self.ground = [(self.ext[0] - 2.0, 0.0), (self.ext[1] + 2.0, 0.0)]

    # -------------------------------------------------------- 輸出
    def run(self):
        self.collect(); self.place_windows(); self.hidden_lines(); self.shadows(); self.context(); self.annotate()
        g = {"side": self.side, "d": [self.dx, self.dy], "title": self.S.get("title", NAME[self.side] + " ELEVATION"), "source": self.data.get("source"), "lines": self.OUT, "ground": self.ground,
             "panes": self.panes, "shade": self.shade, "cast": self.cast, "grail": self.grail, "glass": self.glass_fill, "nb": self.nb_fill, "plants": self.plants,
             "body": [rings_of(p) for p in polys(self.sil)], "anno": self.anno, "texts": self.texts}
        json.dump(g, open(os.path.join(self.dir, "elev_%s_geom.json" % self.side), "w", encoding="utf-8"))
        self.dxf(g)
        print("  窗 %d  線 %s  陰影 %d" % (len(self.items), {k: len(v) for k, v in self.OUT.items()}, len(self.cast)))

    def dxf(self, g):
        import ezdxf
        doc = ezdxf.new("R2018", setup=True)
        doc.header["$INSUNITS"] = 4
        for n, (c, lw) in LAYERS.items():
            doc.layers.add(n, color=c, lineweight=lw)
        ms = doc.modelspace()
        K = lambda c: [(x * 1000, y * 1000) for x, y in c]
        pl = lambda c, l: ms.add_lwpolyline(K(c), dxfattribs={"layer": l})

        def hatch(rings, l):
            h = ms.add_hatch(color=256, dxfattribs={"layer": l})
            for i, r in enumerate(rings):
                h.paths.add_polyline_path(K(r[:-1]), is_closed=True, flags=1 if i == 0 else 0)
        for r in g["nb"]:
            hatch(r, "E-FILL-NB")
        for r, t, _ in g["panes"]:
            hatch(r, "E-FILL-GLASS-D" if t == "D" else "E-FILL-GLASS")
        for r, _ in g["cast"] + g["shade"]:
            hatch(r, "E-FILL-SHADOW")
        for l, cs in g["lines"].items():
            for c in cs:
                pl(c, l)
        for _, _, ls, l in g["plants"]:
            for c in ls:
                pl(c, l)
        pl(g["ground"], "E-GRND")
        for l, c in g["anno"]:
            pl(c, l)
        k = self.E.get("scale", 200)
        for x, y, s, h, al, bold in g["texts"]:
            t = ms.add_text(s, height=h * k, dxfattribs={"layer": "E-TEXT", "rotation": 90 if al == "vert" else 0})
            t.set_placement((x * 1000, y * 1000), align=ezdxf.enums.TextEntityAlignment[{"left": "LEFT", "center": "CENTER", "vert": "CENTER"}[al]])
        out = os.path.join(self.dir, "ELEVATION_%s.dxf" % NAME[self.side])
        stamp = os.path.join(self.dir, "elev_dxf_stamp.json")
        log = json.load(open(stamp)) if os.path.exists(stamp) else {}
        md5 = lambda f: hashlib.md5(open(f, "rb").read()).hexdigest()
        if os.path.exists(out) and log.get(self.side) != md5(out):      # 使用者在 AutoCAD 改過（或不是我出的）→ 不蓋
            out = out[:-4] + " (更新).dxf"
            print("  ! 原 DXF 跟上次輸出不同，另存：", os.path.basename(out))
            doc.saveas(out)
            return
        doc.saveas(out)
        log[self.side] = md5(out)
        json.dump(log, open(stamp, "w"))


if __name__ == "__main__":
    av = sys.argv[1:]
    d = "."
    if "--dir" in av:
        i = av.index("--dir"); d = av[i + 1]; del av[i:i + 2]
    for s in av or ["S"]:
        Elevation(d, s.upper()).run()
