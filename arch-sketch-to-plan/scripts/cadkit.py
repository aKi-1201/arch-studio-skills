# -*- coding: utf-8 -*-
"""建築平面繪圖工具：用「局部座標（公尺）」在 DXF 上畫圖元，圖層、線型、圖塊照圖學慣例。

用法（在專案的 generator 裡）：
    import sys; sys.path.insert(0, SKILL_SCRIPTS)
    from frame import Frame
    from cadkit import new_doc, Drawer
    f = Frame.from_dict(project["frame"])
    doc = new_doc(f, scale=100)
    d = Drawer(doc, f, scale=100, floor="1F")
    d.space("LOBBY", [(0, 0), (6, 0), (6, -8), (0, -8)], program="入口大廳")   # 階段 1
    W = d.walls([((0, 0), (12, 0), 0.20, "rc"), ...], openings=[(0, 3.0, 0.9)])  # 階段 2
    d.door(0, 3.0, 0.9, hinge="a", swing=-1)

所有長度、字高都是「實際尺寸（m）」；1/100 圖上 0.3 m 字高 = 3 mm。
"""
import json
import math
import os
import ezdxf
from ezdxf import units
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

# ---------------------------------------------------------------- 圖層標準（AIA 式命名；render_sheet.py 依名稱決定出圖線寬）
LAYERS = {  # name: (ACI 顏色, 線寬 1/100 mm, 線型, 用途)
    # 基地與周邊
    "A-SITE": (7, 35, "AS-SITE", "基地境界線（一點鏈線）"),
    "X-ROAD-EDGE": (8, 18, "Continuous", "道路邊線"),
    "X-BLDG": (8, 13, "Continuous", "鄰房"),
    "X-CONT": (8, 9, "Continuous", "等高線"),
    "L-PLNT-CNPY": (3, 20, "Continuous", "樹冠（雲形）"),
    "L-PLNT-CNPY-OVHD": (3, 13, "AS-DASHED", "上層看到的樹冠（虛線）"),
    "L-PLNT": (3, 9, "Continuous", "灌木、植栽"),
    "L-PLNT-GC": (3, 9, "Continuous", "地被（花紋）"),
    "L-PAVE-EDGE": (8, 13, "Continuous", "鋪面分區邊界"),
    "L-PAVE-PTRN": (8, 5, "Continuous", "鋪面分割（花紋）"),
    "L-SITE-FURN": (8, 9, "Continuous", "景觀家具"),
    "L-SITE-GRATE": (8, 9, "Continuous", "樹穴格柵（花紋）"),
    "C-PRKG": (8, 13, "Continuous", "停車格"),
    "C-PRKG-STRP": (8, 9, "Continuous", "停車格斜線（花紋）"),
    # 階段 1：空間配置
    "A-AREA": (5, 25, "Continuous", "空間外框（單線配置）"),
    "A-GRID": (8, 9, "AS-CHAIN", "柱網軸線"),
    "A-GRID-IDEN": (7, 13, "Continuous", "軸線編號"),
    # 階段 2：剖到的構造
    "A-WALL": (7, 50, "Continuous", "剖到的 RC／外牆輪廓"),
    "A-WALL-PRTN": (7, 30, "Continuous", "剖到的隔間牆輪廓"),
    "A-WALL-LGT": (8, 25, "Continuous", "輕隔間輪廓（灰）"),
    "A-POCHE": (7, 0, "Continuous", "剖切塗黑"),
    "A-POCHE-LGT": (8, 0, "Continuous", "輕隔間塗灰"),
    "S-COLS": (7, 35, "Continuous", "柱"),
    "A-DOOR": (4, 18, "Continuous", "門扇、開門弧"),
    "A-GLAZ": (4, 13, "Continuous", "窗、玻璃"),
    "A-GLAZ-SWNG": (4, 13, "AS-DASHED", "窗扇開啟弧（虛線）"),
    "A-RAIL": (6, 13, "Continuous", "欄杆扶手"),
    "A-FLOR-LEVL": (6, 18, "Continuous", "地坪高差線"),
    "A-FLOR-STRS": (2, 13, "Continuous", "樓梯踏步"),
    "A-FLOR-STRS-OVHD": (2, 13, "AS-DASHED", "剖切面以上的樓梯（虛線）"),
    "S-STRS-ANNO": (2, 13, "Continuous", "樓梯行走線"),
    "A-FLOR-EVTR": (2, 13, "Continuous", "電梯車廂、配重"),
    "A-OVHD": (8, 18, "AS-OVHD", "剖切面以上的投影（上層出挑、遮簷）"),
    "A-ANNO-VOID-ABV": (8, 13, "AS-VOIDX", "下層挑高的虛線 X（長虛線、淡灰）"),
    "A-ROOF": (8, 25, "Continuous", "屋頂內部線"),
    "A-ROOF-OUTL": (7, 60, "Continuous", "屋頂外輪廓（配置圖加粗）"),
    # 階段 3
    "A-FURN": (8, 13, "Continuous", "家具"),
    "A-PFIX": (5, 13, "Continuous", "衛浴設備"),
    # 標註（出圖時歸在文字符號層）
    "A-ANNO-TEXT": (7, 18, "Continuous", "一般文字"),
    "A-ANNO-NAME": (7, 25, "Continuous", "空間名稱"),
    "A-ANNO-NOTE": (8, 13, "Continuous", "小字說明"),
    "A-ANNO-AREA": (5, 13, "Continuous", "面積標示（階段 1）"),
    "A-ANNO-SYMB": (7, 18, "Continuous", "入口三角、箭頭等符號"),
    "A-ANNO-LEVL": (7, 18, "Continuous", "高程符號"),
    "A-ANNO-DIMS": (7, 13, "Continuous", "尺寸"),
    "A-ANNO-OPEN": (7, 13, "Continuous", "挑空打叉（上層樓板開口：細實線）"),
    "A-SECT": (7, 35, "Continuous", "剖線符號"),
    "A-SECT-LINE": (7, 13, "AS-CHAIN", "剖線"),
    "A-SECT-MASK": (7, 0, "Continuous", "符號白底"),
    # 討論用（出評圖圖面前必須清空）
    "Z-PEND": (1, 35, "Continuous", "待確認：草圖沒交代、尚未決定"),
    "Z-PROP": (6, 35, "Continuous", "建議方案：等使用者確認"),
}

PAPER_LT = {  # 圖紙上的長度（mm）：[總長, 實線, -空白, ...]
    "AS-DASHED": [3.0, 2.0, -1.0],
    "AS-OVHD": [4.5, 3.0, -1.5],
    "AS-VOIDX": [9.0, 6.0, -3.0],      # 下層挑高的 X：長虛線、間距大 —— P2 使用者 2026-11-20
    "AS-CHAIN": [16.0, 10.0, -2.0, 2.0, -2.0],
    "AS-SITE": [13.0, 8.0, -2.0, 1.0, -2.0],
}


def _cjk(s):
    return any(ord(ch) > 0x2E80 for ch in s)


def setup(doc, frame, scale=100):
    """補線型（依出圖比例換算）、圖層、字型、圖塊。對既有 DXF（Revit 匯出等）也可呼叫。"""
    k = scale / 1000.0 * frame.unit                   # 圖紙 mm → 圖面單位
    for n, pat in PAPER_LT.items():
        if n in doc.linetypes:
            continue
        doc.linetypes.add(n, pattern=[v * k for v in pat])
    for n, (c, lw, lt, _) in LAYERS.items():
        if n not in doc.layers:
            doc.layers.add(n, color=c, lineweight=lw, linetype=lt if lt in doc.linetypes else "Continuous")
    for n, font, fam, bold in (("EN", "arial.ttf", "Arial", False), ("EN_B", "arialbd.ttf", "Arial", True),
                               ("CJK", "msjh.ttc", "Microsoft JhengHei", False)):
        if n not in doc.styles:
            st = doc.styles.new(n, dxfattribs={"font": font})
            try:
                st.set_extended_font_data(family=fam, italic=False, bold=bold)
            except Exception:
                pass
    _blocks(doc, frame.unit)


