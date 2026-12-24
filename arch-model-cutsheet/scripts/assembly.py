# -*- coding: utf-8 -*-
"""組裝檢查：零件有沒有互相穿插、照組裝順序放不放得進去。

  import assembly
  assembly.collisions(M)                         → [(體積 mm³, 片A, 片B)]，應為空
  assembly.check_order(M, [("W-S", None), ("F2", "+y"), (("V1", "V2"), "-z")])
                                                 → [(步驟, 片, 擋住它的片)]，應為空

順序的每一步 = (片號或一組先黏好的片號, 放進去時的移動方向)。方向是「往哪邊推進去」：
"+x" 往東、"-x" 往西、"+y" 往北、"-y" 往南、"-z" 從上往下放、"+z" 由下往上；None = 不檢查（例如第一片）。
做法：把片沿反方向拉到模型外，掃過的體積碰到已放好的片就是卡住。

限制：只算軸向的片。斜板、弧牆、旋轉梯會列在 skipped()，要自己看。片會先內縮 tol_mm，剛好貼齊不算碰到。
"""
import numpy as np
from shapely import affinity
from shapely.geometry import Polygon, LineString, box
from shapely.ops import unary_union

FAR = 200.0                                               # 拉出模型外的距離（實際 m）
AX = {"x": 0, "y": 1, "z": 2}


def solids(model):
    """[(pid, 片面輪廓, 洞, place, 由看得到的面往材料內的法向, 厚 m)]；折條一段一個"""
    out = []
    for p in model.P:
        if p.place is None:
            continue
        t = model.t(p.mat)
        segs = getattr(p, "segs", None)
        if segs:
            for u0, u1, n in segs:
                g = p.poly().intersection(box(u0, -1e4, u1, 1e4))
                for q in getattr(g, "geoms", [g]):
                    if q.geom_type == "Polygon" and q.area > 1e-9:
                        out.append((p.pid, list(q.exterior.coords)[:-1], [list(h.coords)[:-1] for h in q.interiors], p.place, n, t))
        elif p.tri and "nout" in p.tri:
            n = p.tri["nout"]; out.append((p.pid, p.outline, p.holes, p.place, (-n[0], -n[1], 0.0), t))
        elif p.kind == "slab":
            out.append((p.pid, p.outline, p.holes, p.place, (0.0, 0.0, -1.0), t))
    return out


def _boxes(model, sol=None):
    """軸向片 → [(pid, 軸, lo, hi, 另兩軸的多邊形)]、略過的 pid"""
    out, skip = [], []
    for pid, outl, holes, place, n, th in (sol if sol is not None else solids(model)):
        ax = int(np.argmax(np.abs(n))); o = [i for i in range(3) if i != ax]
        q = [place(u, v) for u, v in outl]
        if abs(abs(n[ax]) - 1) > 1e-6 or max(abs(a[ax] - q[0][ax]) for a in q) > 1e-6:
            skip.append(pid); continue
        lo, hi = sorted((q[0][ax], q[0][ax] + n[ax] * th))
        pg = Polygon([(a[o[0]], a[o[1]]) for a in q], [[(place(u, v)[o[0]], place(u, v)[o[1]]) for u, v in h] for h in holes]).buffer(0)
        out.append((pid, ax, lo, hi, pg))
    for i, r in enumerate(getattr(model, "rods", [])):
        h = r.dia_mm * model.scale / 2000.0
        for x, y in r.positions:
            out.append(("圓棒%d" % (i + 1), 2, r.z0, r.z0 + r.length, box(x - h, y - h, x + h, y + h)))
    have = {b[0] for b in out}
    skip += [p.pid for p in getattr(model, "P", []) if p.pid not in have]
    return out, sorted(set(skip))


def skipped(model):
    return _boxes(model)[1]


def _shrink(b, e):
    pid, ax, lo, hi, g = b
    e2 = min(e, (hi - lo) / 4)
    return pid, ax, lo + e2, hi - e2, g.buffer(-e, join_style=2)


