# -*- coding: utf-8 -*-
"""sect_<名稱>.json ＋ project.json（＋model.json 的門）→ 剖面的塗黑、線、標註（sect_<名稱>_geom.json）＋ DXF（mm，1:1）
    python -B -X utf8 sectionkit.py A B           （在 project.json 所在的資料夾跑，或加 --dir 路徑）
之後 section_render.py 出 PDF。畫法的理由見 references/drawing.md，清線見 references/cleaning.md；每張的例外寫在 project.json 的 section.cuts.<名稱>。

流程：剖到的合併成一塊塗黑 → 後面同深度的面合併成只剩外輪廓 → 算遮擋 → 依深度分線寬 → 清線（重線、貼邊線、擠在一起的線、斷線頭）
→ 地面與土壤 → 標註（房名自動找空位）→ 列出可疑的地方（檢查清單），自己不猜著改。
"""
import hashlib
import json
import math
import os
import sys

import numpy as np
from shapely import set_precision
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

ENDS = {"N": ("W", "E"), "S": ("E", "W"), "E": ("N", "S"), "W": ("S", "N")}
CLOSE, BIG = 0.004, 1e4
LAYERS = {"S-POCHE": (7, 0), "S-CUT": (7, 35), "S-GLAZ": (7, 13), "S-NEAR": (7, 15), "S-MID": (8, 9), "S-FAR": (9, 5), "S-OPEN": (8, 9), "S-OPEN-F": (9, 5), "S-FURN": (8, 9), "S-FURN-D": (9, 5),
          "S-RAIL": (8, 9), "S-RAIL-D": (9, 5), "S-GRND": (7, 50), "S-EARTH": (9, 5), "S-LEVL": (7, 13), "S-DIMS": (7, 9), "S-COLG": (8, 9), "S-COLG-IDEN": (7, 18), "S-TEXT": (7, 13)}
RANK = {k: i for i, k in enumerate(("S-GLAZ", "S-NEAR", "S-OPEN", "S-RAIL", "S-MID", "S-OPEN-F", "S-FAR", "S-RAIL-D"))}      # 重疊時留前面的
CLS = {"S-NEAR": "m", "S-MID": "m", "S-FAR": "m", "S-OPEN": "o", "S-OPEN-F": "o", "S-RAIL": "r", "S-RAIL-D": "r", "S-GLAZ": "g"}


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


def closed_union(gs, c=CLOSE):
    gs = [g for g in gs if not g.is_empty]
    return unary_union([g.buffer(c, join_style=2) for g in gs]).buffer(-c, join_style=2) if gs else Polygon()


def loops_poly(loops):
    g = Polygon()
    for lp in loops:
        if len(lp) >= 3:
            g = g.symmetric_difference(Polygon(lp).buffer(0))
    return g


def segs_poly(segs):
    """交線 → 斷面（奇偶規則，洞不填）"""
    ls = [LineString(s) for s in segs if math.dist(*s) > 1e-4]
    if not ls:
        return Polygon()
    net = unary_union([set_precision(l, 5e-4) for l in ls])
    out = []
    for p in polygonize(net):
        q = p.representative_point()
        ray = LineString([(q.x, q.y), (q.x + 0.317 * BIG, q.y + 0.949 * BIG)])
        if len(getattr(net.intersection(ray), "geoms", [1])) % 2:
            out.append(p)
    return unary_union(out)


