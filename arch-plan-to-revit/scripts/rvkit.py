# -*- coding: utf-8 -*-
"""Revit 端共用（pyRevit agent，IronPython 2.7）。跟 project.json、model.json 放在同一個 revit_work/，run_* 的 workspace 指向這個資料夾。

IronPython 注意：
- workspace 模組裡的中文字串會被當 latin-1 → 一律包 _u(u"中文")；從 JSON 讀進來的中文沒問題
- 元素編號是 long → 存 JSON 前轉 int；用編號取元素寫 DB.ElementId(Int64(i))
- 沒有 f-string；寫檔用 unicode(json.dumps(...))
"""
import io
import json
import os

from pyrevit.api import DB
from System import Int64
from System.Collections.Generic import List

HERE = os.path.dirname(os.path.abspath(__file__))
FT = 0.3048


def _u(s):
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def load(name):
    with io.open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.loads(f.read())


def dump(name, obj):
    with io.open(os.path.join(HERE, name), "w", encoding="utf-8") as f:
        f.write(unicode(json.dumps(obj)))          # noqa: F821  （IronPython 內建）


CFG = load("project.json")
RV = CFG.get("revit") or {}
KEY = RV.get("key", "proj")
TAG = u"agent:%s" % KEY                             # 我建的元素：註解 = agent:<key>:<階段>[:…]；重跑只刪自己這個階段的
USER = u"user:"                                     # 使用者自己改過、要保留的元素：註解以 user: 開頭 → 永遠不刪、同位置不再建


def guard(doc):
    """只准動專案指定的那個檔（避免改到同時開著的別的專案）"""
    want = RV.get("doc")
    if want and doc.Title.replace(".rvt", "") != want.replace(".rvt", ""):
        raise ValueError((u"active document is '%s', project.json says '%s'" % (doc.Title, want)).encode("ascii", "replace"))


def ft(m):
    return m / FT


def xyz(p, z=0.0):
    return DB.XYZ(ft(p[0]), ft(p[1]), ft(z))


def eid(i):
    return DB.ElementId(Int64(i))


def ids_list(ids):
    return List[DB.ElementId](ids)


def nm(e):
    p = e.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    return (p.AsString() if p else None) or DB.Element.Name.GetValue(e)


# ------------------------------------------------------------ 註解標記
def comment(e):
    p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    return (p.AsString() or u"") if p else u""


def set_comment(e, s):
    p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p and not p.IsReadOnly:
        p.Set(s)
        return True
    return False


def tag(e, stage):
    return set_comment(e, u"%s:%s" % (TAG, stage))


def tagged(doc, stage=None):
    """stage 完全相同，或以 stage: 開頭（wins 不會吃到 wins2）"""
    want = TAG + u":" + (stage or u"")
    out = []
    for e in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
        c = comment(e)
        if c and (c == want or c.startswith(want + u":") or (stage is None and c.startswith(TAG + u":"))):
            out.append(e)
    return out


def clear(doc, stage):
    es = [e.Id for e in tagged(doc, stage)]
    if es:
        doc.Delete(ids_list(es))
    return len(es)


def bbox_m(e):
    bb = e.get_BoundingBox(None)
    if bb is None:
        return None
    return [round(v * FT, 3) for v in (bb.Min.X, bb.Min.Y, bb.Min.Z, bb.Max.X, bb.Max.Y, bb.Max.Z)]


KEEP = "user_keep.json"                             # 使用者搬走、刪掉的元素「原本的位置」（rv_guard.protect 寫入）：不在原位補建


def user_boxes(doc, cls_or_cat):
    """同類別裡不能再建東西的範圍：使用者保留的元素（user:…）＋他搬走或刪掉的原位置"""
    bic = {DB.Wall: DB.BuiltInCategory.OST_Walls, DB.Floor: DB.BuiltInCategory.OST_Floors}.get(cls_or_cat, cls_or_cat)
    out = [bbox_m(e) for e in DB.FilteredElementCollector(doc).OfCategory(bic).WhereElementIsNotElementType() if comment(e).startswith(USER)]
    if os.path.exists(os.path.join(HERE, KEEP)):
        name = DB.Category.GetCategory(doc, bic).Name
        out += [k["box"] for k in load(KEEP) if k["cat"] == name]
    return [b for b in out if b]


