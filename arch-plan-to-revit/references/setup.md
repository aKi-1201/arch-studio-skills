# 安裝、連線、權限

## 組成
Revit ＋ pyRevit（7.1 以上，內建 agent MCP server）＋ Claude Code。Revit 開著、檔案開著，MCP 才有東西可操作。
曾評估過 OmniBridge-MCP，後來採用 pyRevit：能跑自己的 Python、有 dry run、有交易退回。

## 第一次安裝
1. 說明要下載什麼（pyRevit 官方 GitHub release、檔名、大小），**使用者同意後**才下載安裝。
2. 啟用 agent、把 `pyrevit.exe` 註冊成 MCP（路徑依實際安裝位置；確切參數以當版 `pyrevit --help` 和官方文件為準）：
   ```
   pyrevit configs agent enable
   ```
3. 重開 Revit（要看到 pyRevit 頁籤）和 Claude Code。`get_context` 有回版本與檔名就是通了。
設定檔：`%APPDATA%\pyRevit\pyRevit_config.ini` 的 `[agent]`（enabled、policy、engine = ironpython）。

## 核准模式
- `ask`：每次修改 Revit 會跳出確認，適合剛開始。
- `auto`：直接寫入，每次修改仍是一個可復原的動作。
使用者要「不要一直問」時，告訴他這是 `policy` 設定、代表什麼，由**他自己**切換。不要替他放寬。

## 開檔
請使用者自己用樣板開新專案並存檔取名（繁中樣板 `C:\ProgramData\Autodesk\RVT <年>\Templates\Default_M_CHT.rte`），檔名填進 `project.json` 的 `revit.doc`。
混凝土柱、梁族群多半不在樣板裡：請他用「插入 → 載入族群」載入，再把族群名稱與寬、深參數名填進 `column_family`、`column_params`、`beam_family`、`beam_params`。
繁中版曾用過：「混凝土柱」柱寬／柱深、「混凝土樑」樑寬／樑深。名稱不確定就查：
```python
result = [(s.FamilyName, [p.Definition.Name for p in s.Parameters]) for s in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(DB.BuiltInCategory.OST_StructuralColumns)]
```
沒有族群也能做：程式會用實體代替，剖面、立面、渲染都正常。

## 連不上
| 狀況 | 處理 |
|---|---|
| `no_revit`、清單是空的 | Revit 沒開、還在載入（可能要一兩分鐘），或裝完沒重開 |
| `revit_busy` 一直不退 | Revit 有對話框開著，常見是「最近未儲存專案」。請使用者按掉並存檔 |
| `document_changed` | 開著的不是指定的檔。問使用者，不要改 `document` 硬上 |
| 工具不見了 | 重新載入 pyrevit 工具；再不行重開 Claude Code |