def new_doc(frame, scale=100):
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4 if frame.unit == 1000 else (6 if frame.unit == 1 else 0)
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LTSCALE"] = 1.0
    doc.header["$PSLTSCALE"] = 0
    doc.header["$LWDISPLAY"] = 1
    setup(doc, frame, scale)
    return doc


# ---------------------------------------------------------------- 家具、衛浴圖塊（原點、方向寫在註解；單位 m × unit）
def _blocks(doc, u):
    def blk(name, fn):
        if name in doc.blocks:
            return
        b = doc.blocks.new(name)
        fn(b, lambda pts: [(x * u, y * u) for x, y in pts], u)

    def rect(b, S, x0, y0, x1, y1, layer="0"):
        b.add_lwpolyline(S([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), close=True, dxfattribs={"layer": layer})

    # 椅子 0.45×0.45，原點 = 座面中心，椅背在 +y
    blk("CHAIR", lambda b, S, u: (rect(b, S, -0.225, -0.225, 0.225, 0.225), rect(b, S, -0.225, 0.17, 0.225, 0.225)))
    # 馬桶 0.40×0.70，原點 = 靠牆邊中點，水箱貼牆（+y 為牆）
    def toilet(b, S, u):
        rect(b, S, -0.2, -0.18, 0.2, 0.0)
        b.add_ellipse((0, -0.43 * u), major_axis=(0, 0.25 * u), ratio=0.72)
    blk("TOILET", toilet)
    # 洗面盆 0.55×0.45，原點 = 靠牆邊中點
    def lav(b, S, u):
        rect(b, S, -0.275, -0.45, 0.275, 0.0)
        b.add_ellipse((0, -0.24 * u), major_axis=(0.18 * u, 0), ratio=0.7)
    blk("LAV", lav)
    # 小便斗 0.40×0.35，原點 = 靠牆邊中點
    def uri(b, S, u):
        b.add_lwpolyline(S([(-0.2, 0), (-0.2, -0.2), (-0.1, -0.35), (0.1, -0.35), (0.2, -0.2), (0.2, 0)]))
    blk("URINAL", uri)
    # 淋浴 0.90×0.90，原點 = 中心
    def shower(b, S, u):
        rect(b, S, -0.45, -0.45, 0.45, 0.45)
        b.add_line((-0.45 * u, -0.45 * u), (0.45 * u, 0.45 * u)); b.add_line((-0.45 * u, 0.45 * u), (0.45 * u, -0.45 * u))
        b.add_circle((0, 0), 0.04 * u)
    blk("SHOWER", shower)
    # 單人床 0.90×2.00 / 雙人床 1.50×2.00，原點 = 床頭邊中點，床頭靠 +y 的牆
    def bed(w):
        def f(b, S, u):
            rect(b, S, -w / 2, -2.0, w / 2, 0.0)
            for cx in ([0.0] if w < 1.2 else [-w / 4, w / 4]):
                rect(b, S, cx - 0.25 if w < 1.2 else cx - 0.3, -0.45, cx + 0.25 if w < 1.2 else cx + 0.3, -0.1)
            b.add_line((-w / 2 * u, -0.6 * u), (w / 2 * u, -0.6 * u))
        return f
    blk("BED_S", bed(0.9)); blk("BED_D", bed(1.5))
    # 三人沙發 2.00×0.85，原點 = 椅背邊中點，椅背在 +y
    def sofa(b, S, u):
        rect(b, S, -1.0, -0.85, 1.0, 0.0); rect(b, S, -1.0, -0.2, 1.0, 0.0)
        rect(b, S, -1.0, -0.85, -0.82, 0.0); rect(b, S, 0.82, -0.85, 1.0, 0.0)
    blk("SOFA3", sofa)


# ---------------------------------------------------------------- 外部圖塊庫（assets/blocks；單位 mm）
BLOCKLIB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "blocks")
_LIB = {}


def blocklib_catalog():
    """圖塊庫目錄：{名稱: {w_mm, d_mm, anchor, zh, source, license}}。來源與授權見 assets/blocks/SOURCES.md。"""
    if "cat" not in _LIB:
        with open(os.path.join(BLOCKLIB_DIR, "catalog.json"), encoding="utf-8") as f:
            _LIB["cat"] = json.load(f)
    return _LIB["cat"]


def _lib_block(doc, name):
    """把圖庫裡的圖塊定義複製到 doc（第一次用到才複製），回傳圖塊名 LIB_<name>"""
    bname = "LIB_" + name
    if bname in doc.blocks:
        return bname
    if "doc" not in _LIB:
        _LIB["doc"] = ezdxf.readfile(os.path.join(BLOCKLIB_DIR, "library.dxf"))
    src = _LIB["doc"].blocks.get(name)
    if src is None:
        raise KeyError("圖塊庫沒有 %s；可用：%s" % (name, ", ".join(sorted(blocklib_catalog()))))
    blk = doc.blocks.new(bname)
    for e in src:
        blk.add_foreign_entity(e, copy=True)
    return bname


# ---------------------------------------------------------------- 幾何小工具
def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    return (dx / L, dy / L), L


def _add(p, v, k=1.0):
    return (p[0] + v[0] * k, p[1] + v[1] * k)


def _polys(g):
    if g.is_empty:
        return []
    return [g] if g.geom_type == "Polygon" else [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]


WALL_KINDS = {  # kind: (輪廓圖層, 塗黑圖層, 優先序；數字大的蓋過小的)
    "rc": ("A-WALL", "A-POCHE", 3),
    "ext": ("A-WALL", "A-POCHE", 3),
    "prtn": ("A-WALL-PRTN", "A-POCHE", 2),
    "light": ("A-WALL-LGT", "A-POCHE-LGT", 1),
}


_DIRS = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
_TO_WALL = {"N": 0, "W": 90, "S": 180, "E": -90}                 # lib() 的 rot：圖塊 +y（靠牆側、椅背）朝哪個方向


