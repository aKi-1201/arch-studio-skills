# -*- coding: utf-8 -*-
"""剖面用的家具立面。make(項目, u, z, 資料夾) → (遮擋範圍, 外形線, 內部細線)；外形和細線分開，才能一個灰一個更淡。
種類 k：sofa bed chair stool office_chair table desk round_table tv_unit wardrobe shelf counter fridge wc basin shower bathtub
w = 在剖面上看到的寬；h 可改高度；view = front／side／back；side 時 back = "L"／"R"：靠背、床頭、水箱、靠牆那一側。
尺寸是一般家具的常用值，家具只是尺度參考：位置照平面，樣子不用搶戲。
專案自己的素材（車、人、樹、特別的家具）：給 dxf（專案內的相對路徑）＋ block（沒有就用模型空間）＋ w。
"""
import math
import os

from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

W0 = {"sofa": 2.0, "bed": 2.0, "chair": .45, "stool": .35, "office_chair": .6, "table": 1.4, "desk": 1.2, "round_table": .7, "tv_unit": 1.8, "wardrobe": 1.8, "shelf": 1.2,
      "counter": 2.4, "fridge": .7, "wc": .4, "basin": .55, "shower": .9, "bathtub": 1.6}
DEEP = {"sofa": .85, "bed": 2.0, "chair": .5, "office_chair": .6, "counter": .6, "wc": .68, "basin": .45, "wardrobe": .6, "shelf": .35, "fridge": .7, "tv_unit": .45, "desk": .6}
_cache = {}


def make(f, u, z, folder="."):
    if f.get("dxf"):
        return _block(f, u, z, folder)
    k, view = f.get("k"), f.get("view", "front")
    if k not in W0:
        return None, [], []
    w = f.get("w") or (DEEP.get(k, W0[k]) if view == "side" else W0[k])
    h = f.get("h")
    B, O, F = [], [], []                                                   # 遮擋、外形、細線（局部座標：x 0…w，靠背在 x = 0）
    R = lambda a, b, c, d: B.append(box(a, b, c, d))
    line = lambda *p: F.append(LineString(p))
    legs = lambda xs, t: [line((x, 0), (x, t)) for x in xs]
    if k == "sofa":
        if view == "side":
            B.append(Polygon([(0, .07), (w, .07), (w, .60), (.22, .62), (.22, .82), (0, .82)])); line((.22, .42), (w, .42)); legs((.04, w - .04), .07)
        else:
            a = min(.17, w * .12)
            B.append(Polygon([(0, .07), (w, .07), (w, .62), (w - a, .62), (w - a, .80), (a, .80), (a, .62), (0, .62)])); legs((.05, w - .05), .07)
            if view == "front":
                line((a, .20), (a, .62)); line((w - a, .20), (w - a, .62)); line((a, .43), (w - a, .43))
                n = 2 if w < 2 else 3
                for i in range(1, n):
                    x = a + (w - 2 * a) * i / n
                    line((x, .20), (x, .43)); line((x, .47), (x, .78))
    elif k == "bed":
        if view == "side":
            R(0, .10, w, .48); R(0, 0, .05, .95); line((.05, .26), (w, .26)); legs((w - .05,), .10)
            F.append(LineString([(.08 + .54 * t / 8, .48 + .13 * math.sin(math.pi * t / 8)) for t in range(9)])); line((.70, .52), (w - .02, .50), (w, .30))
        else:
            R(0, .10, w, .95 if view == "front" else .95); legs((.05, w - .05), .10)
            if view == "front":
                line((0, .48), (w, .48)); line((0, .26), (w, .26))
                F.append(LineString([(w / 2 - .3 + .6 * t / 8, .48 + .12 * math.sin(math.pi * t / 8)) for t in range(9)]))
    elif k == "stool":
        R(0, .61, w, .65); line((.05, .61), (.02, 0)); line((w - .05, .61), (w - .02, 0)); line((.035, .3), (w - .035, .3))
    elif k in ("chair", "office_chair"):
        s, t = (.48, .95) if k == "office_chair" else (.45, .86)
        R(0, s - .05, w, s)
        if k == "office_chair":
            R(0 if view == "side" else .04, s + .08, .04 if view == "side" else w - .04, t); line((w / 2, .05), (w / 2, s - .05)); line((.02, .05), (w - .02, .05))
        elif view == "side":
            R(0, 0, .04, t); R(w - .04, 0, w, s)
        else:
            R(0, 0, .03, t); R(w - .03, 0, w, t); R(.03, .62, w - .03, t - .02)
    elif k in ("table", "desk"):
        t = h or .75
        R(0, t - .035, w, t)
        for x in ((.04, w - .09) if k == "table" else (0, w - .03)):
            R(x, 0, x + (.05 if k == "table" else .03), t - .035)
        if k == "desk":
            line((.03, t - .15), (w - .03, t - .15))
    elif k == "round_table":
        t = h or .42
        R(0, t - .03, w, t); R(w / 2 - .025, 0, w / 2 + .025, t - .03); line((w * .25, .01), (w * .75, .01))
    elif k == "tv_unit":
        R(0, .06, w, .45); legs((.03, w - .03), .06)
        if view == "side":
            R(w / 2 - .03, .48, w / 2 + .03, 1.18)
        else:
            tw = min(1.25, w - .3); R(w / 2 - tw / 2, .55, w / 2 + tw / 2, .55 + tw * .5625); line((w / 2, .45), (w / 2, .55))
            n = max(2, round(w / .6)); [line((w * i / n, .06), (w * i / n, .45)) for i in range(1, n)] if view == "front" else 0
    elif k in ("wardrobe", "shelf"):
        t = h or (2.2 if k == "wardrobe" else 1.8)
        R(0, 0, w, t)
        if view == "front":
            n = max(1, math.ceil(w / .5 - 1e-9))
            line((0, .08), (w, .08)); [line((w * i / n, .08), (w * i / n, t)) for i in range(1, n)]
            if k == "wardrobe":
                [line((w * i / n + s, 1.0), (w * i / n + s, 1.2)) for i in range(1, n) for s in (-.03, .03)]
            else:
                [line((0, .08 + (t - .08) * i / 5), (w, .08 + (t - .08) * i / 5)) for i in range(1, 5)]
    elif k == "counter":
        R(0, .10, w, .85) if view != "side" else B.append(Polygon([(0, 0), (w - .05, 0), (w - .05, .10), (w, .10), (w, .85), (0, .85)]))
        line((0, .82), (w, .82))
        if view != "side":
            line((.05, .10), (.05, 0), (w - .05, 0), (w - .05, .10))
        if view == "front":
            n = max(1, round(w / .6)); [line((w * i / n, .10), (w * i / n, .82)) for i in range(1, n)]
    elif k == "fridge":
        R(0, .02, w, h or 1.8)
        if view == "front":
            line((0, 1.15), (w, 1.15)); line((w - .06, .75), (w - .06, 1.05)); line((w - .06, 1.25), (w - .06, 1.45))
    elif k == "wc":
        if view == "side":
            R(0, .42, .18, .80); B.append(Polygon([(.16, .42), (w, .42), (w - .02, .34), (w - .08, .26), (.30, .20), (.28, 0), (.16, 0)]))
        else:
            R(.01, .42, w - .01, .80); B.append(Polygon([(0, .42), (w, .42), (w / 2 + .1, 0), (w / 2 - .1, 0)]))
    elif k == "basin":
        if view == "side":
            B.append(Polygon([(0, .70), (w - .03, .72), (w, .86), (0, .86)])); line((.2, .71), (.2, .55), (0, .5)); line((.06, .86), (.06, .98), (.14, .98))
        else:
            B.append(Polygon([(.04, .72), (w - .04, .72), (w, .86), (0, .86)])); line((w / 2, .72), (w / 2, .5)); line((w / 2, .86), (w / 2, .98)); F.append(LineString(box(.02, 1.1, w - .02, 1.75).exterior.coords))
    elif k == "shower":                                                      # 玻璃：不擋後面
        F.append(LineString([(0, 0), (0, 2.0), (w, 2.0), (w, 0)]))
    elif k == "bathtub":
        R(0, 0, w, .55); line((0, .50), (w, .50))
    sg = -1 if f.get("back", "L") == "R" else 1
    X = lambda p: (u + sg * (p[0] - w / 2), z + p[1])
    B = [Polygon([X(p) for p in b.exterior.coords]) for b in B]
    occ = unary_union(B) if B else None
    if occ is not None:
        O = [LineString(r.coords) for p in getattr(occ, "geoms", [occ]) for r in [p.exterior] + list(p.interiors)]
    return occ, O, [LineString([X(p) for p in l.coords]) for l in F]


