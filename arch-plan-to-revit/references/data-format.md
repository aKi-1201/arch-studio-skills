# 資料格式與 build_model.py

長度 m；局部座標（跟平面 generator 同一個原點：+x 向右、+y 往上）；z = 絕對高程，1F FL = 0。

```
平面 ─→ build_model.py ─→ model.json ─→ rv_build（Revit）
                                    └─→ elev_from_model（不開 Revit 先看立面量體）
window_spec.py ─→ windows.json ─→ rv_windows（Revit）、elevkit（立面圖）
Revit 模型 ─→ rv_section_extract ─→ sect_*.json ─→ sectionkit、section_render（剖面圖；不開 Revit 用 section_from_model）
```

## 三種來源
1. **arch-sketch-to-plan 的 generator** → `hook_cadkit.Hook`。直接攔截畫圖指令，牆中心線、厚度、開口寬都是原始值，最準。
   抓得到：牆、門、窗位置、柱、挑空、電梯井、A-RAIL 欄杆，連旋轉放置的單元也正確。
   抓不到、要自己寫：樓板外框、樓梯高程（`h.flights` 會列出位置、方向、級數）、錯層單元的上下高程（用 `with h.at(zb, zt):`）。
2. **一般 DXF** → `dxf_plan.py`。先 `--list` 看圖層跟單位，跟使用者確認哪層是牆、柱、有哪幾種牆厚，再跑；**一定要看疊圖 PNG**。
   「沒配到對的線」很多 = 牆厚給錯或圖層漏了。開口只是候選，哪個是門、寬度多少跟使用者確認。
3. **PDF 或照片** → 不直接建模。先用 arch-sketch-to-plan 變成 CAD。

## Model 的方法（單位 m）
| 方法 | 說明 |
|---|---|
| `slab(層, 外框, holes, t)` | z = 該層 FL = 板頂 |
| `void(層, 外框)` | 在那一層的**樓板**開洞（2F 挑空看下去是 1F → 寫 2F） |
| `wall(a, b, t, 層, zb, zt, kind)` | 預設 FL 到上一層 FL；挑高、錯層自己給 zb、zt。`rc` 或 `prtn` |
| `column(c, w, d, 層)` | 上下層同位置自動合併 |
| `door(c, w, 層, h, sill)` | 只在牆上開洞；門扇之後再放 |
| `flight(start, dir, 級數, 級深, 寬, z0, rise, rails, group)` | start = 第一級踢面中點；rails "L"／"R"／"LR" 以上樓方向分 |
| `landing(外框, z, group)` | 平台 |
| `rail(折線, z, style)` | `glass`：一片一片、有縫、有夾具；`bar`：直立欄杆 |
| `beam_line("x"／"y", 座標, 名稱)` | 使用者指定的梁線；大梁接柱與承重牆，小梁走板邊與懸臂 |
| `no_beam(範圍)` | 使用者說不配梁的懸挑、陽台 |
| `set_site(ground, roads, boundary)` | 地下室範圍要從地面扣掉 |

`finish()` 後看 `m.issues`：樓梯頂底接不上樓板、淨高不足、平台被板蓋住、門洞沒有牆、梁切到門或挑空、柱突出屋頂、欄杆下沒有板。
**error 要清零才進 Revit**；沒配到梁的地方會列出原因，拿去跟使用者確認。

## project.json
見 `templates/project.json` 內的說明。`revit.key` 是所有標記的開頭，開工後不要改，改了就找不到自己以前建的東西。

## 標記（元素的「註解」欄位）
- `agent:<key>:<階段>`：你建的，重跑這個階段會刪掉重建。
- `user:<key>:<名稱>`：使用者要保留的，永遠不刪。
- 沒有標記：使用者自己建的，不碰。

`user_keep.json`（protect 產生）記錄使用者搬走或刪掉的原位置；不要刪這個檔。