def blocked(b, keep, pad=0.05):
    """b（m，x0 y0 z0 x1 y1 z1）跟某個保留範圍「互相」重疊過半 → 同一個東西，不建。
    兩邊都要過半：只看一邊的話，跟保留牆垂直相交的牆、大板裡的小板都會被誤擋。"""
    for k in keep:
        rb = rk = 1.0
        for i in range(3):
            ov = max(0.0, min(b[i + 3], k[i + 3]) - max(b[i], k[i]) + 2 * pad)
            rb *= min(1.0, ov / (b[i + 3] - b[i] + 2 * pad))
            rk *= min(1.0, ov / (k[i + 3] - k[i] + 2 * pad))
        if rb > 0.5 and rk > 0.5:
            return True
    return False


# ------------------------------------------------------------ 交易
class Swallow(DB.IFailuresPreprocessor):
    """警告記下來後消掉；有預設解法的錯誤（例如「無法保持接合元素」→ 取消接合）用預設解法。
    沒有這個，一個接合錯誤就會讓整批退回；dry_run 也看不出來，因為失敗發生在 commit。"""
    def __init__(self):
        self.msgs = []

    def PreprocessFailures(self, fa):
        fixed = False
        for f in fa.GetFailureMessages():
            if f.GetSeverity() == DB.FailureSeverity.Warning:
                self.msgs.append(f.GetDescriptionText())
                fa.DeleteWarning(f)
            elif f.GetSeverity() == DB.FailureSeverity.Error and f.HasResolutions():
                self.msgs.append(u"[resolved] " + f.GetDescriptionText())
                fa.ResolveFailure(f)
                fixed = True
        return DB.FailureProcessingResult.ProceedWithCommit if fixed else DB.FailureProcessingResult.Continue


def run(doc, title, fn):
    """包一個交易：fn(rep) 填報告；例外就整批退回並往外丟"""
    guard(doc)
    rep = {}
    t = DB.Transaction(doc, title)
    t.Start()
    sw = Swallow()
    o = t.GetFailureHandlingOptions()
    o.SetFailuresPreprocessor(sw)
    t.SetFailureHandlingOptions(o)
    try:
        fn(rep)
    except Exception:
        t.RollBack()
        raise
    st = t.Commit()
    if SKIPPED:
        rep["skipped_user_shapes"] = len(SKIPPED)
        del SKIPPED[:]
    rep["committed"] = st == DB.TransactionStatus.Committed
    cnt = {}
    for m in sw.msgs:
        cnt[m] = cnt.get(m, 0) + 1
    rep["warnings"] = sorted(cnt.items(), key=lambda kv: -kv[1])[:8]
    return rep


# ------------------------------------------------------------ 標高、類型、材料
def levels(doc):
    return dict((round(l.Elevation * FT, 3), l) for l in DB.FilteredElementCollector(doc).OfClass(DB.Level))


def level_off(levs, z):
    """(標高, 位移 m)：剛好有就用，沒有就取下面最近的"""
    z = round(z, 3)
    if z in levs:
        return levs[z], 0.0
    below = [k for k in levs if k <= z + 1e-6]
    L = levs[max(below)] if below else levs[min(levs)]
    return L, z - L.Elevation * FT


def types(doc, cls):
    return list(DB.FilteredElementCollector(doc).OfClass(cls))


def type_named(doc, cls, name):
    for t in types(doc, cls):
        if nm(t) == name:
            return t
    return None


def material(doc, name, rgb, transp=0):
    for m in DB.FilteredElementCollector(doc).OfClass(DB.Material):
        if m.Name == name:
            return m.Id
    mid = DB.Material.Create(doc, name)
    m = doc.GetElement(mid)
    m.Color = DB.Color(*rgb)
    m.Transparency = transp
    return mid


