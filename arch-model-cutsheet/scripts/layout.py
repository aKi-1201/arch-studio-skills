# -*- coding: utf-8 -*-
"""排版與輸出：把 cutkit.Model 的零件排到紙張／雷切台面，輸出 PDF＋DXF（1:1 mm）。

  render(model, out_dir, name, mode="print")            A4 紙樣（貼在板上手切）：PDF＋DXF，前面附組裝索引／零件表／說明
  render(model, out_dir, name, mode="print", mirror=True) 鏡射版：紙貼在內側面／底面（殘膠不外露）
  render(model, out_dir, name, mode="laser", bed=(600, 400), kerf=0.15)
                                                         雷切：每種材料一個 DXF（每塊台面一個框），CUT／SCORE／MARK／LABEL 分圖層，
                                                         外框依 kerf/2 外擴、洞內縮；另出 1:1 預覽 PDF

規則（P1 經驗）：
  - 牆片、玻璃不旋轉角度（只可能整片轉 90°），樓板只轉到「某條邊水平」的角度；北向／向上箭頭跟著轉。
  - 排版試好幾種順序取張數最少。片名放不下就只寫編號。
  - 不覆蓋：目標檔已存在時另存 _v2、_v3…（overwrite=True 才覆蓋）；檔案被開著鎖住時另存「(更新)」並回報。
"""
import copy, math, os
import fitz, ezdxf
from shapely.geometry import Polygon, Point, LineString, box
from shapely import affinity
from shapely.ops import polylabel

PAGES = {"A4L": (297.0, 210.0), "A4P": (210.0, 297.0), "A3L": (420.0, 297.0), "A3P": (297.0, 420.0)}
MARG, HEAD, BOT, GAP = 10.0, 15.0, 13.0, 3.0
MM = 72 / 25.4
_FONTS = None


