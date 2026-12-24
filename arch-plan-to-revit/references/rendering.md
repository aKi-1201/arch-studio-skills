# 渲染底圖與 prompt

## 架鏡頭（rv_camera，單位 m）
| 需求 | 用法 |
|---|---|
| 街角人眼 | `eye(doc, "Render SW", eye=[x, y, 1.6], frame=[x0,y0,z0,x1,y1,z1])`，自動把 frame 整個框進來 |
| 室內 | `eye(..., az=方位角, tx=0.9, down=0.5, up=0.45, hide=[擋住鏡頭的牆])`，hide 只影響這個視圖 |
| 單元等角 | `iso(doc, 名稱, box=[…], az, el)` |
| 剖透視 | `section(doc, 名稱, box, look="N", dist=6)` |

然後 `capture_view(view="Render SW", width=2400)`，把 PNG 複製到專案的 `渲染/` 資料夾。

- **鏡頭保持水平**，高樓用上移的畫面涵蓋：垂直線不會歪，AI 也比較不會改形狀。
- 站太近，仰角會很誇張：先給使用者看小圖，他說「拉遠一點」就把 eye 往外移。
- 鏡頭要站在已建的道路或地面上，前景不夠就把道路加大，或縮小 `down`。
- 顯示用「一致的顏色」（FlatColors）＋淡陰影。擬真模式的天花會變黑，AI 會照著畫成黑天花。
- 視圖重建後編號會變，用名稱找。
- 要渲染的東西**必須在模型裡有量體**：樹、花台、主要家具。AI 看不到就會自己亂加，或放錯位置。幾棵簡單的球形樹就夠（`rv_landscape`）。
- 不同材料先給不同的顏色，prompt 才指得出來（「圖上深灰的框架」）。

## prompt 骨架（英文效果較穩；每段固定順序）
```text
Turn this Revit model view into a photorealistic architectural photograph. Keep the building's geometry, proportions, camera angle, window positions, mullion divisions and railings exactly as in the image; do not add, remove or move any building elements.

Materials:
- [部位，對應圖上的顏色]: [顏色 + 材料 + 表面 + 接縫]
- [突出量體]: …
- Window frames and handrails: …

Context: [街道、鋪面、植栽、那棵樹的位置與高度]. No neighbouring buildings.

Lighting: [時間、天氣、室內燈].

Style: realistic architectural photography, 35 mm lens, verticals kept vertical, natural colours.
```

- 材料寫三件事：顏色、表面、細節（`dark bronze` + `anodized aluminium panels` + `fine vertical joints`）。只寫 metal，結果隨機。
- 主材料一深一淺就好，第三種只給窗框。使用者沒想法時給兩三組差異大的，不要給十組。
- 要全部改的部位**寫出數量和位置**（`eight in total: 2 on the left facade, …`），漏改會少很多。
- 一次只換一個變數，方便比較。

## 修圖（渲染好了只改一處）
```text
Edit this image. Change only [部位，用畫面左右上下描述]; keep everything else exactly the same.
[要變成什麼：跟畫面裡哪個部位相同]
Do not change [旁邊容易被動到的東西]. Do not add any new elements.
```
- 還是改錯位置：請使用者在圖上畫紅圈，加一句 `Change only the area circled in red, and remove the red circles.`
- 用另一張圖當參考時，寫清楚每張的角色（第 1 張是要改的、第 2 張只參考植栽、第 3 張只參考位置），並寫明不要抄參考圖的什麼。
- 每改一次畫質會掉一點，改超過三次建議回到最早的圖，一次寫完整。

## 交給使用者之前
自己先看底圖：有沒有穿牆、浮空、露出地面邊緣、樹擋住主要立面。渲染結果跟模型比對窗數與分割，AI 改掉的地方告訴他。
渲染圖上的東西不是設計定案：使用者喜歡 AI 加的元素，要回頭加進模型和圖。
