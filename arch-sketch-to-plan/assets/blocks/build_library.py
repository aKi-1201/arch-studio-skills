# -*- coding: utf-8 -*-
"""圖塊庫建置：把 _raw/ 裡的來源 DXF（Draftsperson 下載、AutoCAD 內建範例）整理成 library.dxf＋catalog.json。

    python -B -X utf8 build_library.py            （在本資料夾執行；要加新圖塊就改下面的 RECIPES 再跑一次）

為什麼要整理：來源檔的單位很亂（mm、公尺、cm、英吋都有）、插入點不一致、有的一個檔裡擠了十幾個圖塊。
整理後每個圖塊都是：
  - 單位 mm、實際尺寸；圖元在圖層 "0"、顏色與線寬 ByLayer（插入後跟著 INSERT 的圖層走）
  - 插入點與方向跟 cadkit 內建圖塊一致：
      anchor "wall"   = 靠牆邊中點在原點，牆在 +y（馬桶、洗面盆、水槽、爐台、床頭、沙發椅背、洗衣機）
      anchor "center" = 中心在原點，椅背在 +y（椅子、盆栽、浴缸）
RECIPE 欄位：name, 來源檔（相對 _raw/）, block（AutoCAD 檔裡的圖塊名；None = 模型空間）, scale（→ mm）,
            rot（度，讓牆／椅背轉到 +y）, anchor, window（來源座標的裁切框，合集檔用）, 說明
"""
import json
import math
import os

import ezdxf
from ezdxf import bbox
from ezdxf import path as ezpath
from ezdxf.math import Matrix44

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw")
DP = "draftsperson"
AC = "autocad"
DP_URL = "https://blocks.draftsperson.net/download/%s/"
DP_LIC = "Draftsperson.net：個人／教育／商業皆可用、可修改、不必標示；不可轉售或重新上架（re-host）"
AC_LIC = "AutoCAD 2027 內建 DesignCenter 範例（隨 AutoCAD 授權使用；不可散布）"
IN = 25.4

RECIPES = [
    # ---- 衛浴
    dict(name="WC", src=(DP, "toilet-with-cistern-plan-view"), scale=1000, rot=0, anchor="wall", zh="馬桶（含水箱）"),
    dict(name="BASIN", src=(DP, "basin-plan"), scale=1, rot=180, anchor="wall", zh="壁掛洗面盆"),
    dict(name="BATHTUB", src=(DP, "bathtub"), scale=1, rot=0, anchor="center", zh="浴缸（長邊沿 y；用 size= 縮放到實際尺寸）"),
    dict(name="WASHER", src=(DP, "top-load-washing-machine-plan-view"), scale=1, rot=0, anchor="wall", zh="上掀式洗衣機"),
    # ---- 廚房
    dict(name="SINK", src=(DP, "rectangular-sink-with-mixer-tap-plan-view"), scale=1000, rot=0, anchor="wall", zh="單槽水槽＋龍頭"),
    dict(name="COOKTOP", src=(DP, "kitchen-cooktops"), scale=10, rot=-90, anchor="wall", window=(618, 190, 678, 248), zh="四口爐（旋鈕在前緣）"),
    dict(name="COOKTOP2", src=(DP, "kitchen-benchtop-with-two-burner-cooktop-and-double-sink-plan-view"), scale=1000, rot=0, anchor="wall",
         window=(301.67, 167.85, 302.26, 168.30), zh="雙口爐 570×425（從檯面圖塊裁出）"),
    # ---- 臥室、客廳
    dict(name="BED", src=(DP, "single-bed-plan"), scale=1, rot=180, anchor="wall", zh="單人床 900×2000（用 size= 縮放，例 1.2×1.9）"),
    dict(name="SOFA1", src=(DP, "sofa-single-seat"), scale=1, rot=0, anchor="wall", zh="單人沙發"),
    dict(name="SOFA2", src=(DP, "sofa-two-seater"), scale=1, rot=0, anchor="wall", zh="雙人沙發 1200"),
    dict(name="COUCH2", src=(DP, "two-seater-couch"), scale=1, rot=0, anchor="wall", zh="雙人沙發 1600（圓弧椅背）"),
    dict(name="ARMCHAIR", src=(DP, "round-tub-armchair-plan-view"), scale=1000, rot=0, anchor="center", zh="圓背單椅"),
    # ---- 椅子
    dict(name="CHAIR_DINING", src=(DP, "dining-chair-with-slatted-back-plan-view"), scale=1, rot=0, anchor="center", zh="餐椅"),
    dict(name="CHAIR_OFFICE", src=(DP, "office-chair-plan-view"), scale=1, rot=180, anchor="center", zh="辦公椅"),
    dict(name="CHAIR_ARM", src=(DP, "chair-plan-view"), scale=1, rot=0, anchor="center", zh="扶手椅"),
    dict(name="STOOL", src=(DP, "bar-stool-with-curved-backrest-plan-view"), scale=1, rot=180, anchor="center", zh="吧台椅"),
    # ---- 植栽
    dict(name="PLANT", src=(DP, "indoor-pot-plant-plan"), scale=1, rot=0, anchor="center", zh="室內盆栽"),
    # ---- AutoCAD 內建（英制 → mm；美規尺寸偏大）
    dict(name="AC_PLANT", src=(AC, "HomeSpacePlanner"), block="植物 - 橡膠樹或黃蘗", scale=IN, rot=0, anchor="center", zh="大葉盆栽"),
    dict(name="AC_CHAIR_DESK", src=(AC, "HomeSpacePlanner"), block="椅子 - 辦公桌", scale=IN, rot=0, anchor="center", zh="書桌椅（有扶手）"),
    dict(name="AC_LOVESEAT", src=(AC, "HomeSpacePlanner"), block="沙發 - 曲背雙人 5 英呎", scale=IN, rot=0, anchor="wall", zh="雙人沙發 1524（曲背）"),
    dict(name="AC_PIANO", src=(AC, "HomeSpacePlanner"), block="鋼琴 - 小型平式", scale=IN, rot=0, anchor="center", zh="小型平台鋼琴"),
    dict(name="AC_WC", src=(AC, "HouseDesigner"), block="抽水馬桶 (俯視)", scale=IN, rot=0, anchor="wall", zh="馬桶（美規，偏大）"),
    dict(name="AC_LAV_OVAL", src=(AC, "HouseDesigner"), block="洗滌槽 - 橢圓形 (俯視)", scale=IN, rot=0, anchor="center", zh="橢圓洗面盆"),
    dict(name="AC_SINK", src=(AC, "Kitchens"), block="洗滌槽 - 單槽 - 30 英吋 (俯視)", scale=IN, rot=0, anchor="wall", zh="單槽水槽 762（美規）"),
    dict(name="AC_FAUCET", src=(AC, "Kitchens"), block="龍頭 - 單柄 (俯視)", scale=IN, rot=0, anchor="wall", zh="單柄龍頭"),
]

