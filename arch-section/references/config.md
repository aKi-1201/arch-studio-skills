# project.json 的 `section`

長度 m；平面位置用平面座標（跟 `model.json` 一樣）；底線開頭的鍵不讀。

## 整體
| 鍵 | 內容 | 預設 |
|---|---|---|
| `scale`、`paper` | 比例、紙張（A4 直式；A3、A2、A1 橫式）。放不下會停下來告訴你要用哪種紙 | 200、A3 |
| `poche` | `black`／`grey`（灰底黑框，1/50 以上） | black |
| `levels` | 要標的樓層名稱（清單） | 全部 |
| `bands` | 近、中、遠的分界（m） | [2.5, 8] |
| `key_plan_z` | 索引平面取哪個高程的牆；需要 `model.json` | 不畫 |
| `ground` | 地面高程，或 `[[位置, 高程], …]` 折線 | 0 |
| `doors` | 用 `model.json` 的門畫後面牆上的門片 | true |
| `label` | 右下角專案名稱 | `name` |
| `line_scale`、`line_override` | 線寬倍率；單一圖層改線寬顏色：`{"S-FAR": [0.05, "#b5b5b5"]}` | |
| `merge_tol`、`pair_mm`、`hug_mm`、`stub_mm`、`min_mm` | 清線門檻，見 `cleaning.md` | .03 .25 .2 .6 .2 |

`levels`、`bands`、`ground`、`doors` 和清線門檻也可以寫在單張裡，單張優先。

## 每一張：`section.cuts.<名稱>`
```json
"A": {
  "line": [[8.6, -4], [8.6, 12]], "look": "W", "depth": 9,
  "title": "SECTION A-A",
  "grid": {"A": 0, "B": 9}, "grid_top": {"B": 14},
  "rooms": [], "furniture": []
}
```
- `line` 平面上的剖線；`look` 看過去的方向；`depth` 看多深（預設 8）。
- `grid` 柱線：往 N/S 看給 x，往 E/W 看給 y。`grid_top` 某幾條柱線的頂端高程，或一個數字全部一樣。
剖線的主要段跟看的方向垂直，轉折的短線跟看的方向平行；長度蓋過建築就好，頭尾不會被裁。

**房名** `rooms`：`{"t": "LOBBY", "at": 3.0, "z": "1F"}`。`at` 同柱線的座標；`z` 樓層名或高程。會自動在那個房間的淨空裡找線最少的位置。
選用：`h` 字高 mm（1.9）、`width` 限制在多寬以內（一個大空間分兩區時）、`v` 指定字的高程。

**家具** `furniture`：`{"k": "bed", "at": [6, 3], "z": "3F", "view": "side", "back": "L"}`
- `at` = 家具靠剖切面那一側的中點（平面座標），深度自動算；只知道左右位置時給一個數，加 `d`（離剖切面多遠）。
- `k`：sofa bed chair stool office_chair table desk round_table tv_unit wardrobe shelf counter fridge wc basin shower bathtub
- `view`：`front`／`side`／`back`；`side` 時 `back` = `L`／`R`，靠背、床頭、靠牆的那一側。`w`、`h` 改尺寸，`dz` 離地高。
- 自己的素材：`{"dxf": "assets/car.dxf", "block": "CAR", "w": 4.5, "at": [3, 8], "z": "B1", "flip": true}`；沒寫 `block` 就用整個模型空間，依 `w` 等比縮放。
- 模型裡已經有家具族群，就用 `X.run(doc, "A", furn=True)`，不要兩邊都畫。

## 圖面修正（只改這張圖，不動模型）
座標是**圖上的 u、z**：z 高程；u 由左到右，往 N 看 u = x、往 S 看 u = −x、往 E 看 u = −y、往 W 看 u = y。
| 鍵 | 寫法 |
|---|---|
| `drop_ids`、`drop_tags` | 元件編號；註解裡含這段字的元件整個不畫 |
| `erase` | `[u0, z0, u1, z1, "v"]`：擦掉框裡的線；`"v"` 只擦直線、`"h"` 只擦橫線、不寫全擦 |
| `patch_cut`、`patch_void` | 多邊形 `[[u, z], …]`：補塗黑、挖掉塗黑 |
| `lines` | `["S-NEAR", [[u, z], …], 深度]`：補線，照深度被擋；圖層名見 `drawing.md` |

檢查清單印的 u、z 就是這個座標，可以直接抄來用。每一筆都記進 `model_log.md`。

## 指令
```
python -B -X utf8 sectionkit.py A B
python -B -X utf8 section_render.py A B [--nogrid] [--check] [--layers]
python -B -X utf8 section_from_model.py A        （不開 Revit，試位置用）
```
都在 `revit_work` 裡跑；在別的地方加 `--dir <路徑>`。需要 numpy、shapely、matplotlib、ezdxf、pymupdf。
