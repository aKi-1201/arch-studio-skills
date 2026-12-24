# -*- coding: utf-8 -*-
"""【專案】模型零件定義 —— 從 templates/model_template.py 複製到 model_work/model.py 再改。

每個數字都要有出處（圖面檔名＋圖層／使用者確認日期），寫在旁邊的註解，同時記進 model_log.md。
圖面讀不到的尺寸不要自己估：寫進 model_log.md 的「待確認」，問使用者。

執行：
  python -B -X utf8 model.py print            A4 紙樣（正貼）＋說明頁＋DXF
  python -B -X utf8 model.py mirror           A4 紙樣鏡射版（紙貼內側／底面）
  python -B -X utf8 model.py laser 600x400 0.15   雷切 DXF（台面 600×400、kerf 0.15 mm）
  python -B -X utf8 model.py estimate         片數、切割長、時間粗估
  python -B -X utf8 model.py preview          只出 3D 組合預覽 PNG
"""
import math, os, sys
sys.path.insert(0, os.path.expanduser("~/.claude/skills/arch-model-cutsheet/scripts"))
from cutkit import Model, Material, rect, sector, isect, offset_line, udir, add, mul, norm, sub
import layout, preview3d, estimate, assembly

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")            # 交件前先輸出到這裡；成品再複製到使用者指定的資料夾
NAME = "範例_1-100模型切割"

# ---------------------------------------------------------------- 討論後定案的參數（model_log.md 有紀錄）
SCALE = 100
MATS = {
    "board": Material("board", "牛奶板", 2.0, "board"),                       # 使用者手邊的板材（厚度問使用者）
    "clear": Material("clear", "透明片", 0.3, "sheet", color=(0.0, 0.35, 0.75)),
    "strip": Material("strip", "窗框細條（牛奶板）", 2.0, "strip"),
}
M = Model("範例：兩層樓＋雙坡屋頂", SCALE, MATS)
T = M.t()                                   # 板厚的實際尺寸（2 mm @1:100 = 0.2 m）

# 樓層（來源：剖面圖）。牆頂＝上一層樓板底；樓板頂＝樓層高程
Z1F, Z2F, ZRF = 0.0, 3.5, 6.5
Z1 = Z2F - T                                # 1F 牆頂
ZR = ZRF - T                                # 2F 牆頂
M.levels = [("1F（地面起的牆、柱）", -1, 3.4), ("2F（樓板＋2F 牆）", 3.4, 6.0), ("屋頂", 6.0, 99)]

# ---------------------------------------------------------------- 範例量體：8 × 6 m，兩層，北面 2F 整排玻璃，雙坡屋頂
X0, X1, Y0, Y1 = 0.0, 8.0, -6.0, 0.0        # 外牆外皮（平面局部座標 m）
# 南牆（從南看：左＝西）貫通；北牆貫通；東西牆頂在南北牆內側
M.wall("W-S", "南牆", (X0, Y0), (X1, Y0), 0.0, ZR, group="外牆",
       openings=[((2.0, Y0), (3.0, Y0), 0.0, 2.1), ((5.0, Y0), (7.0, Y0), 1.0, 2.2)])     # 門 1.0 m、窗 2.0×1.2 m
M.wall("W-N1", "北牆 1F", (X1, Y1), (X0, Y1), 0.0, Z1, group="外牆")                      # 2F 北面是玻璃
M.wall("W-E", "東牆", (X1, Y0 + T), (X1, Y1 - T), 0.0, ZR, group="外牆", circles=[((X1, -3.0), 5.0, 0.4)])
M.wall("W-W", "西牆", (X0, Y1 - T), (X0, Y0 + T), 0.0, ZR, group="外牆")
# 樓板、屋頂
M.slab("F2", "2F 樓板", rect(X0 + T, Y0 + T, X1 - T, Y1), Z2F, group="樓板",            # 三面頂在整片牆內側，北邊壓在 W-N1 上
       holes=[rect(5.5, -2.5, 7.5, -1.0)])                                                  # 樓梯開口
