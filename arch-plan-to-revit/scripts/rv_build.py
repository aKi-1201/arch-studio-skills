# -*- coding: utf-8 -*-
"""model.json → Revit，分階段、可重跑（每階段只刪自己上次建的；註解 user:… 的元素不碰）。
run_modify，workspace = revit_work，document = 專案檔名：
    import rv_build as B
    result = B.stage(doc, "levels")
依序：levels → structure（柱牆板）→ openings → stairs → rails → beams → site。每階段做完看圖再往下。
"""
import math

from pyrevit.api import DB
from System.Collections.Generic import List

import rvkit as K
from rvkit import _u, ft, xyz, FT, RV

BIP, BIC = DB.BuiltInParameter, DB.BuiltInCategory


def _prefix(s):
    return u"%s %s" % (K.KEY.upper(), s)


def stage(doc, name):
    M = K.load("model.json")
    fn = {"levels": levels, "structure": structure, "openings": openings, "stairs": stairs, "rails": rails, "beams": beams, "site": site}[name]
    return K.run(doc, "%s %s" % (K.KEY, name), lambda rep: fn(doc, M, rep))


# ------------------------------------------------------------ 1 標高
def levels(doc, M, rep):
    levs = K.levels(doc)
    taken = dict((l.Name, l) for l in levs.values())
    want = sorted(((round(z, 3), n) for n, z in M["levels"].items()))
    zs = set(z for z, _ in want)
    for z, n in want:                                   # 名稱被別的高程佔用（樣板預設的 FL2 之類）→ 先改名讓開
        if n in taken and round(taken[n].Elevation * FT, 3) != z:
            taken[n].Name = n + u" (old)"
    vft = [v for v in K.types(doc, DB.ViewFamilyType) if v.ViewFamily == DB.ViewFamily.FloorPlan][0]
    have = set(v.GenLevel.Id.Value for v in K.types(doc, DB.ViewPlan) if not v.IsTemplate and v.ViewType == DB.ViewType.FloorPlan and v.GenLevel)
    names = set(v.Name for v in K.types(doc, DB.ViewPlan))
    rep["created"], rep["views"] = 0, 0
    for z, n in want:
        L = levs.get(z)
        if L is None:
            L = DB.Level.Create(doc, ft(z))
            rep["created"] += 1
        if L.Name != n:
            L.Name = n
        if L.Id.Value not in have:
            v = DB.ViewPlan.Create(doc, vft.Id, L.Id)
            if n not in names:
                v.Name = n
            rep["views"] += 1
    rep["levels"] = [(l.Name, z) for z, l in sorted(K.levels(doc).items())]
    rep["not_in_project"] = [l.Name for z, l in K.levels(doc).items() if z not in zs]      # 樣板多出來的標高：告訴使用者，不自己刪


# ------------------------------------------------------------ 2 柱、牆、板
def _layered(t, width, m):
    """只留一層結構層、指定厚度與材料"""
    cs = t.GetCompoundStructure()
    ls = cs.GetLayers()
    core = [i for i in range(cs.LayerCount) if cs.GetLayerFunction(i) == DB.MaterialFunctionAssignment.Structure]
    lay = ls[core[0] if core else 0]
    lay.Width = ft(width)
    lay.MaterialId = m
    cs.SetLayers(List[DB.CompoundStructureLayer]([lay]))
    cs.SetNumberOfShellLayers(DB.ShellLayerType.Exterior, 0)
    cs.SetNumberOfShellLayers(DB.ShellLayerType.Interior, 0)
    t.SetCompoundStructure(cs)


def _basic(doc, cls, src_name):
    """拿來複製的來源類型：project.json 指定的 → 否則找第一個有一般構造層的"""
    if src_name:
        t = K.type_named(doc, cls, src_name)
        if t is not None:
            return t
    ok = []
    for t in K.types(doc, cls):
        if cls is DB.WallType and t.Kind != DB.WallKind.Basic:
            continue
        if cls is DB.FloorType and t.IsFoundationSlab:
            continue
        cs = t.GetCompoundStructure()
        if cs is not None and cs.LayerCount >= 1 and cs.IsVerticallyHomogeneous():      # IsVerticallyCompound 對一般牆也是 True，不能用來判斷
            ok.append((cs.LayerCount, t.Id.Value, t))
    if ok:
        return min(ok)[2]                                # 層數最少的（樣板的「通用」）
    raise ValueError("no usable source type for " + cls.__name__)


def _type(doc, cls, name, width, m, src):
    t = K.type_named(doc, cls, name)
    if t is None:
        t = _basic(doc, cls, src).Duplicate(name)
        _layered(t, width, m)
    return t


