# -*- coding: utf-8 -*-
"""渲染用底圖視圖。run_modify：
    import rv_camera as C
    result = C.eye(doc, "Render SW", eye=[-14, -20, 1.6], frame=[0, 0, 0, 14, 28, 38])            # 人眼透視：鏡頭水平（垂直線不歪），自動把 frame 這個方塊框進畫面
    result = C.eye(doc, "Render lobby", eye=[1, 1, 1.6], az=40, tx=0.9, down=0.5, up=0.45, hide=[牆的編號])   # 室內：自己給方位角與視角
    result = C.iso(doc, "Render unit A", box=[0, 0, 0, 4, 8, 5.2], az=225, el=40)                  # 剖面框裡的等角圖
    result = C.section(doc, "Render cut", box=[…], look="N", dist=6)                               # 一點剖透視（切面在 box 靠近鏡頭的那一面）
接著 capture_view(view="Render SW", width=2400) 出 PNG。長度 m、角度度（0 = +x，逆時針）。
"""
import math

from pyrevit.api import DB

import rvkit as K
from rvkit import ft, xyz, FT

HIDE = ("OST_Levels", "OST_Grids", "OST_SectionBox", "OST_Cameras", "OST_CLines", "OST_Lines", "OST_VolumeOfInterest")
NEAR = 0.3929                                    # 新透視視圖預設近裁剪距離（呎）
KREF = 3.93                                      # 實測（Revit 2027）：裁剪框的 xy 定義在 NEAR/KREF 遠的平面上。別版框不準時，用已知尺寸的方塊重新量


def _view(doc, name, persp):
    old = [v for v in K.types(doc, DB.View3D) if not v.IsTemplate and v.Name == name]
    if old and old[0].IsPerspective == persp:
        return old[0]
    if old:
        name += u" (2)"
        again = [v for v in K.types(doc, DB.View3D) if not v.IsTemplate and v.Name == name]
        if again:
            return again[0]
    vft = [x for x in K.types(doc, DB.ViewFamilyType) if x.ViewFamily == DB.ViewFamily.ThreeDimensional][0]
    v = DB.View3D.CreatePerspective(doc, vft.Id) if persp else DB.View3D.CreateIsometric(doc, vft.Id)
    v.Name = name
    return v


def _look(doc, v, style, shadow, hide):
    """一致的顏色＋淡陰影：每個面照材料原色，AI 才讀得懂哪裡是哪種材料；「擬真」會把天花、背光面壓成黑色"""
    v.DetailLevel = DB.ViewDetailLevel.Fine
    v.DisplayStyle = getattr(DB.DisplayStyle, style)
    v.SunlightIntensity, v.ShadowIntensity = 80, shadow
    for n in HIDE:
        try:
            v.SetCategoryHidden(DB.ElementId(getattr(DB.BuiltInCategory, n)), True)
        except Exception:
            pass
    ids = []
    for i in hide or ():                             # 只在這個視圖藏起來，模型不動
        e = doc.GetElement(K.eid(i))
        if e is None:
            continue
        ids.append(e.Id)
        if isinstance(e, DB.Wall):
            ids += list(e.FindInserts(True, True, True, True))
    ids = [i for i in ids if not doc.GetElement(i).IsHidden(v) and doc.GetElement(i).CanBeHidden(v)]
    if ids:
        v.HideElements(K.ids_list(ids))
    dm = v.GetViewDisplayModel()
    dm.SmoothEdges = True
    v.SetViewDisplayModel(dm)


def _corners(b):
    return [(x, y, z) for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]


def _box3(b):
    bb = DB.BoundingBoxXYZ()
    bb.Min, bb.Max = xyz(b[:2], b[2]), xyz(b[3:5], b[5])
    return bb


