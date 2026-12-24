# 圖塊庫來源與授權（2026-11-13 建立）

`library.dxf`（單位 mm）＋`catalog.json` 由 `build_library.py` 從 `_raw/` 的來源檔整理而成。
用法：`d.lib("WC", p, rot)`（見 `scripts/cadkit.py` 的 `Drawer.lib`）；目錄：`cadkit.blocklib_catalog()`。

## ⚠ 不要連圖塊一起分享這個 skill
兩個來源都**不允許重新散布圖塊檔**。這個資料夾（`library.dxf`、`catalog.json`、`_raw/`）只留在使用者自己的電腦。
要把 skill 給別人時，先刪掉 `assets/blocks/library.dxf`、`catalog.json`、`_raw/`，請對方照下面的來源自行下載後跑 `build_library.py`。
用這些圖塊畫出來的**圖面**（DXF、PDF）可以正常交件、分享。

## 來源 1：Draftsperson.net CAD Blocks（17 個）
- 網站：https://blocks.draftsperson.net/ ；授權頁：https://blocks.draftsperson.net/license/
- 授權重點（2026-11-13 讀取）：個人、教育、商業專案都可免費使用；可修改、縮放、炸開；不必標示出處；
  不可轉售、不可重新上架（re-host）圖塊檔，要分享請連結到該網站；不附任何保證。
- 下載方式：每個圖塊一頁，`https://blocks.draftsperson.net/download/<slug>/`，免註冊，DWG 格式。
- 注意：各檔單位不一致（mm、公尺、cm、英吋都有），`build_library.py` 的 RECIPES 已逐一換算成 mm。

| 圖塊 | 來源 slug | 來源單位 |
|---|---|---|
| WC | toilet-with-cistern-plan-view | m |
| BASIN | basin-plan | mm |
| BATHTUB | bathtub（zip 內的 bathtub_plan.dwg） | mm |
| WASHER | top-load-washing-machine-plan-view | mm |
| SINK | rectangular-sink-with-mixer-tap-plan-view | m |
| COOKTOP | kitchen-cooktops（合集，取第二列第二個） | cm |
| COOKTOP2 | kitchen-benchtop-with-two-burner-cooktop-and-double-sink-plan-view（只裁出雙口爐） | m |
| BED | single-bed-plan | mm |
| SOFA1 | sofa-single-seat | mm |
| SOFA2 | sofa-two-seater | mm |
| COUCH2 | two-seater-couch | mm |
| ARMCHAIR | round-tub-armchair-plan-view | m |
| CHAIR_DINING | dining-chair-with-slatted-back-plan-view | mm |
| CHAIR_OFFICE | office-chair-plan-view | mm |
| CHAIR_ARM | chair-plan-view | mm |
| STOOL | bar-stool-with-curved-backrest-plan-view | mm |
| PLANT | indoor-pot-plant-plan | mm |

下載後沒採用的（立面圖、無障礙馬桶、商用設備、尺寸不合）：toilet-wc-plan、vanity-unit-with-sink、
square-shower-with-mixer-and-floor-waste-plan-view、single-bowl-sink-with-drainers-plan-view、gas-stove-top、
cooker-hood-plan-view、gas-cookers-plan-view（六口商用爐）、refrigerators、built-in-robe-plan-with-hanging-rail、round-table-plan、small-desk、pot-plant-in-plan-view。

## 來源 2：AutoCAD 2027 內建 DesignCenter 範例（8 個，名稱以 AC_ 開頭）
- 位置：`C:\Program Files\Autodesk\AutoCAD 2027\Sample\zh-TW\DesignCenter\`
  （Home - Space Planner.dwg、House Designer.dwg、Kitchens.dwg）
- 隨 AutoCAD 授權使用；英制（英吋）、美規尺寸，已換算成 mm 但尺寸偏大（例：AC_WC 533×838）。
- 圖塊：AC_PLANT、AC_CHAIR_DESK、AC_LOVESEAT、AC_PIANO、AC_WC、AC_LAV_OVAL、AC_SINK、AC_FAUCET。

## 來源 3：skill 自繪（1 個）
- IH2：雙口 IH 爐 600×400，由 `build_library.py` 的 `build_ih2()` 產生，沒有授權限制。

## 調查過但沒採用的圖庫
- First In Architecture（firstinarchitecture.co.uk/free-cad-blocks）：公制／英制壓縮包，免費供任何人使用，不可分享或轉售。備選。
- cadblocksdwg.com：FAQ 寫個人與商業專案可用，轉散布未說明。備選。
- LibreCAD 社群 architecture 圖庫：DXF，授權未標示。不建議。
- cadforum.cz：只限自用、禁止轉散布、要註冊。dimensions.com：非商業。

## 加新圖塊
1. 下載 DWG → `python scripts/dwg2dxf.py in.dwg` 轉成 DXF → 放進 `_raw/draftsperson/`。
2. 先畫出來看單位、方向、是不是合集（量一下外框尺寸就知道單位）。
3. 在 `build_library.py` 的 RECIPES 加一列（scale、rot、anchor、必要時 window）→ 重跑 → 目視檢查插入點與方向。
