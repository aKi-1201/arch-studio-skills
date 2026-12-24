# -*- coding: utf-8 -*-
"""Revit 端（pyRevit agent，IronPython，只讀）：從開著的模型抽一個立面 → elev_<side>.json（m）。run_query，workspace = 這個檔所在的資料夾：
    import rv_elev_extract as X
    result = X.run(doc, "S")                       # 也可以 X.run(doc, "E", cut=(-40, -16))：只留深度在範圍內的元件
側面 side = 看得到的那一面朝向（S：站在南邊往北看）。u 由左到右、z 高程、d 深度（沿視線的絕對座標，越大越遠）。
faces：朝向觀者的面；edges：欄杆的邊線。kind：mass 不透明實體／glass 帷幕、門窗／glassrail 玻璃護欄（透明）／rail 欄杆。
帷幕豎框、地形、家具、整個在地面以下的元件不抽。自己建的窗（註解含 :win:）標成 win，由 elevkit 換成窗清單的畫法。
"""
import json
import os

from pyrevit.api import DB

FT = 0.3048
HERE = os.path.dirname(os.path.abspath(__file__))
VIEW = {"S": (0, 1), "N": (0, -1), "W": (1, 0), "E": (-1, 0)}
CATS = [("OST_Walls", "mass"), ("OST_Floors", "mass"), ("OST_Roofs", "mass"), ("OST_Ceilings", "mass"), ("OST_StructuralColumns", "mass"), ("OST_Columns", "mass"),
        ("OST_StructuralFraming", "mass"), ("OST_Stairs", "mass"), ("OST_Ramps", "mass"), ("OST_GenericModel", "mass"), ("OST_StairsRailing", "rail"),
        ("OST_RailingTopRail", "rail"), ("OST_RailingHandRail", "rail"), ("OST_Windows", "glass"), ("OST_Doors", "glass"), ("OST_CurtainWallPanels", "glass")]


def _solids(geo, out):
    for g in geo:
        if isinstance(g, DB.Solid):
            if g.Volume > 1e-9:
                out.append(g)
        elif isinstance(g, DB.GeometryInstance):
            _solids(g.GetInstanceGeometry(), out)
        elif isinstance(g, DB.GeometryElement):
            _solids(g, out)
    return out


def run(doc, side, cut=None, out=None, glass_min=0.25):
    DX, DY = VIEW[side]
    D = lambda p: (p.X * DX + p.Y * DY) * FT                    # 深度
    U = lambda p: (p.X * DY - p.Y * DX) * FT                    # 由左到右
    r4 = lambda v: round(v, 4)
    opt = DB.Options()
    opt.DetailLevel = DB.ViewDetailLevel.Fine
    recs, stats, errs = [], {}, []
    for cname, kind0 in CATS:
        for e in DB.FilteredElementCollector(doc).OfCategory(getattr(DB.BuiltInCategory, cname)).WhereElementIsNotElementType():
            if isinstance(e, DB.Wall) and e.CurtainGrid is not None:
                continue                                          # 帷幕牆本身；嵌板另外抽
            bb = e.get_BoundingBox(None)
            if bb is None or bb.Max.Z * FT < 0.01:
                continue
            lo, hi = sorted((D(bb.Min), D(bb.Max)))
            if cut and (hi < cut[0] or lo > cut[1]):
                continue
            p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
            tag = (p.AsString() or u"") if p else u""
            geo = e.get_Geometry(opt)
            sols = _solids(geo, []) if geo is not None else []
            if not sols:
                continue
            rec = {"id": int(e.Id.Value), "cat": cname, "kind": "win" if u":win:" in tag else kind0, "tag": tag, "faces": [], "edges": []}
            for s in sols:
                kind = rec["kind"]
                if kind == "rail" and s.Faces.Size and _is_glass(doc, s):
                    kind = "glassrail"
                if kind == "rail":
                    for ed in s.Edges:
                        q = list(ed.AsCurve().Tessellate())
                        if max(k.Z for k in q) > 0:
                            rec["edges"].append({"d": r4(min(D(k) for k in q)), "pts": [(r4(U(k)), r4(k.Z * FT)) for k in q]})
                    continue
                for f in s.Faces:
                    if isinstance(f, DB.PlanarFace):
                        n = f.FaceNormal
                        if n.X * DX + n.Y * DY > -0.02:
                            continue                                  # 背向、側向、水平面看不到
                        lps, dv = [], []
                        for cl in f.GetEdgesAsCurveLoops():
                            pts = []
                            for c in cl:
                                pts += list(c.Tessellate())[:-1]
                            lps.append([(r4(U(k)), r4(k.Z * FT)) for k in pts])
                            dv += [r4(D(k)) for k in pts]
                        fr = {"d": min(dv), "d1": max(dv), "loops": lps}
                    else:                                              # 曲面：三角化，立面只畫合併後的外輪廓
                        try:
                            m = f.Triangulate()
                        except Exception as ex:
                            errs.append([rec["id"], str(ex)[:60]])
                            continue
                        tri, dv = [], []
                        for i in range(m.NumTriangles):
                            v = [m.get_Triangle(i).get_Vertex(k) for k in range(3)]
                            nx = (v[1] - v[0]).CrossProduct(v[2] - v[0])
                            if nx.X * DX + nx.Y * DY < -1e-9:
                                tri.append([(r4(U(k)), r4(k.Z * FT)) for k in v])
                                dv += [r4(D(k)) for k in v]
                        if not tri:
                            continue
                        fr = {"d": min(dv), "d1": max(dv), "tri": tri}
                    if kind == "glassrail":
                        fr["glassrail"] = True
                    rec["faces"].append(fr)
            if rec["faces"] or rec["edges"]:
                recs.append(rec)
                stats[cname] = stats.get(cname, 0) + 1
    path = os.path.join(HERE, out or "elev_%s.json" % side)
    with open(path, "w") as fh:
        json.dump({"side": side, "doc": doc.Title.encode("ascii", "replace"), "source": "revit", "elements": recs}, fh)
    return {"elements": len(recs), "by_cat": stats, "errors": errs[:10], "file": os.path.basename(path)}


def _is_glass(doc, s):
    """欄杆類實體裡，材料透明的 = 玻璃片"""
    for f in s.Faces:
        m = doc.GetElement(f.MaterialElementId)
        return m is not None and m.Transparency >= 30
    return False
