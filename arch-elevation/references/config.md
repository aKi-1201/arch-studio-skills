# project.json 的 elevation

```json
"elevation": {
  "scale": 200, "paper": "A3", "style": "line", "light": "right",
  "label": "專案名稱（圖框右下）",
  "levels": ["1F", "2F", "RF"],
  "key_plan_z": 5.0,
  "neighbour_width": 18,
  "planting": [ … ],
  "sides": {
    "S": {
      "title": "SOUTH ELEVATION",
      "grid": [{"_name": "MAIN", "1": 0.0, "2": 6.0}, {"_name": "ANNEX", "5": 17.2, "6": 21.1}],
      "main_depth": -0.45, "bands": [0.6, 12.0],
      "glazing": [ … ], "erase": [[u0, z0, u1, z1, "h"]], "shadow_skip": [[u0, z0, u1, z1]],
      "neighbours": true, "neighbour_front": -3.0, "planting": []
    }
  }
}
```

| 欄位 | 說明 |
|---|---|
| `levels` | 要標的樓層；不寫 = 全部 ±0 以上 |
| `grid` | 柱線名稱 → 世界座標（S／N 用 x，W／E 用 y）。一排寫物件，兩排寫清單 |
| `main_depth` | 主立面在哪個深度。預設自動：最前面 4 m 內面積最大的一片。前面有小棟時，自動值會抓到小棟，看終端機印的數字決定要不要指定 |
| `bands` | 主立面往後多少內算近、中（m），之後算遠 |
| `merge_tol` | 深度差多少當同一面，預設 0.205 |
| `glazing` | 帷幕分割，格式同窗：`{"a","b","z0","z1","vs":[直框],"hs":[橫框],"doors":[{"a","b","z1","leaves":2}]}`，座標是世界座標與絕對高程 |
| `erase` | 拿掉某範圍的水平（`h`）或垂直（`v`）線，u = 圖上由左到右座標。只用在說得出理由的例外 |
| `shadow` | `false` 關掉；或改 `k`、`min`、`max`、`from`、`drop`、`recess`（true = 凹框內也投影） |
| `planting` | 花圃 `{"row": [[x,y],[x,y]], "w": [0.6,1.2], "h": 0.6, "dxf": "檔", "blocks": ["名稱"]}`；樹 `{"at": [x,y], "w": 4, "h": 5, "dxf": "檔", "block": "名稱"}`。素材路徑相對 project.json |

u 座標：由左到右。S：u = x；N：u = −x；W：u = −y；E：u = y。深度 d 沿視線方向，越大越遠。

## 指令
```
python -B -X utf8 elevkit.py S W E N            算線、出 DXF
python -B -X utf8 elev_render.py S W E N         出 PDF、預覽
python -B -X utf8 elev_render.py S --style sky --layers
```
大模型一面約 10–15 秒。1/200 A3 放不下時程式會停下來並建議紙張。

## 疑難
| 現象 | 原因 |
|---|---|
| 某面多出接縫線 | 兩片深度差超過 20 cm，或模型裡真的不齊 → 先看模型 |
| 整棟變很淡 | `main_depth` 抓到前面的小量體 |
| 窗不見了 | 位置超出牆、被更前面的東西擋住，或 S／N、W／E 座標鏡射寫反 |
| 圖上窗洞看到室內 | 窗在模型裡，但不在 `windows.json` → 補進清單或重跑 `rv_windows` |
| 少了使用者新加的窗 | 用了舊的抽取檔 |
