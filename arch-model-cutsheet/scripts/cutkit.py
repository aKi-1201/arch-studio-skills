# -*- coding: utf-8 -*-
"""cutkit：把建築拆成模型切割零件。

座標與單位
  - 平面局部座標：x、y（m，實際尺寸），z = 高程（m，±0 = 1F 地坪）。跟 arch-sketch-to-plan 的局部座標相同。
  - 每片的「片面座標」(u, v) 也是實際尺寸（m）；輸出時才依比例換成紙上 mm（mm = m × 1000 / scale）。
  - 牆片：u 沿牆、由室外看「左 → 右」；v = 高程 z。樓板／屋頂：u, v = 平面 x, y（上視、北朝上）。

板厚
  - Model.t(mat) = 板材厚度換算成實際尺寸（2 mm 板 @1:100 = 0.2 m）。
  - 牆一律「貼齊外牆面、往內長一個板厚」；轉角由呼叫端決定哪片貫通、哪片頂在它內側（給端點時就扣好）。

這個檔只描述幾何；排版、PDF／DXF、雷切輸出在 layout.py。
"""
import math
from shapely.geometry import Polygon, LineString, box
from shapely.ops import unary_union


# ---------------------------------------------------------------- 向量小工具
def sub(a, b): return (a[0] - b[0], a[1] - b[1])
def add(a, b): return (a[0] + b[0], a[1] + b[1])
def mul(a, k): return (a[0] * k, a[1] * k)
def dot(a, b): return a[0] * b[0] + a[1] * b[1]
def norm(a):
    L = math.hypot(*a)
    return (a[0] / L, a[1] / L)
def lerp(a, b, t): return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
def udir(deg): return (math.cos(math.radians(deg)), math.sin(math.radians(deg)))


def isect(p1, p2, p3, p4):
    """直線 p1p2 與直線 p3p4 的交點（無限延伸）"""
    d1, d2 = sub(p2, p1), sub(p4, p3)
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        raise ValueError("平行線沒有交點")
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / den
    return add(p1, mul(d1, t))


def offset_line(a, b, dist):
    """把線 a→b 往左（逆時針側）平移 dist；負值往右"""
    d = norm(sub(b, a)); n = (-d[1], d[0])
    return add(a, mul(n, dist)), add(b, mul(n, dist))


def arc_pts(c, r, a0, a1, n=24):
    return [add(c, mul(udir(a0 + (a1 - a0) * i / n), r)) for i in range(n + 1)]


def sector(c, r0, r1, a0, a1, n=24):
    """環形扇區（外弧 a0→a1、內弧 a1→a0）"""
    return arc_pts(c, r1, a0, a1, n) + arc_pts(c, r0, a1, a0, n)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def union_outline(polys, eps=1e-4):
    """幾塊多邊形併成一片（共用邊有浮點誤差時也能接起來）；不連續會丟例外"""
    g = unary_union([Polygon(p).buffer(eps, join_style=2) for p in polys]).buffer(-eps, join_style=2)
    if g.geom_type != "Polygon":
        raise ValueError("併不成一片（%s）：檢查各塊是否相接" % g.geom_type)
    return list(g.exterior.coords)[:-1], [list(h.coords)[:-1] for h in g.interiors]


# ---------------------------------------------------------------- 材料與零件
class Material:
    """kind：board（板材）、sheet（透明片等薄片）、strip（細條，由程式自動算長條）、rod（圓棒，只出量尺）"""
    def __init__(self, mid, name, thickness_mm, kind="board", color=(0, 0, 0), sheet_mm=None, laser_ok=None, note=""):
        self.id, self.name, self.thickness_mm, self.kind = mid, name, float(thickness_mm), kind
        self.color, self.sheet_mm, self.laser_ok, self.note = color, sheet_mm, laser_ok, note

    def label(self):
        return "%s %g mm" % (self.name, self.thickness_mm) if self.thickness_mm else self.name