class Section:
    def __init__(self, folder, name):
        self.dir, self.name = folder, name
        rd = lambda n: json.load(open(os.path.join(folder, n), encoding="utf-8"))
        self.cfg = rd("project.json")
        self.E = self.cfg.get("section", {})
        self.C = self.E.get("cuts", {}).get(name, {})
        self.data = rd("sect_%s.json" % name)
        self.model = rd("model.json") if os.path.exists(os.path.join(folder, "model.json")) else None
        self.D = self.data["d"]
        self.scale = self.E.get("scale", 200)
        self.mm = lambda v: v * self.scale / 1000.0                   # 圖面 mm → m
        opt = lambda k, v: self.C.get(k, self.E.get(k, v))
        self.tol, self.bands = opt("merge_tol", 0.03), opt("bands", [2.5, 8.0])
        self.hug, self.pair = self.mm(opt("hug_mm", 0.2)), self.mm(opt("pair_mm", 0.25))
        self.stub, self.minl = self.mm(opt("stub_mm", 0.6)), self.mm(opt("min_mm", 0.2))
        self.items, self.issues, self.fixes = [], [], []

    # -------------------------------------------------------- 座標
    def U(self, v):
        """平面座標 → 圖上 u：[x, y]，或只給沿剖線的那個座標（往 N/S 看給 x，往 E/W 看給 y）"""
        x, y = v if isinstance(v, (list, tuple)) else (v, v)
        if not isinstance(v, (list, tuple)):
            assert min(map(abs, self.D)) < 1e-6, "斜剖面的位置要給 [x, y]"
        return x * self.D[1] - y * self.D[0]

    def seg_of(self, u):
        return next((s for s in self.data["segs"] if s["u"][0] <= u <= s["u"][1]), self.data["segs"][0])

    def depth_of(self, p):
        return p[0] * self.D[0] + p[1] * self.D[1] - self.seg_of(self.U(p))["at"]

    def Z(self, v):
        return float(self.cfg["levels"][v]) if isinstance(v, str) else float(v)

    def where(self, u, z):
        lv = [(k, v) for k, v in self.cfg["levels"].items() if isinstance(v, (int, float)) and v <= z + 0.05]
        gd = [(abs(self.U(v) - u), k, self.U(v)) for k, v in self.C.get("grid", {}).items() if not k.startswith("_")]
        g = min(gd) if gd else None
        return "%s%s" % (max(lv, key=lambda t: t[1])[0] if lv else "最下層以下", "、柱線 %s %s %.1f m" % (g[1], "右" if u > g[2] else "左", g[0]) if g else "")

    def issue(self, kind, u, z, text):
        self.issues.append({"n": len(self.issues) + 1, "kind": kind, "u": round(u, 2), "z": round(z, 2), "where": self.where(u, z), "text": text})

    def add(self, d, occ, lines, layer, own=None, tone=None, occ_d=None):
        """d：這些線的深度；occ：會擋住後面的範圍；own：同一塊曲面不擋自己；tone：決定線寬的深度"""
        self.items.append({"d": d, "occ": occ, "occ_d": d if occ_d is None else occ_d, "lines": lines, "layer": layer, "own": own, "tone": d if tone is None else tone})

    # -------------------------------------------------------- 收集
    def collect(self):
        self.cut, self.cutg, self.steps, self.joints = [], [], [], [s["u"][0] for s in self.data["segs"][1:]]
        ids, tags = set(self.C.get("drop_ids", [])), self.C.get("drop_tags", [])
        planar, dropped = {}, 0
        for k, S in enumerate(self.data["segs"]):
            clip = box(S["u"][0], -BIG, S["u"][1], BIG)
            jog = len(self.data["segs"]) > 1
            for e in S["elements"]:
                if e["id"] in ids or any(t in (e["tag"] or "") for t in tags):
                    dropped += 1
                    continue
                kind, own, stair = e["kind"], (k, e["id"]), e["cat"] == "OST_Stairs"
                if kind == "ground":                                    # 地面用地面線＋土壤表示，不塗黑（不然一條黑帶會搶過建築）
                    continue
                for c in e["cut"] + ([{"loops": None, "glass": e.get("segglass")}] if e["segs"] else []):
                    g = loops_poly(c["loops"]) if c["loops"] else segs_poly(e["segs"])
                    g = g.intersection(clip) if jog else g
                    if g.is_empty:
                        continue
                    if c.get("glass") or kind in ("glass", "frame", "win", "door", "rail"):
                        self.cutg.append((g, kind))
                    elif kind == "furn":
                        self.add(0.0, g, lines_of(bounds_lines(g)), "S-FURN")
                    else:
                        self.cut.append((g, e["id"]))
                        if stair:
                            self.steps += polys(g)
                whole, obl = [], []
                dmin = max(0.0, min([v for f in e["faces"] for r in f["dv"] for v in r] or [0]))
                for f in e["faces"]:
                    if "tri" in f:
                        obl += [(Polygon(t), d, True, f.get("glass")) for t, d in zip(f["tri"], f["dv"])]
                        continue
                    g = loops_poly(f["loops"])
                    g = g.intersection(clip) if jog else g
                    if g.is_empty or g.area < 1e-5:
                        continue
                    dv = [v for r in f["dv"] for v in r]
                    if max(dv) - min(dv) > 0.01:
                        obl.append((g, f, False, f.get("glass")))
                    elif -1e-3 <= min(dv) <= self.data["depth"]:
                        d = max(0.0, min(dv))
                        if kind == "door":
                            whole.append((d, g))
                        elif kind == "rail":                              # 玻璃護欄：看得穿，不擋
                            if g.bounds[2] - g.bounds[0] > 0.1:
                                self.add(d, None, lines_of(bounds_lines(g)), "S-RAIL-D")
                        else:
                            key = "win" if kind in ("win", "frame", "glass") else kind if kind == "furn" else ("stair", own) if stair else "mass"
                            planar.setdefault(key, []).append((d, g, f.get("glass"), dmin if stair else None))
                if obl and kind == "rail":                                    # 圓管扶手、欄杆柱：投影合起來取外輪廓
                    g = closed_union([q.buffer(0) for q, _, _, _ in obl], 1e-3)
                    g = g.intersection(clip) if jog else g
                    self.add(dmin, None, lines_of(bounds_lines(g)), "S-RAIL")
                elif obl:
                    self.oblique(obl, own, {"win": "S-OPEN", "glass": "S-OPEN", "frame": "S-OPEN", "door": "S-OPEN", "furn": "S-FURN"}.get(kind, "S-NEAR"), dmin if stair else None, clip if jog else None)
                if whole:
                    g = closed_union([q for _, q in whole])
                    if not g.is_empty and g.bounds[2] - g.bounds[0] > 0.3:      # 側看只剩門厚、門把 → 不畫
                        self.door(min(d for d, _ in whole), g.envelope)
                if e["edges"]:
                    ls = [l for ed in e["edges"] for l in lines_of(LineString(ed["pts"]).intersection(clip) if jog else LineString(ed["pts"])) if l.length > 0.012]
                    if ls:
                        self.add(min(ed["d"] for ed in e["edges"]), None, ls, "S-RAIL")
        self.wall_faces = [(d, g) for d, g, _, _ in planar.get("mass", [])]
        for key, fs in planar.items():                                    # 同一深度的面合併 → 牆、梁、板、柱齊平時中間沒有接縫線
            fs.sort(key=lambda t: t[0])
            i = 0
            while i < len(fs):
                j = i
                while j < len(fs) and fs[j][0] <= fs[i][0] + self.tol:
                    j += 1
                g, d = closed_union([q for _, q, _, _ in fs[i:j]]), fs[i][0]
                if key == "win":                                          # 玻璃面負責擋，線由框料和嵌板分割決定
                    fr = closed_union([q for _, q, gl, _ in fs[i:j] if not gl]) if any(not gl for _, _, gl, _ in fs[i:j]) else Polygon()
                    ln = [bounds_lines(q).difference(fr.buffer(0.03)) for _, q, gl, _ in fs[i:j] if gl]      # 沒有豎框的帷幕：嵌板的分割線要留
                    self.add(d, g, lines_of(unary_union(([] if fr.is_empty else [bounds_lines(fr)]) + ln)), "S-OPEN")
                elif key == "furn":
                    self.add(d, g, lines_of(bounds_lines(g)), "S-FURN")
                else:
                    self.add(d, g, lines_of(bounds_lines(g)), "S-NEAR", tone=fs[i][3])
                i = j
        if dropped:
            self.fixes.append("不畫的元件 %d 個（drop_ids／drop_tags）" % dropped)

    def oblique(self, faces, own, layer, tone, clip):
        """斜面、曲面：相鄰而且方向接近的合成一塊，只畫外輪廓；依深度切成一條一條（8–25 cm），遮擋才對"""
        F = []
        for g, f, tri, glass in faces:
            pts = [(x, z, v) for x, z, v in zip([p[0] for p in list(g.exterior.coords)[:3]], [p[1] for p in list(g.exterior.coords)[:3]], f)] if tri else [(p[0], p[1], v) for lp, dv in zip(f["loops"], f["dv"]) for p, v in zip(lp, dv)]
            g = g.buffer(0) if tri else g
            g = g.intersection(clip) if clip is not None else g
            if g.is_empty or g.area < 1e-6:
                continue
            A = np.array([(x, z, 1.0) for x, z, _ in pts])
            a, b, c = np.linalg.lstsq(A, np.array([v for _, _, v in pts]), rcond=None)[0]
            n = np.array([a, b, -1.0]); n /= np.linalg.norm(n)
            F.append((g, (a, b, c), n))
        if not F:
            return
        par = list(range(len(F)))

        def root(i):
            while par[i] != i:
                i = par[i]
            return i
        T = STRtree([g for g, _, _ in F])
        for i, (g, pl, n) in enumerate(F):                                # 夾角 15° 以內、共邊、邊上深度也接得起來 → 同一塊
            for j in T.query(g.buffer(2e-3)):
                if j > i and root(i) != root(j) and float(n @ F[j][2]) > 0.966:
                    h = g.buffer(2e-3).intersection(F[j][0].buffer(2e-3))
                    if not h.is_empty:
                        q, dz = h.representative_point(), lambda p: p[0] * q.x + p[1] * q.y + p[2]
                        if abs(dz(pl) - dz(F[j][1])) < 0.03:
                            par[root(j)] = root(i)
        for r in set(map(root, range(len(F)))):
            mem = [F[i] for i in range(len(F)) if root(i) == r]
            edge = bounds_lines(closed_union([g for g, _, _ in mem], 1e-3))
            dep = [p[0] * x + p[1] * z + p[2] for g, p, _ in mem for x, z in g.exterior.coords]
            t = tone if tone is not None else max(0.0, sum(dep) / len(dep))
            for g, (a, b, c), _ in mem:
                ds = [a * x + b * z + c for x, z in g.exterior.coords]
                lo, hi = max(0.0, min(ds)), min(self.data["depth"], max(ds))
                if hi < lo:
                    continue
                m = max(1, math.ceil((hi - lo) / (0.08 if hi - lo < 3 else 0.25)))
                gl = math.hypot(a, b)
                for k in range(m):
                    p, q = lo + (hi - lo) * k / m, lo + (hi - lo) * (k + 1) / m
                    s = g
                    if m > 1 or min(ds) < -1e-3 or max(ds) > self.data["depth"]:
                        x, y = (a / gl, b / gl) if gl > 1e-9 else (1, 0)
                        t0, t1 = (p - c) / gl, (q - c) / gl
                        s = g.intersection(Polygon([(x * t_ - y * w, y * t_ + x * w) for t_, w in ((t0, -BIG), (t1, -BIG), (t1, BIG), (t0, BIG))]))
                    if s.is_empty or s.area < 1e-7:
                        continue
                    self.add(max(0.0, p - 1e-3), s.buffer(2e-3, join_style=2), lines_of(edge.intersection(s.buffer(2e-3))), layer, (own, r), t, occ_d=q)

    def door(self, d, r):
        u0, z0, u1, z1 = r.bounds
        two, um = u1 - u0 > 1.3, (u0 + u1) / 2
        ls = [LineString([(u0, z0), (u0, z1), (u1, z1), (u1, z0)])] + ([LineString([(um, z0), (um, z1)])] if two else [])
        ls += [LineString([(h, z0 + 0.95), (h, z0 + 1.15)]) for h in ((um - 0.1, um + 0.1) if two else (u1 - 0.1,))]
        self.add(max(0.0, d - 2e-3), r, ls, "S-OPEN")

    def doors(self):
        """後面牆上的門：Revit 裡只有門洞時，用 model.json 的門畫成關著的門片（不然會透過門洞看到更後面一堆線）"""
        if not self.model or self.C.get("doors", self.E.get("doors", True)) is False:
            return
        have = [i["occ"] for i in self.items if i["layer"] == "S-OPEN" and i["occ"] is not None]
        for o in self.model.get("openings", []):
            if o["kind"] != "door":
                continue
            ws = [w for w in self.model["walls"] if LineString([w["a"], w["b"]]).distance(Point(o["c"])) < w["t"] / 2 + 0.03 and w["zb"] < o["zb"] + o["sill"] + 0.1 < w["zt"]]
            if not ws:
                continue
            w = ws[0]
            L = math.dist(w["a"], w["b"])
            c = ((w["b"][0] - w["a"][0]) * self.D[0] + (w["b"][1] - w["a"][1]) * self.D[1]) / L
            d, u, z = self.depth_of(o["c"]), self.U(o["c"]), o["zb"] + o["sill"]
            r = box(u - o["w"] / 2, z, u + o["w"] / 2, z + o["h"])
            if abs(d) < 0.5 * abs(c) * o["w"] and abs(c) > 0.7:
                solid = unary_union([g for g, _ in self.cut] or [Polygon()]).intersects(box(u - w["t"] / 4, z + 0.5, u + w["t"] / 4, z + 1.5))
                self.issue("剖過門", u, z + o["h"], "剖線穿過這個門，但模型這道牆沒有開門洞，會整片塗黑 → 先在 Revit 開洞（或 patch_void）" if solid else "剖線穿過這個門：上方那塊黑的是門楣。不想看到就把剖線移開門")
                continue
            if abs(c) > 0.1 or not 0.02 < d <= self.data["depth"]:
                continue
            host = [g for dd, g in self.wall_faces if abs(dd - (d - w["t"] / 2)) < 0.1]
            ring = r.buffer(0.15, join_style=2).difference(r)
            if not host or unary_union(host).intersection(ring).area < 0.4 * ring.area:
                continue                                                      # Revit 裡這道牆已經改掉了
            if not any(h.intersection(r).area > 0.3 * r.area for h in have):
                self.door(d - w["t"] / 2, r)

    # -------------------------------------------------------- 家具
    def furniture(self):
        """section.cuts.<名稱>.furniture：[{"k": "bed", "at": [x, y], "z": "3F", "w": 2.0, "view": "side", "back": "L"}, …]
        at = 靠剖切面那一側的中點；只給一個數 → 另外給 d（離剖切面多遠）。dxf＋block = 專案自己的素材圖塊"""
        import furnkit as FK
        for f in self.C.get("furniture", []):
            u, z = self.U(f["at"]), self.Z(f["z"]) + f.get("dz", 0.0)
            d = f["d"] if "d" in f else self.depth_of(f["at"])
            if d < -0.01 or d > self.data["depth"]:
                self.issue("家具", u, z, "%s 不在這個剖面的可見範圍（深度 %.2f m），沒畫" % (f.get("k") or f.get("block"), d))
                continue
            occ, outer, fine = FK.make(f, u, z, self.dir)
            if occ is None and not outer and not fine:
                self.issue("家具", u, z, "素材或種類找不到：%s" % (f.get("k") or f.get("dxf")))
                continue
            self.add(max(0.0, d), occ, outer, "S-FURN", own=("furn", id(f)))
            self.add(max(0.0, d), None, fine, "S-FURN-D", own=("furn", id(f)))

    # -------------------------------------------------------- 塗黑
    def poche(self):
        thin = [(g, i) for g, i in self.cut if g.buffer(-0.0075, join_style=2).is_empty]
        for g, i in thin:
            q = g.representative_point()
            self.issue("薄片", q.x, q.y, "元件 %s 剖出來不到 1.5 cm 厚，沒畫（多半是剖線剛好擦過牆面，把剖線移 10 cm）" % i)
        ps = [g for g, i in self.cut if (g, i) not in thin]
        for q in self.C.get("patch_cut", []):
            ps.append(Polygon(q).buffer(0))
        g = closed_union(ps, 0.01)                                         # 2 cm 以內的縫是建模誤差，直接接起來
        for q in self.C.get("patch_void", []):
            g = g.difference(Polygon(q).buffer(0))
        for k, t in (("patch_cut", "補畫的塗黑"), ("patch_void", "挖掉的塗黑"), ("lines", "補畫的線"), ("erase", "擦掉的線")):
            if self.C.get(k):
                self.fixes.append("%s %d 處（%s）" % (t, len(self.C[k]), k))
        self.CUT = unary_union([p for p in polys(g) if p.area > 1e-3])
        if self.CUT.is_empty:
            raise SystemExit("[%s] 沒有剖到任何東西：檢查 line、look（look 是看的方向）" % self.name)
        st = unary_union(self.steps).buffer(0.02) if self.steps else Polygon()      # 橫切到的梯段旁邊本來就有縫、本來就懸空，另外檢查頭尾
        gap = self.CUT.buffer(0.10, join_style=2).buffer(-0.10, join_style=2).difference(self.CUT)
        for p in polys(gap):
            if p.area > 0.004 and not p.buffer(-0.01).is_empty and not any(p.intersects(q.buffer(0.02)) for q in self.steps if q.bounds[2] - q.bounds[0] < 1.6):
                q = p.representative_point()
                self.issue("縫", q.x, q.y, "塗黑之間有 %.0f × %.0f cm 的縫：模型沒接好？" % tuple(100 * v for v in (p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1])))
        comp = sorted(polys(self.CUT.buffer(0.01, join_style=2)), key=lambda p: -p.area)
        for p in comp[1:]:
            if p.area < 1.0 and p.difference(st).area > 0.1 * p.area:
                q = p.representative_point()
                self.issue("懸空", q.x, q.y, "這塊塗黑（%.1f × %.1f m）沒有接到主結構：後面有柱、牆在撐就正常；否則是少了一段，或多出來的小構件" % (p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]))

        for p in self.steps:                                               # 剖到的梯段：頭尾要接到板或平台
            x0, z0, x1, z1 = p.bounds
            if z1 - z0 < 0.5 or x1 - x0 < 0.5:
                continue
            rest = self.CUT.difference(p.buffer(0.012, join_style=2))
            tops = [q[0] for q in p.exterior.coords if q[1] > z1 - 1e-3]
            a, b = min(tops), max(tops)
            if not rest.intersects(unary_union([box(b, z1 - 0.15, b + 0.05, z1 - 0.02), box(a - 0.05, z1 - 0.15, a, z1 - 0.02)])):
                self.issue("樓梯口", (a + b) / 2, z1, "梯段的頂端沒有接到樓板或平台：少一塊平台，還是板邊沒伸到？")
            lows = [q[0] for q in p.exterior.coords if q[1] < z0 + 1e-3]
            if z0 > min(self.cfg["levels"].values()) + 0.1 and not rest.intersects(box(min(lows) - 0.05, z0 - 0.06, max(lows) + 0.05, z0 + 0.05)):
                self.issue("樓梯口", min(lows), z0, "梯段的底端下面沒有樓板或平台")

    # -------------------------------------------------------- 遮擋與線寬
    def band(self, d):
        return "S-NEAR" if d <= self.bands[0] else "S-MID" if d <= self.bands[1] else "S-FAR"

    @staticmethod
    def same(o, it):
        """自己不擋自己：同一塊曲面；或同一個元件相鄰、深度差不到 40 cm 的面（坡道是很多小平面拼的）"""
        a, b = o["own"], it["own"]
        return a is not None and b is not None and (a == b or (a[0] == b[0] and it["d"] - o["occ_d"] < 0.4))

    def hidden(self):
        self.seg = []                                                      # [layer, depth, (x0, y0), (x1, y1)]
        self.OUT = {}
        for q in self.C.get("lines", []):                                    # [圖層, [[u, z], …], 深度]
            self.add(q[2] if len(q) > 2 else 0.0, None, [LineString(q[1])], q[0])
        occ = [i for i in self.items if i["occ"] is not None and not i["occ"].is_empty]
        geo = [i["occ"].buffer(0) for i in occ]
        T = STRtree(geo)
        for it in self.items:
            if not it["lines"]:
                continue
            ln = unary_union([l for l in it["lines"]])
            hit = [geo[k] for k in T.query(ln) if occ[k]["occ_d"] < it["d"] - 1e-3 and not self.same(occ[k], it)]
            vis = ln.difference(unary_union(hit + [self.CUT]))
            lay = it["layer"]
            if lay == "S-NEAR":
                lay = self.band(it["tone"])
            elif lay == "S-OPEN" and it["tone"] > self.bands[1]:
                lay = "S-OPEN-F"
            if lay in ("S-FURN", "S-FURN-D"):
                self.OUT.setdefault(lay, []).extend([[(round(x, 4), round(y, 4)) for x, y in l.coords] for l in lines_of(vis) if l.length > 0.01])
                continue
            for l in lines_of(vis):
                for a, b in zip(l.coords, list(l.coords)[1:]):
                    if math.dist(a, b) > 1e-4:
                        k = lay
                        if lay == "S-RAIL" and abs(a[0] - b[0]) < 1e-3:       # 直立欄杆比扶手淡：一排直線最容易把圖弄灰
                            k = "S-RAIL-D"
                        self.seg.append([k, it["tone"], a, b])
        for g, kind in self.cutg:                                          # 剖到的玻璃、窗框：細線，不塗黑
            vis = bounds_lines(g).difference(self.CUT)
            for l in lines_of(vis):
                self.seg += [["S-RAIL" if kind == "rail" else "S-GLAZ", 0.0, a, b] for a, b in zip(l.coords, list(l.coords)[1:]) if math.dist(a, b) > 1e-4]

    # -------------------------------------------------------- 清線
    def clean(self):
        n0 = len(self.seg)
        self.seg = [k for k in self.join(self.seg) if CLS.get(k[0]) != "r" or math.dist(*k[2:]) > 0.08]      # 先把被交點打斷的線接回來，再丟掉欄杆底座、接頭的碎線
        # 1 重疊、太近：依重要性一條一條放，已經有線的那一段不再放（不到 0.5 mm 的碎段最後放，免得把長線咬出缺口）
        self.seg.sort(key=lambda s: (math.dist(s[2], s[3]) < min(self.mm(0.5), 0.1), RANK.get(s[0], 9), s[1], -math.dist(s[2], s[3])))
        kept, grid = [], {}

        def frame(a, b):
            t = math.atan2(b[1] - a[1], b[0] - a[0]) % math.pi
            t = 0.0 if t > math.pi - 1e-4 else t
            c, s = math.cos(t), math.sin(t)
            return t, -a[0] * s + a[1] * c, *sorted((a[0] * c + a[1] * s, b[0] * c + b[1] * s))
        for lay, d, a, b in self.seg:
            t, off, s0, s1 = frame(a, b)
            c, s, iv, ki, me = math.cos(t), math.sin(t), [(s0, s1)], round(t / 0.02), CLS.get(lay)
            for dk in (-1, 0, 1):
                for r in grid.get((ki + dk) % round(math.pi / 0.02), []):
                    dt = abs(r[0] - t)
                    if min(dt, math.pi - dt) > 0.012:
                        continue
                    m0, m1 = r[4], r[5]                                      # 對方的端點換到我的座標
                    q0, q1 = sorted((m0[0] * c + m0[1] * s, m1[0] * c + m1[1] * s))
                    if q1 <= s0 or q0 >= s1:
                        continue
                    o = (-(m0[0] + m1[0]) / 2 * s + (m0[1] + m1[1]) / 2 * c)
                    lim = {"mm": self.pair, "gg": self.pair, "rr": 0.06 if abs(c) < 0.05 else 0.03, "oo": 0.03}.get(me + r[6] if me and r[6] else "", 0.012)    # 欄杆柱畫一條線就好，扶手留兩條
                    if abs(o - off) < lim - 1e-6:
                        iv = [p for x, y in iv for p in ((x, min(y, q0)), (max(x, q1), y)) if p[1] - p[0] > 1e-4]
                if not iv:
                    break
            for x, y in iv:
                p, q = (x * c - off * s, x * s + off * c), (y * c - off * s, y * s + off * c)
                if y - x < (s1 - s0) - 1e-3 and y - x < self.minl:
                    continue
                kept.append([lay, d, p, q])
                grid.setdefault(ki % round(math.pi / 0.02), []).append((t, off, x, y, p, q, me))
        # 2 貼著塗黑邊緣走的線：跟黑邊糊在一起，只會讓邊看起來毛毛的
        rim, rimo = self.CUT.buffer(self.hug, join_style=2), self.CUT.buffer(max(self.hug, self.mm(0.5)), join_style=2)      # 門窗邊放寬：被牆遮到只剩一條縫的不畫
        kept = [k for k in kept if CLS.get(k[0]) == "g" or LineString(k[2:]).intersection(rimo if CLS.get(k[0]) == "o" else rim).length < 0.8 * math.dist(*k[2:]) or math.dist(*k[2:]) < 1e-3]
        # 3 轉折剖面：轉折那條線不畫
        for j in self.joints:
            kept = [k for k in kept if not (abs(k[2][0] - j) < 0.005 and abs(k[3][0] - j) < 0.005)]
        # 4 指定擦掉的：[u0, z0, u1, z1, "v"／"h"／""]
        for e in self.C.get("erase", []):
            z, o, nk = box(*e[:4]), e[4] if len(e) > 4 else "", []
            for k in kept:
                if (o == "v" and abs(k[2][0] - k[3][0]) > 1e-3) or (o == "h" and abs(k[2][1] - k[3][1]) > 1e-3):
                    nk.append(k)
                else:
                    nk += [[k[0], k[1], l.coords[0], l.coords[-1]] for l in lines_of(LineString(k[2:]).difference(z)) if l.length > 1e-3]
            kept = nk
        # 5 接起來：同一條直線上頭尾相連的
        kept = [k for k in self.join(kept) if math.dist(*k[2:]) > 0.005]            # 切面交接處 2 mm 的渣，會讓斷線頭以為自己有接到東西
        # 6 斷線頭、碎線：短、而且有一頭沒接到東西
        while True:
            G = [LineString(k[2:]) for k in kept]
            T, solid = STRtree(G), self.CUT.buffer(0.02)
            gl = unary_union([g for g, _ in self.cutg]) if self.cutg else Polygon()

            def free(i, p):
                P = Point(p)
                return not solid.contains(P) and gl.distance(P) > 0.02 and not any(j != i and G[j].distance(P) < 0.015 for j in T.query(P.buffer(0.02)))
            fr = [(free(i, k[2]), free(i, k[3])) for i, k in enumerate(kept)]
            bad = {i for i, k in enumerate(kept) if CLS.get(k[0]) == "m" and ((any(fr[i]) and G[i].length < self.stub) or (all(fr[i]) and G[i].length < self.mm(3)))}
            if not bad:
                break
            kept = [k for i, k in enumerate(kept) if i not in bad]
        for i, k in enumerate(kept):
            if CLS.get(k[0]) == "m" and all(fr[i]):
                m = G[i].interpolate(0.5, normalized=True)
                self.issue("孤線", m.x, m.y, "%.1f m 的線兩頭都沒接到東西，後面深度 %.1f m：是真的構件邊，還是該擦掉？" % (G[i].length, k[1]))
        for k in kept:
            self.OUT.setdefault(k[0], []).append([(round(x, 4), round(y, 4)) for x, y in k[2:]])
        print("  清線：%d 段 → %d 段" % (n0, len(kept)))

    def join(self, segs):
        by = {}
        for k in segs:
            a, b = sorted((k[2], k[3]))
            t = math.atan2(b[1] - a[1], b[0] - a[0])
            c, s = math.cos(t), math.sin(t)
            by.setdefault((k[0], round(t / 0.004), round((-a[0] * s + a[1] * c) / 0.004)), []).append((a[0] * c + a[1] * s, b[0] * c + b[1] * s, a, b, k[1]))
        out = []
        for (lay, _, _), v in by.items():
            v.sort()
            cur = list(v[0])
            for q in v[1:]:
                if q[0] <= cur[1] + 0.012:
                    if q[1] > cur[1]:
                        cur[1], cur[3] = q[1], q[3]
                    cur[4] = min(cur[4], q[4])
                else:
                    out.append([lay, cur[4], cur[2], cur[3]]); cur = list(q)
            out.append([lay, cur[4], cur[2], cur[3]])
        return out

    # -------------------------------------------------------- 地面、土壤
    def ground(self):
        x0, y0, x1, y1 = self.CUT.bounds
        fx = [p[0] for ls in self.OUT.values() for l in ls for p in l] + [x0, x1]
        self.ext = [min(fx), max(fx)]
        g = self.C.get("ground", self.E.get("ground", 0.0))
        a, b = self.ext[0] - self.mm(10), self.ext[1] + self.mm(10)
        pts = [(a, float(g)), (b, float(g))] if isinstance(g, (int, float)) else sorted((self.U(p[0]), float(p[1])) for p in g)
        if not isinstance(g, (int, float)):
            pts = [(min(a, pts[0][0]), pts[0][1])] + pts + [(max(b, pts[-1][0]), pts[-1][1])]
        prof = LineString(pts)
        bot = min(y0, min(p[1] for p in pts)) - self.mm(6)
        soil = Polygon(pts + [(pts[-1][0], bot), (pts[0][0], bot)]).buffer(0)
        up = []                                                             # 剖到的地下構件以上都是室內 → 往上掃到地面
        for p in polys(self.CUT.intersection(soil)):
            c = list(p.exterior.coords)
            up += [p] + [q for q in (Polygon([s, e, (e[0], 50), (s[0], 50)]).buffer(0) for s, e in zip(c, c[1:]) if abs(s[0] - e[0]) > 1e-4) if q.is_valid]
        env = unary_union(up).buffer(0.005, join_style=2) if up else Polygon()
        soil = soil.difference(env)
        for p in polys(soil):
            for hole in polys(soil.intersection(box(x0 + 0.3, y0 + 0.5, x1 - 0.3, BIG))):
                if y0 < min(q[1] for q in pts) - 1.5 and hole.area > 0.5 and hole.bounds[0] > x0 + 0.3 and hole.bounds[2] < x1 - 0.3:
                    self.issue("土進室內", hole.representative_point().x, hole.bounds[1] + 0.5, "地下室底板在這裡沒有剖到，土會畫進室內：底板缺一塊，還是這裡真的沒有底板？")
            break
        step, k, hs = self.mm(1.5), pts[0][0] - (max(p[1] for p in pts) - bot), []
        while k < pts[-1][0]:
            hs.append(LineString([(k, bot), (k + 60, bot + 60)])); k += step
        # 斜線只在邊緣一帶：下方 6 mm、兩側 10 mm，不要整張底都是線
        self.earth = [[(round(x, 3), round(y, 3)) for x, y in l.coords] for l in lines_of(unary_union(hs).intersection(soil)) if l.length > 0.05]
        self.grnd = [[(round(x, 4), round(y, 4)) for x, y in l.coords] for l in lines_of(prof.difference(env)) if l.length > 0.05]
        self.bot = bot
        for lay in list(self.OUT):                                             # 被土蓋住的線（基礎、地面以下的外牆面）不畫
            if lay != "S-GLAZ":
                self.OUT[lay] = [[(round(x, 4), round(y, 4)) for x, y in q.coords] for l in self.OUT[lay] for q in lines_of(LineString(l).difference(soil.buffer(0.005))) if q.length > 0.02]

    # -------------------------------------------------------- 標註
    def annotate(self):
        A, T, mm = [], [], self.mm
        lv = self.C.get("levels") or self.E.get("levels") or [k for k, v in self.cfg["levels"].items() if isinstance(v, (int, float)) and not k.startswith("EL ")]
        lv = sorted(((k, float(self.cfg["levels"][k])) for k in lv), key=lambda t: t[1])
        ut, L = min(self.ext[0] - mm(10), self.grnd[0][0][0] if self.grnd else 0) - mm(2), mm(max(17.5, 16 + 2.0 * max(len(k) for k, _ in lv)))
        for (n, a), (_, b) in zip(lv, lv[1:]):
            if b - a < mm(3.2):
                self.issue("標高太擠", ut - L, a, "%s 和上一個標高只差 %.2f m，字會疊在一起：section.levels 只留主要樓層" % (n, b - a))
        for n, v in lv:                                                       # 高程符號：引線＋空心倒三角，只放左邊
            A += [["S-LEVL", [(ut, v), (ut - L, v)]], ["S-LEVL", [(ut - L + mm(q), v + mm(r)) for q, r in ((.9, 1.45), (2.6, 1.45), (1.75, 0), (.9, 1.45))]]]
            T += [[ut - L + mm(3.5), v + mm(.5), n, 2.4, "left", 1, 0], [ut - mm(.5), v + mm(.5), "FL " + ("%+.2f" % v if abs(v) > 1e-6 else "±0.00"), 2.0, "right", 0, 0]]
        tick = lambda x, y: ["S-DIMS", [(x - mm(.9), y - mm(.9)), (x + mm(.9), y + mm(.9))]]
        ud = ut - L - mm(4)
        A.append(["S-DIMS", [(ud, lv[0][1]), (ud, lv[-1][1])]])
        for _, v in lv:
            A += [["S-DIMS", [(ud - mm(1.2), v), (ud + mm(1.2), v)]], tick(ud, v)]
        for (_, a), (_, b) in zip(lv, lv[1:]):
            T.append([ud - mm(1.2), (a + b) / 2, "%d" % round((b - a) * 1000), 1.9, "vert", 0, 0])
        T.append([ud, lv[-1][1] + mm(4), "%d" % round((lv[-1][1] - lv[0][1]) * 1000), 1.9, "center", 0, 0])
        gs = sorted((self.U(v), k) for k, v in self.C.get("grid", {}).items() if not k.startswith("_"))
        self.grid = []
        yd = self.bot - mm(6)
        if gs:
            tops = self.C.get("grid_top")
            zt = max(self.CUT.bounds[3], max((p[1] for ls in self.OUT.values() for l in ls for p in l), default=0)) + mm(5)
            A.append(["S-DIMS", [(gs[0][0], yd), (gs[-1][0], yd)]])
            for u, n in gs:
                t = tops.get(n, zt) if isinstance(tops, dict) else tops or zt
                self.grid.append({"n": n, "u": round(u, 4), "v0": yd - mm(5), "v1": t})
                A += [["S-DIMS", [(u, yd - mm(1.2)), (u, yd + mm(1.2))]], tick(u, yd)]
            for (a, _), (b, _) in zip(gs, gs[1:]):
                T.append([(a + b) / 2, yd + mm(.7), "%d" % round((b - a) * 1000), 1.9, "center", 0, 0])
        look = self.C.get("look")
        e = self.C.get("ends") or (ENDS.get(look) if isinstance(look, str) else None)
        if e:
            lo, hi = (gs[0][0], gs[-1][0]) if gs else self.ext
            T += [[lo - mm(9), yd - mm(1), e[0], 2.4, "center", 1, 0], [hi + mm(9), yd - mm(1), e[1], 2.4, "center", 1, 0]]
        self.anno, self.texts = A, T
        self.rooms()

    def rooms(self):
        """房名：先找剖到的牆之間的淨寬，掛在天花下，挑線最少的位置放；放不下就斷行、縮字，再不行就列出來"""
        G = [LineString(l) for k, ls in self.OUT.items() for l in ls]
        T, used = STRtree(G) if G else None, []
        for r in self.C.get("rooms", []):
            u, z, h, t = self.U(r["at"]), self.Z(r["z"]), r.get("h", 1.9), r["t"]
            for zz in (z + 1.5, z + 2.3, z + 0.9):                                 # 位置剛好有剖到的梯段、檯面 → 換個高度找淨寬
                ray = LineString([(-BIG, zz), (BIG, zz)]).difference(self.CUT)
                gap = next((l for l in lines_of(ray) if l.bounds[0] <= u <= l.bounds[2]), None)
                if gap is not None:
                    break
            if gap is None:
                self.issue("房名", u, z + 1.5, "「%s」的位置剛好在剖到的牆上" % t)
                continue
            a, b = max(gap.bounds[0], self.ext[0]), min(gap.bounds[2], self.ext[1])
            if "width" in r:
                a, b = max(a, u - r["width"] / 2), min(b, u + r["width"] / 2)
            up = LineString([(u, zz), (u, z + 40)]).intersection(self.CUT)
            top = up.bounds[1] if not up.is_empty else z + 3.0
            wid = lambda s, k: sum(1.0 if ord(c) > 0x2e80 else 0.62 for c in s) * self.mm(k)
            rows = [t]
            if wid(t, h) > b - a - self.mm(2) and " " in t:
                m = t.split(" ")
                rows = min(([" ".join(m[:i]), " ".join(m[i:])] for i in range(1, len(m))), key=lambda q: max(map(len, q)))
            while max(wid(s, h) for s in rows) > b - a - self.mm(1) and h > 1.3:
                h = round(h - 0.1, 2)
            w, ht = max(wid(s, h) for s in rows), self.mm(h * 1.25 * len(rows))
            if w > b - a:
                self.issue("房名", u, z + 1.5, "「%s」放不進 %.1f m 的淨寬：改用代碼" % (t, b - a))
            best = None
            if "v" in r:                                                          # 指定字的高度（挑空、天花很高的地方）
                top = self.Z(r["v"]) + ht + self.mm(3)
            for i in range(1 if "v" in r else 9):
                v = top - self.mm(3) - ht - i * self.mm(1.0)
                if v < z + 1.6 and i:
                    break
                for k in range(-6, 7):
                    c = (a + b) / 2 + k / 6 * max(0.0, (b - a - w) / 2 - self.mm(1.5))
                    B = box(c - w / 2 - self.mm(.4), v - self.mm(.4), c + w / 2 + self.mm(.4), v + ht)
                    if B.intersects(self.CUT) or any(B.intersects(q) for q in used) or LineString([(c, v), (c, zz)]).intersects(self.CUT):      # 隔著樓板 = 跑到別的房間
                        continue
                    x = sum(G[j].intersection(B).length for j in T.query(B)) if T else 0
                    s = x * 10 + abs(c - (a + b) / 2) * 0.15 + i * self.mm(1) * 0.3
                    if best is None or s < best[0]:
                        best = (s, c, v, x, B)
            if best is None:
                self.issue("房名", u, z + 1.5, "「%s」找不到不壓到塗黑的位置，沒放" % t)
                continue
            used.append(best[4])
            for i, s in enumerate(rows):
                self.texts.append([best[1], best[2] + self.mm(h * 1.25) * (len(rows) - 1 - i), s, h, "center", 0, 1 if best[3] > 0.01 else 0])

    # -------------------------------------------------------- 輸出
    def run(self):
        print("[%s] 往 %s 看，剖切面 %s，看到後面 %.1f m，來源 %s" % (self.name, self.C.get("look"), "、".join("%.2f" % s["at"] for s in self.data["segs"]), self.data["depth"], self.data["source"]))
        self.collect(); self.doors(); self.furniture(); self.poche(); self.hidden(); self.clean(); self.ground(); self.annotate()
        g = {"name": self.name, "title": self.C.get("title", "SECTION %s-%s" % (self.name, self.name)), "d": self.D, "line": self.data["line"], "source": self.data["source"], "cut": [rings_of(p) for p in polys(self.CUT)],
             "lines": self.OUT, "ground": self.grnd, "earth": self.earth, "anno": self.anno, "texts": self.texts, "grid": self.grid, "issues": self.issues, "fixes": self.fixes}
        json.dump(g, open(os.path.join(self.dir, "sect_%s_geom.json" % self.name), "w", encoding="utf-8"), ensure_ascii=False)
        self.dxf(g)
        for f in self.fixes:
            print("  圖 ≠ 模型：" + f)
        kinds = {}
        for i in self.issues:
            kinds.setdefault(i["kind"], []).append(i)
        for k, v in kinds.items():
            print("  檢查【%s】%d 處" % (k, len(v)))
            for i in v[:12]:
                print("    #%d %s（u %.2f, z %.2f）%s" % (i["n"], i["where"], i["u"], i["z"], i["text"]))
        print("  線", {k: len(v) for k, v in self.OUT.items()})

    def dxf(self, g):
        import ezdxf
        from ezdxf.enums import TextEntityAlignment as TA
        doc = ezdxf.new("R2018", setup=True)
        doc.header["$INSUNITS"] = 4
        for n, (c, lw) in LAYERS.items():
            doc.layers.add(n, color=c, lineweight=lw, linetype="CENTER" if n == "S-COLG" else "Continuous")
        ms = doc.modelspace()
        K = lambda c: [(x * 1000, y * 1000) for x, y in c]
        pl = lambda c, l: ms.add_lwpolyline(K(c), dxfattribs={"layer": l})
        for r in g["cut"]:
            h = ms.add_hatch(color=256, dxfattribs={"layer": "S-POCHE"})
            for i, q in enumerate(r):
                h.paths.add_polyline_path(K(q[:-1]), is_closed=True, flags=1 if i == 0 else 16)
                pl(q, "S-CUT")
        for l, cs in list(g["lines"].items()) + [("S-GRND", g["ground"]), ("S-EARTH", g["earth"])]:
            for c in cs:
                pl(c, l)
        for l, c in g["anno"]:
            pl(c, l)
        k = self.scale
        txt = lambda s, x, y, h, al, l="S-TEXT", rot=0: ms.add_text(s, height=h * k, dxfattribs={"layer": l, "rotation": rot}).set_placement((x * 1000, y * 1000), align=al)
        for x, y, s, h, al, _, _ in g["texts"]:
            txt(s, x, y, h, {"left": TA.LEFT, "right": TA.RIGHT, "center": TA.CENTER, "vert": TA.CENTER}[al], rot=90 if al == "vert" else 0)
        for q in g["grid"]:
            r = 3.2 * k
            ms.add_line((q["u"] * 1000, q["v0"] * 1000), (q["u"] * 1000, q["v1"] * 1000), dxfattribs={"layer": "S-COLG", "ltscale": k / 10})
            ms.add_circle((q["u"] * 1000, q["v0"] * 1000 - r), r, dxfattribs={"layer": "S-COLG-IDEN"})
            txt(q["n"], q["u"], q["v0"] - r / 1000, 2.9, TA.MIDDLE_CENTER, "S-COLG-IDEN")
        out = os.path.join(self.dir, "SECTION_%s-%s.dxf" % (self.name, self.name))
        stamp = os.path.join(self.dir, "sect_dxf_stamp.json")
        log = json.load(open(stamp)) if os.path.exists(stamp) else {}
        md5 = lambda f: hashlib.md5(open(f, "rb").read()).hexdigest()
        if os.path.exists(out) and log.get(self.name) != md5(out):          # 使用者在 AutoCAD 改過（或不是我出的）→ 不蓋
            out = out[:-4] + " (更新).dxf"
            print("  ! 原 DXF 跟上次輸出不同，另存：", os.path.basename(out))
            doc.saveas(out)
            return
        doc.saveas(out)
        log[self.name] = md5(out)
        json.dump(log, open(stamp, "w"))


if __name__ == "__main__":
    av, d = sys.argv[1:], "."
    if "--dir" in av:
        i = av.index("--dir"); d = av[i + 1]; del av[i:i + 2]
    for s in av or list(json.load(open(os.path.join(d, "project.json"), encoding="utf-8"))["section"]["cuts"]):
        Section(d, s).run()