def _symbol(doc, bic, fam, params, w, d, name):
    """柱、梁族群：族群名稱開頭＋兩個尺寸參數。樣板沒有載入族群 → 回 None，改用實體代替"""
    if not fam:
        return None
    syms = [s for s in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(bic) if s.FamilyName.startswith(fam)]
    if not syms:
        return None
    s = [x for x in syms if K.nm(x) == name]
    s = s[0] if s else syms[0].Duplicate(name)
    ps = [s.LookupParameter(p) for p in params]
    if None in ps:
        raise ValueError(u"family parameter names in project.json do not exist".encode("ascii"))
    ps[0].Set(ft(w)); ps[1].Set(ft(d))
    if not s.IsActive:
        s.Activate()
    return s


def structure(doc, M, rep):
    levs = K.levels(doc)
    conc, prt = K.mat(doc, "concrete"), K.mat(doc, "partition")
    for st in ("cols", "walls", "floors"):
        rep["deleted_" + st] = K.clear(doc, st)
    doc.Regenerate()
    fail, skip = [], 0
    # 柱
    keep = K.user_boxes(doc, BIC.OST_StructuralColumns)
    n = 0
    for c in M["columns"]:
        x, y = c["c"]
        if K.blocked([x - c["w"] / 2, y - c["d"] / 2, c["zb"], x + c["w"] / 2, y + c["d"] / 2, c["zt"]], keep):
            skip += 1
            continue
        s = _symbol(doc, BIC.OST_StructuralColumns, RV.get("column_family"), RV.get("column_params", []), c["w"], c["d"], _prefix(u"%dx%d" % (round(c["w"] * 100), round(c["d"] * 100))))
        if s is None:
            q = [(x - c["w"] / 2, y - c["d"] / 2), (x + c["w"] / 2, y - c["d"] / 2), (x + c["w"] / 2, y + c["d"] / 2), (x - c["w"] / 2, y + c["d"] / 2)]
            K.shape(doc, BIC.OST_StructuralColumns, [K.prism([q], c["zb"], c["zt"] - c["zb"], conc)], _prefix(u"column"), "cols")
            rep["columns_as_shapes"] = True
        else:
            (bl, bo), (tl, to) = K.level_off(levs, c["zb"]), K.level_off(levs, c["zt"])
            e = doc.Create.NewFamilyInstance(xyz(c["c"], c["zb"]), s, bl, DB.Structure.StructuralType.Column)
            e.get_Parameter(BIP.FAMILY_TOP_LEVEL_PARAM).Set(tl.Id)
            e.get_Parameter(BIP.FAMILY_BASE_LEVEL_OFFSET_PARAM).Set(ft(bo))
            e.get_Parameter(BIP.FAMILY_TOP_LEVEL_OFFSET_PARAM).Set(ft(to))
            K.tag(e, "cols")
        n += 1
    rep["columns"] = n
    # 牆
    keep = K.user_boxes(doc, DB.Wall)
    n = 0
    for i, w in enumerate(M["walls"]):
        (ax, ay), (bx, by) = w["a"], w["b"]
        h = w["t"] / 2
        if K.blocked([min(ax, bx) - h, min(ay, by) - h, w["zb"], max(ax, bx) + h, max(ay, by) + h, w["zt"]], keep):
            skip += 1
            continue
        rc = w["kind"] == "rc"
        wt = _type(doc, DB.WallType, _prefix(u"%s %gcm" % (u"RC" if rc else _u(u"隔間"), round(w["t"] * 100, 1))), w["t"], conc if rc else prt, RV.get("wall_src"))
        L, off = K.level_off(levs, w["zb"])
        try:
            e = DB.Wall.Create(doc, DB.Line.CreateBound(xyz(w["a"], w["zb"] - off), xyz(w["b"], w["zb"] - off)), wt.Id, L.Id, ft(w["zt"] - w["zb"]), ft(off), False, rc)
            e.get_Parameter(BIP.WALL_KEY_REF_PARAM).Set(0)                    # 定位線 = 牆中心線
            K.tag(e, "walls")
            n += 1
        except Exception as ex:
            fail.append(["wall", i, str(ex)[:80]])
    rep["walls"] = n
    # 板
    keep = K.user_boxes(doc, DB.Floor)
    n = 0
    for i, f in enumerate(M["floors"]):
        xs, ys = [p[0] for p in f["outer"]], [p[1] for p in f["outer"]]
        if K.blocked([min(xs), min(ys), f["z"] - f["t"], max(xs), max(ys), f["z"]], keep):
            skip += 1
            continue
        ftp = _type(doc, DB.FloorType, _prefix(_u(u"樓板 ") + u"%gcm" % round(f["t"] * 100, 1)), f["t"], conc, RV.get("floor_src"))
        L, off = K.level_off(levs, f["z"])
        try:
            z = L.Elevation * FT
            e = DB.Floor.Create(doc, List[DB.CurveLoop]([K.loop([xyz(p, z) for p in r]) for r in [f["outer"]] + f["holes"]]), ftp.Id, L.Id)
            e.get_Parameter(BIP.FLOOR_HEIGHTABOVELEVEL_PARAM).Set(ft(off))
            K.tag(e, "floors")
            n += 1
        except Exception as ex:
            fail.append(["floor", i, f["z"], f["area"], str(ex)[:80]])
    rep["floors"], rep["skipped_user"], rep["fail"] = n, skip, fail[:15]


