# -*- coding: utf-8 -*-
"""片數、切割長度、板材用量與時間粗估（開工前的討論、與拆件完成後的確認都用）。

  from estimate import estimate, report
  print(report(estimate(model, board_mm={"board": (450, 600)})))

時間模型（預設值是粗估，請照使用者實際速度校正並記進 model_log.md 的「速度校正」）：
  手切   = 切割總長 ÷ hand_mm_per_min ＋ 開口數 × opening_min ＋ 片數 × paste_min（貼紙樣、撕紙）
  雷切   = 切割總長 ÷ laser_mm_per_s ＋ 每張台面 setup_min
  組裝   = 片數 × glue_min ＋ 圓棒段數 × rod_min ＋ 窗框細條段數 × strip_min
"""
import math
from shapely.geometry import Polygon

SPEED = {
    # 每種材料手切速度（紙上 mm／分鐘，含多刀）；沒列的用 default
    "hand_mm_per_min": {"default": 250.0, "sheet": 900.0, "board_thick": 150.0},
    "opening_min": 1.5,      # 每個開口（窗、門洞）額外時間
    "paste_min": 0.7,        # 每片貼紙樣＋撕紙
    "laser_mm_per_s": 12.0,  # 視機台與材料差很多，問雷切室
    "setup_min": 5.0,        # 每張台面放板、對焦
    "glue_min": 2.5,         # 每片定位黏合
    "rod_min": 1.5,
    "strip_min": 0.8,
}


def estimate(model, board_mm=None, pack_eff=0.7, speed=None):
    """board_mm：{材料 id: (寬, 高) 買到的板材尺寸 mm}，用來算要買幾張"""
    sp = dict(SPEED); sp.update(speed or {})
    k = 1000.0 / model.scale
    per = {}
    for p in model.P:
        g = Polygon([(u * k, v * k) for u, v in p.outline], [[(u * k, v * k) for u, v in h] for h in p.holes])
        m = per.setdefault(p.mat, dict(pieces=0, area=0.0, cut=0.0, score=0.0, openings=0, strips=0))
        m["pieces"] += p.qty
        m["area"] += g.area * p.qty
        m["cut"] += g.length * p.qty
        m["score"] += sum(math.dist(a, b) * k for a, b in p.scores) * p.qty
        m["openings"] += len(p.holes) * p.qty
        m["strips"] += len(p.strips) * p.qty
    out = dict(materials={}, rods=sum(r.qty for r in model.rods))
    tot_hand = tot_laser = tot_glue = 0.0
    for mid, m in per.items():
        mat = model.mats[mid]
        kind = "sheet" if mat.kind == "sheet" else ("board_thick" if mat.thickness_mm >= 3 else "default")
        v = sp["hand_mm_per_min"].get(kind, sp["hand_mm_per_min"]["default"])
        hand = m["cut"] / v + m["openings"] * sp["opening_min"] + m["pieces"] * sp["paste_min"] * (0 if mat.kind == "sheet" else 1)
        laser = (m["cut"] + m["score"]) / sp["laser_mm_per_s"] / 60.0
        glue = m["pieces"] * sp["glue_min"] + m["strips"] * sp["strip_min"]
        bm = (board_mm or {}).get(mid) or mat.sheet_mm
        sheets = math.ceil(m["area"] / (bm[0] * bm[1] * pack_eff)) if bm else None
        out["materials"][mid] = dict(name=mat.label(), laser_ok=mat.laser_ok, sheets=sheets, board=bm,
                                     hand_min=hand, laser_min=laser, glue_min=glue, **m)
        tot_hand += hand; tot_laser += laser; tot_glue += glue
    tot_glue += out["rods"] * sp["rod_min"]
    out.update(hand_h=tot_hand / 60, laser_h=tot_laser / 60, glue_h=tot_glue / 60)
    return out


def report(e):
    L = ["| 材料 | 片數 | 開口 | 切割長 (m) | 紙上面積 (cm²) | 需買板材 | 手切 (h) | 雷切 (min) | 組裝 (h) |",
         "|---|---|---|---|---|---|---|---|---|"]
    for mid, m in e["materials"].items():
        L.append("| %s | %d | %d | %.1f | %.0f | %s | %.1f | %.0f | %.1f |" % (
            m["name"], m["pieces"], m["openings"], m["cut"] / 1000, m["area"] / 100,
            ("%d 張 %d×%d" % (m["sheets"], m["board"][0], m["board"][1])) if m["sheets"] else "—",
            m["hand_min"] / 60, m["laser_min"], m["glue_min"] / 60))
    L.append("")
    L.append("圓棒 %d 段。合計：手切約 %.1f h、雷切約 %.1f h、組裝約 %.1f h（粗估，照實際速度校正）。"
             % (e["rods"], e["hand_h"], e["laser_h"], e["glue_h"]))
    return "\n".join(L)


def quick_scale_table(footprint_m, floors, scales=(200, 100, 50)):
    """開工前（還沒拆件）用：建築外框 (長, 寬) m 與樓層數 → 各比例的模型尺寸，判斷放不放得進底板、A4 切不切得完"""
    L = ["| 比例 | 模型平面 (mm) | 每層牆高 (mm @3.5 m) | 2 mm 板代表的實際厚度 |", "|---|---|---|---|"]
    for s in scales:
        L.append("| 1:%d | %.0f × %.0f | %.0f | %.0f cm |" % (s, footprint_m[0] * 1000 / s, footprint_m[1] * 1000 / s, 3500 / s, 0.2 * s))
    return "\n".join(L)
