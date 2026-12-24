# -*- coding: utf-8 -*-
"""平面資料 → model.json（單位 m，局部座標，z = 絕對高程）。一般 Python 3（需要 shapely、matplotlib），不在 Revit 裡跑。

用法（build_model.py）：
    from modelkit import Model
    m = Model(cfg)                         # cfg = project.json
    m.slab("1F", [...])                    # 樓板外框（z = 該層 FL = 板頂）；holes= 直接給洞
    m.void("2F", [...])                    # 2F 樓板上的挑空
    m.wall((0,0), (8,0), 0.20, "1F")       # 中心線＋厚度；預設從該層 FL 到上一層 FL
    m.column((0,0), 0.6, 0.6, "1F")
    m.door((3,0), 0.9, "1F")               # 只在牆上開洞；sill=、h= 可改
    m.flight(start, (1,0), 12, 0.25, 1.2, z0=0.0, rise=2.0, rails="LR", group="stair1")
    m.landing([...], z=2.0, group="stair1")
    m.rail([...], z=4.2, style="glass")
    m.beam_line("x", 0.0, "A")             # x = 0 的南北向梁線；("y", 8.0, "1") = y = 8 的東西向梁線
    m.finish(); m.save("model.json"); m.check_png("model_check.png")

finish() 會：樓板扣挑空 → 同線同厚的牆合併（沿牆 × 高度）→ 柱上下合併 → 沿梁線配梁 → 衝突檢查（m.issues）。
"""
import json
import math

from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

R = lambda v: round(float(v), 4)


def polys(g):
    if g is None or g.is_empty:
        return []
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-6]


def _ring(r):
    return [[R(x), R(y)] for x, y in list(r.coords)[:-1]]


def _intervals(iv, tol=0.006):
    """合併一維區間"""
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + tol:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


