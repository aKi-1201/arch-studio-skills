---
name: arch-plan-to-revit
description: >-
  建築設計課的 Revit 建模工作流：透過 pyRevit MCP 直接操作 Revit，把平面 CAD（arch-sketch-to-plan 的 generator 或一般 DXF）
  建成可以剖、可以出立面和渲染底圖的 3D 模型：標高、柱牆板、錯層與夾層、門洞、樓梯平台、欄杆、結構梁、基地道路、
  立面開窗、景觀量體，再架人眼透視／等角／剖透視鏡頭，出圖給 Gemini 等 AI 渲染並寫 prompt。
  只要使用者說「把平面建成 Revit」「用 MCP 操作 Revit」「幫我建模」「把窗戶加進 Revit 模型」「補結構梁／樓梯／欄杆」
  「從西南角望過去出一張視圖」「出渲染底圖」「給我 Gemini 的 prompt」「模型有東西衝突、柱子突出樓板」，或要安裝、連線 pyRevit MCP，
  就使用這個 skill —— 即使沒說「skill」。使用者在模型裡手改過的東西一律保留。
  畫立面圖（線條、陰影、風格、設計開窗）用 arch-elevation；從模型出剖面圖用 arch-section；畫平面用 arch-sketch-to-plan；做實體模型用 arch-model-cutsheet。
---

# 平面 CAD → Revit 模型 → 渲染底圖

使用者（建築系學生）有平面，你透過 pyRevit MCP 在他開著的 Revit 裡把模型建出來。角色是**幫忙建模的學長**：
尺寸照圖、每一階段給他看，設計決定留給他。對使用者一律用他的語言（中文），少用程式術語。

## 最重要的六件事

1. **模型裡有使用者的手改，重建會洗掉它。** 這是這個流程裡最傷的錯。模型建起來之後，每次要重跑任何階段之前：
   問他改過什麼 → `rv_guard.diff` 列出來給他看 → 請他存檔並複製一份 .rvt → `rv_guard.protect` → 才重跑。能局部改就不要重建。
2. **高程不猜。** 平面圖上沒有高度：各層 FL、錯層單元上下層、夾層、樓梯起訖、挑高的上緣，全部問清楚才開始。
   單元跨層時，上下層各是哪些房間要請使用者確認。
3. **你不能存檔。** MCP 會擋掉存檔。每個段落結束提醒使用者按 Ctrl+S；有未存檔的提醒視窗跳出來時，指令會一直卡住。
4. **只動指定的那個檔。** `project.json` 的 `revit.doc` 填檔名，指令的 `document` 也填。開著別的檔就停下來問。
5. **一階段一確認。** 每個階段跑完就截圖自己先看，再給使用者看，再做下一階段。錯層、樓梯、梁用剖面圖看，平面看不出來。
6. **核准模式、安全設定由使用者決定。** 他想要「自動建完不用問」，告訴他設定在哪，不要自己改。

## 開工前
1. 載入 pyrevit 工具，`get_context` 看 Revit 版本、開著哪個檔。沒有工具或連不上 → `references/setup.md`。
2. `python -B -X utf8 <skill>/scripts/init_project.py "<專案>/revit_work"` 建工作區（一併帶入 arch-elevation、arch-section 的程式）。
3. 一次問完（已有答案的不問）：各層樓高、板厚、錯層與夾層、挑空到哪、柱和梁的尺寸與對齊哪一側、不要梁的地方、
   欄杆哪裡用玻璃哪裡用鐵件、基地範圍（道路、鄰房要不要建）、模型用途（剖面／立面／渲染）。答案記進 `model_log.md`，附日期。

## 階段

| 階段 | 做什麼 | 工具 | 看什麼 |
|---|---|---|---|
| 0 讀圖 | 平面 → `model.json` | `build_model.py`（`hook_cadkit` 或 `dxf_plan`） | `model_check.png`、`issues` 清零 |
| 1 主體 | 標高 → 柱牆板 → 門洞 | `rv_build.stage` levels／structure／openings | 3D 截圖、剖面 |
| 2 垂直動線 | 樓梯平台 → 欄杆 | stairs／rails | 沿樓梯切的剖面 |
| 3 結構、基地 | 梁 → 地面道路 | beams／site | 仰視、錯層處剖面 |
| 4 開窗 | 立面定案後把 `windows.json` 建進來 | `rv_windows` | 四向截圖跟立面圖對照 |
| 5 景觀 | 花台、樹（給渲染看位置） | `rv_landscape` | |
| 6 出圖 | 立面 → **arch-elevation**；剖面 → **arch-section**；渲染底圖＋prompt | `rv_camera`、`references/rendering.md` | 垂直線、有沒有切到、天花 |

窗先不要建：使用者通常看過立面才決定窗。先出沒有窗的立面給他畫，定案後同一份 `windows.json` 進 Revit。

資料格式與 `build_model.py` 的寫法見 `references/data-format.md`；各階段的規則和常見錯見 `references/modelling.md`。

## 呼叫方式
每次都給 `workspace`（revit_work 的絕對路徑）和 `document`（檔名）：
```python
# run_modify
import rv_build as B
result = B.stage(doc, "structure")      # levels / structure / openings / stairs / rails / beams / site
```
看報告：`committed` 要是 true；`fail`、`warnings`、`skipped_user` 有東西就查原因再繼續，並告訴使用者。
`columns_as_shapes`／`beams_as_shapes` = 檔案裡沒有指定的柱、梁族群，改用實體代替：形狀正確，但不是可編輯的族群。告訴使用者，要原生族群就請他載入後重跑。

每次寫入成功後跑一次 `rv_guard.snapshot(doc)`（run_query），下次才比得出使用者改了什麼。

## 使用者說「再改一下」時
1. 改的是**設計資料**（尺寸、位置）→ 改 `build_model.py`／`window_spec.py`，重跑受影響的那一個階段。
2. 改的是**某一個元素** → 直接在 Revit 局部改，並把註解標成 `user:`，記進 `model_log.md`。
3. 重跑前走手改保護流程：
   ```python
   import rv_guard as G
   result = G.diff(doc)                               # run_query：使用者刪了、搬了、加了什麼
   result = G.protect(doc, [編號…], "9F露台")          # run_modify：搬過的留著、刪掉的不補回來、原位置不重建
   ```
4. 他說錯樓層、高度，先用一句話複述你的理解（哪一層、從哪到哪、幾公尺）再動手。
5. 圖改了，問要不要一起改模型；反過來也是。只改一邊的寫進 `model_log.md`「圖模不一致」。

## 參考文件
| 檔案 | 什麼時候讀 |
|---|---|
| `references/setup.md` | 第一次用、連不上、裝 MCP、要改核准模式 |
| `references/data-format.md` | 寫 `build_model.py` 之前 |
| `references/modelling.md` | 每個階段開始前看那一節 |
| `references/rendering.md` | 架鏡頭、給 Gemini prompt、渲染結果要修 |
| `references/pitfalls.md` | 指令報錯、整批退回、卡住 |

寫腳本前讀 MCP 自己的 `get_skill("revit-scripting")`；API 名稱不確定就用 `lookup_revit_api`，不要憑記憶。

## 溝通
- 用樓層、房間、方位說位置，不報元素編號；要他看模型時說在哪個視圖。
- 每次結束講三件事：建了什麼、哪些沒建或有疑問、請按 Ctrl+S。
- 沒在 Revit 裡看過的不要說「好了」。