SKIP = {"HATCH", "DIMENSION", "TEXT", "MTEXT", "ATTDEF", "ATTRIB", "LEADER", "MLEADER", "POINT", "SOLID", "WIPEOUT", "IMAGE",
        "VIEWPORT", "TOLERANCE", "ACAD_PROXY_ENTITY"}
NATIVE = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE"}


def flat_entities(ents, depth=0):
    """展開 INSERT，去掉填充／文字／尺寸"""
    for e in ents:
        t = e.dxftype()
        if t == "INSERT":
            if depth < 6:
                try:
                    yield from flat_entities(list(e.virtual_entities()), depth + 1)
                except Exception:
                    pass
        elif t not in SKIP:
            yield e


def center_of(e):
    b = bbox.extents([e])
    return ((b.extmin.x + b.extmax.x) / 2, (b.extmin.y + b.extmax.y) / 2) if b.has_data else None


def build_one(lib, r):
    kind, stem = r["src"]
    doc = ezdxf.readfile(os.path.join(RAW, kind, stem + ".dxf"))
    src = list(doc.blocks[r["block"]]) if r.get("block") else list(doc.modelspace())
    ents = list(flat_entities(src))
    if r.get("window"):
        x0, y0, x1, y1 = r["window"]
        ents = [e for e in ents if (lambda c: c and x0 <= c[0] <= x1 and y0 <= c[1] <= y1)(center_of(e))]
    m = Matrix44.scale(r["scale"], r["scale"], 1) @ Matrix44.z_rotate(math.radians(r["rot"]))
    paths = []                                                # (path, 原生圖元或 None)
    for e in ents:
        try:
            p = ezpath.make_path(e).transform(m)
        except Exception:
            continue
        paths.append((p, e if e.dxftype() in NATIVE else None))
    pts = [v for p, _ in paths for v in p.flattening(0.5)]
    xs, ys = [v.x for v in pts], [v.y for v in pts]
    w, d = max(xs) - min(xs), max(ys) - min(ys)
    cx = (max(xs) + min(xs)) / 2
    oy = max(ys) if r["anchor"] == "wall" else (max(ys) + min(ys)) / 2
    shift = Matrix44.translate(-cx, -oy, 0)
    blk = lib.blocks.new(r["name"])
    att = {"layer": "0", "color": 256, "linetype": "BYLAYER"}
    n = 0
    for p, native in paths:
        if native is not None:
            try:
                c = native.copy()
                c.transform(m @ shift)
                c.dxf.layer, c.dxf.color, c.dxf.linetype = "0", 256, "BYLAYER"
                for a in ("lineweight", "true_color", "thickness", "ltscale"):
                    c.dxf.discard(a)
                blk.add_foreign_entity(c, copy=False)
                n += 1
                continue
            except Exception:
                pass
        for sub in p.transform(shift).sub_paths():            # 舊式 POLYLINE、SPLINE、ELLIPSE → 細分成聚合線（弦高 0.3 mm）
            v = [(q.x, q.y) for q in sub.flattening(0.3)]
            if len(v) > 1:
                blk.add_lwpolyline(v, close=sub.is_closed, dxfattribs=att)
                n += 1
    url = (DP_URL % stem) if kind == DP else r"C:\Program Files\Autodesk\AutoCAD 2027\Sample\zh-TW\DesignCenter\（%s）" % r.get("block")
    return {"w_mm": round(w), "d_mm": round(d), "anchor": r["anchor"], "zh": r["zh"], "entities": n,
            "source": url, "license": DP_LIC if kind == DP else AC_LIC}