M.stair_plate("ST", "樓梯（簡化斜板）", (7.0, -4.8), (7.0, -1.0), 0.0, Z2F, 1.0, group="樓板")
# 雙坡屋頂：屋脊沿 x、坡度 1:2，出簷 0.5 m；山牆頂緣跟著屋面底面
RIDGE_Y, PITCH = (Y0 + Y1) / 2, 0.5
zr = lambda x, y: ZRF + (abs(Y1 - Y0) / 2 - abs(y - RIDGE_Y)) * PITCH                       # 屋面底面
M.sloped("RF-N", "北坡屋頂", rect(X0 - 0.5, RIDGE_Y, X1 + 0.5, Y1 + 0.5), lambda x, y: zr(x, y) + T * math.hypot(1, PITCH), 270, group="屋頂")
M.sloped("RF-S", "南坡屋頂", rect(X0 - 0.5, Y0 - 0.5, X1 + 0.5, RIDGE_Y), lambda x, y: zr(x, y) + T * math.hypot(1, PITCH), 90, group="屋頂")
def gable(L, W):                             # 山牆頂緣：從 s=L 走回 0
    n = 12
    return [(L * (n - i) / n, zr(0, W(L * (n - i) / n)[1])) for i in range(n + 1)]
M.wall("G-E", "東山牆", (X1, Y0 + T), (X1, Y1 - T), ZRF, gable, group="屋頂")
M.wall("G-W", "西山牆", (X0, Y1 - T), (X0, Y0 + T), ZRF, gable, group="屋頂")
M.slab("RF-B", "屋頂底板（2F 天花）", rect(X0, Y0, X1, Y1), ZRF, group="屋頂")
# 北面 2F 玻璃：每 1.6 m 直框、+4.6 橫框
M.glass("G-N", "北面 2F 玻璃", rect(0, Z2F, X1 - X0, ZR), verts=[(1.6 * k, 0, 99) for k in range(1, 5)],
        hors=[(4.6, 0, X1 - X0)], A=(X1, Y1), B=(X0, Y1), group="玻璃")
# 柱與量尺
M.rod("前廊圓柱 Ø30 cm", 3, Z1, 3.0, positions=[(2.0, 1.5), (4.0, 1.5), (6.0, 1.5)])
M.slab("C", "前廊雨遮", rect(X0, Y1, X1, Y1 + 2.0), Z2F, group="樓板")
M.notes = [("這個專案", ["範例：北面 2F 玻璃用透明片，窗框貼 1.5 mm 細條；前廊 3 根圓柱 Ø3 mm。"])]


# 組裝順序：(片或一組先黏好的片, 往哪邊放進去)；說明頁與回覆都照這份寫，改零件就重跑檢查
ORDER = [("W-S", None), ("W-W", None), ("W-N1", None), ("F2", "-x"), ("ST", None), ("W-E", "-x"), ("圓棒1", None), ("C", "-z"),
         ("RF-B", "-z"), ("G-N", "-y"), (("G-E", "G-W"), "-z"), (("RF-N", "RF-S"), None)]


# ---------------------------------------------------------------- 執行
if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "print"
    for w in M.check():
        print("檢查：", w)
    for v, a, b in assembly.collisions(M): print("穿插：%s × %s（%.0f mm³）" % (a, b, v))
    for i, a, b in assembly.check_order(M, ORDER): print("順序第 %d 步：%s 會被 %s 擋住" % (i, a, b))
    print("沒檢查到（斜板、弧牆，自己看）：", " ".join(assembly.skipped(M)))
    if cmd == "estimate":
        print(estimate.report(estimate.estimate(M, board_mm={"board": (450, 600)})))
        sys.exit()
    pv = preview3d.render(M, os.path.join(OUT if os.path.isdir(OUT) else HERE, "preview3d.png"))
    if cmd == "preview":
        print(pv); sys.exit()
    os.makedirs(OUT, exist_ok=True)
    if cmd in ("print", "mirror"):
        r = layout.render(M, OUT, NAME + ("_鏡射版" if cmd == "mirror" else ""), mode="print", mirror=(cmd == "mirror"), preview_png=pv, gap=0)
    elif cmd == "laser":
        bed = tuple(float(v) for v in (sys.argv[2] if len(sys.argv) > 2 else "600x400").split("x"))
        kerf = float(sys.argv[3]) if len(sys.argv) > 3 else 0.15
        r = layout.render(M, OUT, NAME, mode="laser", bed=bed, kerf=kerf, preview_png=pv)
    for f in r["files"]: print("輸出：", f)
    for m, k, ids in r["sheets"]: print("  %s 第 %d 張：%s" % (m, k, " ".join(ids)))
    for w in r["warnings"]: print("警告：", w)