def _block(f, u, z, folder):
    """DXF 圖塊 → 寬 w、底邊中點放在 (u, z)。外形 = 所有線圍出來的輪廓"""
    import ezdxf
    from ezdxf import path as epath
    key = (f["dxf"], f.get("block"))
    if key not in _cache:
        p = os.path.join(folder, f["dxf"])
        if not os.path.exists(p):
            print("  ! 素材不在：%s → 不畫（先問使用者要不要下載，不要用自己畫的符號頂替）" % p)
            return None, [], []
        doc, S = ezdxf.readfile(p), []

        def walk(es):
            for e in es:
                if e.dxftype() == "INSERT":
                    walk(e.virtual_entities())
                else:
                    try:
                        S.append([(q.x, q.y) for q in epath.make_path(e).flattening(0.01)])
                    except Exception:
                        pass
        walk(doc.blocks.get(key[1]) if key[1] and key[1] in doc.blocks else doc.modelspace())
        S = [s for s in S if len(s) > 1]
        xs, ys = [p[0] for s in S for p in s], [p[1] for s in S for p in s]
        k = max(xs) - min(xs)
        _cache[key] = [[((x - (max(xs) + min(xs)) / 2) / k, (y - min(ys)) / k) for x, y in s] for s in S]
    w = f["w"] * (-1 if f.get("flip") else 1)
    L = [LineString([(u + x * w, z + y * abs(w)) for x, y in s]) for s in _cache[key]]
    m = unary_union([l.buffer(.03) for l in L]).buffer(.05).buffer(-.075)
    occ = unary_union([Polygon(p.exterior) for p in getattr(m, "geoms", [m])]) if not m.is_empty else None
    rim = occ.boundary.buffer(.03) if occ is not None else None
    if rim is None:
        return None, L, []
    al = unary_union(L)
    g = lambda q: [q] if q.geom_type == "LineString" else [s for s in getattr(q, "geoms", []) if s.geom_type == "LineString"]
    return occ, g(al.intersection(rim)), g(al.difference(rim))
