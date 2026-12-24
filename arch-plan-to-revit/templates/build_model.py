# -*- coding: utf-8 -*-
"""（專案名稱）平面 → model.json。執行：python -B -X utf8 build_model.py
下面是一棟可以直接跑的範例（三層、外凸量體、陽台、挑空、折返梯），改成自己的專案。
每個值的來源寫在旁邊：平面常數名稱／圖檔／使用者確認的日期。說不出來源的先問，不要填。

平面是 arch-sketch-to-plan 的 generator 畫的 → 用 hook_cadkit 直接抓牆、柱、挑空、門、欄杆（見檔尾），
這裡只補圖上沒有的：樓板外框、樓梯高程、錯層單元的上下高程、梁線。
"""
import json
import os

from modelkit import Model

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "project.json"), encoding="utf-8"))
m = Model(CFG)
W, D, T = 12.0, 9.0, 0.20                                             # 柱心外框、外牆厚 —— 範例
OUT = [(-0.3, -0.3), (W + 0.3, -0.3), (W + 0.3, D + 0.3), (-0.3, D + 0.3)]

# ---- 樓板（z = 該層 FL）
for f in ("1F", "2F", "3F", "RF"):
    m.slab(f, OUT)
m.slab("2F", [(0.0, -1.5), (5.8, -1.5), (5.8, -0.3), (0.0, -0.3)])       # 2F 陽台
for f in ("3F", "RF"):
    m.slab(f, [(5.9, -1.8), (12.1, -1.8), (12.1, -0.3), (5.9, -0.3)])    # 3F 外凸量體
m.void("2F", [(0.4, 0.4), (4.0, 0.4), (4.0, 4.0), (0.4, 4.0)])           # 大廳挑空

# ---- 柱、外牆、隔間
for f in ("1F", "2F", "3F"):
    for x in (0.0, W / 2, W):
        for y in (0.0, D):
            m.column((x, y), 0.6, 0.6, f)
    m.wall((0, D), (W, D), T, f); m.wall((0, 0), (0, D), T, f); m.wall((W, 0), (W, D), T, f)
    m.wall((0, 0), (6.0 if f == "3F" else W, 0), T, f)
    m.wall((7.2, 6.3), (W, 6.3), 0.15, f); m.wall((7.2, 6.3), (7.2, 6.5), 0.15, f)     # 梯間
m.wall((6.0, -1.7), (12.0, -1.7), T, "3F"); m.wall((6.0, -1.7), (6.0, 0), T, "3F"); m.wall((12.0, -1.7), (12.0, 0), T, "3F")
m.wall((4.5, 0), (4.5, D), 0.12, "3F", kind="prtn")
m.door((4.5, 4.5), 0.90, "3F"); m.door((2.0, 0.0), 1.80, "1F", h=2.40)
m.door((2.0, 0.0), 1.80, "2F")                                          # 出陽台

# ---- 樓梯：每一跑的 z0、rise 自己給（圖上沒有高程；錯層時最容易抄錯樓層）
for f, n in (("1F", 24), ("2F", 18)):
    z0, h, k = m.z(f), m.above(f) - m.z(f), n // 2
    run = (k - 1) * 0.25
    up = "2F" if f == "1F" else "3F"
    m.flight((7.3, 7.0), (1, 0), k, 0.25, 1.15, z0, h / 2, rails="L", group="梯 " + f)
    m.landing([(7.3 + run, 6.4), (11.9, 6.4), (11.9, 8.9), (7.3 + run, 8.9)], z0 + h / 2, group="梯 " + f)
    m.flight((7.3 + run, 8.3), (-1, 0), k, 0.25, 1.15, z0 + h / 2, h / 2, rails="L", group="梯 " + f)
    m.void(up, [(7.3, 6.4), (11.9, 6.4), (11.9, 8.9), (7.3, 8.9)])

# ---- 水平欄杆
m.rail([(0.05, -0.3), (0.05, -1.45), (5.75, -1.45), (5.75, -0.3)], "2F", style="glass")      # 陽台
m.rail([(0.1, 4.05), (4.05, 4.05), (4.05, 0.1)], "2F", style="glass")                          # 挑空

# ---- 梁線（問使用者哪幾條；梁跟柱對齊哪一側也要問）＋使用者說不用梁的懸挑
for x, n in ((0.0, "1"), (W / 2, "2"), (W, "3")):
    m.beam_line("x", x, n)
for y, n in ((0.0, "A"), (D, "B")):
    m.beam_line("y", y, n)
m.no_beam([(-1, -3), (13, -3), (13, -0.35), (-1, -0.35)])

# ---- 基地
m.set_site(ground=[[(-4, -6), (16, -6), (16, 13), (-4, 13)]], roads=[[(-24, -26), (36, -26), (36, -6), (-24, -6)]], boundary=[(-4, -6), (16, -6), (16, 13), (-4, 13)])

# ---- 平面來自 generator 時：上面的牆、柱、門改用這段
# import hook_cadkit as H
# with H.Hook(m, gen_dir=os.path.join(HERE, "..", "plan_work")) as h:
#     import generator as G
#     for f, fn in G.FLOORS.items():
#         h.run(f, lambda d, fn=fn: fn(d, 2), frame=G.F)
# print(h.flights)                     # 圖上的梯：位置、方向、級數 → 照這份寫 m.flight()，補上 z0、rise

m.finish()
m.save(os.path.join(HERE, "model.json"))
m.check_png(os.path.join(HERE, "model_check.png"))
