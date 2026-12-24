# -*- coding: utf-8 -*-
"""Revit 端（pyRevit agent，IronPython，只讀）：依 project.json 的 section.cuts 從開著的模型切剖面 → sect_<名稱>.json（m）。
run_query，workspace = 這個檔所在的資料夾：
    import rv_section_extract as X
    result = X.run(doc, "A")                       # furn=True：模型裡的家具、衛浴也抽（族群很細時會慢）
座標：u 由左到右、z 高程、d 離剖切面多遠（0 = 剖切面，越大越後面）。
cut：剖到的斷面；segs：網格做不出斷面時的交線（sectionkit 會接成面）；faces：後面朝向我們的面，附各頂點深度；edges：欄杆邊線。
kind：mass 實體／ground 地面／glass 玻璃／frame 框料／win 自己建的窗／door 門／rail 欄杆／glassrail 玻璃護欄／furn 家具。
轉折剖面：每一段各切一次，裁到哪一段寬度由 sectionkit 處理。
"""
import json
import math
import os

from pyrevit.api import DB

FT = 0.3048
HERE = os.path.dirname(os.path.abspath(__file__))
VIEW = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}          # 看的方向（往北看 = N）
CATS = [("OST_Walls", "mass"), ("OST_Floors", "mass"), ("OST_Roofs", "mass"), ("OST_Ceilings", "mass"), ("OST_StructuralColumns", "mass"), ("OST_Columns", "mass"),
        ("OST_StructuralFraming", "mass"), ("OST_StructuralFoundation", "mass"), ("OST_Stairs", "mass"), ("OST_Ramps", "mass"), ("OST_GenericModel", "mass"),
        ("OST_Site", "ground"), ("OST_Toposolid", "ground"), ("OST_StairsRailing", "rail"), ("OST_RailingTopRail", "rail"), ("OST_RailingHandRail", "rail"),
        ("OST_Windows", "win"), ("OST_Doors", "door"), ("OST_CurtainWallPanels", "glass"), ("OST_CurtainWallMullions", "frame")]
FURN = [(c, "furn") for c in ("OST_Furniture", "OST_FurnitureSystems", "OST_PlumbingFixtures", "OST_Casework", "OST_SpecialityEquipment")]


def _geo(geo, sol, mesh):
    for g in geo:
        if isinstance(g, DB.Solid):
            if g.Volume > 1e-9:
                sol.append(g)
        elif isinstance(g, DB.Mesh):
            mesh.append(g)
        elif isinstance(g, DB.GeometryInstance):
            _geo(g.GetInstanceGeometry(), sol, mesh)
        elif isinstance(g, DB.GeometryElement):
            _geo(g, sol, mesh)


def _glass(doc, s):
    for f in s.Faces:
        m = doc.GetElement(f.MaterialElementId)
        return m is not None and m.Transparency >= 30
    return False


class Cutter(object):
    def __init__(self, doc, D, at, depth):
        self.doc, (self.dx, self.dy), self.at, self.depth, self.errs = doc, D, at, depth, []
        n = DB.XYZ(self.dx, self.dy, 0)
        self.plane = DB.Plane.CreateByNormalAndOrigin(n, n * (at / FT))      # 保留後面那一半

    def d(self, p):
        return (p.X * self.dx + p.Y * self.dy) * FT - self.at

    def uz(self, p):
        return round((p.X * self.dy - p.Y * self.dx) * FT, 4), round(p.Z * FT, 4)

    def tris(self, meshes, rec, both, glass=False, cut=True):
        """網格：後面的三角形當面，跨過剖切面的取交線"""
        tri, dv = [], []
        for m in meshes:
            for i in range(m.NumTriangles):
                v = [m.get_Triangle(i).get_Vertex(k) for k in range(3)]
                ds = [self.d(q) for q in v]
                if cut and min(ds) < 0 < max(ds):
                    hit = []
                    for a, b in ((0, 1), (1, 2), (2, 0)):
                        if ds[a] * ds[b] < 0:
                            t = ds[a] / (ds[a] - ds[b])
                            hit.append(self.uz(v[a] + (v[b] - v[a]) * t))
                    if len(hit) == 2:
                        rec["segs"].append(hit)
                n = (v[1] - v[0]).CrossProduct(v[2] - v[0])
                k = n.X * self.dx + n.Y * self.dy
                if max(ds) > 0 and min(ds) < self.depth and (k < -1e-9 or (both and k > 1e-9)):
                    tri.append([self.uz(q) for q in v]); dv.append([round(q, 3) for q in ds])
        if tri:
            rec["faces"].append({"tri": tri, "dv": dv, "glass": glass})

    def solid(self, s, rec, kind):
        ds = [self.d(q) for ed in s.Edges for q in ed.AsCurve().Tessellate()]
        if not ds or max(ds) < 1e-4 or min(ds) > self.depth:
            return
        glass = kind == "glass" or (kind in ("rail", "win", "door", "mass") and _glass(self.doc, s))
        if min(ds) < -1e-4:                                               # 跨過剖切面
            try:
                s = DB.BooleanOperationsUtils.CutWithHalfSpace(s, self.plane)
                if s is None or s.Volume < 1e-9:
                    return
            except Exception as ex:                                       # 切不動 → 用三角形
                self.errs.append([rec["id"], str(ex)[:60]])
                self.tris([f.Triangulate() for f in s.Faces], rec, False, glass)
                return
        if kind == "rail" and not glass and any(not isinstance(f, DB.PlanarFace) for f in s.Faces):
            self.tris([f.Triangulate() for f in s.Faces], rec, True, cut=False)      # 圓管：模型裡沒有輪廓邊線，要靠投影的外形，不然扶手會整條消失
            return
        if kind == "rail" and not glass:
            for ed in s.Edges:
                q = list(ed.AsCurve().Tessellate())
                e = [self.d(k) for k in q]
                rec["edges"].append({"d": round(max(0.0, min(e)), 3), "cut": max(e) < 2e-4, "pts": [self.uz(k) for k in q]})
            return
        for f in s.Faces:
            if not isinstance(f, DB.PlanarFace):
                self.tris([f.Triangulate()], rec, False, glass, cut=False)
                continue
            n = f.FaceNormal
            k = n.X * self.dx + n.Y * self.dy
            if k > -0.02:
                continue
            lps, dv = [], []
            for cl in f.GetEdgesAsCurveLoops():
                pts = []
                for c in cl:
                    pts += list(c.Tessellate())[:-1]
                if len(pts) >= 3:
                    lps.append([self.uz(q) for q in pts]); dv.append([round(self.d(q), 3) for q in pts])
            if not lps:
                continue
            if k < -0.999 and abs(dv[0][0]) < 2e-3:
                rec["cut"].append({"loops": lps, "glass": glass})
            elif min(dv[0]) < self.depth:
                rec["faces"].append({"loops": lps, "dv": dv, "glass": glass})


