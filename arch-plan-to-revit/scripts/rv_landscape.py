# -*- coding: utf-8 -*-
"""景觀量體 → Revit（給渲染 AI 看的替身：畫面裡沒有的東西，AI 不會照位置補，只會亂長）。
資料：project.json 的 "landscape"：
  {"beds": [{"outer": [[x, y], …]}], "trees": [{"c": [x, y], "h": 5.0, "crown": 4.5, "clear": 2.0}], "curb": [0.12, 0.15]}   曲線花圃先打散成短線段
run_modify：import rv_landscape as L; result = L.apply(doc)
"""
import math

from pyrevit.api import DB
from System.Collections.Generic import List

import rvkit as K
from rvkit import ft


def _inset(pts, d):
    """多邊形往內縮 d（逐邊平移求交；花圃夠大時夠用，太尖的角請在資料裡先簡化）"""
    a = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    if a < 0:
        pts = pts[::-1]
    out, n = [], len(pts)
    for i in range(n):
        p, q, r = pts[i - 1], pts[i], pts[(i + 1) % n]
        u, v = [(b[0] - c[0], b[1] - c[1]) for b, c in ((q, p), (r, q))]
        lu, lv = math.hypot(*u), math.hypot(*v)
        n1, n2 = (-u[1] / lu, u[0] / lu), (-v[1] / lv, v[0] / lv)
        k = 1 + n1[0] * n2[0] + n1[1] * n2[1]
        out.append([q[0] + d * (n1[0] + n2[0]) / k, q[1] + d * (n1[1] + n2[1]) / k])
    return out


def _tree(t, trunk, leaf):
    x, y = t["c"]
    h, r, z0 = t["h"], t["crown"] / 2.0, t.get("clear", t["h"] * 0.4)
    ring = [(x + 0.15 * math.cos(k * math.pi / 8), y + 0.15 * math.sin(k * math.pi / 8)) for k in range(16)]
    ry = (h - z0) / 2.0
    c = K.xyz([x, y], z0 + ry)
    top, bot = c + DB.XYZ(0, 0, ft(ry)), c - DB.XYZ(0, 0, ft(ry))
    cl = DB.CurveLoop()
    cl.Append(DB.Line.CreateBound(top, bot))
    cl.Append(DB.Ellipse.CreateCurve(c, ft(ry), ft(r), DB.XYZ(0, 0, -1), DB.XYZ.BasisX, 0, math.pi))
    fr = DB.Frame(c, DB.XYZ.BasisX, DB.XYZ.BasisY, DB.XYZ.BasisZ)
    o = DB.SolidOptions(leaf, DB.ElementId.InvalidElementId)
    try:
        crown = DB.GeometryCreationUtilities.CreateRevolvedGeometry(fr, List[DB.CurveLoop]([cl]), 0, 2 * math.pi, o)
    except Exception:
        cl.Flip()
        crown = DB.GeometryCreationUtilities.CreateRevolvedGeometry(fr, List[DB.CurveLoop]([cl]), 0, 2 * math.pi, o)
    return [K.prism([ring], 0.0, z0 + ry * 0.4, trunk), crown]


def apply(doc):
    S = K.CFG.get("landscape") or {}
    cw, ch = S.get("curb", [0.12, 0.15])

    def fn(rep):
        rep["deleted"] = K.clear(doc, "landscape")
        green, curb, trunk, leaf = [K.mat(doc, k) for k in ("green", "curb", "trunk", "leaf")]
        P = DB.BuiltInCategory.OST_Planting
        for i, b in enumerate(S.get("beds", [])):
            o, inn = b["outer"], b.get("inner") or _inset(b["outer"], cw)
            K.shape(doc, P, [K.prism([o, inn], 0.0, ch, curb), K.prism([inn], 0.0, ch - 0.05, green)], u"bed %d" % i, "landscape:bed")
        for i, t in enumerate(S.get("trees", [])):
            K.shape(doc, P, _tree(t, trunk, leaf), u"tree %d" % i, "landscape:tree")
        rep["beds"], rep["trees"] = len(S.get("beds", [])), len(S.get("trees", []))
    return K.run(doc, "%s landscape" % K.KEY, fn)