def _persp(doc, name, e, az, t, style, shadow, hide, box):
    v = _view(doc, name, True)
    a = math.radians(az)
    v.SetOrientation(DB.ViewOrientation3D(xyz(e, e[2]), DB.XYZ(0, 0, 1), DB.XYZ(math.cos(a), math.sin(a), 0)))
    if box:
        v.SetSectionBox(_box3(box))
    elif v.IsSectionBoxActive:
        v.IsSectionBoxActive = False
    cb, d = v.CropBox, NEAR / KREF
    nb = DB.BoundingBoxXYZ()
    nb.Transform = cb.Transform
    nb.Min, nb.Max = DB.XYZ(t[0] * d, t[2] * d, cb.Min.Z), DB.XYZ(t[1] * d, t[3] * d, -NEAR)
    v.CropBox = nb                                    # 不對稱裁剪 = 移軸鏡頭：鏡頭保持水平、畫面往上長
    v.CropBoxActive, v.CropBoxVisible = True, False
    _look(doc, v, style, shadow, hide)
    return {"id": int(v.Id.Value), "name": v.Name, "eye": e, "az": round(az, 1), "fov_h": round(math.degrees(math.atan(t[1]) - math.atan(t[0])), 1),
            "aspect": round((t[1] - t[0]) / (t[3] - t[2]), 2), "up_tangent": round(t[3], 2)}


def _tan(e, az, pts, margin):
    a = math.radians(az)
    xs, ys = [], []
    for p in pts:
        dx, dy = p[0] - e[0], p[1] - e[1]
        dep = dx * math.cos(a) + dy * math.sin(a)
        if dep < 0.2:
            raise ValueError("frame reaches behind the camera: move the eye back or change az")
        xs.append((dx * math.sin(a) - dy * math.cos(a)) / dep)
        ys.append((p[2] - e[2]) / dep)
    mx = margin * (max(xs) - min(xs))
    my = margin * (max(ys) - min(ys))
    return [min(xs) - mx, max(xs) + mx, min(ys) - my, max(ys) + my]


def eye(doc, name, eye, frame=None, az=None, tx=0.9, down=0.45, up=0.45, margin=0.08, floor=0.35, style="FlatColors", shadow=25, hide=None, box=None):
    """floor：畫面下緣至少留多少地面（往下的 tangent）；up_tangent > 1.6 表示站太近、仰角變形明顯 → 往後退"""
    e = list(eye)
    if frame:
        if az is None:
            az = math.degrees(math.atan2((frame[1] + frame[4]) / 2.0 - e[1], (frame[0] + frame[3]) / 2.0 - e[0]))
        t = _tan(e, az, _corners(frame), margin)
        t[2] = min(t[2], -floor)
    else:
        t = [-tx, tx, -down, up]
    out = {}
    K.run(doc, "render view", lambda rep: out.update(_persp(doc, name, e, az, t, style, shadow, hide, box)))
    return out


def iso(doc, name, box=None, az=225.0, el=35.0, style="FlatColors", shadow=25, hide=None):
    """az = 鏡頭站在哪個方位（225 = 西南）"""
    out = {}

    def fn(rep):
        v = _view(doc, name, False)
        a, b = math.radians(az + 180), math.radians(el)
        f = DB.XYZ(math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), -math.sin(b))
        u = DB.XYZ(math.cos(a) * math.sin(b), math.sin(a) * math.sin(b), math.cos(b))
        c = xyz([(box[0] + box[3]) / 2.0, (box[1] + box[4]) / 2.0], (box[2] + box[5]) / 2.0) if box else DB.XYZ.Zero
        v.SetOrientation(DB.ViewOrientation3D(c - f * 200.0, u, f))
        if box:
            v.SetSectionBox(_box3(box))
        _look(doc, v, style, shadow, hide)
        out.update({"id": int(v.Id.Value), "name": v.Name})
    K.run(doc, "render view", fn)
    return out


def section(doc, name, box, look="N", dist=6.0, eye_h=None, margin=0.04, **kw):
    """look：往哪個方向看（N/S/E/W）；鏡頭在切面外 dist 公尺、眼高 eye_h（預設：下層地板 +1.5）"""
    x0, y0, z0, x1, y1, z1 = box
    cx, cy, h = (x0 + x1) / 2.0, (y0 + y1) / 2.0, z0 + 1.5 if eye_h is None else eye_h
    e, az, face = {"N": ([cx, y0 - dist, h], 90, [x0, y0, z0, x1, y0, z1]), "S": ([cx, y1 + dist, h], 270, [x0, y1, z0, x1, y1, z1]),
                   "E": ([x0 - dist, cy, h], 0, [x0, y0, z0, x0, y1, z1]), "W": ([x1 + dist, cy, h], 180, [x1, y0, z0, x1, y1, z1])}[look]
    out = {}
    t = _tan(e, az, _corners(face), margin)
    K.run(doc, "render view", lambda rep: out.update(_persp(doc, name, e, az, t, kw.get("style", "FlatColors"), kw.get("shadow", 25), kw.get("hide"), box)))
    return out