class Model:
    def __init__(self, cfg):
        self.cfg = cfg
        self.levels = dict((k, float(v)) for k, v in cfg["levels"].items() if not k.startswith("_"))
        self.order = sorted(self.levels, key=lambda k: self.levels[k])
        self.slab_t = float(cfg.get("slab_t", 0.18))
        b = cfg.get("beams", {})
        self.girder = tuple(b.get("girder", (0.35, 0.70)))          # 寬、深（m）
        self.second = tuple(b.get("secondary", (0.25, 0.50)))
        self.min_head = float(b.get("min_clear_height", 2.10))
        self._w, self._c, self._s, self._v, self._beam_lines, self._no_beam = [], [], [], [], [], []
        self.openings, self.flights, self.landings, self.rails = [], [], [], []
        self.site = {"ground": [], "roads": [], "boundary": []}
        self.issues = []
        self.walls, self.columns, self.floors, self.beams = [], [], [], []

    # ------------------------------------------------------------ 輸入
    def z(self, storey):
        return self.levels[storey] if isinstance(storey, str) else float(storey)

    def above(self, storey):
        """上一層的 FL（夾層、錯層請直接給 zb、zt，不要靠這個推）"""
        z = self.z(storey)
        up = [v for v in self.levels.values() if v > z + 1e-6]
        if not up:
            raise ValueError("%s 是最上層，請給 zt=" % storey)
        return min(up)

    def _span(self, storey, zb, zt):
        zb = self.z(storey) if zb is None else float(zb)
        return R(zb), R(self.above(zb) if zt is None else float(zt))

    def wall(self, a, b, t, storey=None, zb=None, zt=None, kind="rc", src=""):
        zb, zt = self._span(storey, zb, zt)
        if math.dist(a, b) < 0.02:
            return
        self._w.append({"a": [R(a[0]), R(a[1])], "b": [R(b[0]), R(b[1])], "t": R(t), "kind": kind, "zb": zb, "zt": zt, "src": src})

    def column(self, c, w, d=None, storey=None, zb=None, zt=None):
        zb, zt = self._span(storey, zb, zt)
        self._c.append({"c": [R(c[0]), R(c[1])], "w": R(w), "d": R(d or w), "zb": zb, "zt": zt})

    def slab(self, storey, outline, holes=(), t=None):
        g = outline if hasattr(outline, "geom_type") else Polygon(outline, [h for h in holes])
        if not g.is_valid:
            self.issues.append(["error", "樓板外框自我相交（已自動修正，請看檢查圖）", R(self.z(storey)), None])
            g = g.buffer(0)
        self._s.append({"z": R(self.z(storey)), "t": R(t or self.slab_t), "g": g})

    def void(self, storey, pts):
        self._v.append((R(self.z(storey)), Polygon(pts).buffer(0)))

    def door(self, c, w, storey=None, zb=None, h=2.10, sill=0.0, kind="door"):
        zb = R(self.z(storey) if zb is None else zb)
        self.openings.append({"c": [R(c[0]), R(c[1])], "w": R(w), "h": R(h), "sill": R(sill), "zb": zb, "kind": kind})

    opening = door

    def flight(self, start, direction, risers, tread, width, z0, rise, rails="", style="bar", group=""):
        """一跑梯：start = 第一級踢面中點，direction = 上樓方向向量，risers = 踢面數（含接平台那一條），rise = 這一跑總高
        rails：面向上樓方向的左 L／右 R 哪幾側有欄杆"""
        n = math.hypot(*direction)
        self.flights.append({"start": [R(start[0]), R(start[1])], "dir": [direction[0] / n, direction[1] / n], "n": int(risers),
                             "tread": R(tread), "width": R(width), "z0": R(z0), "rh": rise / float(risers),
                             "rails": rails, "style": style, "group": group})

    def landing(self, pts, z, group=""):
        self.landings.append({"pts": [[R(x), R(y)] for x, y in pts], "z": R(z), "group": group})

    def rail(self, pts, z, style="bar"):
        self.rails.append({"pts": [[R(x), R(y)] for x, y in pts], "z": R(self.z(z)), "style": style})

    def beam_line(self, axis, coord, name=""):
        self._beam_lines.append((axis, float(coord), name))

    def no_beam(self, pts, storey=None):
        """不要配梁的範圍（陽台、床龕這類使用者說不用梁的懸挑）；storey=None = 每一層"""
        self._no_beam.append((None if storey is None else R(self.z(storey)), Polygon(pts)))

    def set_site(self, ground=(), roads=(), boundary=()):
        cut = unary_union([s["g"] for s in self._s if s["z"] <= 0.001] or [Polygon()])
        for key, src in (("ground", ground), ("roads", roads)):
            for pts in src:                                          # 地面挖掉室內樓板、地下室，免得地形填進樓板的洞
                for p in polys(Polygon(pts).buffer(0).difference(cut.buffer(0.01, join_style=2))):
                    self.site[key].append({"outer": _ring(p.exterior), "holes": [_ring(h) for h in p.interiors]})
        self.site["boundary"] = [[R(x), R(y)] for x, y in boundary]

    # ------------------------------------------------------------ 整理
    def finish(self):
        self._floors(); self._walls(); self._columns(); self._beams(); self._check()
        return self

    def _floors(self):
        by = {}
        for s in self._s:
            by.setdefault((s["z"], s["t"]), []).append(s["g"])
        self.slab_geom = {}
        for (z, t), gs in sorted(by.items()):
            g = unary_union(gs)
            vs = [v for vz, v in self._v if abs(vz - z) < 0.005]
            if vs:
                g = g.difference(unary_union(vs))
            g = g.buffer(-0.02, join_style=2).buffer(0.02, join_style=2)   # 去掉牆厚造成的細縫、碎片
            self.slab_geom[z] = unary_union([self.slab_geom.get(z, Polygon()), g])
            for p in polys(g):
                if p.area < 0.05:
                    continue
                self.floors.append({"outer": _ring(p.exterior), "holes": [_ring(h) for h in p.interiors if Polygon(h).area > 0.01],
                                    "z": z, "t": t, "area": round(p.area, 2)})
        for vz, v in self._v:
            if vz not in self.slab_geom:
                self.issues.append(["error", "挑空所在高程沒有樓板", vz, _c(v)])

    def _walls(self):
        """同一條線、同厚、同種的牆：以「沿牆 × 高度」的格子合併，上下對齊的牆變成一道通高牆"""
        groups = {}
        for w in self._w:
            (x0, y0), (x1, y1) = w["a"], w["b"]
            L = math.hypot(x1 - x0, y1 - y0)
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            if ux < -1e-6 or (abs(ux) <= 1e-6 and uy < 0):
                ux, uy = -ux, -uy
            off = -uy * x0 + ux * y0
            groups.setdefault((round(math.degrees(math.atan2(uy, ux)), 1), round(off / 0.01), w["t"], w["kind"]), []).append((ux, uy, off, w))
        for (_, _, t, kind), ws in groups.items():
            ux, uy, off = ws[0][:3]
            iv = [sorted((ux * w["a"][0] + uy * w["a"][1], ux * w["b"][0] + uy * w["b"][1])) + [w["zb"], w["zt"]] for *_, w in ws]
            cuts = sorted(set(R(v) for i in iv for v in i[:2]))
            cells = []
            for s0, s1 in zip(cuts, cuts[1:]):
                if s1 - s0 < 0.005:
                    continue
                zs = _intervals([(i[2], i[3]) for i in iv if i[0] <= s0 + 1e-3 and i[1] >= s1 - 1e-3])
                if zs and cells and abs(cells[-1][1] - s0) < 0.006 and cells[-1][2] == zs:
                    cells[-1][1] = s1
                elif zs:
                    cells.append([s0, s1, zs])
            P = lambda s: [R(ux * s - uy * off), R(uy * s + ux * off)]
            for s0, s1, zs in cells:
                for z0, z1 in zs:
                    self.walls.append({"a": P(s0), "b": P(s1), "t": t, "kind": kind, "zb": R(z0), "zt": R(z1)})

    def _columns(self):
        by = {}
        for c in self._c:
            by.setdefault((round(c["c"][0], 2), round(c["c"][1], 2), c["w"], c["d"]), []).append((c["zb"], c["zt"]))
        for (x, y, w, d), iv in sorted(by.items()):
            for z0, z1 in _intervals(iv):
                self.columns.append({"c": [x, y], "w": w, "d": d, "zb": R(z0), "zt": R(z1)})

    # ------------------------------------------------------------ 梁
    def _beams(self):
        """沿使用者給的梁線：兩柱（或承重牆）之間、至少一側有樓板、沒有跨過挑空 → 大梁；
        最外側支點到板緣的懸臂 → 小梁。跳過的都寫進 self.beam_skipped，附原因。"""
        self.beam_skipped = []
        for z, slab in sorted(self.slab_geom.items()):
            if z <= min(self.levels.values()) + 1e-6:
                continue                                              # 最底層＝基礎板，不配梁
            ban = unary_union([p for bz, p in self._no_beam if bz is None or abs(bz - z) < 0.005] or [Polygon()])
            cols = [c for c in self.columns if c["zb"] < z - 0.05 and c["zt"] >= z - 0.05]
            for axis, k, name in self._beam_lines:
                i = 1 if axis == "x" else 0                           # 沿哪個座標走
                pt = (lambda s: (k, s)) if axis == "x" else (lambda s: (s, k))
                sup = []
                for c in cols:
                    half = (c["w"] if i == 1 else c["d"]) / 2.0        # 垂直梁線方向的半寬
                    if abs(c["c"][1 - i] - k) <= half + 0.02:
                        sup.append((c["c"][i], (c["d"] if i == 1 else c["w"]) / 2.0))
                for w in self.walls:                                   # 垂直於梁線的承重牆也算支點
                    if w["kind"] != "rc" or not (w["zb"] < z - 0.05 <= w["zt"] + 0.05):
                        continue
                    if abs(w["a"][i] - w["b"][i]) < 0.01 and min(w["a"][1 - i], w["b"][1 - i]) - 0.05 <= k <= max(w["a"][1 - i], w["b"][1 - i]) + 0.05:
                        sup.append((w["a"][i], w["t"] / 2.0))
                sup = sorted(sup)
                uniq = []
                for s in sup:
                    if not uniq or s[0] - uniq[-1][0] > 0.3:
                        uniq.append(s)
                if not uniq:
                    continue
                band = slab.buffer(0.01)
                for (s0, h0), (s1, h1) in zip(uniq, uniq[1:]):
                    ln = LineString([pt(s0 + h0), pt(s1 - h1)]) if s1 - h1 > s0 + h0 else None
                    if ln is None or ln.length < 0.3:
                        continue
                    self._try_beam(z, name, pt(s0), pt(s1), ln, band, ban, "girder")
                x0, y0, x1, y1 = slab.bounds                          # 懸臂：端點到板緣
                lo, hi = (x0, x1) if i == 0 else (y0, y1)
                for s, h, end in ((uniq[0][0], -uniq[0][1], lo - 1), (uniq[-1][0], uniq[-1][1], hi + 1)):
                    g = LineString([pt(s + h), pt(end)]).intersection(slab)
                    seg = [q for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString" and q.distance(Point(pt(s + h))) < 0.02]
                    if seg and seg[0].length > 0.6:
                        e = max(seg[0].coords, key=lambda q: abs(q[i] - s))
                        self._try_beam(z, name, pt(s), e, seg[0], band, ban, "secondary")

    def _try_beam(self, z, name, a, b, ln, band, ban, kind):
        w, d = self.girder if kind == "girder" else self.second
        L = ln.length
        # 梁兩側 25 cm 內有板才算承板；兩側都沒有的那段＝跨過挑空或室外
        both = ln.difference(band.buffer(0.25, join_style=2)).length
        why = None
        if both > 0.05 * L + 0.05:
            why = "跨過挑空或板外 %.1f m" % both
        elif ln.intersection(ban).length > 0.5 * L:
            why = "使用者指定不配梁"
        if why:
            self.beam_skipped.append([name, z, [R(v) for v in a], [R(v) for v in b], why])
            return
        self.beams.append({"a": [R(a[0]), R(a[1])], "b": [R(b[0]), R(b[1])], "z": z, "w": w, "d": d, "kind": kind, "line": name})

    # ------------------------------------------------------------ 檢查
    def _check(self):
        I = self.issues
        # 1 樓梯：每一跑的頂端要接得到樓板或平台；同一組第一跑從樓板起步
        tops = [(z, g) for z, g in self.slab_geom.items()] + [(l["z"], Polygon(l["pts"])) for l in self.landings]
        for f in self.flights:
            run = (f["n"] - 1) * f["tread"]
            top = f["z0"] + f["n"] * f["rh"]
            e = Point(f["start"][0] + f["dir"][0] * (run + 0.1), f["start"][1] + f["dir"][1] * (run + 0.1))
            s = Point(f["start"][0] - f["dir"][0] * 0.1, f["start"][1] - f["dir"][1] * 0.1)
            if not any(abs(z - top) < 0.012 and g.buffer(0.05).contains(e) for z, g in tops):
                I.append(["error", "梯 %s 頂端 %+.2f 沒有接到同高的樓板或平台" % (f["group"], top), R(top), [R(e.x), R(e.y)]])
            if not any(abs(z - f["z0"]) < 0.012 and g.buffer(0.05).contains(s) for z, g in tops):
                I.append(["error", "梯 %s 起步 %+.2f 沒有踩在同高的樓板或平台" % (f["group"], f["z0"]), f["z0"], [R(s.x), R(s.y)]])
            if f["rh"] > 0.20 or f["rh"] < 0.10:
                I.append(["warn", "梯 %s 級高 %.1f cm 不合理，檢查樓層高差" % (f["group"], f["rh"] * 100), f["z0"], f["start"]])
            # 2 梯上方淨高：樓板蓋住梯段
            for k in range(f["n"]):
                p = Point(f["start"][0] + f["dir"][0] * k * f["tread"], f["start"][1] + f["dir"][1] * k * f["tread"])
                zt = f["z0"] + (k + 1) * f["rh"]
                hit = [z for z, g in self.slab_geom.items() if zt + 0.05 < z - self.slab_t < zt + 1.90 and g.contains(p)]
                hit += [z for z, g in self.slab_geom.items() if z - self.slab_t <= zt + 0.05 < z - 0.02 and g.contains(p)]
                if hit:
                    I.append(["error", "梯 %s 第 %d 級上方淨高不足 1.90（%+.2f 樓板沒開口？）" % (f["group"], k + 1, hit[0]), hit[0], [R(p.x), R(p.y)]])
                    break
        for l in self.landings:
            g = Polygon(l["pts"])
            for z, s in self.slab_geom.items():
                if l["z"] + 0.05 < z < l["z"] + 2.0 and s.intersection(g).area > 0.15 * g.area:
                    I.append(["error", "平台 %+.2f 上方 %+.2f 樓板沒開口" % (l["z"], z), z, _c(g)])
        # 3 門：要在牆上；門頂不能碰到梁
        for o in self.openings:
            p = Point(o["c"])
            host = [w for w in self.walls if w["zb"] - 0.01 <= o["zb"] < w["zt"] and LineString([w["a"], w["b"]]).distance(p) < 0.05]
            if not host:
                I.append(["error", "開口找不到牆", o["zb"], o["c"]])
            top = o["zb"] + o["sill"] + o["h"]
            for b in self.beams:
                if o["zb"] < b["z"] <= o["zb"] + 6 and b["z"] - b["d"] < top - 0.005 and LineString([b["a"], b["b"]]).distance(p) < b["w"] / 2.0 + 0.05 and b["z"] > top - 1.0:
                    I.append(["warn", "梁 %s 底 %+.2f 低於開口頂 %+.2f" % (b["line"], b["z"] - b["d"], top), b["z"], o["c"]])
        # 4 梁穿過錯層：梁帶範圍內還有別的樓板夾在梁深裡，或梁下淨高不足
        for b in self.beams:
            ln = LineString([b["a"], b["b"]]).buffer(b["w"] / 2.0)
            for z, g in self.slab_geom.items():
                clear = b["z"] - b["d"] - z
                ar = g.intersection(ln).area / ln.area
                if ar < 0.25 or abs(z - b["z"]) < 0.005:
                    continue
                if -b["d"] < clear < 0:
                    I.append(["error", "梁 %s（%+.2f）跟 %+.2f 的樓板相撞" % (b["line"], b["z"], z), b["z"], _c(ln)])
                elif 0 <= clear < self.min_head:
                    I.append(["warn", "梁 %s（%+.2f）下淨高 %.2f m" % (b["line"], b["z"], clear), b["z"], _c(ln)])
        # 5 柱頂：有樓板時柱頂要停在某一層 FL，不突出屋頂
        zs = list(self.slab_geom)
        for c in self.columns:
            if zs and min(abs(c["zt"] - z) for z in zs) > 0.02:
                I.append(["warn", "柱頂 %+.2f 不在任何樓板高程" % c["zt"], c["zt"], c["c"]])
        # 6 水平欄杆要站在樓板上
        for r in self.rails:
            g = self.slab_geom.get(r["z"])
            m = LineString(r["pts"])
            if g is None or g.buffer(0.15).intersection(m).length < 0.8 * m.length:
                I.append(["warn", "欄杆 %+.2f 腳下沒有樓板（沿梯的欄杆請用 flight 的 rails=）" % r["z"], r["z"], _c(m)])

    # ------------------------------------------------------------ 輸出
    def data(self):
        lv = dict(self.levels)
        for z in sorted(set([f["z"] for f in self.floors] + [w["zb"] for w in self.walls])):
            if not any(abs(z - v) < 0.005 for v in lv.values()):
                lv["EL %+.2f" % z] = z                                 # 錯層、夾層的高程也建標高
        return {"levels": lv, "walls": self.walls, "columns": self.columns, "floors": self.floors, "openings": self.openings,
                "flights": self.flights, "landings": self.landings, "rails": self.rails, "beams": self.beams, "site": self.site}

    def save(self, path="model.json"):
        d = self.data()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        print("model:", ", ".join("%s %d" % (k, len(v)) for k, v in d.items() if isinstance(v, (list, dict)) and k != "site"))
        for x in getattr(self, "beam_skipped", []):
            print("  沒配梁：線 %s  z %+.2f  %s → %s  %s" % tuple(x))
        for lv, msg, z, at in self.issues:
            print("  [%s] %s  @%s" % (lv, msg, at))
        print("issues: %d error, %d warn" % (sum(i[0] == "error" for i in self.issues), sum(i[0] == "warn" for i in self.issues)))

    def check_png(self, path="model_check.png"):
        """每個樓板高程一格：樓板（灰）、該層牆柱（黑）、上方那一層的梁（橘）、樓梯（藍）、欄杆（綠）、門洞（紅）、問題（紫圈）"""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Arial Unicode MS", "Noto Sans CJK TC", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
        zs = sorted(self.slab_geom)
        nc = min(4, max(1, len(zs)))
        nr = -(-len(zs) // nc)
        fig, axs = plt.subplots(nr, nc, figsize=(5.2 * nc, 5.2 * nr), squeeze=False, sharex=True, sharey=True)
        name = dict((round(v, 3), k) for k, v in self.levels.items())
        for ax in axs.flat:
            ax.set_aspect("equal"); ax.axis("off")
        for ax, z in zip(axs.flat, zs):
            zc = z + 1.0
            up = min([q for q in zs if q > z + 0.05] or [z])
            for p in polys(self.slab_geom[z]):
                ax.fill(*p.exterior.xy, fc="#e6e6e6", ec="#999", lw=.6)
                for h in p.interiors:
                    ax.fill(*h.xy, fc="white", ec="#c33", lw=.6)
            for b in self.beams:
                if abs(b["z"] - up) < 0.01 and up > z:
                    ax.plot([b["a"][0], b["b"][0]], [b["a"][1], b["b"][1]], color="#f39a3d", lw=3 if b["kind"] == "girder" else 1.6, alpha=.7)
            for w in self.walls:
                if w["zb"] <= zc < w["zt"]:
                    g = LineString([w["a"], w["b"]]).buffer(w["t"] / 2, cap_style=2)
                    ax.fill(*g.exterior.xy, fc="#222" if w["kind"] == "rc" else "#777")
            for c in self.columns:
                if c["zb"] <= zc < c["zt"]:
                    ax.fill(*box(c["c"][0] - c["w"] / 2, c["c"][1] - c["d"] / 2, c["c"][0] + c["w"] / 2, c["c"][1] + c["d"] / 2).exterior.xy, fc="#000")
            for f in self.flights:
                if z - 0.02 <= f["z0"] < up - 0.02 or (up == z and f["z0"] >= z - 0.02):
                    n = (-f["dir"][1], f["dir"][0])
                    for k in range(f["n"]):
                        x, y = f["start"][0] + f["dir"][0] * k * f["tread"], f["start"][1] + f["dir"][1] * k * f["tread"]
                        ax.plot([x - n[0] * f["width"] / 2, x + n[0] * f["width"] / 2], [y - n[1] * f["width"] / 2, y + n[1] * f["width"] / 2], color="#2b6cb0", lw=.6)
                    ax.annotate("", xy=(x, y), xytext=f["start"], arrowprops=dict(arrowstyle="->", color="#2b6cb0", lw=.9))
            for r in self.rails:
                if abs(r["z"] - z) < 0.01:
                    ax.plot(*zip(*r["pts"]), color="#2f9e44", lw=1.4)
            for o in self.openings:
                if abs(o["zb"] - z) < 0.01:
                    ax.plot(*o["c"], "s", color="#e03131", ms=3.5)
            for lv, msg, iz, at in self.issues:
                if at and abs((iz or 0) - z) < 0.01:
                    ax.plot(*at, "o", mfc="none", mec="#9c36b5", ms=13, mew=1.8)
            ax.set_title("%s  %+.2f" % (name.get(round(z, 3), "EL"), z), fontsize=10)
        fig.tight_layout(); fig.savefig(path, dpi=110); plt.close(fig)
        print("saved", path)


def _c(g):
    p = g.representative_point() if hasattr(g, "representative_point") else g.centroid
    return [R(p.x), R(p.y)]
