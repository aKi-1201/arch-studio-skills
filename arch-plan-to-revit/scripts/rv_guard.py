# -*- coding: utf-8 -*-
"""重建前保護使用者的手改。
每次 commit 後：run_query → import rv_guard as G; result = G.snapshot(doc)      記下我建的每個元素
重建之前：      run_query → result = G.diff(doc)                                列出使用者刪了、搬了、加了什麼
使用者說要留的：run_modify → result = G.protect(doc, [ids], "roof")             註解改成 user:<key>:roof，之後不刪、同位置不重建
                diff 裡 deleted_by_user 的編號也放進 ids：記住「這裡是使用者刪的」，不補建。搬過的元素，原位置同樣不補建。
要在 snapshot 之後、重建之前做 protect（原位置從 snapshot.json 讀）。
"""
import os

from pyrevit.api import DB

import rvkit as K

MODEL = [DB.BuiltInCategory.OST_Walls, DB.BuiltInCategory.OST_Floors, DB.BuiltInCategory.OST_Roofs, DB.BuiltInCategory.OST_StructuralColumns, DB.BuiltInCategory.OST_Columns,
         DB.BuiltInCategory.OST_StructuralFraming, DB.BuiltInCategory.OST_Stairs, DB.BuiltInCategory.OST_StairsRailing, DB.BuiltInCategory.OST_Doors, DB.BuiltInCategory.OST_Windows,
         DB.BuiltInCategory.OST_GenericModel, DB.BuiltInCategory.OST_CurtainWallPanels, DB.BuiltInCategory.OST_Ceilings, DB.BuiltInCategory.OST_Toposolid, DB.BuiltInCategory.OST_Site]


def _all(doc):
    out = {}
    for bic in MODEL:
        for e in DB.FilteredElementCollector(doc).OfCategory(bic).WhereElementIsNotElementType():
            b = K.bbox_m(e)
            if b:
                out[str(int(e.Id.Value))] = [e.Category.Name, K.comment(e), b]
    return out


def snapshot(doc):
    K.guard(doc)
    d = _all(doc)
    K.dump("snapshot.json", {"doc": doc.Title, "elements": d})
    return {"elements": len(d), "mine": len([1 for v in d.values() if v[1].startswith(K.TAG)])}


def diff(doc, tol=0.01, show=40):
    K.guard(doc)
    old, new = K.load("snapshot.json")["elements"], _all(doc)
    rec = lambda i, v: [int(i), v[0], v[1], v[2]]
    gone = [rec(i, v) for i, v in old.items() if i not in new]
    add = [rec(i, v) for i, v in new.items() if i not in old]
    moved = [rec(i, v) + [old[i][2]] for i, v in new.items() if i in old and max(abs(a - b) for a, b in zip(v[2], old[i][2])) > tol]
    return {"deleted_by_user": gone[:show], "added_by_user": add[:show], "changed_by_user": moved[:show], "counts": [len(gone), len(add), len(moved)],
            "protected": len([1 for v in new.values() if v[1].startswith(K.USER)])}


def protect(doc, ids, name):
    old = K.load("snapshot.json")["elements"] if os.path.exists(os.path.join(K.HERE, "snapshot.json")) else {}
    keep = K.load(K.KEEP) if os.path.exists(os.path.join(K.HERE, K.KEEP)) else []
    have = set(k["id"] for k in keep)
    keep += [{"id": int(i), "cat": old[str(i)][0], "box": old[str(i)][2], "name": name} for i in ids if str(i) in old and i not in have]

    def fn(rep):
        rep["done"] = [i for i in ids if doc.GetElement(K.eid(i)) is not None and K.set_comment(doc.GetElement(K.eid(i)), u"user:%s:%s" % (K.KEY, name))]
        rep["deleted_kept_empty"] = [i for i in ids if i not in rep["done"] and str(i) in old]
        rep["not_done"] = [i for i in ids if i not in rep["done"] and str(i) not in old]
    rep = K.run(doc, "protect user elements", fn)
    K.dump(K.KEEP, keep)
    return rep