def _vol(a, b):
    _, ax1, l1, h1, g1 = a; _, ax2, l2, h2, g2 = b
    if g1.is_empty or g2.is_empty: return 0.0
    if ax1 == ax2:
        d = min(h1, h2) - max(l1, l2)
        return g1.intersection(g2).area * d if d > 0 else 0.0
    k1 = [i for i in range(3) if i != ax1].index(ax2); k2 = [i for i in range(3) if i != ax2].index(ax1)
    band = lambda g, k, lo, hi: g.intersection(box(lo, -1e4, hi, 1e4) if k == 0 else box(-1e4, lo, 1e4, hi))
    s1, s2 = band(g1, k1, l2, h2), band(g2, k2, l1, h1)
    if s1.area < 1e-9 or s2.area < 1e-9: return 0.0
    ts = set()
    for s, k in ((s1, k1), (s2, k2)):
        for q in getattr(s, "geoms", [s]):
            if q.geom_type == "Polygon":
                for r in [q.exterior] + list(q.interiors): ts |= {round(c[1 - k], 6) for c in r.coords}
    ts = sorted(ts); v = 0.0
    def width(s, k, t):
        ln = LineString([(-1e4, t), (1e4, t)] if k == 0 else [(t, -1e4), (t, 1e4)])
        return s.intersection(ln).length
    for a_, b_ in zip(ts, ts[1:]):
        if b_ - a_ > 1e-5:
            m = (a_ + b_) / 2; w = width(s1, k1, m)
            if w: v += w * width(s2, k2, m) * (b_ - a_)
    return v


def _bb(b):
    _, ax, lo, hi, g = b
    x0, y0, x1, y1 = g.bounds; o = [i for i in range(3) if i != ax]
    r = [None] * 3; r[ax] = (lo, hi); r[o[0]] = (x0, x1); r[o[1]] = (y0, y1)
    return r


def _near(a, b):
    return all(p[0] < q[1] and q[0] < p[1] for p, q in zip(_bb(a), _bb(b)))


def collisions(model, tol_mm=0.1, sol=None):
    """互相穿插的片，體積是紙上 mm³"""
    k = 1000.0 / model.scale; e = tol_mm / k
    bx = [_shrink(b, e) for b in _boxes(model, sol)[0]]
    bx = [b for b in bx if not b[4].is_empty]
    bad = {}
    for i, a in enumerate(bx):
        for b in bx[i + 1:]:
            if a[0] == b[0] or not _near(a, b): continue
            v = _vol(a, b) * k ** 3
            if v > 1e-3: bad[(a[0], b[0])] = bad.get((a[0], b[0]), 0) + v
    return sorted(((round(v, 2), a, b) for (a, b), v in bad.items()), reverse=True)


def _sweep(b, d):
    pid, ax, lo, hi, g = b
    s, i = (1 if d[0] == "+" else -1), AX[d[1]]
    if i == ax:
        return (pid, ax, lo - FAR, hi, g) if s > 0 else (pid, ax, lo, hi + FAR, g)
    k = [j for j in range(3) if j != ax].index(i)
    v = (-s * FAR, 0.0) if k == 0 else (0.0, -s * FAR)
    parts = [g, affinity.translate(g, *v)]
    for q in getattr(g, "geoms", [g]):
        for r in [q.exterior] + list(q.interiors):
            for p1, p2 in zip(r.coords, list(r.coords)[1:]):
                pg = Polygon([p1, p2, (p2[0] + v[0], p2[1] + v[1]), (p1[0] + v[0], p1[1] + v[1])])
                if pg.area > 1e-9: parts.append(pg.buffer(0))
    return pid, ax, lo, hi, unary_union(parts)


def check_order(model, steps, tol_mm=0.1, sol=None):
    """回傳 [(第幾步, 片, 擋住它的片)]；順序漏掉或打錯的片號會丟例外"""
    e = tol_mm * model.scale / 1000.0
    by = {}
    bx, skip = _boxes(model, sol)
    for b in bx: by.setdefault(b[0], []).append(_shrink(b, e))
    listed = [q for ps, _ in steps for q in ((ps,) if isinstance(ps, str) else ps)]
    miss = set(by) - set(listed); extra = set(listed) - set(by) - set(skip)
    if miss or extra or len(listed) != len(set(listed)):
        raise ValueError("順序漏了 %s；沒有這些片 %s；重複 %s" % (sorted(miss), sorted(extra), sorted({q for q in listed if listed.count(q) > 1})))
    done, bad = [], []
    for i, (ps, d) in enumerate(steps, 1):
        ps = (ps,) if isinstance(ps, str) else tuple(ps)
        mine = [b for q in ps for b in by.get(q, [])]
        if d:
            for b in mine:
                sw = _sweep(b, d)
                for c in done:
                    if _near(sw, c) and _vol(sw, c) > 1e-6 and (i, b[0], c[0]) not in bad: bad.append((i, b[0], c[0]))
        done += mine
    return bad