# ------------------------------------------------------------ 3 開口（門洞；門扇族群等使用者決定再放）
def openings(doc, M, rep):
    walls = K.tagged(doc, "walls")
    ids = set(w.Id.Value for w in walls)
    mine = K.load("door_openings.json") if _exists("door_openings.json") else []
    old = [K.eid(i) for i in mine if isinstance(doc.GetElement(K.eid(i)), DB.Opening) and doc.GetElement(K.eid(i)).Host.Id.Value in ids]   # 只刪自己開在自己牆上的；使用者保留的牆，門洞跟著留
    if old:
        doc.Delete(K.ids_list(old))
    rep["deleted"], rep["made"], rep["fail"], new = len(old), 0, [], []
    for i, o in enumerate(M["openings"]):
        p, zb = xyz(o["c"], 0), o["zb"]
        best = None
        for w in walls:
            c = w.Location.Curve
            if not isinstance(c, DB.Line):
                continue
            a, b, bb = c.GetEndPoint(0), c.GetEndPoint(1), w.get_BoundingBox(None)
            if not (bb.Min.Z * FT - 0.02 <= zb < bb.Max.Z * FT - 0.02):
                continue
            a, b = DB.XYZ(a.X, a.Y, 0), DB.XYZ(b.X, b.Y, 0)
            d = DB.Line.CreateBound(a, b).Distance(p) * FT
            if d < 0.05 and (best is None or d < best[0]):
                best = (d, w, (b - a).Normalize())
        if best is None:
            rep["fail"].append([i, "no wall (or the wall belongs to the user)"])
            continue
        _, w, u = best
        z0 = zb + o["sill"]
        try:
            op = doc.Create.NewOpening(w, p - u * ft(o["w"] / 2) + DB.XYZ(0, 0, ft(z0)), p + u * ft(o["w"] / 2) + DB.XYZ(0, 0, ft(z0 + o["h"])))
            new.append(int(op.Id.Value))
            rep["made"] += 1
        except Exception as ex:
            rep["fail"].append([i, str(ex)[:80]])
    K.dump("door_openings.json", new)
    rep["fail"] = rep["fail"][:15]


def _exists(name):
    import os
    return os.path.exists(os.path.join(K.HERE, name))


# ------------------------------------------------------------ 4 樓梯（DirectShape，類別＝樓梯：剖面、立面看得到正確踏階；不能用樓梯工具編輯）
WAIST = 0.15


def _flight(f, m):
    n, t, rh, z0 = f["n"], f["tread"], f["rh"], f["z0"]
    u, v = f["dir"], (-f["dir"][1], f["dir"][0])
    sx, sy = f["start"][0] - v[0] * f["width"] / 2, f["start"][1] - v[1] * f["width"] / 2
    prof = [(0.0, z0)]
    for k in range(n):
        prof.append((k * t, z0 + (k + 1) * rh))
        if k < n - 1:
            prof.append(((k + 1) * t, z0 + (k + 1) * rh))
    d = WAIST * math.sqrt(1 + (rh / t) ** 2) + rh             # 踢面底角到梯板底的垂直厚
    e = (n - 1) * t + 0.05                                    # 最後一級往平台多 5 cm，輪廓才不會在踢面上折返
    if n * rh - d < 0.02:                                     # 級數很少的台階：直接做成實心
        prof += [(e, z0 + n * rh), (e, z0)]
    else:
        prof += [(e, z0 + n * rh), (e, z0 + n * rh - d), ((d - rh) * t / rh, z0)]    # 梯板底斜到起步樓板
    pts = [DB.XYZ(ft(sx + u[0] * s), ft(sy + u[1] * s), ft(z)) for s, z in prof]
    return K.extrude([K.loop(pts)], DB.XYZ(v[0], v[1], 0), f["width"], m)


