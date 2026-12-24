# -*- coding: utf-8 -*-
"""（專案名稱）平面 generator —— 由 arch-sketch-to-plan skill 建立，跟 project.json、design_log.md 放在一起。

規則（為什麼這樣寫：讓每個數字都追得到出處，使用者問「這個尺寸哪來的」時答得出來，也避免把猜的值畫成定案）：
- 每個設計值都是一個具名常數，後面註解寫來源：草圖（檔名／日期）、使用者確認（日期）、法規（條文）。
- 沒有來源的值不准用。草圖上看得到位置、但尺寸或用途沒交代的，用 d.pend() 畫紅色並寫下要問的問題。
- 使用者請你協助決定的（例如廁所怎麼排）：條件問齊後，提一個建議方案用 d.propose() 畫洋紅色，確認後才改成正式圖元。
- 階段由 project.json 的 "stage" 控制（可以各樓層不同）：1 空間配置、2 牆厚／開口／結構、3 家具設備、4 評圖標註。

執行：python -B -X utf8 generator.py
"""
import os
import sys

SKILL = os.path.join(os.path.expanduser("~"), ".claude", "skills", "arch-sketch-to-plan", "scripts")
sys.path.insert(0, SKILL)
from frame import Frame                      # noqa: E402
from cadkit import new_doc, Drawer           # noqa: E402
import project as P                          # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(HERE, "project.json")
CFG = P.load(PROJ)
F = Frame.from_dict(CFG["frame"])
SCALE = CFG["scales"]["plan"]
OUT = os.path.join(HERE, CFG.get("out_dir", "out"))
os.makedirs(OUT, exist_ok=True)
SITE = [tuple(p) for p in CFG["site"]["boundary_local"]]

# ============================================================ 設計值（每行都要有來源）
# 例：
# Y_N_WING = (-0.6, -5.1)     # 北翼：距北界 0.6 m、深 4.5 m —— 使用者 2026-10-09 確認
# HALL_W = 9.0                # 大廳寬 —— 草圖 1007.jpg 標註
# STAIR_RISER_MAX = 0.18      # 級高上限 —— 建技規設施編 §33（第二類）；使用者 2026-10-10 確認用此類


# ============================================================ 各樓層
def floor_1f(d, stage):
    d.import_site(os.path.join(HERE, CFG["site_cad"]), CFG["site_layers"]) if CFG.get("site_cad", "").endswith(".dxf") else None
    if stage == 1:
        # 階段 1：單線空間外框＋名稱＋面積；不畫牆厚、門窗、家具
        # d.space("LOBBY", [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], program="入口大廳")
        # d.pend([...], "這塊草圖沒寫用途：儲藏？走道？", closed=True)
        pass
    else:
        # 階段 2：牆（中心線＋厚度）、開口、柱、樓梯、電梯
        # W = d.walls([((x0, y0), (x1, y0), 0.20, "rc"), ...], openings=[(0, 3.0, 0.9)])
        # d.door(0, 3.0, 0.9, hinge="a", swing=-1); d.window(1, 2.0, 1.8, kind="fixed", out=-1); d.column((x, y), 0.5)
        if stage >= 3:
            # 階段 3：家具、衛浴（d.lib("WC", p, rot, "A-PFIX")、d.table(...)）
            pass
        if stage >= 4:
            # 階段 4：評圖標註（空間名稱、高程、剖線、尺寸、入口、景觀）
            pass


FLOORS = {"1F": floor_1f}


def build(floor, fn):
    stage = CFG.get("stage", {}).get(floor, 1)
    doc = new_doc(F, SCALE)
    d = Drawer(doc, F, SCALE, floor=floor)
    fn(d, stage)
    path = os.path.join(OUT, "%s_PLAN.dxf" % floor)
    P.safe_save_dxf(doc, path, PROJ)            # 檔案被使用者改過 → 拒絕覆蓋（先 diff_dxf.py 比對再合併）
    d.export_rooms(os.path.join(OUT, "%s_rooms.json" % floor))
    d.export_pending(os.path.join(OUT, "%s_pending.md" % floor), floor)
    print("%s：階段 %d，空間 %d、待確認 %d、建議方案 %d → %s" % (floor, stage, len(d.rooms), len(d.pending), len(d.proposals), path))


if __name__ == "__main__":
    for fl in (sys.argv[1:] or list(FLOORS)):
        build(fl, FLOORS[fl])