class Drawer:
    def __init__(self, doc, frame, scale=100, floor=""):
        self.doc, self.f, self.scale, self.floor = doc, frame, scale, floor
        self.msp = doc.modelspace()
        self.u = frame.unit
        self.k = scale / 100.0                    # 標註大小倍率：1/200 的字、符號是 1/100 的兩倍
        self.rooms, self.pending, self.proposals = [], [], []
        self.wall_segs = []                       # walls() 存的牆段（給 door / window 用）
        setup(doc, frame, scale)

    # ---- 基本圖元（局部座標 m）
    def W(self, p):
        return self.f.to_world(p)

    def _a(self, layer, kw):
        a = {"layer": layer}; a.update(kw); return a

    def pl(self, pts, layer, closed=False, **kw):
        return self.msp.add_lwpolyline([self.W(p) for p in pts], close=closed, dxfattribs=self._a(layer, kw))

    def line(self, a, b, layer, **kw):
        return self.msp.add_line(self.W(a), self.W(b), dxfattribs=self._a(layer, kw))

    def circle(self, c, r, layer, **kw):
        return self.msp.add_circle(self.W(c), r * self.u, dxfattribs=self._a(layer, kw))

    def arc(self, c, r, a0, a1, layer, **kw):
        """a0→a1 逆時針（局部角度，度）"""
        return self.msp.add_arc(self.W(c), r * self.u, self.f.ang_to_world(a0), self.f.ang_to_world(a1),
                                dxfattribs=self._a(layer, kw))

    def solid(self, pts, layer, holes=()):
        h = self.msp.add_hatch(color=7, dxfattribs={"layer": layer})
        h.paths.add_polyline_path([self.W(p) for p in pts], is_closed=True)
        for hp in holes:
            h.paths.add_polyline_path([self.W(p) for p in hp], is_closed=True)
        return h

    def solid_geom(self, g, layer):
        for p in _polys(g):
            if p.area > 1e-6:
                self.solid(list(p.exterior.coords)[:-1], layer, [list(r.coords)[:-1] for r in p.interiors])

    def outline_geom(self, g, layer):
        for p in _polys(g):
            self.pl(list(p.exterior.coords)[:-1], layer, closed=True)
            for r in p.interiors:
                self.pl(list(r.coords)[:-1], layer, closed=True)

    def text(self, p, s, h, layer="A-ANNO-TEXT", rot=0.0, align="MIDDLE_CENTER", bold=False):
        style = "CJK" if _cjk(s) else ("EN_B" if bold else "EN")
        t = self.msp.add_text(s, height=h * self.u, rotation=self.f.ang_to_world(rot),
                              dxfattribs={"layer": layer, "style": style})
        t.set_placement(self.W(p), align=getattr(TextEntityAlignment, align))
        return t

    def name(self, p, title, sub=None, h=0.30, rot=0.0, sub_h=None, gap=0.08):
        """空間名稱：粗體主標＋下方小字（整組以 p 為中心）"""
        if not sub:
            return self.text(p, title, h, "A-ANNO-NAME", rot, bold=True)
        sh = sub_h or h * 0.5
        a = math.radians(rot); n = (math.sin(a), -math.cos(a))
        tot = h + gap + sh
        c1 = _add(p, n, -(tot / 2 - h / 2)); c2 = _add(p, n, tot / 2 - sh / 2)
        self.text(c1, title, h, "A-ANNO-NAME", rot, bold=True)
        for i, s in enumerate(sub if isinstance(sub, (list, tuple)) else [sub]):
            self.text(_add(c2, n, i * sh * 1.35), s, sh, "A-ANNO-NOTE", rot)

    def place(self, at=(0.0, 0.0), rot=0.0, pivot=(0.0, 0.0), mirror=False):
        """同一個單元畫進整層平面：回傳可以照樣畫圖的 Drawer，單元的局部點 pivot 落在 at，繞它逆時針轉 rot 度。
        mirror = 先左右翻（x → -x）再轉。單元寫成 unit_a(d)，房型圖呼叫 unit_a(d)，各層呼叫 unit_a(d.place(...))，
        改一次單元，所有地方一起變。上下翻 = mirror=True 加 rot=180。"""
        return Placed(self, at, rot, pivot, mirror)

    # ---- 階段 1：空間、待確認、建議方案
    def space(self, name, pts, program=None, label=True, h=None, layer="A-AREA", label_at=None, note=None):
        """單線空間外框＋名稱＋面積；記錄到 self.rooms（area_check.py 用）"""
        poly = Polygon(pts)
        h = h or 0.30 * self.scale / 100.0                       # 1/100 → 3 mm；1/200 → 字高加倍
        self.pl(pts, layer, closed=True)
        if label:
            c = label_at or (poly.representative_point().x, poly.representative_point().y)
            self.text(c, name, h, "A-ANNO-NAME", bold=True)
            self.text(_add(c, (0, -1), h * 1.25), "%.1f m²" % poly.area, h * 0.55, "A-ANNO-AREA")
        self.rooms.append({"floor": self.floor, "name": name, "program": program or name,
                           "area": round(poly.area, 2), "pts": [list(map(float, p)) for p in pts], "note": note})
        return poly

    def pend(self, geom, question, at=None, closed=False):
        """待確認：畫紅線＋編號，問題寫進清單。geom = 點 (x, y) 或點列"""
        n = len(self.pending) + 1
        if isinstance(geom[0], (int, float)):
            c = geom
            self.circle(c, 0.35 * self.k, "Z-PEND")
        else:
            self.pl(geom, "Z-PEND", closed=closed)
            c = at or Polygon(geom).centroid.coords[0] if closed else (at or geom[len(geom) // 2])
        self.text(_add(c, (0.45 * self.k, 0.45 * self.k)), "?%d" % n, 0.35 * self.k, "Z-PEND", bold=True, align="MIDDLE_LEFT")
        self.pending.append({"id": n, "floor": self.floor, "question": question, "at": list(map(float, c))})
        return n

    def propose(self, geom, note, closed=True, at=None):
        """建議方案（等確認）：洋紅色，編號 P1、P2…"""
        n = len(self.proposals) + 1
        self.pl(geom, "Z-PROP", closed=closed)
        c = at or (Polygon(geom).centroid.coords[0] if closed else geom[0])
        self.text(c, "P%d" % n, 0.35 * self.k, "Z-PROP", bold=True)
        self.proposals.append({"id": n, "floor": self.floor, "note": note, "at": list(map(float, c))})
        return n

    def grid(self, a, b, label, bubble="a", r=0.4):
        """柱網軸線 a→b，軸號圓圈在 a 端（或 b 端）"""
        self.line(a, b, "A-GRID")
        (u, _), p = _unit(a, b), (a if bubble == "a" else b)
        c = _add(p, u, -r if bubble == "a" else r)
        self.circle(c, r, "A-GRID-IDEN")
        self.text(c, label, r * 0.9, "A-GRID-IDEN", bold=True)

    # ---- 階段 2：牆、開口、柱
    def walls(self, segs, openings=(), join_tol=0.03):
        """segs: [(a, b, t, kind), ...]，a、b = 牆中心線端點（局部 m），t = 厚度 m，kind ∈ rc/ext/prtn/light
        openings: [(seg_index, s, width), ...]，s = 開口中心距 a 端的距離（m）
        回傳 {kind: shapely 幾何}。轉角、T 接自動補齊；塗黑只填牆身，不會溢到牆外。"""
        segs = [tuple(s) + (("rc",) if len(s) == 3 else ()) for s in segs]
        base = len(self.wall_segs)
        self.wall_segs += segs

        def band(a, b, t, ext=0.0):
            (u, L) = _unit(a, b)
            return LineString([_add(a, u, -ext), _add(b, u, ext)]).buffer(t / 2, cap_style="flat", join_style="mitre")

        parts = {}
        for i, (a, b, t, kind) in enumerate(segs):
            parts.setdefault(kind, []).append(band(a, b, t))
        tmax = max(s[2] for s in segs)
        for i, (a, b, t, kind) in enumerate(segs):
            (u, L) = _unit(a, b)
            for p, uo in ((a, (-u[0], -u[1])), (b, u)):
                for j, (c, d, tj, kj) in enumerate(segs):
                    if j == i or LineString([c, d]).distance(Point(p)) > join_tol:
                        continue
                    (v, _) = _unit(c, d)
                    s = abs(u[0] * v[1] - u[1] * v[0])
                    if s < 0.2:
                        continue                                     # 幾乎共線：兩段平頭對接即可
                    e = (tj / 2) / s
                    ext = LineString([p, _add(p, uo, e)]).buffer(t / 2, cap_style="flat", join_style="mitre")
                    parts[kind].append(ext.intersection(band(c, d, tj, ext=tmax)))
        cuts = []
        for (si, s, w) in openings:
            a, b, t, _ = segs[si]
            (u, L) = _unit(a, b); n = (-u[1], u[0])
            c = _add(a, u, s)
            q = [_add(_add(c, u, k1 * w / 2), n, k2 * (t / 2 + 0.01)) for k1, k2 in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            cuts.append(Polygon(q))
        cut = unary_union(cuts) if cuts else None
        out, higher = {}, None
        for kind in sorted(parts, key=lambda k: -WALL_KINDS[k][2]):
            g = unary_union([p for p in parts[kind] if not p.is_empty])
            if higher is not None:
                g = g.difference(higher)
            if cut is not None:
                g = g.difference(cut)
            out[kind] = g
            higher = g if higher is None else unary_union([higher, g])
            lay, poche, _ = WALL_KINDS[kind]
            self.solid_geom(g, poche)
            self.outline_geom(g, lay)
        self._last_wall_base = base
        return out

    def _seg(self, si):
        a, b, t, kind = self.wall_segs[si]
        (u, L) = _unit(a, b)
        return a, b, t, u, (-u[1], u[0])

    def door(self, si, s, w, hinge="a", swing=1, angle=90.0, layer="A-DOOR"):
        """單開門：si = 牆段編號（walls() 的順序，跨多次呼叫累加），s = 開口中心距 a 端，w = 門寬
        hinge = 鉸鏈在 a 側或 b 側；swing = +1 開向牆段左手邊（a→b 的左側），-1 開向右手邊"""
        a, b, t, u, n = self._seg(si)
        c = _add(a, u, s)
        sgn = -1 if hinge == "a" else 1
        jamb = _add(c, u, sgn * w / 2)
        hp = _add(jamb, n, swing * t / 2)
        leaf_dir = (n[0] * swing, n[1] * swing)
        tip = _add(hp, leaf_dir, w)
        self.line(hp, tip, layer)
        closed_dir = (-u[0] * sgn, -u[1] * sgn)                   # 門關上時：從鉸鏈指向另一側門框
        a0 = math.degrees(math.atan2(closed_dir[1], closed_dir[0]))
        a1 = math.degrees(math.atan2(leaf_dir[1], leaf_dir[0]))
        d = (a1 - a0 + 540) % 360 - 180
        lo, hi = (a0, a0 + d) if d > 0 else (a0 + d, a0)
        self.arc(hp, w, lo, hi, layer)

    def window(self, si, s, w, layer="A-GLAZ", kind=None, out=1):
        """窗：si、s、w 同 door()（開口要先在 walls() 的 openings 挖好）；out = 牆外側：+1 在牆段左手邊（a→b 的左側），-1 在右手邊
        kind（畫法照 drafting-standards.md 第 3 節，正規施工圖）：
          "casement2" 雙開窗：內外窗台線＋窗框帶＋兩扇外開 30° 的窗扇＋虛線開啟弧
          "fixed"     固定窗：內外窗台線＋窗框帶＋玻璃
          "fw_fix"    固定落地窗：外牆面地板線＋窗框帶＋直料（每格 ≤ 1.2 m）＋玻璃
          "fw_slide"  推拉落地窗：外牆面地板線＋外框＋內外兩軌各一扇，中間重疊 10 cm
          None        只畫三條線的占位窗：種類還沒問到時用，不能留在評圖圖面
        回傳窗扇伸出牆外側面的距離（m），尺寸線、文字要放在這之外"""
        a, b, t, u, n = self._seg(si)
        c = _add(a, u, s)
        if kind is None:
            for off in (-t / 2, 0.0, t / 2):
                p = _add(c, n, off)
                self.line(_add(p, u, -w / 2), _add(p, u, w / 2), layer)
            return 0.0
        if kind not in ("casement2", "fixed", "fw_fix", "fw_slide"):
            raise ValueError("窗種類只能是 casement2 / fixed / fw_fix / fw_slide / None：%s" % kind)
        v, h = (n[0] * out, n[1] * out), w / 2.0
        FW, FB, GL = 0.05, 0.035, 0.01                               # 框料寬、窗框帶半深、玻璃半厚
        P = lambda al, of: _add(_add(c, u, al), v, of)               # al 沿牆、of 往牆外（0 = 牆中心線）
        L = lambda p, q: self.line(P(*p), P(*q), layer)
        R = lambda a0, a1, o0, o1: self.pl([P(a0, o0), P(a1, o0), P(a1, o1), P(a0, o1)], layer, closed=True)

        def band(half):                                              # 窗框帶＋兩端框料
            R(-h, h, -half, half)
            L((-h + FW, -half), (-h + FW, half)); L((h - FW, -half), (h - FW, half))

        if kind in ("casement2", "fixed"):                           # 有窗台：內外牆面線
            L((-h, -t / 2), (h, -t / 2)); L((-h, t / 2), (h, t / 2))
        else:                                                        # 落地窗：只有外牆面的地板線
            L((-h, t / 2), (h, t / 2))
        reach = 0.0
        if kind == "fixed":
            band(FB); R(-h + FW, h - FW, -GL, GL)
        elif kind == "casement2":
            band(FB)
            ls, st, ang = (w - 2 * FW) / 2.0, 0.04, math.radians(30)
            for sg in (-1, 1):
                hx, hy = sg * (h - FW), FB                           # 鉸鏈：框料外角
                d = (-sg * math.cos(ang), math.sin(ang)); q = (sg * math.sin(ang), math.cos(ang))
                tip = (hx + d[0] * ls, hy + d[1] * ls)
                self.pl([P(hx, hy), P(*tip), P(tip[0] + q[0] * st, tip[1] + q[1] * st), P(hx + q[0] * st, hy + q[1] * st)],
                        layer, closed=True)
                od = (u[0] * d[0] + v[0] * d[1], u[1] * d[0] + v[1] * d[1])
                self._swing(P(hx, hy), ls, (-sg * u[0], -sg * u[1]), od, "A-GLAZ-SWNG")
            reach = max(0.0, FB + ls * math.sin(ang) + st * math.cos(ang) - t / 2)
        elif kind == "fw_fix":
            band(FB)
            inner = w - 2 * FW
            k = max(1, int(math.ceil(inner / 1.2 - 1e-9)))
            pw, x = (inner - (k - 1) * FW) / k, -h + FW
            for i in range(k):
                R(x, x + pw, -GL, GL); x += pw
                if i < k - 1:
                    L((x, -FB), (x, FB)); L((x + FW, -FB), (x + FW, FB)); x += FW
        else:
            band(0.05)
            for s0, s1, o0, o1 in ((-h + FW, 0.05, -0.04, -0.01), (-0.05, h - FW, 0.01, 0.04)):
                R(s0, s1, o0, o1)
                L((s0 + 0.04, o0), (s0 + 0.04, o1)); L((s1 - 0.04, o0), (s1 - 0.04, o1))
        return reach

    def _swing(self, c, r, closed, opened, layer):
        """開啟弧：圓心 c，從關閉方向到打開方向（向量），走較短的那一側"""
        a0 = math.degrees(math.atan2(closed[1], closed[0])); a1 = math.degrees(math.atan2(opened[1], opened[0]))
        d = (a1 - a0 + 540) % 360 - 180
        self.arc(c, r, *((a0, a0 + d) if d > 0 else (a0 + d, a0)), layer)

    def glass(self, a, b, t=0.03):
        """玻璃隔間（淋浴區）：雙細線，不塗黑"""
        (u, _) = _unit(a, b); n = (-u[1], u[0])
        for sg in (-1, 1):
            self.line(_add(a, n, sg * t / 2), _add(b, n, sg * t / 2), "A-GLAZ")

    def glass_door(self, hinge, w, open_deg, closed_deg):
        """玻璃門：鉸鏈點、門寬、打開與關上時門扇的方向（度）"""
        o, c = [(math.cos(math.radians(x)), math.sin(math.radians(x))) for x in (open_deg, closed_deg)]
        self.line(hinge, _add(hinge, o, w), "A-DOOR")
        self._swing(hinge, w, c, o, "A-DOOR")

    def hung_door(self, rect, to, room):
        """吊軌拉門：rect = 門扇關閉位置（細長矩形），to = 拉開方向，room = 箭頭畫在哪一側；方向用 N/S/E/W"""
        x0, y0, x1, y1 = rect
        self._rect(x0, y0, x1, y1, "A-DOOR")
        v, r = _DIRS[to], _DIRS[room]
        c = ((x0 + x1) / 2 + r[0] * 0.12, (y0 + y1) / 2 + r[1] * 0.12)
        L = 0.55 * max(abs(x1 - x0), abs(y1 - y0))
        a, b = _add(c, v, -L / 2), _add(c, v, L / 2)
        self.line(a, b, "A-DOOR")
        for sg in (1, -1):
            self.line(b, (b[0] - v[0] * .07 + v[1] * .04 * sg, b[1] - v[1] * .07 - v[0] * .04 * sg), "A-DOOR")

    def _rect(self, x0, y0, x1, y1, layer="A-FURN"):
        return self.pl([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layer, closed=True)

    def column(self, c, w, d=None, rot=0.0, r=None):
        """柱：方柱 w×d（局部旋轉 rot 度）或圓柱半徑 r；輪廓＋塗黑"""
        if r:
            g = Point(c).buffer(r, 48)
        else:
            d = d or w
            a = math.radians(rot); u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
            g = Polygon([_add(_add(c, u, k1 * w / 2), n, k2 * d / 2) for k1, k2 in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
        self.solid_geom(g, "A-POCHE")
        self.outline_geom(g, "S-COLS")
        return g

    # ---- 垂直動線
    def stair(self, start, direction, width, risers, tread, label="UP", side_rails=True, cut_after=None):
        """直跑梯：start = 第一級踢面中點，direction = 上樓方向（局部角度，度），risers = 級數，tread = 級深 m
        cut_after = 下層平面剖切線位置（第幾級後折斷，之後畫虛線）；None = 全部實線"""
        a = math.radians(direction); u = (math.cos(a), math.sin(a)); n = (-u[1], u[0])
        run = (risers - 1) * tread
        for k in range(risers):
            p = _add(start, u, k * tread)
            lay = "A-FLOR-STRS" if (cut_after is None or k <= cut_after) else "A-FLOR-STRS-OVHD"
            self.line(_add(p, n, -width / 2), _add(p, n, width / 2), lay)
        if side_rails:
            for sgn in (-1, 1):
                self.line(_add(start, n, sgn * width / 2), _add(_add(start, u, run), n, sgn * width / 2), "A-FLOR-STRS")
        end = _add(start, u, run + tread * 0.6) if cut_after is None else _add(start, u, (cut_after + 0.5) * tread)
        self.walk_line([start, end], head=0.2)
        self.text(_add(start, u, -0.45), label, 0.2, "A-ANNO-TEXT", bold=True)
        if cut_after is not None:                                    # 折斷線（斜向 Z 字）
            p = _add(start, u, (cut_after + 0.5) * tread)
            q0, q1 = _add(_add(p, n, -width / 2 - 0.1), u, -0.15), _add(_add(p, n, width / 2 + 0.1), u, 0.15)
            m = _add(p, u, 0.0)
            self.pl([q0, _add(m, n, -0.08), _add(_add(m, u, 0.12), n, 0.0), _add(m, n, 0.08), q1], "A-FLOR-STRS")
        return {"run": run, "risers": risers, "tread": tread}

    def flight(self, start, direction, risers, tread, width, solid_to=None, brk=True):
        """一跑樓梯（不含行走線）：start = 第一級踢面中點，direction = 上樓方向（度），risers = 踢面數（含接平台那一條）
        solid_to = 第幾條踢面（0 起算）以前畫實線、之後在剖切面以上畫虛線，中間加折斷線；None = 全部看得到
        折返梯、L 形梯：各跑用 flight()，平台自己畫框，最後用一條 walk_line() 走完全程。回傳水平長（m）"""
        a = math.radians(direction); u = (math.cos(a), math.sin(a)); n = (-u[1], u[0]); h = width / 2.0
        run = (risers - 1) * tread
        cut = run if solid_to is None else min(run, (solid_to + 0.5) * tread)
        for k in range(risers):
            p = _add(start, u, k * tread)
            self.line(_add(p, n, -h), _add(p, n, h), "A-FLOR-STRS" if solid_to is None or k <= solid_to else "A-FLOR-STRS-OVHD")
        for sg in (-1, 1):
            p = _add(start, n, sg * h)
            self.line(p, _add(p, u, cut), "A-FLOR-STRS")
            if cut < run:
                self.line(_add(p, u, cut), _add(p, u, run), "A-FLOR-STRS-OVHD")
        if brk and cut < run:                                        # 折斷線
            c = _add(start, u, cut)
            self.pl([_add(_add(c, n, x), u, y) for x, y in ((-h - .08, -.10), (-.06, -.03), (0, .08), (.06, -.08), (h + .08, .10))],
                    "A-FLOR-STRS")
        return run

    def walk_line(self, pts, head=0.2, dot=0.05, layer="S-STRS-ANNO"):
        """樓梯行走線：起點小圓點、終點開口箭頭（head<=0 不畫箭頭）"""
        self.pl(pts, layer)
        self.solid([(pts[0][0] + dot * math.cos(2 * math.pi * i / 24), pts[0][1] + dot * math.sin(2 * math.pi * i / 24))
                    for i in range(24)], layer)
        if head > 0:
            (ax, ay), (bx, by) = pts[-2], pts[-1]
            a = math.atan2(by - ay, bx - ax)
            for da in (150, -150):
                self.line((bx, by), (bx + head * math.cos(a + math.radians(da)), by + head * math.sin(a + math.radians(da))), layer)

    def elevator(self, inner, door_sides=("S",), cw_side="N", label="EV"):
        """電梯：inner = 井道淨空 (x0, y0, x1, y1)（局部軸向），車廂方框＋對角線（中間留字）、配重、門扇"""
        x0, y0, x1, y1 = inner
        L = "A-FLOR-EVTR"
        cw = {"N": (x0 + (x1 - x0) * .25, y1 - .16, x1 - (x1 - x0) * .25, y1 - .02),
              "S": (x0 + (x1 - x0) * .25, y0 + .02, x1 - (x1 - x0) * .25, y0 + .16),
              "E": (x1 - .16, y0 + (y1 - y0) * .25, x1 - .02, y1 - (y1 - y0) * .25),
              "W": (x0 + .02, y0 + (y1 - y0) * .25, x0 + .16, y1 - (y1 - y0) * .25)}[cw_side]
        self.pl([(cw[0], cw[1]), (cw[2], cw[1]), (cw[2], cw[3]), (cw[0], cw[3])], L, closed=True)
        self.line((cw[0], cw[1]), (cw[2], cw[3]), L)
        g = 0.08
        c = [x0 + g, y0 + g, x1 - g, y1 - g]
        if cw_side == "N": c[3] = cw[1] - 0.06
        if cw_side == "S": c[1] = cw[3] + 0.06
        if cw_side == "E": c[2] = cw[0] - 0.06
        if cw_side == "W": c[0] = cw[2] + 0.06
        self.pl([(c[0], c[1]), (c[2], c[1]), (c[2], c[3]), (c[0], c[3])], L, closed=True)
        cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
        for ax, ay in ((c[0], c[1]), (c[2], c[1]), (c[2], c[3]), (c[0], c[3])):
            D = math.dist((ax, ay), (cx, cy)); k = max(0.0, (D - 0.3) / D)
            self.line((ax, ay), (ax + (cx - ax) * k, ay + (cy - ay) * k), L)
        for side in door_sides:                                       # 兩片式門扇（關閉狀態），門洞寬 0.9
            if side in "NS":
                yy = y1 + 0.06 if side == "N" else y0 - 0.06
                for xa, xb in ((cx - 0.45, cx), (cx, cx + 0.45)):
                    self.pl([(xa, yy - .025), (xb, yy - .025), (xb, yy + .025), (xa, yy + .025)], L, closed=True)
            else:
                xx = x1 + 0.06 if side == "E" else x0 - 0.06
                for ya, yb in ((cy - 0.45, cy), (cy, cy + 0.45)):
                    self.pl([(xx - .025, ya), (xx + .025, ya), (xx + .025, yb), (xx - .025, yb)], L, closed=True)
        if label:
            self.text((cx, cy), label, 0.16, "A-ANNO-NOTE", bold=True)

    # ---- 標註符號
    def void_x(self, pts4):
        """挑空（畫在有開口的那一層）：開口四角對角線，細實線打叉 —— 2026-11-20 由虛線改為實線
        （TAC 一級建築士製圖講義：2 階「吹抜け」實線 X；虛線 X 留給下層的「上部吹抜け」）"""
        a, b, c, d = pts4
        self.line(a, c, "A-ANNO-OPEN"); self.line(b, d, "A-ANNO-OPEN")

    def void_above(self, pts4):
        """挑高（畫在開口下方那一層）：上層樓板開口的投影在剖切面以上 → 虛線框＋虛線打叉（圖層 A-OVHD）"""
        a, b, c, d = pts4
        self.pl([a, b, c, d], "A-OVHD", closed=True)                  # 框 = 上層樓板邊緣（實際的邊）
        self.line(a, c, "A-ANNO-VOID-ABV"); self.line(b, d, "A-ANNO-VOID-ABV")   # X = 符號：長虛線、淡灰（2026-11-20）

    def level(self, p, s, h=0.16, side="right", size=0.22):
        """高程：倒三角（尖端在 p）＋文字，例：FL +3.50"""
        t = size
        self.pl([p, (p[0] - t * .6, p[1] + t), (p[0] + t * .6, p[1] + t)], "A-ANNO-LEVL", closed=True)
        self.solid([p, (p[0], p[1] + t), (p[0] + t * .6, p[1] + t)], "A-ANNO-LEVL")
        dx = t * 0.8 if side == "right" else -t * 0.8
        self.text((p[0] + dx, p[1] + t * .5), s, h, "A-ANNO-LEVL", align="MIDDLE_LEFT" if side == "right" else "MIDDLE_RIGHT")

    def section_mark(self, p_start, p_end, letter="A", look=None, r=0.45, stub=1.4, h=0.36, mask=True):
        """剖線：兩端粗短線＋圓圈字母＋指向看去方向的三角；中間細鏈線。
        look = 看去的方向向量（預設 = 剖線方向轉 -90°，也就是 start→end 的右手邊）"""
        (u, L) = _unit(p_start, p_end)
        look = look or (u[1], -u[0])
        lk, _ = _unit((0, 0), look)
        for p, inward, lab in ((p_start, u, letter), (p_end, (-u[0], -u[1]), letter + "'")):
            self.line(p, _add(p, inward, stub), "A-SECT")
            c = _add(p, lk, r + 0.35)
            if mask:
                self.solid([_add(c, (math.cos(t), math.sin(t)), r) for t in [i * math.pi / 24 for i in range(48)]], "A-SECT-MASK")
            self.circle(c, r, "A-SECT")
            self.text(c, lab, h if lab == letter else h * 0.82, "A-SECT", bold=True)
            tip = _add(c, lk, r + 0.45); base = _add(c, lk, r * 0.55); nn = (-lk[1], lk[0])
            self.solid([tip, _add(base, nn, r * 0.8), _add(base, nn, -r * 0.8)], "A-SECT")
            self.line(p, _add(c, lk, -r), "A-SECT")
        self.line(_add(p_start, u, stub), _add(p_end, u, -stub), "A-SECT-LINE")

    def dim_chain(self, origin, axis_deg, stations, offset, ext_from=None, h=0.15, total=True, gap=0.6, tick=0.18):
        """連續尺寸：origin = 基準點，axis_deg = 量測方向，stations = 沿方向的位置（m），
        offset = 尺寸線離基準線的距離（正 = 方向左手邊），ext_from = 延伸線起點距離（預設 offset 往內 0.6）"""
        a = math.radians(axis_deg); u = (math.cos(a), math.sin(a)); n = (-u[1], u[0])
        P = lambda s, o: _add(_add(origin, u, s), n, o)
        sgn = 1 if offset >= 0 else -1
        ext_from = offset - sgn * 0.6 if ext_from is None else ext_from
        rows = [(offset, stations)] + ([(offset + sgn * gap, [stations[0], stations[-1]])] if total and len(stations) > 2 else [])
        top = rows[-1][0]
        for s in stations:
            end = top if s in (stations[0], stations[-1]) else offset
            self.line(P(s, ext_from), P(s, end + sgn * 0.15), "A-ANNO-DIMS")
        for o, ss in rows:
            self.line(P(ss[0], o), P(ss[-1], o), "A-ANNO-DIMS")
            for s in ss:
                c = P(s, o); dd = (u[0] + n[0], u[1] + n[1])
                self.line(_add(c, dd, -tick / 2 / math.sqrt(2) * 1.41), _add(c, dd, tick / 2 / math.sqrt(2) * 1.41), "A-ANNO-DIMS", lineweight=35)
            for s0, s1 in zip(ss, ss[1:]):
                self.text(P((s0 + s1) / 2, o + sgn * 0.1), "%d" % round((s1 - s0) * 1000), h, "A-ANNO-DIMS",
                          rot=axis_deg, align="BOTTOM_CENTER" if sgn > 0 else "TOP_CENTER")

    def entry(self, tip, ang_deg, length=0.4, half_w=0.16, label=None, label_offset=0.35, h=0.2):
        """入口：實心三角形，尖端在 tip、指向 ang_deg"""
        a = math.radians(ang_deg); u = (math.cos(a), math.sin(a)); n = (-u[1], u[0])
        base = _add(tip, u, -length)
        self.solid([tip, _add(base, n, half_w), _add(base, n, -half_w)], "A-ANNO-SYMB")
        if label:
            self.text(_add(base, u, -label_offset), label, h, "A-ANNO-TEXT", bold=True)

    def tree(self, c, r, trunk=0.2, overhead=False, scallops=26, amp=0.35):
        """樹：雲形樹冠＋樹幹圓。overhead=True → 從上層看到（虛線圖層）"""
        pts = []
        for i in range(scallops * 8):
            t = 2 * math.pi * i / (scallops * 8)
            k = abs(math.sin(scallops * t / 2))
            rr = r - amp + amp * k
            pts.append((c[0] + rr * math.cos(t), c[1] + rr * math.sin(t)))
        self.pl(pts, "L-PLNT-CNPY-OVHD" if overhead else "L-PLNT-CNPY", closed=True)
        if trunk and not overhead:
            self.circle(c, trunk, "L-PLNT-CNPY")

    # ---- 階段 3：家具、衛浴
    def insert(self, block, p, rot=0.0, layer="A-FURN"):
        return self.msp.add_blockref(block, self.W(p), dxfattribs={"layer": layer, "rotation": self.f.ang_to_world(rot)})

    def lib(self, name, p, rot=0.0, layer="A-FURN", size=None):
        """插入圖塊庫（assets/blocks/library.dxf）的圖塊。name 見 blocklib_catalog()（例 WC、BASIN、SINK、COOKTOP、BED、COUCH2、
        CHAIR_DINING、CHAIR_OFFICE、STOOL、BATHTUB、PLANT…）。
        p = 插入點（局部 m）：anchor "wall" 的圖塊是靠牆邊中點、牆在圖塊的 +y；"center" 是中心、椅背在 +y。
        rot = 把圖塊 +y 轉到哪裡（度，0 = 局部 +y；牆在西邊用 90、南邊 180、東邊 -90）。
        size = (寬, 深)（m）把圖塊拉伸到指定外框（床 1.2×1.9、沙發、浴缸）；None = 原尺寸。"""
        c = blocklib_catalog()[name]
        bname = _lib_block(self.doc, name)
        k = self.u / 1000.0                                        # 圖庫單位 mm → 圖面單位
        sx = sy = 1.0
        if size:
            sx, sy = size[0] * 1000.0 / c["w_mm"], size[1] * 1000.0 / c["d_mm"]
        return self.msp.add_blockref(bname, self.W(p), dxfattribs={
            "layer": layer, "rotation": self.f.ang_to_world(rot), "xscale": k * sx, "yscale": k * sy})

    def table(self, c, w, d, rot=0.0, chairs=(("N", 2), ("S", 2)), chair="CHAIR"):
        """桌子 w×d（中心 c）＋椅子：chairs = [(邊 N/S/E/W, 張數), ...]（邊以桌子自身方向計）
        chair = 圖塊庫的椅子（"CHAIR_DINING"、"CHAIR_OFFICE"、"STOOL"…）；預設 "CHAIR" 是簡化方塊"""
        put = self.insert if chair == "CHAIR" else self.lib
        off = 0.28 if chair == "CHAIR" else 0.24
        a = math.radians(rot); u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        P = lambda x, y: _add(_add(c, u, x), n, y)
        self.pl([P(-w / 2, -d / 2), P(w / 2, -d / 2), P(w / 2, d / 2), P(-w / 2, d / 2)], "A-FURN", closed=True)
        for side, k in chairs:
            for i in range(k):
                t = (i + 0.5) / k
                if side in "NS":
                    x = -w / 2 + w * t; y = (d / 2 + off) * (1 if side == "N" else -1)
                    put(chair, P(x, y), rot + (0 if side == "N" else 180))
                else:
                    y = -d / 2 + d * t; x = (w / 2 + off) * (1 if side == "E" else -1)
                    put(chair, P(x, y), rot + (-90 if side == "E" else 90))

    # ---- 階段 3：跟著房間尺寸走的櫃體、廚具（rect = (x0, y0, x1, y1)，局部 m；長邊就是櫃子的長向）
    def _cabinet(self, rect, cell):
        """雙線外框＋雙線分隔（板厚 2 cm）。回傳各格內框 [(c0, c1)...]、橫向內緣 d0, d1、(沿長向, 橫向) → 點"""
        x0, y0, x1, y1 = rect; t = 0.02
        self._rect(x0, y0, x1, y1); self._rect(x0 + t, y0 + t, x1 - t, y1 - t)
        hz = (x1 - x0) >= (y1 - y0)
        a0, a1, d0, d1 = (x0, x1, y0 + t, y1 - t) if hz else (y0, y1, x0 + t, x1 - t)
        P = (lambda al, ac: (al, ac)) if hz else (lambda al, ac: (ac, al))
        n = max(1, int(math.ceil((a1 - a0) / cell - 1e-9)))
        cells, prev = [], a0 + t
        for i in range(1, n):
            m = a0 + (a1 - a0) * i / n
            for e in (m - t / 2, m + t / 2):
                self.line(P(e, d0), P(e, d1), "A-FURN")
            cells.append((prev, m - t / 2)); prev = m + t / 2
        return cells + [(prev, a1 - t)], d0, d1, P

    def _hangers(self, a0, a1, c, hl, P, k=0):
        """一段吊衣桿＋衣架線：間距約 9 cm，方向略有變化（相鄰差 ≤ 8°，否則會交叉成鋸齒）"""
        deg = (0, 3, -2, 6, 10, 4, -1, -5, -2, 2, 0, -4, -8, -3, 1, 5)
        self.line(P(a0 + .03, c), P(a1 - .03, c), "A-FURN")
        n = max(2, int(round((a1 - a0 - .12) / .09)) + 1)
        for i in range(n):
            al = a0 + .06 + i * (a1 - a0 - .12) / (n - 1)
            sk = hl * math.tan(math.radians(deg[(k + i) % len(deg)]))
            self.line(P(al - sk, c - hl), P(al + sk, c + hl), "A-FURN")
        return k + n

    def wardrobe(self, rect, cell=1.0):
        """衣櫃：雙線外框、每格 ≤ cell；每格一段吊衣桿＋衣架線"""
        cells, d0, d1, P = self._cabinet(rect, cell)
        k = 0
        for c0, c1 in cells:
            k = self._hangers(c0, c1, (d0 + d1) / 2, min(.44, d1 - d0 - .10) / 2, P, k)

    def tall_cabinet(self, rect, cell=0.6):
        """高櫃（高於剖切面：鞋櫃、收納櫃、書櫃）：雙線外框，每格各打一個 X"""
        cells, d0, d1, P = self._cabinet(rect, cell)
        for c0, c1 in cells:
            self.line(P(c0, d0), P(c1, d1), "A-FURN"); self.line(P(c0, d1), P(c1, d0), "A-FURN")

    def open_closet(self, rect, back):
        """更衣室的開放吊衣區（沒有櫃門）：back = 靠牆側 N/S/E/W；層板外緣畫虛線，面向走道"""
        x0, y0, x1, y1 = rect
        a, b = {"N": ((x0, y0), (x1, y0)), "S": ((x0, y1), (x1, y1)), "E": ((x0, y0), (x0, y1)), "W": ((x1, y0), (x1, y1))}[back]
        self.line(a, b, "A-OVHD")
        hz = back in "NS"
        a0, a1, d0, d1 = (x0, x1, y0, y1) if hz else (y0, y1, x0, x1)
        self._hangers(a0, a1, (d0 + d1) / 2, min(.44, d1 - d0 - .08) / 2, (lambda al, ac: (al, ac)) if hz else (lambda al, ac: (ac, al)))

    def counter(self, rect, back, sink=None, stove=None, work=0.6):
        """流理台／中島：back = 靠牆側（中島 = 座位側）N/S/E/W；sink、stove = 沿檯面長向的中心座標。
        水槽（SINK，龍頭在靠牆側）、爐台（IH2）放在工作側往內 work 的中央；中島較深時多出來的是座位側"""
        x0, y0, x1, y1 = rect
        self._rect(x0, y0, x1, y1)
        b = _DIRS[back]
        c = {"N": y0 + work / 2, "S": y1 - work / 2, "E": x0 + work / 2, "W": x1 - work / 2}[back]
        for name, at, d in (("SINK", sink, .383), ("IH2", stove, .40)):
            if at is not None:
                p = (at, c + b[1] * d / 2) if back in "NS" else (c + b[0] * d / 2, at)
                self.lib(name, p, _TO_WALL[back], "A-FURN")

    def shower_tray(self, rect):
        """淋浴底盤：外框＋X＋排水孔。跟玻璃隔間留約 7 cm，否則 1/50 印出來線會黏成一道牆"""
        x0, y0, x1, y1 = rect
        self._rect(x0, y0, x1, y1, "A-PFIX")
        self.line((x0, y0), (x1, y1), "A-PFIX"); self.line((x0, y1), (x1, y0), "A-PFIX")
        self.circle(((x0 + x1) / 2, (y0 + y1) / 2), .04, "A-PFIX")

    # ---- 基地資料
    def import_site(self, src, layer_map):
        """從基地 CAD 複製周邊資料（世界座標不變，直接疊合）。
        layer_map = {原圖層名: 本圖圖層}，例 {"地界線": "A-SITE", "道路": "X-ROAD-EDGE", "建物": "X-BLDG"}
        顏色、線型、線寬改由本圖圖層決定；圖塊、標註、填充不複製（回傳略過的數量，必要時請使用者先在 AutoCAD 炸開）。"""
        doc = ezdxf.readfile(src) if isinstance(src, str) else src
        n, skipped = 0, 0
        for e in doc.modelspace():
            L = layer_map.get(e.dxf.layer)
            if not L:
                continue
            if e.dxftype() in ("INSERT", "DIMENSION", "HATCH", "IMAGE", "ACAD_TABLE"):
                skipped += 1; continue
            try:
                c = e.copy()
                c.dxf.layer = L
                for attr in ("color", "linetype", "lineweight", "true_color"):
                    if c.dxf.hasattr(attr):
                        c.dxf.discard(attr)
                if c.dxftype() in ("TEXT", "MTEXT"):
                    c.dxf.style = "CJK" if _cjk(c.dxf.text if c.dxftype() == "TEXT" else c.text) else "EN"
                self.msp.add_foreign_entity(c, copy=False)
                n += 1
            except Exception:
                skipped += 1
        return n, skipped

    # ---- 匯出
    def export_rooms(self, path):
        import json
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.rooms, f, ensure_ascii=False, indent=1)

    def export_pending(self, path, title=""):
        lines = ["# 待確認與建議方案 %s" % title, ""]
        if self.pending:
            lines += ["## 待確認（圖上紅色 ?n）", ""] + ["- ?%d（%s）%s" % (p["id"], p["floor"], p["question"]) for p in self.pending] + [""]
        if self.proposals:
            lines += ["## 建議方案（圖上洋紅色 Pn，等你確認）", ""] + ["- P%d（%s）%s" % (p["id"], p["floor"], p["note"]) for p in self.proposals]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


class _PlacedFrame:
    def __init__(self, owner):
        self.o, self.unit, self.north = owner, owner.parent.f.unit, owner.parent.f.north

    def to_world(self, p):
        return self.o.parent.f.to_world(self.o.T(p))

    def ang_to_world(self, deg):
        a = math.radians(deg); v = self.o.V((math.cos(a), math.sin(a)))
        return self.o.parent.f.ang_to_world(math.degrees(math.atan2(v[1], v[0])))


class Placed(Drawer):
    """Drawer.place() 的回傳值：同一個單元函式畫進不同位置、方向。牆、門窗、家具跟著轉；名稱、高程、文字保持可讀"""
    def __init__(self, parent, at, rot, pivot, mirror):
        self.parent, self.at, self.pivot, self.mirror = parent, at, pivot, mirror
        self.rot, self.r = rot, math.radians(rot)
        self.doc, self.msp, self.u, self.k = parent.doc, parent.msp, parent.u, parent.k
        self.scale, self.floor = parent.scale, parent.floor
        self.rooms, self.pending, self.proposals = parent.rooms, parent.pending, parent.proposals
        self.wall_segs = []                                          # 牆段編號各單元自己從 0 起算
        self.f = _PlacedFrame(self)

    def V(self, v):
        """方向向量 → 上一層（先左右鏡射、再旋轉）"""
        x, y = (-v[0] if self.mirror else v[0]), v[1]
        c, s = math.cos(self.r), math.sin(self.r)
        return (x * c - y * s, x * s + y * c)

    def T(self, p):
        return _add(self.at, self.V((p[0] - self.pivot[0], p[1] - self.pivot[1])))

    def arc(self, c, r, a0, a1, layer, **kw):
        return super().arc(c, r, *((a1, a0) if self.mirror else (a0, a1)), layer, **kw)

    def text(self, p, s, h, layer="A-ANNO-TEXT", rot=0.0, align="MIDDLE_CENTER", bold=False):
        if rot == 0 and align.startswith("MIDDLE"):                  # 一般標註：永遠水平
            return self.parent.text(self.T(p), s, h, layer, 0.0, align, bold)
        a = math.radians(rot)
        ex, ey = self.V((math.cos(a), math.sin(a))), self.V((-math.sin(a), math.cos(a)))
        ang = math.degrees(math.atan2(ex[1], ex[0]))
        ang = (ang + 90 - 1e-6) % 180 - 90 + 1e-6                    # 轉到 (-90, 90]，不會上下顛倒
        c, sn = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        vert, horz = align.split("_")
        if vert in ("BOTTOM", "TOP") and ey[0] * -sn + ey[1] * c < 0:
            vert = "TOP" if vert == "BOTTOM" else "BOTTOM"
        if horz in ("LEFT", "RIGHT") and ex[0] * c + ex[1] * sn < 0:
            horz = "RIGHT" if horz == "LEFT" else "LEFT"
        return self.parent.text(self.T(p), s, h, layer, ang, vert + "_" + horz, bold)

    def name(self, p, title, sub=None, h=0.30, rot=0.0, sub_h=None, gap=0.08):
        return self.parent.name(self.T(p), title, sub, h, 0.0, sub_h, gap)

    def level(self, p, s, h=0.16, side="right", size=0.22):
        return self.parent.level(self.T(p), s, h, side, size)

    def space(self, name, pts, *a, **kw):
        poly = super().space(name, pts, *a, **kw)
        self.rooms[-1]["pts"] = [list(map(float, self.T(q))) for q in self.rooms[-1]["pts"]]
        return poly

    def pend(self, geom, question, at=None, closed=False):
        n = super().pend(geom, question, at, closed)
        self.pending[-1]["at"] = list(map(float, self.T(self.pending[-1]["at"])))
        return n

    def propose(self, geom, note, closed=True, at=None):
        n = super().propose(geom, note, closed, at)
        self.proposals[-1]["at"] = list(map(float, self.T(self.proposals[-1]["at"])))
        return n

    def _mirrored(self, e, rot):
        if self.mirror:                                              # 圖塊左右翻：+y 的方向照轉，x 取負
            e.dxf.rotation = self.f.ang_to_world(rot + 90) - 90
            e.dxf.xscale = -e.dxf.xscale
        return e

    def insert(self, block, p, rot=0.0, layer="A-FURN"):
        return self._mirrored(super().insert(block, p, rot, layer), rot)

    def lib(self, name, p, rot=0.0, layer="A-FURN", size=None):
        return self._mirrored(super().lib(name, p, rot, layer, size), rot)