def stairs(doc, M, rep):
    rep["deleted"], rep["fail"] = K.clear(doc, "stairs"), []
    m = K.mat(doc, "concrete")
    t = float(K.CFG.get("slab_t", 0.18))
    n = 0
    for kind, it in [("flight", f) for f in M["flights"]] + [("landing", l) for l in M["landings"]]:
        try:
            s = _flight(it, m) if kind == "flight" else K.prism([it["pts"]], it["z"] - t, t, m)
            K.shape(doc, BIC.OST_Stairs, [s], _prefix(u"%s %s" % (kind, it.get("group", ""))), "stairs")
            n += 1
        except Exception as ex:
            rep["fail"].append([kind, it.get("group"), str(ex)[:80]])
    rep["made"] = n


# ------------------------------------------------------------ 5 欄杆
# 水平：bar = Revit 原生欄杆（可編輯）；glass = 一片一片玻璃＋夾具＋扶手（DirectShape，尺寸剛好分滿，不會在端點留 30 cm 空隙）
# 沿梯：Revit 沒有掛在樓梯上的欄杆只收水平路徑 → 斜的做成實體（扶手＋欄杆柱）
def _rail_h():
    return float(K.CFG.get("rail_h", 1.10))


def _stair_rail(p, q, m, gap=0.12):
    H = _rail_h()
    L = math.hypot(q[0] - p[0], q[1] - p[1])
    out = [K.bar([p[0], p[1], p[2] + H], [q[0], q[1], q[2] + H], 0.05, 0.05, m)]
    n = max(1, int(round(L / gap)))
    for k in range(n + 1):
        s = min(max(k / float(n), 0.0125 / L), 1 - 0.0125 / L)
        x, y, z = [p[i] + (q[i] - p[i]) * s for i in range(3)]
        r = 0.0125
        out.append(K.prism([[(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)]], z, H - 0.05, m))
    return out