def build_ih2(lib):
    """雙口 IH 爐 600×400（skill 自繪，不是下載的）：圓角玻璃面板＋兩個加熱區（雙圈）＋前緣觸控條。anchor wall。"""
    blk = lib.blocks.new("IH2")
    att = {"layer": "0", "color": 256, "linetype": "BYLAYER"}
    w, d, r = 600.0, 400.0, 20.0
    b = math.tan(math.radians(22.5))                         # 90° 圓角的 bulge
    x0, x1, y0, y1 = -w / 2, w / 2, -d, 0.0
    blk.add_lwpolyline([(x0 + r, y0, 0), (x1 - r, y0, b), (x1, y0 + r, 0), (x1, y1 - r, b), (x1 - r, y1, 0), (x0 + r, y1, b),
                        (x0, y1 - r, 0), (x0, y0 + r, b)], format="xyb", close=True, dxfattribs=att)
    for cx in (-150.0, 150.0):
        blk.add_circle((cx, -175.0), 100.0, dxfattribs=att)
        blk.add_circle((cx, -175.0), 60.0, dxfattribs=att)
    blk.add_lwpolyline([(-90, -372), (90, -372), (90, -340), (-90, -340)], close=True, dxfattribs=att)   # 觸控面板
    for cx in (-60.0, -20.0, 20.0, 60.0):
        blk.add_circle((cx, -356.0), 6.0, dxfattribs=att)
    return {"w_mm": 600, "d_mm": 400, "anchor": "wall", "zh": "雙口 IH 爐 600×400（skill 自繪）", "entities": len(blk),
            "source": "skill 自繪（build_library.py 的 build_ih2）", "license": "自繪，無限制"}


def main():
    lib = ezdxf.new("R2018")
    lib.header["$INSUNITS"] = 4
    cat = {}
    for r in RECIPES:
        cat[r["name"]] = build_one(lib, r)
        print("%-14s %5d x %-5d %-7s %3d 圖元  %s" % (r["name"], cat[r["name"]]["w_mm"], cat[r["name"]]["d_mm"], r["anchor"],
                                                   cat[r["name"]]["entities"], r["zh"]))
    cat["IH2"] = build_ih2(lib)
    print("%-14s %5d x %-5d %-7s %3d 圖元  %s" % ("IH2", 600, 400, "wall", cat["IH2"]["entities"], cat["IH2"]["zh"]))
    msp = lib.modelspace()                                    # 模型空間放一份型錄，方便在 AutoCAD 打開來看
    x = 0.0
    for name, c in cat.items():
        msp.add_blockref(name, (x + c["w_mm"] / 2, 0))
        msp.add_text("%s  %dx%d" % (name, c["w_mm"], c["d_mm"]), height=60, dxfattribs={"layer": "0"}).set_placement((x, 300))
        x += c["w_mm"] + 500
    lib.saveas(os.path.join(HERE, "library.dxf"))
    with open(os.path.join(HERE, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
    print("→ library.dxf、catalog.json（%d 個圖塊）" % len(cat))


if __name__ == "__main__":
    main()