def fonts():
    """(regular, bold) 中文字型路徑"""
    global _FONTS
    if _FONTS:
        return _FONTS
    cands = [(r"C:\Windows\Fonts\msjh.ttc", r"C:\Windows\Fonts\msjhbd.ttc"),
             (r"C:\Windows\Fonts\NotoSansTC-VF.ttf", r"C:\Windows\Fonts\NotoSansTC-VF.ttf"),
             ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/PingFang.ttc")]
    for r, b in cands:
        if os.path.exists(r):
            _FONTS = (r, b if os.path.exists(b) else r); return _FONTS
    raise RuntimeError("找不到中文字型（msjh／Noto Sans TC）")


_FCACHE = {}
def tlen(s, size, bold=False):
    f = fonts()[1 if bold else 0]
    if f not in _FCACHE: _FCACHE[f] = fitz.Font(fontfile=f)
    return _FCACHE[f].text_length(s, fontsize=size * MM) / MM


class Page:
    """PDF 頁（mm、原點左下）"""
    def __init__(self, doc, W, H):
        self.W, self.H = W, H
        self.pg = doc.new_page(width=W * MM, height=H * MM)
        r, b = fonts()
        self.pg.insert_font(fontname="tc", fontfile=r); self.pg.insert_font(fontname="tcb", fontfile=b)

    def P(self, x, y): return fitz.Point(x * MM, (self.H - y) * MM)

    def poly(self, pts, color=(0, 0, 0), width=0.35, dashes=None, fill=None, closed=True):
        q = [self.P(x, y) for x, y in pts]
        sh = self.pg.new_shape(); sh.draw_polyline(q + ([q[0]] if closed else []))
        sh.finish(color=color, width=width, dashes=dashes, fill=fill, closePath=closed); sh.commit()

    def text(self, x, y, s, size, bold=False, color=(0, 0, 0), align="l", rotate=0):
        w = tlen(s, size, bold); dx = {"l": 0, "c": -w / 2, "r": -w}[align]
        if rotate == 90:
            self.pg.insert_text(self.P(x, y + dx), s, fontname="tcb" if bold else "tc", fontsize=size * MM, color=color, rotate=90)
        else:
            self.pg.insert_text(self.P(x + dx, y), s, fontname="tcb" if bold else "tc", fontsize=size * MM, color=color)
        return w

    def circle(self, x, y, r, color=(0, 0, 0), fill=None):
        self.pg.draw_circle(self.P(x, y), r * MM, color=color, fill=fill, width=0.3)

    def image(self, x0, y0, x1, y1, path):
        self.pg.insert_image(fitz.Rect(x0 * MM, (self.H - y1) * MM, x1 * MM, (self.H - y0) * MM), filename=path, keep_proportion=True)

    def arrow(self, x, y, ang_deg, L=4.0, label=None, width=0.3):
        a = math.radians(ang_deg)
        tip = (x + L * 0.55 * math.cos(a), y + L * 0.55 * math.sin(a)); tail = (x - L * 0.45 * math.cos(a), y - L * 0.45 * math.sin(a))
        self.poly([tail, tip], width=width, closed=False)
        h = L * 0.25
        self.poly([(tip[0] - h * math.cos(a - 0.5), tip[1] - h * math.sin(a - 0.5)), tip,
                   (tip[0] - h * math.cos(a + 0.5), tip[1] - h * math.sin(a + 0.5))], width=width, closed=False)
        if label:
            self.text(tip[0] + 1.0 * math.cos(a), tip[1] + 1.0 * math.sin(a) - 0.6, label, 1.8, True, align="c")


# ---------------------------------------------------------------- 零件 → 排版單元（mm）
class Item:
    pass


def _edge_angle(g):
    """只試「讓某條邊水平」的角度，取外框面積最小；跟 0° 差不到 3% 就不轉"""
    cs = list(g.exterior.coords); cands = {0.0}
    for i in range(len(cs) - 1):
        a = -math.degrees(math.atan2(cs[i + 1][1] - cs[i][1], cs[i + 1][0] - cs[i][0]))
        cands.add(round((a + 45) % 90 - 45, 2))
    area = lambda a: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(affinity.rotate(g, a, origin="centroid").bounds)
    best = min(cands, key=area)
    return 0.0 if area(0.0) <= area(best) * 1.03 else best


def make_items(model, mirror=False):
    k = 1000.0 / model.scale
    S = lambda pts: [(u * k, v * k) for u, v in pts]
    items = []
    for p in model.P:
        for i in range(p.qty):
            it = Item(); it.p = p; it.k = i; it.rod = None
            g = Polygon(S(p.outline), [S(h) for h in p.holes])
            sc = [LineString(S([a, b])) for a, b in p.scores]
            mk = [LineString(S(m)) for m in p.marks if len(m) > 1]
            st = [Polygon(S(s)) for s in p.strips]
            if mirror and p.face not in ("內側面（刻痕面）",):
                fl = lambda s: affinity.scale(s, -1, 1, origin=(0, 0))
                g = fl(g); sc = [fl(s) for s in sc]; mk = [fl(s) for s in mk]; st = [fl(s) for s in st]
            ang = _edge_angle(g) if p.kind in ("slab", "special") else 0.0
            org = g.centroid
            rot = lambda s: affinity.rotate(s, ang, origin=org)
            g = rot(g); sc = [rot(s) for s in sc]; mk = [rot(s) for s in mk]; st = [rot(s) for s in st]
            x0, y0, x1, y1 = g.bounds
            tr = lambda s: affinity.translate(s, -x0, -y0)
            it.g, it.sc, it.mk, it.st = tr(g), [tr(s) for s in sc], [tr(s) for s in mk], [tr(s) for s in st]
            it.w, it.h, it.ang, it.rotok = x1 - x0, y1 - y0, ang, True
            items.append(it)
    return items


def rod_items(model):
    out = []
    for r in model.rods:
        it = Item(); it.p = None; it.rod = r; it.k = 0; it.ang = 0; it.rotok = False
        L = r.length * 1000.0 / model.scale
        it.w, it.h = L + 60, 4.0
        it.g = box(0, 0, it.w, it.h); it.sc = it.mk = it.st = []
        out.append(it)
    return out


def strip_items(model, stock_mm=250.0, spare=1.2):
    """窗框細條料：總長 ×1.2 ÷ 每條長 → 條數；回傳 (items, 條數, 總長 mm)"""
    k = 1000.0 / model.scale
    tot = 0.0
    for p in model.P:
        for s in p.strips:
            b = Polygon(s).bounds
            tot += max(b[2] - b[0], b[3] - b[1]) * k * p.qty
    if tot <= 0:
        return [], 0, 0.0
    n = math.ceil(tot * spare / stock_mm)
    w = model.strip_w * k
    out = []
    for i in range(n):
        it = Item(); it.p = None; it.rod = None; it.strip = (w, stock_mm, n); it.k = i; it.ang = 0; it.rotok = False
        it.w, it.h = stock_mm, w
        it.g = box(0, 0, it.w, it.h); it.sc = it.mk = it.st = []
        out.append(it)
    return out, n, tot


# ---------------------------------------------------------------- MaxRects
class Bin:
    def __init__(s, W, H):
        s.free = [(0.0, 0.0, W, H)]

    def find(s, w, h, rot=True):
        best = None
        for (fx, fy, fw, fh) in s.free:
            for rw, rh, r in ((w, h, False), (h, w, True))[:2 if rot else 1]:
                if rw <= fw + 1e-9 and rh <= fh + 1e-9:
                    sc = min(fw - rw, fh - rh)
                    if best is None or sc < best[0] or (sc == best[0] and fy < best[2]):
                        best = (sc, fx, fy, rw, rh, r)
        return best

    def place(s, x, y, w, h):
        nf = []
        for (fx, fy, fw, fh) in s.free:
            if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
                nf.append((fx, fy, fw, fh)); continue
            if x > fx: nf.append((fx, fy, x - fx, fh))
            if x + w < fx + fw: nf.append((x + w, fy, fx + fw - x - w, fh))
            if y > fy: nf.append((fx, fy, fw, y - fy))
            if y + h < fy + fh: nf.append((fx, y + h, fw, fy + fh - y - h))
        s.free = [a for a in nf if not any(a != b and a[0] >= b[0] - 1e-9 and a[1] >= b[1] - 1e-9 and a[0] + a[2] <= b[0] + b[2] + 1e-9
                                           and a[1] + a[3] <= b[1] + b[3] + 1e-9 for b in nf)]


def _pack_once(order, W, H, gap):
    bins = []; res = {}
    for it in order:
        w, h = it.w + gap, it.h + gap
        done = False
        for bi, b in enumerate(bins):
            f = b.find(w, h, it.rotok)
            if f:
                _, x, y, rw, rh, r = f; b.place(x, y, rw, rh); res[id(it)] = (bi, x, y, r); done = True; break
        if not done:
            b = Bin(W + gap, H + gap); f = b.find(w, h, it.rotok)
            if not f:
                raise ValueError("零件 %.0f×%.0f mm 放不進 %.0f×%.0f mm" % (it.w, it.h, W, H))
            bins.append(b); _, x, y, rw, rh, r = f; b.place(x, y, rw, rh); res[id(it)] = (len(bins) - 1, x, y, r)
    return len(bins), res


def pack(items, W, H, gap=GAP):
    keys = [lambda it: (-(max(it.w, it.h)), -(it.w * it.h)), lambda it: -(it.w * it.h), lambda it: (-it.h, -it.w),
            lambda it: (-it.w, -it.h), lambda it: -(it.w + it.h), lambda it: (-min(it.w, it.h), -max(it.w, it.h))]
    best = None
    for kf in keys:
        n, res = _pack_once(sorted(items, key=kf), W, H, gap)
        if best is None or n < best[0]:
            best = (n, res)
    n, res = best
    for it in items:
        it.bin, it.x, it.y, it.rot = res[id(it)]
    return n


def place_items(items, ox, oy):
    for it in items:
        def T(s, it=it):
            if it.rot:
                s = affinity.rotate(s, 90, origin=(0, 0)); s = affinity.translate(s, it.h, 0)
            return affinity.translate(s, ox + it.x, oy + it.y)
        it.G = T(it.g); it.SC = [T(s) for s in it.sc]; it.MK = [T(s) for s in it.mk]; it.ST = [T(s) for s in it.st]
        it.dir_rot = 90 if it.rot else 0


# ---------------------------------------------------------------- 繪製
BLUE, GREY, GREEN = (0, 0.35, 0.9), (0.55, 0.55, 0.55), (0.1, 0.55, 0.2)


def face_text(p, mirror):
    if not mirror or not p.face or p.face.startswith("內側面（刻痕"):
        return p.face
    if p.kind in ("wall", "glass"):
        return "內側面（鏡射）"
    return "底視（鏡射）"


def label(pg, it, mirror, dx_txt):
    p = it.p; G = it.G
    try:
        c = polylabel(G, tolerance=0.3)
    except Exception:
        c = G.representative_point()
    d = G.exterior.distance(c)
    for h in G.interiors: d = min(d, h.distance(c))
    sid = p.pid + ("  %d/%d" % (it.k + 1, p.qty) if p.qty > 1 else "")
    x0, y0, x1, y1 = G.bounds
    s1 = min(3.4, d * 0.75); w1 = tlen(sid, s1, True)
    if d >= 4.2 and w1 <= (x1 - x0) - 1.5:
        s2 = min(2.0, s1 * 0.62)
        lines = [p.zh] + ([face_text(p, mirror)] if d >= 7.0 and face_text(p, mirror) else [])
        lines = [l for l in lines if tlen(l, s2) <= (x1 - x0) - 1]
        pg.text(c.x, c.y + 0.4, sid, s1, True, align="c")
        for i, s in enumerate(lines):
            pg.text(c.x, c.y - s2 * 1.5 * (i + 1) + 0.2, s, s2, color=(0.25, 0.25, 0.25), align="c")
        dx_txt.append((c.x, c.y + 0.4, sid, s1, 0, "c"))
        if p.up == "north":
            a = 90 + it.ang + it.dir_rot
            ax_, ay_ = c.x, c.y + s1 + 2.6
            if G.contains(Point(ax_, ay_ + 2)): pg.arrow(ax_, ay_, a, 4.6, "北")
        elif p.up == "z":
            ax_, ay_ = c.x + w1 / 2 + 2.5, c.y + 1.0
            if G.contains(Point(ax_, ay_)): pg.arrow(ax_, ay_, 90 + it.dir_rot, 3.0, None, 0.25)
    else:
        horiz = (x1 - x0) >= (y1 - y0)
        s = max(1.3, min(2.2, d * 1.5))
        if horiz:
            t = sid + "  " + p.zh
            if tlen(t, s, True) > (x1 - x0) - 1: t = sid
            pg.text(c.x, c.y - s * 0.35, t, s, True, align="c"); dx_txt.append((c.x, c.y - s * 0.35, t, s, 0, "c"))
        else:
            pg.text(c.x + s * 0.35, c.y, sid, s, True, align="c", rotate=90); dx_txt.append((c.x + s * 0.35, c.y, sid, s, 90, "c"))


def header(pg, model, title, k, n):
    pg.text(MARG, pg.H - MARG - 4.2, "%s  1:%g 模型" % (model.name, model.scale), 4.0, True)
    pg.text(MARG, pg.H - MARG - 9.5, title, 3.0)
    pg.text(pg.W - MARG, pg.H - MARG - 4.2, "%d / %d" % (k, n), 4.0, True, align="r")
    x0, y0 = pg.W - MARG - 120, pg.H - MARG - 10.5
    pg.poly([(x0, y0), (x0 + 50, y0)], width=0.5, closed=False)
    for i in range(6):
        pg.poly([(x0 + 10 * i, y0), (x0 + 10 * i, y0 + (2.2 if i % 5 == 0 else 1.2))], width=0.4, closed=False)
    pg.poly([(x0 + 54, y0), (x0 + 64, y0), (x0 + 64, y0 + 10), (x0 + 54, y0 + 10)], width=0.4)
    pg.text(x0, y0 - 3.4, "列印選「實際大小／100%」：此線應為 50 mm、方格 10 mm", 2.2)
    pg.poly([(MARG, pg.H - MARG - HEAD + 2.5), (pg.W - MARG, pg.H - MARG - HEAD + 2.5)], width=0.2, color=(0.6, 0.6, 0.6), closed=False)


def legend(pg, color, mode):
    x, y = MARG, 8.5
    ent = [("切割線", dict(color=color)), ("刻痕／彎折（劃半深，不切斷）", dict(color=BLUE, dashes="[1.5 1] 0", width=0.3)),
           ("定位線（不切）", dict(color=GREY, dashes="[1 1] 0", width=0.25)), ("窗框細條位置", "strip"),
           ("量尺（不是板材）", dict(color=GREEN, width=0.6))]
    for t, st in ent:
        if st == "strip":
            pg.poly([(x, y - 0.75), (x + 8, y - 0.75), (x + 8, y + 0.75), (x, y + 0.75)], width=0.1, color=GREY, fill=(0.78, 0.78, 0.78))
        else:
            pg.poly([(x, y), (x + 8, y)], closed=False, **st)
        x += 9.5; x += pg.text(x, y - 0.8, t, 2.2) + 5


def draw_items(pg, items, bi, model, mirror, msp=None, ox=0.0, kerf=0.0, laser=False):
    dx_txt = []; strip_lab = None
    for it in [i for i in items if i.bin == bi]:
        if it.rod is not None:
            r = it.rod; L = r.length * 1000.0 / model.scale
            x0, y0 = it.G.bounds[0], it.G.bounds[1] + 2
            pg.poly([(x0, y0), (x0 + L, y0)], width=0.6, color=GREEN, closed=False)
            for xx in (x0, x0 + L):
                pg.poly([(xx, y0 - 1.5), (xx, y0 + 1.5)], width=0.4, color=GREEN, closed=False)
            pg.text(x0 + L + 1.5, y0 - 0.8, "Ø%g 圓棒 %.1f mm × %d（%s）" % (r.dia_mm, L, r.qty, r.name), 2.2, True, GREEN)
            if msp is not None:
                msp.add_line((ox + x0, y0), (ox + x0 + L, y0), dxfattribs={"layer": "GAUGE"})
            continue
        if getattr(it, "strip", None):
            b = it.G.bounds
            strip_lab = (b[0], b[3]) if strip_lab is None or b[3] > strip_lab[1] else strip_lab
            pg.poly(list(it.G.exterior.coords)[:-1], width=0.3)
            if msp is not None:
                msp.add_lwpolyline([(ox + x, y) for x, y in it.G.exterior.coords], close=True, dxfattribs={"layer": "CUT"})
            sw, sl, n = it.strip
            continue
        p = it.p; G = it.G
        col = model.mats[p.mat].color
        for s in it.ST:
            c = list(s.exterior.coords)[:-1]
            pg.poly(c, width=0.1, color=(0.45, 0.45, 0.45), fill=(0.78, 0.78, 0.78))
            if msp is not None: msp.add_lwpolyline([(ox + x, y) for x, y in c], close=True, dxfattribs={"layer": "MARK"})
        pg.poly(list(G.exterior.coords)[:-1], width=0.35, color=col)
        for h in G.interiors: pg.poly(list(h.coords)[:-1], width=0.35, color=col)
        for s in it.SC: pg.poly(list(s.coords), width=0.3, color=BLUE, dashes="[1.5 1] 0", closed=False)
        for s in it.MK: pg.poly(list(s.coords), width=0.25, color=GREY, dashes="[1 1] 0", closed=False)
        if msp is not None:
            Gc = G.buffer(kerf / 2, join_style=2) if kerf else G
            for ring in [Gc.exterior] + list(Gc.interiors):
                msp.add_lwpolyline([(ox + x, y) for x, y in ring.coords], close=True, dxfattribs={"layer": "CUT"})
            for s in it.SC: msp.add_lwpolyline([(ox + x, y) for x, y in s.coords], dxfattribs={"layer": "SCORE"})
            for s in it.MK: msp.add_lwpolyline([(ox + x, y) for x, y in s.coords], dxfattribs={"layer": "MARK"})
        label(pg, it, mirror, dx_txt)
    if strip_lab:
        pg.text(strip_lab[0], strip_lab[1] + 1.5, "窗框細條：%.1f × %.0f mm × %d 條（照透明片上灰色位置剪段）" % (sw, sl, n), 2.4, True)
    if msp is not None:
        for (x, y, s, h, r, al) in dx_txt:
            t = msp.add_text(s, height=h * 0.8, rotation=r, dxfattribs={"layer": "LABEL", "style": "CJK"})
            t.set_placement((ox + x, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER if al == "c" else ezdxf.enums.TextEntityAlignment.LEFT)


# ---------------------------------------------------------------- 說明頁
GROUPC = [(0.81, 0.88, 0.96), (0.96, 0.89, 0.81), (0.85, 0.94, 0.84), (0.95, 0.84, 0.90), (0.91, 0.91, 0.78), (0.88, 0.85, 0.95)]


def _wall_quad(p):
    A, B, n, t = p.tri["A"], p.tri["B"], p.tri["nout"], p.tri["t"]
    return [A, B, (B[0] - t * n[0], B[1] - t * n[1]), (A[0] - t * n[0], A[1] - t * n[1])]


def key_plan(pg, model, x0, y0, w, h, lo, hi, title):
    """在 (x0,y0,w,h) 框內畫 lo ≤ z < hi 的零件平面位置"""
    from cutkit import arc_pts
    geo = []
    for p in model.P:
        if p.key: geo += p.key
        if p.tri and "A" in p.tri: geo += [p.tri["A"], p.tri["B"]]
        if p.tri and "arc" in p.tri: geo += arc_pts(*p.tri["arc"], 12)
        geo += [(a, b) for (a, b, *_r) in getattr(p, "posts", [])]
    for r in model.rods: geo += list(r.positions)
    if not geo:
        return
    xs, ys = [q[0] for q in geo], [q[1] for q in geo]
    ex, ey = max(xs) - min(xs), max(ys) - min(ys)
    k = min(w / ex, (h - 8) / ey)
    nice = [1000.0 / s for s in (100, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1500, 2000)]
    k = max([v for v in nice if v <= k] or [k])
    X = lambda x: x0 + (x - min(xs)) * k + (w - ex * k) / 2
    ytop = y0 + h - 8
    Y = lambda y: ytop - (max(ys) - y) * k                       # 上緣對齊
    pg.text(x0, ytop + 5, "%s（1:%g）" % (title, round(1000.0 / k)), 3.0, True)
    groups = sorted({p.group for p in model.P})
    gc = {g: GROUPC[i % len(GROUPC)] for i, g in enumerate(groups)}
    def zin(p):
        zr = p.zrange()
        if zr is None: return p.kind in ("special",) and lo <= 0 < hi
        z = zr[1] if p.kind in ("slab", "special") else zr[0]
        return lo <= z < hi
    for p in model.P:
        if p.kind in ("slab", "special") and p.key and zin(p):
            pg.poly([(X(a), Y(b)) for a, b in p.key], width=0.25, fill=gc[p.group])
            c = Polygon(p.key).representative_point(); pg.text(X(c.x), Y(c.y) - 1, p.pid, 2.4, True, (0.15, 0.15, 0.15), "c")
    for p in model.P:
        if not p.tri or not zin(p): continue
        if "arc" in p.tri:
            c, r, a0, a1 = p.tri["arc"]; t = p.tri["t"]
            pts = arc_pts(c, r, a0, a1, 20) + arc_pts(c, r - t, a1, a0, 20)
            pg.poly([(X(a), Y(b)) for a, b in pts], width=0.1, fill=(0, 0, 0))
            m = arc_pts(c, r + 0.8, (a0 + a1) / 2, (a0 + a1) / 2, 1)[0]
            pg.text(X(m[0]), Y(m[1]) - 0.7, p.pid, 1.9, True, (0.75, 0.1, 0.1), "c"); continue
        if p.tri.get("glass"):
            pg.poly([(X(p.tri["A"][0]), Y(p.tri["A"][1])), (X(p.tri["B"][0]), Y(p.tri["B"][1]))], width=1.0, color=(0, 0.35, 0.75), closed=False)
            m = ((p.tri["A"][0] + p.tri["B"][0]) / 2 + p.tri["nout"][0] * 0.9, (p.tri["A"][1] + p.tri["B"][1]) / 2 + p.tri["nout"][1] * 0.9)
            pg.text(X(m[0]), Y(m[1]) - 0.7, p.pid, 1.9, True, (0, 0.35, 0.75), "c"); continue
        q = _wall_quad(p)
        pg.poly([(X(a), Y(b)) for a, b in q], width=0.1, fill=(0, 0, 0))
        n = p.tri["nout"]
        m = ((q[0][0] + q[1][0]) / 2 + n[0] * 0.9, (q[0][1] + q[1][1]) / 2 + n[1] * 0.9)
        pg.text(X(m[0]), Y(m[1]) - 0.7, p.pid, 1.9, True, (0.75, 0.1, 0.1), "c")
    for r in model.rods:
        if lo <= r.z0 < hi:
            for (a, b) in r.positions: pg.circle(X(a), Y(b), 0.7, GREEN, GREEN)
    for p in model.P:
        for (a, b, z0, z1, ww, dd) in getattr(p, "posts", []):
            if lo <= z0 < hi:
                pg.poly([(X(a - ww / 2), Y(b - dd / 2)), (X(a + ww / 2), Y(b - dd / 2)), (X(a + ww / 2), Y(b + dd / 2)), (X(a - ww / 2), Y(b + dd / 2))], width=0.1, fill=(0, 0, 0))


def wrap(pg, x, y, s, size, maxw, lead=1.6):
    line = ""
    for ch in s:
        if tlen(line + ch, size) > maxw:
            pg.text(x, y, line, size); y -= size * lead; line = ""
        line += ch
    if line: pg.text(x, y, line, size); y -= size * lead
    return y


GENERIC = {
    "print": ["列印一定選「實際大小／100%」，先量每頁右上的 50 mm 線再切。",
              "紙樣用可再貼噴膠（如 3M 75、Spray Mount；不要用 77 或 Photo Mount）薄噴在紙背，貼在板上沿實線切，切完當天撕紙。",
              "牆片印的是外側面、樓板印的是上視：紙貼在看得到的那面，門窗才不會左右反。（鏡射版：紙貼內側面／底面。）",
              "透明片不用貼紙樣：直接蓋在紙上用膠帶固定，沿藍線劃開；窗框細條照灰色位置剪段貼在朝上那面（室外面）。",
              "板厚已扣好：牆一律貼齊外牆面往內長一個板厚；轉角是一片貫通、一片頂在它內側，照片長切就會密合。"],
    "laser": ["DXF 單位 mm、1:1。CUT＝切穿（外框已依 kerf/2 外擴、洞內縮）；SCORE＝刻痕／彎折（半深或雕刻線）；MARK＝定位線與窗框位置（可關掉或淺雕）；LABEL＝文字（預設不要送雷切）；BED＝台面範圍（不切）。",
              "顏色與圖層照雷切室規定調整；送切前先用廢料試 kerf 與功率。PVC（含氯）不能雷切，牛奶板、透明片送切前先確認材質。"],
}


def guide_pages(doc, model, total, mode, mirror, preview_png=None, strip_info=None, Wp=297.0, Hp=210.0):
    pages = []
    # 1. 索引平面
    lv = model.levels or [("全部", -1e9, 1e9)]
    for i in range(0, len(lv), 2):
        pg = Page(doc, Wp, Hp); pages.append(pg)
        header(pg, model, "組裝索引：各層零件位置（紅字＝牆片、色塊＝樓板、藍線＝玻璃、綠點＝圓棒）", len(pages), total)
        for j, (t, lo, hi) in enumerate(lv[i:i + 2]):
            key_plan(pg, model, MARG + j * (Wp - 2 * MARG) / 2, BOT + 5, (Wp - 2 * MARG) / 2 - 6, Hp - MARG - HEAD - BOT - 12, lo, hi, t)
    # 2. 3D 預覽
    if preview_png and os.path.exists(preview_png):
        pg = Page(doc, Wp, Hp); pages.append(pg)
        header(pg, model, "組合預覽（檢查各片接得起來；色塊＝分組）", len(pages), total)
        pg.image(MARG, BOT, Wp - MARG, Hp - MARG - HEAD, preview_png)
    # 3. 零件表
    rows = [(p.pid, p.zh, model.mats[p.mat].label(), p.qty, "%.0f × %.0f" % tuple(model.mm(v) for v in
             (Polygon(p.outline).bounds[2] - Polygon(p.outline).bounds[0], Polygon(p.outline).bounds[3] - Polygon(p.outline).bounds[1])))
            for p in model.P]
    per = int((Hp - MARG - HEAD - BOT - 10) / 3.55)
    chunks = [rows[i:i + per * 2] for i in range(0, len(rows), per * 2)] or [[]]
    for ci, ch in enumerate(chunks):
        pg = Page(doc, Wp, Hp); pages.append(pg)
        header(pg, model, "零件表（尺寸＝外框寬×高，紙上 mm）", len(pages), total)
        for col in range(2):
            x0 = MARG + col * (Wp - 2 * MARG) / 2; y = Hp - MARG - HEAD - 3
            for h_, dx in (("編號", 0), ("名稱", 15), ("材料", 72), ("數", 104), ("尺寸", 112)):
                pg.text(x0 + dx, y, h_, 2.4, True)
            y -= 1.4; pg.poly([(x0, y), (x0 + (Wp - 2 * MARG) / 2 - 6, y)], width=0.3, closed=False)
            for (pid, zh, mat, q, sz) in ch[col * per:(col + 1) * per]:
                y -= 3.55
                pg.text(x0, y, pid, 2.2, True); pg.text(x0 + 15, y, zh if tlen(zh, 2.0) < 55 else zh[:22] + "…", 2.0)
                pg.text(x0 + 72, y, mat if tlen(mat, 2.0) < 30 else mat[:12], 2.0); pg.text(x0 + 104, y, "%d" % q, 2.2); pg.text(x0 + 112, y, sz, 2.2)
        if ci == len(chunks) - 1:
            y = BOT + 4 + 3.8 * (len(model.rods) + (1 if strip_info else 0))
            for r in model.rods:
                pg.text(MARG, y, "Ø%g 圓棒（%s）：%.1f mm × %d 根" % (r.dia_mm, r.name, model.mm(r.length), r.qty), 2.2); y -= 3.8
            if strip_info:
                pg.text(MARG, y, "窗框細條：%.1f × %.0f mm × %d 條（總長約 %.0f mm，含兩成備料）" % strip_info, 2.2)
    # 4. 說明
    pg = Page(doc, Wp, Hp); pages.append(pg)
    header(pg, model, "做法說明" + ("（鏡射版：紙貼在內側面／底面）" if mirror else ""), len(pages), total)
    y = Hp - MARG - HEAD - 3
    secs = [("通用", list(GENERIC["laser" if mode == "laser" else "print"]))]
    if mirror:
        secs[0][1].insert(0, "這是鏡射版：牆片印內側面、樓板印底面，紙貼在組好後看不到的那面；定位虛線在底面時，先用針在兩端刺穿把點帶到上面。")
    secs += [(t, s if isinstance(s, list) else [s]) for t, s in model.notes]
    for t, ss in secs:
        y -= 1.5; pg.text(MARG, y, t, 3.0, True); y -= 4.6
        for s in ss:
            y = wrap(pg, MARG + 4, y, s, 2.3, Wp - 2 * MARG - 8, 1.55) - 1.0
    return pages


# ---------------------------------------------------------------- 主程式
def _safe_path(path, overwrite):
    if overwrite or not os.path.exists(path):
        return path
    b, e = os.path.splitext(path); i = 2
    while os.path.exists("%s_v%d%s" % (b, i, e)): i += 1
    return "%s_v%d%s" % (b, i, e)


def _save_pdf(doc, path):
    doc.subset_fonts()
    try:
        doc.save(path, garbage=3, deflate=True); return path
    except Exception:
        b, e = os.path.splitext(path); alt = b + "(更新)" + e
        doc.save(alt, garbage=3, deflate=True); return alt


def _new_dxf():
    dx = ezdxf.new("R2010", setup=True); dx.units = 4
    for nm, col in (("FRAME", 8), ("BED", 8), ("CUT", 1), ("SCORE", 5), ("MARK", 3), ("LABEL", 7), ("GAUGE", 3)):
        dx.layers.add(nm, color=col)
    dx.layers.get("SCORE").dxf.linetype = "DASHED"
    dx.styles.new("CJK", dxfattribs={"font": os.path.basename(fonts()[0])})
    return dx


def render(model, out_dir, name, mode="print", page="A4L", mirror=False, bed=(600.0, 400.0), kerf=0.0, guide=True,
           preview_png=None, overwrite=False, stock_mm=250.0, gap=GAP, only=None):
    """回傳 dict(files=[...], sheets=[(材料, 張次, [編號...])], warnings=[...])
    gap：片與片的間距（mm）；0 ＝ 片緊貼、共用切割線（手切一刀分兩片）
    guide=False：只出切割頁（列印版）。only=[片號]：只出這幾片（補印）"""
    os.makedirs(out_dir, exist_ok=True)
    if only is not None:
        miss = set(only) - {p.pid for p in model.P}
        if miss: raise ValueError("沒有這些片：%s" % sorted(miss))
        model = copy.copy(model); model.P = [p for p in model.P if p.pid in set(only)]; model.rods = []
    warnings = list(model.check())
    items_all = make_items(model, mirror)
    groups = {}
    for it in items_all:
        groups.setdefault(it.p.mat, []).append(it)
    s_items, n_strip, s_tot = strip_items(model, stock_mm)
    smat = "strip" if "strip" in model.mats else model.board
    if s_items: groups.setdefault(smat, []).extend(s_items)
    r_items = rod_items(model)
    if r_items: groups.setdefault(model.board, []).extend(r_items)
    order = [m for m in model.mats if m in groups] + [m for m in groups if m not in model.mats]
    if mode == "laser":
        W, H = bed; UW, UH = W - 2 * 5.0, H - 2 * 5.0; ox0, oy0 = 5.0, 5.0
    else:
        W, H = PAGES[page]; UW, UH = W - 2 * MARG, H - MARG - HEAD - BOT; ox0, oy0 = MARG, BOT
    packs = []
    for m in order:
        its = groups[m]
        n = pack(its, UW, UH, gap)
        place_items(its, ox0, oy0)
        packs.append((m, its, n))
    doc = fitz.open(); files = []; sheets = []
    nsheet = sum(n for _, _, n in packs)
    ng = 0
    if guide:
        tmp = fitz.open()
        ng = len(guide_pages(tmp, model, 0, mode, mirror, preview_png, None, *PAGES["A4L"]))
        tmp.close()
        guide_pages(doc, model, ng + nsheet, mode, mirror, preview_png,
                    (model.strip_w * 1000 / model.scale, stock_mm, n_strip, s_tot * 1.2) if n_strip else None, *PAGES["A4L"])
    k = ng
    dx_all = _new_dxf() if mode != "laser" else None
    for m, its, n in packs:
        mat = model.mats.get(m)
        dxm = _new_dxf() if mode == "laser" else None
        for bi in range(n):
            k += 1
            pg = Page(doc, W, H)
            ttl = "%s：第 %d／%d 張" % (mat.label() if mat else m, bi + 1, n) + ("（鏡射版：紙貼內側面／底面）" if mirror else "")
            if mode == "laser":
                ttl += "　雷切台面 %.0f×%.0f mm，kerf %.2f mm" % (W, H, kerf)
            if mode != "laser":
                header(pg, model, ttl, k, ng + nsheet); legend(pg, mat.color if mat else (0, 0, 0), mode)
            else:
                pg.text(5, H - 4, "%s　%s　（%d / %d）" % (model.name, ttl, k, ng + nsheet), 2.6, True)
            msp = (dx_all or dxm).modelspace()
            ox = (k - ng - 1 if mode != "laser" else bi) * (W + 30)
            msp.add_lwpolyline([(ox, 0), (ox + W, 0), (ox + W, H), (ox, H)], close=True,
                               dxfattribs={"layer": "BED" if mode == "laser" else "FRAME"})
            draw_items(pg, its, bi, model, mirror, msp, ox, kerf if mode == "laser" else 0.0, mode == "laser")
            sheets.append((mat.label() if mat else m, bi + 1, [i.p.pid for i in its if i.bin == bi and i.p is not None]))
        if dxm is not None:
            pth = _safe_path(os.path.join(out_dir, "%s_雷切_%s.dxf" % (name, mat.name if mat else m)), overwrite)
            dxm.saveas(pth); files.append(pth)
    if dx_all is not None:
        pth = _safe_path(os.path.join(out_dir, name + ".dxf"), overwrite); dx_all.saveas(pth); files.append(pth)
    pdf = _safe_path(os.path.join(out_dir, name + ("_雷切預覽" if mode == "laser" else "") + ".pdf"), overwrite)
    files.insert(0, _save_pdf(doc, pdf))
    return dict(files=files, sheets=sheets, warnings=warnings, strips=(n_strip, s_tot))


def tile(src_pdf, dst_pdf, page=None, lap=5.0, title="", overwrite=False, clip=None):
    """大圖（A3 以上）切成 A4 拼貼版，1:1。紅虛線＝接縫：相鄰兩張都印到接縫外 lap mm，一張沿紅線裁齊、疊到另一張的紅線上。
    page=None：直式、橫式挑張數少的。clip=(左, 上, 右, 下) mm：只切原圖這個範圍（避開頁首、圖例）。
    空白的格子不出頁。回傳 (檔案, 頁數)。立面有很多窗時，接縫會落在窗上：印完先量總尺寸。"""
    src, doc = fitz.open(src_pdf), fitz.open()
    m, top = 6.0, 13.0
    net_wh = lambda q: (PAGES[q][0] - 2 * (m + lap), PAGES[q][1] - m - top - 2 * lap)
    for si, sp in enumerate(src):
        rs = [d["rect"] for d in sp.get_drawings()]
        if clip:
            cr = fitz.Rect(*[v * MM for v in clip])
            rs = [fitz.Rect(max(q.x0, cr.x0), max(q.y0, cr.y0), min(q.x1, cr.x1), min(q.y1, cr.y1)) for q in rs
                  if q.x0 <= cr.x1 and q.x1 >= cr.x0 and q.y0 <= cr.y1 and q.y1 >= cr.y0]
        if not rs: continue
        x0, y0 = min(r.x0 for r in rs) / MM - 1, min(r.y0 for r in rs) / MM - 1
        x1, y1 = max(r.x1 for r in rs) / MM + 1, max(r.y1 for r in rs) / MM + 1
        count = lambda q: tuple(max(1, math.ceil((d - 2 * lap) / n - 1e-6)) for d, n in zip((x1 - x0, y1 - y0), net_wh(q)))
        pn = page or min(("A4L", "A4P"), key=lambda q: count(q)[0] * count(q)[1])
        (W, H), (nw, nh), (nc, nr) = PAGES[pn], net_wh(pn), count(pn)
        x0, y0 = x0 + lap, y0 + lap                       # 最外圈的內容印在 lap 裡，不另開一張
        for r in range(nr):
            for c in range(nc):
                a, b = x0 + c * nw, y0 + r * nh
                net = fitz.Rect((a - lap * (c == 0)) * MM, (b - lap * (r == 0)) * MM, (a + nw + lap * (c == nc - 1)) * MM, (b + nh + lap * (r == nr - 1)) * MM)
                if not any(q.x0 <= net.x1 and q.x1 >= net.x0 and q.y0 <= net.y1 and q.y1 >= net.y0 for q in rs): continue
                pg = Page(doc, W, H)
                area = fitz.Rect((a - lap) * MM, (b - lap) * MM, (a + nw + lap) * MM, (b + nh + lap) * MM) & (cr if clip else sp.rect)
                ox, oy = (m + lap - a) * MM, (top + lap - b) * MM
                pg.pg.show_pdf_page(fitz.Rect(area.x0 + ox, area.y0 + oy, area.x1 + ox, area.y1 + oy), src, si, clip=area)
                L, R, T, B = m + lap, m + lap + nw, H - top - lap, H - top - lap - nh
                for ok, p, q in ((c > 0, (L, B), (L, T)), (c < nc - 1, (R, B), (R, T)), (r > 0, (L, T), (R, T)), (r < nr - 1, (L, B), (R, B))):
                    if ok: pg.poly([p, q], width=0.3, color=(0.8, 0.1, 0.1), dashes="[4 2] 0", closed=False)
                pg.text(m, H - 8, "%s　原圖第 %d 頁：上起第 %d／%d 列、左起第 %d／%d 欄" % (title, si + 1, r + 1, nr, c + 1, nc), 2.8, True)
                pg.poly([(W - 70, H - 8), (W - 20, H - 8)], width=0.5, closed=False); pg.text(W - 18, H - 9, "50 mm", 2.2)
    return _save_pdf(doc, _safe_path(dst_pdf, overwrite)), doc.page_count


def verify_pdf(pdf, expect, tol=0.15):
    """在輸出的 PDF 上量零件外框，跟預期尺寸 (w_mm, h_mm) 比對；回傳找不到的項目"""
    d = fitz.open(pdf); k = 72 / 25.4
    got = set()
    for pg in d:
        for dr in pg.get_drawings():
            r = dr["rect"]; got.add((round(r.width / k, 1), round(r.height / k, 1)))
    miss = []
    for w, h in expect:
        if not any((abs(a - w) <= tol and abs(b - h) <= tol) or (abs(a - h) <= tol and abs(b - w) <= tol) for a, b in got):
            miss.append((w, h))
    return miss