def _glass_rail(pts, z, glass, steel, pmax=1.20, gap=0.02):
    H, out = _rail_h(), []
    for a, b in zip(pts, pts[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 0.15:
            continue
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = int(math.ceil(L / pmax))
        w = (L - gap * (n + 1)) / n
        P = lambda s, zz: [a[0] + u[0] * s, a[1] + u[1] * s, zz]
        out.append(K.bar(P(0, z + H), P(L, z + H), 0.05, 0.04, steel))
        for k in range(n):
            s = gap + k * (w + gap)
            out.append(K.bar(P(s, z + H - 0.06), P(s + w, z + H - 0.06), 0.012, H - 0.14, glass))
            for c in (s + w * 0.2, s + w * 0.8):                       # 夾具
                out.append(K.bar(P(c - 0.03, z + 0.14), P(c + 0.03, z + 0.14), 0.05, 0.14, steel))
    return out


def rails(doc, M, rep):
    rep["deleted"], rep["fail"] = K.clear(doc, "rails"), []
    levs = K.levels(doc)
    steel, glass = K.mat(doc, "steel"), K.mat(doc, "glass")
    RT = DB.Architecture.RailingType
    rt = None
    if [r for r in M["rails"] if r["style"] != "glass"]:
        rt = K.type_named(doc, RT, RV["rail_src"]) if RV.get("rail_src") else (K.types(doc, RT) or [None])[0]
    rep["bar"] = rep["glass"] = rep["stair"] = 0
    for i, r in enumerate(M["rails"]):
        try:
            if r["style"] == "glass" or rt is None:
                K.shape(doc, BIC.OST_StairsRailing, _glass_rail(r["pts"], r["z"], glass, steel), _prefix(u"glass rail"), "rails:glass")
                rep["glass"] += 1
            else:
                L, off = K.level_off(levs, r["z"])
                cl = DB.CurveLoop()
                for a, b in zip(r["pts"], r["pts"][1:]):
                    cl.Append(DB.Line.CreateBound(xyz(a, r["z"] - off), xyz(b, r["z"] - off)))
                e = DB.Architecture.Railing.Create(doc, cl, rt.Id, L.Id)
                p = e.get_Parameter(BIP.STAIRS_RAILING_HEIGHT_OFFSET)
                if p is not None and not p.IsReadOnly:
                    p.Set(ft(off))
                K.tag(e, "rails:bar")
                rep["bar"] += 1
        except Exception as ex:
            rep["fail"].append(["rail", i, str(ex)[:80]])
    for f in M["flights"]:
        u, v = f["dir"], (-f["dir"][1], f["dir"][0])
        run = (f["n"] - 1) * f["tread"]
        for side in f.get("rails", ""):
            k = (f["width"] / 2 - 0.04) * (1 if side == "L" else -1)
            a = [f["start"][0] + v[0] * k, f["start"][1] + v[1] * k, f["z0"] + f["rh"]]
            b = [a[0] + u[0] * run, a[1] + u[1] * run, f["z0"] + f["n"] * f["rh"]]
            try:
                K.shape(doc, BIC.OST_StairsRailing, _stair_rail(a, b, steel), _prefix(u"stair rail"), "rails:stair")
                rep["stair"] += 1
            except Exception as ex:
                rep["fail"].append(["stair rail", f.get("group"), str(ex)[:80]])


# ------------------------------------------------------------ 6 梁
def beams(doc, M, rep):
    rep["deleted"], rep["made"], rep["fail"] = K.clear(doc, "beams"), 0, []
    levs = K.levels(doc)
    keep = K.user_boxes(doc, BIC.OST_StructuralFraming)
    for i, b in enumerate(M["beams"]):
        (ax, ay), (bx, by) = b["a"], b["b"]
        h = b["w"] / 2
        if K.blocked([min(ax, bx) - h, min(ay, by) - h, b["z"] - b["d"], max(ax, bx) + h, max(ay, by) + h, b["z"]], keep):
            rep["skipped_user"] = rep.get("skipped_user", 0) + 1
            continue
        s = _symbol(doc, BIC.OST_StructuralFraming, RV.get("beam_family"), RV.get("beam_params", []), b["w"], b["d"],
                    _prefix(u"%s %dx%d" % (_u(u"大梁") if b["kind"] == "girder" else _u(u"小梁"), round(b["w"] * 100), round(b["d"] * 100))))
        try:
            if s is None:
                K.shape(doc, BIC.OST_StructuralFraming, [K.bar([ax, ay, b["z"]], [bx, by, b["z"]], b["w"], b["d"], K.mat(doc, "concrete"))], _prefix(u"beam"), "beams")
                rep["beams_as_shapes"] = True
            else:
                L, off = K.level_off(levs, b["z"])
                e = doc.Create.NewFamilyInstance(DB.Line.CreateBound(xyz(b["a"], b["z"]), xyz(b["b"], b["z"])), s, L, DB.Structure.StructuralType.Beam)
                for bip, val in ((BIP.Z_JUSTIFICATION, int(DB.Structure.ZJustification.Top)), (BIP.Y_JUSTIFICATION, int(DB.Structure.YJustification.Center))):
                    p = e.get_Parameter(bip)                                # 梁頂 = 樓板頂
                    if p is not None and not p.IsReadOnly:
                        p.Set(val)
                for bip in (BIP.STRUCTURAL_BEAM_END0_ELEVATION, BIP.STRUCTURAL_BEAM_END1_ELEVATION):
                    p = e.get_Parameter(bip)
                    if p is not None and not p.IsReadOnly:
                        p.Set(ft(off))
                K.tag(e, "beams")
            rep["made"] += 1
        except Exception as ex:
            rep["fail"].append([i, b["line"], b["z"], str(ex)[:80]])


# ------------------------------------------------------------ 7 基地地面、道路
def site(doc, M, rep):
    rep["deleted"], rep["fail"] = K.clear(doc, "site"), []
    levs = K.levels(doc)
    S = M["site"]
    for key, src in (("ground", RV.get("topo_ground")), ("roads", RV.get("topo_road"))):
        rep[key] = 0
        tt = K.type_named(doc, DB.ToposolidType, src) if src else None
        for g in S.get(key, []):
            rings = [g["outer"]] + g["holes"]
            try:
                if tt is not None:
                    L, off = K.level_off(levs, 0.0)
                    e = DB.Toposolid.Create(doc, List[DB.CurveLoop]([K.loop([xyz(p, 0.0) for p in r]) for r in rings]), tt.Id, L.Id)
                    K.tag(e, "site")
                else:                                                      # 沒指定地形類型 → 30 cm 厚的地面實體，渲染、立面夠用
                    K.shape(doc, BIC.OST_Site, [K.prism(rings, -0.30, 0.30 if key == "ground" else 0.28, K.mat(doc, "ground" if key == "ground" else "road"))], _prefix(key), "site")
                rep[key] += 1
            except Exception as ex:
                rep["fail"].append([key, str(ex)[:80]])
