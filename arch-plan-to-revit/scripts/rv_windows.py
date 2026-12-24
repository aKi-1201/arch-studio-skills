# -*- coding: utf-8 -*-
"""windows.json → Revit：從立面外面往內打射線找到外牆 → 每道重疊的牆開矩形洞 → 窗本體做成 DirectShape（類別：窗）。
為什麼不用窗族群：立面上的分割（直框、橫框、挑高、貼柱）每扇都不同，族群要一種做一個；而且寬窗、跨兩道牆的窗族群放不進去。
run_modify（workspace = revit_work）：
    import rv_windows as W
    result = W.probe(doc)                          # 先查每扇窗打到哪道牆（不改模型）
    result = W.apply(doc)                          # 全部重做；sides=("S",) 只重做南面
資料格式見 references/data-format.md。side = 窗朝向 S/N/W/E（只支援跟局部座標軸平行的外牆）；ray0 = 射線起點（前面有別棟擋住時給）。
"""
from pyrevit.api import DB

import rvkit as K
from rvkit import ft, FT

AX = {"S": (1, 1), "N": (1, -1), "W": (0, 1), "E": (0, -1)}          # side → (法線軸 0=x 1=y, 往內方向)
G = K.CFG.get("window_detail") or {}
FR, MU, GL = G.get("frame", 0.05), G.get("mullion", 0.05), 0.012       # 外框、中框、玻璃厚
INSET, DEPTH = G.get("reveal", 0.10), G.get("depth", 0.07)             # 窗框外緣退外牆面多少（立面的開口陰影就是它）、窗框深


def _load(sides=None):
    return [w for w in K.load("windows.json") if not sides or w["side"] in sides]


def _view3d(doc):
    for v in K.types(doc, DB.View3D):
        if not v.IsTemplate and not v.IsPerspective and not v.IsSectionBoxActive:
            return v
    if not doc.IsModifiable:
        raise ValueError("no plain 3D view without section box; run apply() once or create one")
    vt = [t for t in K.types(doc, DB.ViewFamilyType) if t.ViewFamily == DB.ViewFamily.ThreeDimensional][0]      # 新檔案沒有 3D 視圖 → 建一個，打射線用
    v = DB.View3D.CreateIsometric(doc, vt.Id)
    v.Name = "%s work 3D" % K.KEY.upper()
    doc.Regenerate()
    return v


def _hosts(doc, w, view):
    """(外牆面座標, [(牆, 沿面 a0, a1, z0, z1)])"""
    ax, sg = AX[w["side"]]
    c, zc = (w["a"] + w["b"]) / 2.0, (w["z0"] + w["z1"]) / 2.0
    r0 = w["ray0"] if w.get("ray0") is not None else -sg * 500.0
    o = DB.XYZ(ft(c), ft(r0), ft(zc)) if ax else DB.XYZ(ft(r0), ft(c), ft(zc))
    d = DB.XYZ(0, sg, 0) if ax else DB.XYZ(sg, 0, 0)
    hit = DB.ReferenceIntersector(DB.ElementCategoryFilter(DB.BuiltInCategory.OST_Walls), DB.FindReferenceTarget.Face, view).FindNearest(o, d)
    if hit is None:
        return None, []
    p = hit.GetReference().GlobalPoint
    face, out = (p.Y if ax else p.X) * FT, []
    for wl in K.types(doc, DB.Wall):
        lc = getattr(wl.Location, "Curve", None)
        if not isinstance(lc, DB.Line) or wl.CurtainGrid is not None:
            continue
        q = [((e.X, e.Y) if ax else (e.Y, e.X)) for e in (lc.GetEndPoint(0), lc.GetEndPoint(1))]          # (沿面, 法線)
        if abs(q[0][1] - q[1][1]) > 1e-3 or abs(q[0][1] * FT - (face + sg * wl.Width * FT / 2.0)) > 0.03:
            continue                                                         # 不平行，或外牆面不在同一面
        bb = wl.get_BoundingBox(None)
        a0, a1 = sorted((q[0][0] * FT, q[1][0] * FT))
        z0, z1 = bb.Min.Z * FT, bb.Max.Z * FT
        if a1 > w["a"] + 0.01 and a0 < w["b"] - 0.01 and z1 > w["z0"] + 0.01 and z0 < w["z1"] - 0.01:
            out.append((wl, a0, a1, z0, z1))
    return face, out


def probe(doc, sides=None):
    """裝窗之前先看每扇窗打在哪面牆。已經裝了窗的面不能 probe（射線會穿過洞口）"""
    done = [s for s in (sides or "SNWE") if K.tagged(doc, u"win:" + s)]
    if done:
        return {"already_has_windows": done, "hint": "apply() clears and rebuilds its own windows; its report lists nohost"}
    v = _view3d(doc)
    out = []
    for w in _load(sides):
        face, hs = _hosts(doc, w, v)
        cover = sum((min(w["b"], h[2]) - max(w["a"], h[1])) * (min(w["z1"], h[4]) - max(w["z0"], h[3])) for h in hs)
        out.append({"id": "%s%d" % (w["side"], w["i"]), "name": w["name"], "face": None if face is None else round(face, 3),
                    "walls": [int(h[0].Id.Value) for h in hs], "wall_cover": round(cover / ((w["b"] - w["a"]) * (w["z1"] - w["z0"])), 2)})
    return out                                                                # wall_cover < 0.95：窗有一部分落在牆外（柱、梁、挑空）