def mat(doc, key):
    """專案材料：project.json revit.materials 可改名字、顏色、透明度"""
    base = {"concrete": [_u(u"混凝土"), [200, 200, 198], 0], "partition": [_u(u"隔間"), [235, 235, 232], 0],
            "frame": [_u(u"窗框 深灰"), [70, 72, 75], 0], "glass": [_u(u"玻璃"), [190, 214, 225], 60],
            "steel": [_u(u"鐵件 黑"), [45, 46, 48], 0], "ground": [_u(u"地面"), [196, 192, 184], 0], "road": [_u(u"道路"), [120, 121, 123], 0],
            "green": [_u(u"植栽 綠"), [96, 132, 78], 0], "curb": [_u(u"花台緣"), [205, 205, 200], 0],
            "trunk": [_u(u"樹幹"), [88, 66, 50], 0], "leaf": [_u(u"樹冠"), [110, 150, 85], 0]}
    n, rgb, tr = (RV.get("materials") or {}).get(key) or base[key]
    return material(doc, u"%s %s" % (KEY.upper(), n), rgb, tr)


# ------------------------------------------------------------ 實體（DirectShape 用）
def loop(pts3):
    cl = DB.CurveLoop()
    n = len(pts3)
    for i in range(n):
        a, b = pts3[i], pts3[(i + 1) % n]
        if a.DistanceTo(b) > 0.004:                 # Revit 最短線 ≈ 0.8 mm
            cl.Append(DB.Line.CreateBound(a, b))
    return cl


def extrude(loops, direction, dist_m, m):
    o = DB.SolidOptions(m or DB.ElementId.InvalidElementId, DB.ElementId.InvalidElementId)
    ls = List[DB.CurveLoop](loops)
    try:
        return DB.GeometryCreationUtilities.CreateExtrusionGeometry(ls, direction, ft(dist_m), o)
    except Exception:
        for l in loops:
            l.Flip()
        return DB.GeometryCreationUtilities.CreateExtrusionGeometry(List[DB.CurveLoop](loops), direction, ft(dist_m), o)


def prism(rings, z0, h, m):
    """水平輪廓（外框＋洞，m）往上拉 h"""
    return extrude([loop([xyz(p, z0) for p in r]) for r in rings], DB.XYZ.BasisZ, h, m)


def bar(a, b, w, h, m):
    """a → b（3D，m）的扁桿：水平寬 w、垂直高 h，頂面中線 = a-b（可以是斜的）"""
    import math
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    n = (-dy / L, dx / L)
    q = [DB.XYZ(ft(p[0] - n[0] * w / 2), ft(p[1] - n[1] * w / 2), ft(p[2] - dz)) for p, dz in ((a, h), (b, h), (b, 0), (a, 0))]
    return extrude([loop(q)], DB.XYZ(n[0], n[1], 0), w, m)


def solid_box(solids):
    ps = []
    for s in solids:
        bb = s.GetBoundingBox()                     # 角點在 bb.Transform 的座標系裡
        for x in (bb.Min.X, bb.Max.X):
            for y in (bb.Min.Y, bb.Max.Y):
                for z in (bb.Min.Z, bb.Max.Z):
                    ps.append(bb.Transform.OfPoint(DB.XYZ(x, y, z)))
    c = [[p.X * FT for p in ps], [p.Y * FT for p in ps], [p.Z * FT for p in ps]]
    return [min(v) for v in c] + [max(v) for v in c]


SKIPPED = []


def shape(doc, bic, solids, name, stage):
    cat, cat_bic = DB.ElementId(bic), bic
    if not DB.DirectShape.IsValidCategoryId(cat, doc):
        cat_bic = DB.BuiltInCategory.OST_GenericModel
        cat = DB.ElementId(cat_bic)
    if blocked(solid_box(solids), user_boxes(doc, cat_bic)):
        SKIPPED.append(name)                        # run() 的報告 skipped_user_shapes
        return None
    ds = DB.DirectShape.CreateElement(doc, cat)
    ds.SetShape(List[DB.GeometryObject](solids))
    ds.Name = name
    tag(ds, stage)
    return ds