def default_materials():
    return {
        "board": Material("board", "牛奶板", 2.0, "board"),
        "clear": Material("clear", "透明片", 0.3, "sheet", color=(0.0, 0.35, 0.75)),
        "strip": Material("strip", "窗框細條（牛奶板）", 2.0, "strip"),
    }


class Piece:
    def __init__(self, pid, zh, kind, mat, outline, holes=(), scores=(), marks=(), strips=(), qty=1, face="",
                 up=None, note="", group="", place=None, tri=None, key=None, preview=None, size_note=""):
        self.pid, self.zh, self.kind, self.mat = pid, zh, kind, mat
        self.outline = [tuple(p) for p in outline]       # 片面座標（m）
        self.holes = [[tuple(p) for p in h] for h in holes]
        self.scores = list(scores)                       # [((u,v),(u,v))] 刻痕／彎折線（藍虛線）
        self.marks = [list(m) for m in marks]            # [[(u,v)...]] 定位線（灰虛線，不切）
        self.strips = [list(s) for s in strips]          # [[(u,v)...]] 窗框細條位置（灰底）
        self.qty, self.face, self.up, self.note, self.group = qty, face, up, note, group
        self.place = place      # (u, v) -> (x, y, z)：3D 預覽用（牆＝外皮面、板＝頂面）
        self.tri = tri          # 牆：dict(A, B, nout, t) 供索引平面畫牆位
        self.key = key          # 索引平面用的平面多邊形（板、玻璃線等），[(x, y)...]
        self.preview = preview  # 特殊構件的 3D 預覽多邊形 [[(x,y,z)...]]
        self.size_note = size_note

    def poly(self):
        return Polygon(self.outline, self.holes)

    def zrange(self):
        if self.place is None:
            return None
        zs = [self.place(u, v)[2] for u, v in self.outline]
        return min(zs), max(zs)


class Rod:
    def __init__(self, name, qty, length, dia_mm=3.0, positions=(), z0=0.0, note=""):
        self.name, self.qty, self.length, self.dia_mm = name, qty, float(length), dia_mm
        self.positions, self.z0, self.note = list(positions), z0, note