def _P(w, face, s, dep, z):
    ax, sg = AX[w["side"]]
    return DB.XYZ(ft(s), ft(face + sg * dep), ft(z)) if ax else DB.XYZ(ft(face + sg * dep), ft(s), ft(z))


def _box(w, face, s0, s1, z0, z1, d0, d1, m):
    ax, sg = AX[w["side"]]
    if sg < 0:
        d0, d1 = d1, d0                                                        # 一律往世界 +x／+y 擠出
    q = [_P(w, face, s0, d0, z0), _P(w, face, s1, d0, z0), _P(w, face, s1, d0, z1), _P(w, face, s0, d0, z1)]
    return K.extrude([K.loop(q)], DB.XYZ(0, 1, 0) if ax else DB.XYZ(1, 0, 0), abs(d1 - d0), m)


def solids(w, face, frame, glass):
    a, b, z0, z1 = w["a"], w["b"], w["z0"], w["z1"]
    d0, d1 = INSET, INSET + DEPTH
    B = lambda *r: _box(w, face, *(r + (d0, d1, frame)))
    out = [B(a, b, z1 - FR, z1), B(a, b, z0, z0 + FR), B(a, a + FR, z0 + FR, z1 - FR), B(b - FR, b, z0 + FR, z1 - FR)]
    for s in w.get("vs", []):
        out.append(B(s - MU / 2, s + MU / 2, z0 + FR, z1 - FR))
    cuts = [a + FR] + [x for s in sorted(w.get("vs", [])) for x in (s - MU / 2, s + MU / 2)] + [b - FR]
    for h in w.get("hs", []):                                                 # 橫框在直框之間分段，避免重疊
        for i in range(0, len(cuts), 2):
            out.append(B(cuts[i], cuts[i + 1], h - MU / 2, h + MU / 2))
    m = (d0 + d1) / 2.0
    out.append(_box(w, face, a + FR, b - FR, z0 + FR, z1 - FR, m - GL / 2, m + GL / 2, glass))
    return out


def apply(doc, sides=None):
    def fn(rep):
        import os
        ops = K.load("win_openings.json") if os.path.exists(os.path.join(K.HERE, "win_openings.json")) else {}
        todo = sides or sorted(set(w["side"] for w in _load()) | set(ops))
        old = []
        for s in todo:
            old += [e.Id for e in K.tagged(doc, u"win:" + s)]
            old += [K.eid(i) for i in ops.get(s, []) if isinstance(doc.GetElement(K.eid(i)), DB.Opening)]
            ops[s] = []
        if old:
            doc.Delete(K.ids_list(old))
        doc.Regenerate()                                                      # 舊洞補起來之後才打射線
        view, frame, glass = _view3d(doc), K.mat(doc, "frame"), K.mat(doc, "glass")
        rep.update({"deleted": len(old), "windows": 0, "openings": 0, "nohost": [], "user_windows": [], "fail": []})
        keep = K.user_boxes(doc, DB.BuiltInCategory.OST_Windows)
        for w in _load(todo):
            key = "%s%d" % (w["side"], w["i"])
            face, hs = _hosts(doc, w, view)
            if not hs:
                rep["nohost"].append(key)
                continue
            sol = solids(w, face, frame, glass)
            if K.blocked(K.solid_box(sol), keep):                             # 使用者搬走或刪掉的窗：洞也不開。要改窗請改 window_spec，圖和模型才會一起改
                rep["user_windows"].append(key)
                continue
            for wl, a0, a1, z0, z1 in hs:
                s0, s1, h0, h1 = max(w["a"], a0), min(w["b"], a1), max(w["z0"], z0), min(w["z1"], z1)
                if s1 - s0 < 0.05 or h1 - h0 < 0.05:
                    continue
                try:
                    ops[w["side"]].append(int(doc.Create.NewOpening(wl, _P(w, face, s0, 0, h0), _P(w, face, s1, 0, h1)).Id.Value))
                    rep["openings"] += 1
                except Exception as ex:
                    rep["fail"].append([key, "opening", str(ex)[:80]])
            try:
                K.shape(doc, DB.BuiltInCategory.OST_Windows, sol, u"%s %s" % (K.KEY.upper(), w["name"]), u"win:%s:%d" % (w["side"], w["i"]))
                rep["windows"] += 1
            except Exception as ex:
                rep["fail"].append([key, "window", str(ex)[:80]])
        K.dump("win_openings.json", ops)
    return K.run(doc, "%s windows" % K.KEY, fn)