def segments(c):
    """section.cuts.<名稱>.line（平面上的剖線，兩點或轉折）＋ look → [(看的方向, 剖切面位置, [u0, u1] 或 None)]"""
    D = VIEW[c["look"]] if c["look"] in VIEW else c["look"]
    n = math.hypot(D[0], D[1])
    D = (D[0] / n, D[1] / n)
    dep, u = lambda p: p[0] * D[0] + p[1] * D[1], lambda p: p[0] * D[1] - p[1] * D[0]
    legs = [(a, b) for a, b in zip(c["line"], c["line"][1:]) if abs(u(a) - u(b)) > 0.01]
    for a, b in legs:
        assert abs(dep(a) - dep(b)) < 0.01, "剖線的每一段要跟看的方向垂直（轉折處的短線跟看的方向平行）"
    out = [[dep(a), sorted((u(a), u(b)))] for a, b in legs]
    out.sort(key=lambda s: s[1][0])
    out[0][1][0], out[-1][1][1] = -1e4, 1e4                                # 頭尾不裁：剖線畫短了也不會切掉房子
    return D, out


def run(doc, name="A", furn=False, out=None):
    cfg = json.loads(open(os.path.join(HERE, "project.json"), "rb").read().decode("utf-8"))
    want = cfg.get("revit", {}).get("doc")
    assert not want or doc.Title == want, "Revit open document is not the one in project.json"
    c = cfg["section"]["cuts"][name]
    D, segs = segments(c)
    depth = float(c.get("depth", 8.0))
    opt = DB.Options()
    opt.DetailLevel = DB.ViewDetailLevel.Fine
    data, stats, errs = [], {}, []
    for at, ur in segs:
        X, recs = Cutter(doc, D, at, depth), []
        for cname, kind0 in CATS + (FURN if furn else []):
            bic = getattr(DB.BuiltInCategory, cname, None)
            if bic is None:
                continue
            for e in DB.FilteredElementCollector(doc).OfCategory(bic).WhereElementIsNotElementType():
                if isinstance(e, DB.Wall) and e.CurtainGrid is not None:
                    continue                                                  # 帷幕牆本身；嵌板、豎框另外抽
                bb = e.get_BoundingBox(None)
                if bb is None:
                    continue
                ds = [X.d(DB.XYZ(x, y, 0)) for x in (bb.Min.X, bb.Max.X) for y in (bb.Min.Y, bb.Max.Y)]
                if max(ds) < 1e-4 or min(ds) > depth:
                    continue
                p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
                tag = (p.AsString() or u"") if p else u""
                geo = e.get_Geometry(opt)
                if geo is None:
                    continue
                sol, mesh = [], []
                _geo(geo, sol, mesh)
                kind = "win" if u":win:" in tag else "ground" if u":site" in tag else kind0
                rec = {"id": int(e.Id.Value), "cat": cname, "kind": kind, "tag": tag, "cut": [], "segs": [], "faces": [], "edges": []}
                for s in sol:
                    X.solid(s, rec, kind)
                if mesh:
                    X.tris(mesh, rec, True)
                if kind == "ground":
                    rec["faces"] = []
                if rec["cut"] or rec["segs"] or rec["faces"] or rec["edges"]:
                    recs.append(rec)
                    stats[cname] = stats.get(cname, 0) + 1
        errs += X.errs
        data.append({"at": at, "u": ur, "elements": recs})
    path = os.path.join(HERE, out or "sect_%s.json" % name)
    with open(path, "w") as fh:
        json.dump({"name": name, "d": list(D), "depth": depth, "line": c["line"], "source": "revit", "segs": data}, fh)
    return {"elements": sum(len(s["elements"]) for s in data), "by_cat": stats, "boolean_failed": errs[:20], "file": os.path.basename(path)}