# ---------------------------------------------------------------- 模型
class Model:
    """一個專案的全部零件。scale = 比例分母（100 = 1:100）。"""

    def __init__(self, name, scale=100, materials=None, board="board"):
        self.name, self.scale = name, float(scale)
        self.mats = materials or default_materials()
        self.board = board
        self.P, self.rods, self.notes = [], [], []
        self.levels = []            # 索引平面分層 [(標題, z 下限, z 上限)]
        self.strip_w = 0.15         # 窗框細條寬（實際 m）；@1:100 = 1.5 mm

    # 單位
    def t(self, mat=None):
        return self.mats[mat or self.board].thickness_mm * self.scale / 1000.0

    def mm(self, m):
        return m * 1000.0 / self.scale

    def _ids(self):
        return {p.pid for p in self.P}

    def add(self, p):
        if p.pid in self._ids():
            raise ValueError("零件編號重複：%s" % p.pid)
        self.P.append(p)
        return p

    # ------------------------------------------------------------ 牆
    def wall(self, pid, zh, A, B, z0, top, openings=(), circles=(), polys=(), mat=None, qty=1, note="", group="",
             face="外側面"):
        """A→B：從室外看由左到右的外牆面端點（m）。
        top：常數 z；或 f(世界點)→z（頂邊為直線，取兩端點）；或 f(L, W)→[(s, z)...]（由 s=L 走回 0 的頂邊折線）。
        openings：(p1, p2, z0, z1)，p 可為世界點（投影到牆上）或沿牆距離 s。
        circles：(p, zc, r)。polys：f(L, W, S)→[(s, z)...] 任意開口。
        開口碰到外框 → 自動變缺口（從外框挖掉），否則是洞。"""
        mat = mat or self.board
        d = norm(sub(B, A)); L = math.hypot(*sub(B, A))
        nout = (d[1], -d[0])
        W = lambda s: add(A, mul(d, s))
        S = lambda p: p if isinstance(p, (int, float)) else dot(sub(p, A), d)
        if isinstance(top, (int, float)):
            topl = [(L, float(top)), (0.0, float(top))]
        elif callable(top) and top.__code__.co_argcount == 1:
            topl = [(L, top(W(L))), (0.0, top(W(0.0)))]
        else:
            topl = list(top(L, W))
        outline = [(0.0, z0), (L, z0)] + topl
        holes = []
        for (p1, p2, a, b) in openings:
            s1, s2 = sorted((S(p1), S(p2)))
            holes.append(rect(max(s1, 0.0), a, min(s2, L), b))
        for (pc, zc, r) in circles:
            sc = S(pc)
            holes.append([(sc + r * math.cos(k * math.pi / 24), zc + r * math.sin(k * math.pi / 24)) for k in range(48)])
        holes += [h(L, W, S) for h in polys]
        pg = Polygon(outline); inner = []
        for h in holes:
            hp = Polygon(h)
            if hp.buffer(1e-6).intersects(pg.exterior) and not pg.buffer(-1e-6).contains(hp):
                pg = pg.difference(hp)
            else:
                inner.append(h)
        if pg.geom_type != "Polygon":
            raise ValueError("%s 被開口切成好幾塊，請檢查開口位置" % pid)
        place = lambda u, v, A=A, d=d: (A[0] + d[0] * u, A[1] + d[1] * u, v)
        return self.add(Piece(pid, zh, "wall", mat, list(pg.exterior.coords)[:-1], inner, qty=qty, face=face, up="z",
                              note=note, group=group, place=place, tri=dict(A=A, B=B, nout=nout, t=self.t(mat))))

    def arc_wall(self, pid, zh, center, r_out, th_start, th_end, z0, z1, kerf_m=None, mat=None, note="", group=""):
        """弧牆：外皮半徑 r_out，θ 由 th_start（從室外看左端）到 th_end（度）。長度取外皮弧長。
        刻痕畫在內側（凹面），預設每 2 mm 一條（實際尺寸 = 2 mm × scale / 1000）。"""
        mat = mat or self.board
        L = r_out * abs(math.radians(th_end - th_start))
        k = kerf_m or 2.0 * self.scale / 1000.0
        sc, s = [], k
        while s < L - k * 0.75:
            sc.append(((s, z0), (s, z1))); s += k
        sgn = 1 if th_end > th_start else -1
        def place(u, v):
            th = math.radians(th_start) + sgn * u / r_out
            return (center[0] + r_out * math.cos(th), center[1] + r_out * math.sin(th), v)
        tri = dict(arc=(center, r_out, th_start, th_end), t=self.t(mat))
        return self.add(Piece(pid, zh, "wall", mat, rect(0, z0, L, z1), scores=sc, face="內側面（刻痕面）", up="z",
                              note=note or "內側（凹面）照虛線劃半深刻痕，不切斷，再慢慢彎", group=group, place=place, tri=tri))

    def fold_strip(self, pid, zh, path, z0, z1, mat=None, note="", group="", face="看得到的那面"):
        """立著的折條（突出框、內凹襯板、轉角實牆）：一長條沿 path 折。path 從看得到的那面看由左到右，材料在行進方向左邊。
        折線畫成刻痕。長度照看得到那面量；1 mm 板外折要先在背面劃 V 溝。"""
        mat = mat or self.board
        segs, info, s = [], [], 0.0
        for a, b in zip(path, path[1:]):
            L = math.hypot(*sub(b, a)); d = norm(sub(b, a))
            segs.append((s, s + L, (-d[1], d[0], 0.0))); info.append((s, a, d)); s += L
        def place(u, v):
            for (s0, s1, _), (_, a, d) in zip(segs, info):
                if u <= s1 + 1e-9: break
            return (a[0] + d[0] * (u - s0), a[1] + d[1] * (u - s0), v)
        folds = [g[1] for g in segs[:-1]]
        out = [(0.0, z0)] + [(f, z0) for f in folds] + [(s, z0), (s, z1)] + [(f, z1) for f in folds[::-1]] + [(0.0, z1)]
        nt = "折線距左端 %s mm" % "／".join("%.1f" % self.mm(f) for f in folds) if folds else ""
        p = self.add(Piece(pid, zh, "wall", mat, out, scores=[((f, z0), (f, z1)) for f in folds], face=face, up="z",
                           note="；".join(t for t in (nt, note) if t), group=group, place=place))
        p.segs = segs                                     # assembly.py 用
        return p

    # ------------------------------------------------------------ 樓板、屋頂、斜板
    def slab(self, pid, zh, pts, ztop, holes=(), marks=(), mat=None, qty=1, note="", group=""):
        mat = mat or self.board
        return self.add(Piece(pid, zh, "slab", mat, pts, holes, marks=marks, qty=qty, face="上視", up="north",
                              note=note, group=group, place=lambda u, v, z=ztop: (u, v, z), key=list(pts)))

    def sloped(self, pid, zh, plan_pts, zfun, dir_deg, holes_plan=(), marks=(), mat=None, note="", group=""):
        """斜板：plan_pts 平面輪廓；zfun(x, y) = 板頂高程；dir_deg = 往上坡的平面方向（度，0 = +x）。
        沿坡向展開成實長（垂直坡向的尺寸不變）。展開後仍以平面方向擺（坡向朝原本方向）。"""
        mat = mat or self.board
        dv = udir(dir_deg); nv = (-dv[1], dv[0])
        c0 = Polygon(plan_pts).centroid
        g = (zfun(c0.x + 0.05 * dv[0], c0.y + 0.05 * dv[1]) - zfun(c0.x - 0.05 * dv[0], c0.y - 0.05 * dv[1])) / 0.1   # 每公尺升高
        k = math.hypot(1.0, g)
        t0 = min(dot(p, dv) for p in plan_pts)
        def f(p):
            a, b = dot(p, dv), dot(p, nv)
            a2 = t0 + (a - t0) * k
            return (dv[0] * a2 + nv[0] * b, dv[1] * a2 + nv[1] * b)
        def inv(u, v):
            a, b = dot((u, v), dv), dot((u, v), nv)
            a1 = t0 + (a - t0) / k
            return (dv[0] * a1 + nv[0] * b, dv[1] * a1 + nv[1] * b)
        def place(u, v):
            x, y = inv(u, v)
            return (x, y, zfun(x, y))
        return self.add(Piece(pid, zh, "slab", mat, [f(p) for p in plan_pts], [[f(p) for p in h] for h in holes_plan],
                              marks=[[f(p) for p in m] for m in marks], face="上視（已展開成實長）", up="north",
                              note=note or "坡度 %.3f（實長 ×%.4f）" % (g, k), group=group, place=place, key=list(plan_pts)))

    def stair_plate(self, pid, zh, p_low, p_high, z_low, z_high, width, mat=None, qty=1, note="", group=""):
        """直跑梯／坡道簡化成一片斜板：p_low → p_high 為中心線平面端點，板頂從 z_low 升到 z_high。"""
        mat = mat or self.board
        run = math.hypot(*sub(p_high, p_low)); rise = z_high - z_low
        L = math.hypot(run, rise)
        d = norm(sub(p_high, p_low)); n = (-d[1], d[0])
        def place(u, v):
            q = add(add(p_low, mul(d, u * run / L)), mul(n, v - width / 2))
            return (q[0], q[1], z_low + u * rise / L)
        key = [add(p_low, mul(n, -width / 2)), add(p_high, mul(n, -width / 2)), add(p_high, mul(n, width / 2)), add(p_low, mul(n, width / 2))]
        return self.add(Piece(pid, zh, "slab", mat, rect(0, 0, L, width), qty=qty, face="", up=None,
                              note=note or "實長 %.2f m（水平 %.2f、升 %.2f）" % (L, run, rise), group=group, place=place, key=key))

    def spiral_stair(self, pid, zh, center, flights, landing=None, kerf_m=None, mat=None, note="", group=""):
        """旋轉／弧形梯一片式：landing = 平台平面多邊形（平的，不展開），flights = 梯段 list：
           dict(r0, r1, th_joint, dth, rise, sign=+1)：從平台邊 θ=th_joint 往 θ 增加（sign=+1）或減少（-1）展開；
           rise = 這段的高差（正負都可，只影響長度）。
        螺旋面不可展，梯段用「保留中心線測地曲率」的近似展開：R_dev = (R² + c²) / R、長度 = 中心線實長；
        平台與梯段交界是彎折線，梯段上畫刻痕（每 kerf_m）幫助扭轉。2 mm 硬板通常扭不動 → 建議改薄材。"""
        mat = mat or self.board
        k = kerf_m or 2.0 * self.scale / 1000.0
        polys, scores, info = [], [], []
        if landing:                                       # 一個多邊形或多個（平台要接到每段梯段的交界邊）
            polys += landing if isinstance(landing[0][0], (list, tuple)) else [landing]
        for f in flights:
            r0, r1, tj, dth, rise = f["r0"], f["r1"], f["th_joint"], abs(f["dth"]), abs(f["rise"])
            sg = f.get("sign", 1)
            R = (r0 + r1) / 2; w = r1 - r0
            c = rise / math.radians(dth)
            Rd = (R * R + c * c) / R
            Lt = math.hypot(R * math.radians(dth), rise)
            ad = math.degrees(Lt / Rd) * sg
            D = add(center, mul(udir(tj), R - Rd))
            polys.append(sector(D, Rd - w / 2, Rd + w / 2, tj, tj + ad))
            scores.append((add(center, mul(udir(tj), r0)), add(center, mul(udir(tj), r1))))   # 彎折線
            n = max(1, int(Lt / k))
            for i in range(1, n + 1):
                a = tj + ad * i / (n + 1)
                scores.append((add(D, mul(udir(a), Rd - w / 2)), add(D, mul(udir(a), Rd + w / 2))))
            info.append("R %.2f→展開 %.2f m、實長 %.2f m" % (R, Rd, Lt))
        out, holes = union_outline(polys)
        key = (landing[0] if landing and isinstance(landing[0][0], (list, tuple)) else landing) or None
        return self.add(Piece(pid, zh, "special", mat, out, holes, scores=scores, face="上視（梯段已展開）", up=None,
                              note=note or "；".join(info), group=group, key=list(key) if key else None))

    # ------------------------------------------------------------ 玻璃、柱、量尺
    def frame_strips(self, outline, verts=(), hors=()):
        """verts：(s, z0, z1) 直框（貫通）；hors：(z, s0, s1) 橫框（在直框處斷開）。回傳細條矩形（裁在玻璃內）"""
        SW = self.strip_w
        pg = Polygon(outline); rs = []
        for s, a, b in verts:
            rs.append(box(s - SW / 2, a, s + SW / 2, b))
        for z, s0, s1 in hors:
            cuts = sorted(s for s, a, b in verts if a - 1e-6 <= z <= b + 1e-6 and s0 < s < s1)
            pts = [s0] + cuts + [s1]
            for a, b in zip(pts, pts[1:]):
                a2 = a + (SW / 2 if a in cuts else 0); b2 = b - (SW / 2 if b in cuts else 0)
                if b2 - a2 > SW / 3:
                    rs.append(box(a2, z - SW / 2, b2, z + SW / 2))
        out = []
        for r in rs:
            g = r.intersection(pg)
            if not g.is_empty and g.area > 1e-6:
                for gg in getattr(g, "geoms", [g]):
                    out.append(list(gg.exterior.coords)[:-1])
        return out

    def glass(self, pid, zh, outline, verts=(), hors=(), holes=(), A=None, B=None, mat="clear", qty=1, note="", group=""):
        """玻璃片：片面座標同牆（從室外看、z 絕對高程）。A、B = 玻璃外皮的平面端點（給了才有 3D 預覽與索引線）。
        verts／hors 見 frame_strips；z1 給大一點會自動裁到玻璃輪廓。"""
        strips = self.frame_strips(outline, verts, hors)
        place = tri = None
        if A is not None and B is not None:
            d = norm(sub(B, A))
            place = lambda u, v, A=A, d=d: (A[0] + d[0] * u, A[1] + d[1] * u, v)
            tri = dict(A=A, B=B, nout=(d[1], -d[0]), t=0.0, glass=True)
        return self.add(Piece(pid, zh, "glass", mat, outline, holes, strips=strips, qty=qty, face="室外面朝上", up="z",
                              note=note, group=group, place=place, tri=tri))

    def post(self, pid, zh, w, d, h, positions=(), z0=0.0, mat=None, note="", group=""):
        """方柱：用板材條疊黏。寬 w、深 d（實際 m）、高 h；層數 = ceil(d / 板厚)。"""
        mat = mat or self.board
        layers = max(1, math.ceil(d / self.t(mat) - 1e-6))
        n = layers * max(1, len(positions))
        p = self.add(Piece(pid, zh, "wall", mat, rect(0, 0, w, h), qty=n, face="", up="z", group=group,
                           note=note or "%d 層疊黏 ≈ %.1f×%.1f mm" % (layers, self.mm(w), self.mm(layers * self.t(mat)))))
        p.posts = [(x, y, z0, z0 + h, w, d) for x, y in positions]
        return p

    def rod(self, name, qty, length, dia_mm=3.0, positions=(), z0=0.0, note=""):
        r = Rod(name, qty, length, dia_mm, positions, z0, note)
        self.rods.append(r)
        return r

    # ------------------------------------------------------------ 檢查
    def check(self, sheet_mm=(277.0, 172.0), min_feature_mm=1.2):
        """回傳警告清單：太大放不進紙、細到切不了的部分、零面積、開口太靠邊（形成細條）"""
        warn = []
        mf = min_feature_mm * self.scale / 1000.0
        for p in self.P:
            g = p.poly()
            if not g.is_valid or g.area <= 0:
                warn.append("%s：輪廓無效或面積為 0" % p.pid); continue
            w, h = self.mm(g.bounds[2] - g.bounds[0]), self.mm(g.bounds[3] - g.bounds[1])
            if min(w, h) > min(sheet_mm) or max(w, h) > max(sheet_mm):
                warn.append("%s：%.0f×%.0f mm 放不進可排版區 %.0f×%.0f（考慮分片或換大紙）" % (p.pid, w, h, *sheet_mm))
            if p.kind in ("wall", "slab", "special", "glass") and min(w, h) > 2 * min_feature_mm:
                core = g.buffer(-mf / 2, join_style=2)
                if core.is_empty or core.geom_type == "MultiPolygon":
                    warn.append("%s：有寬度 < %.1f mm 的細條（開口太靠邊或兩開口太近），切的時候容易斷" % (p.pid, min_feature_mm))
        return warn


# ---------------------------------------------------------------- 雜項
def roof_planes(*planes):
    """多個屋面底面高程函式合成一個：z = max(各面)；常用來給山牆頂緣 profile 用"""
    return lambda x, y=None: max(f(x) if y is None else f(x, y) for f in planes)
