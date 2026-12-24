# arch-studio-skills

建築設計課用的五份 [Claude Code](https://claude.com/claude-code) skill，從草圖、平面、Revit 模型，一路到立面、剖面和實體模型。
說明以繁體中文撰寫，法規與出圖習慣以台灣為準。

| Skill | 做什麼 |
|---|---|
| [arch-sketch-to-plan](arch-sketch-to-plan/SKILL.md) | 手繪草圖＋基地 CAD → 配置圖、各層平面、房型平面（DXF、實際比例 PDF） |
| [arch-plan-to-revit](arch-plan-to-revit/SKILL.md) | 平面 CAD → Revit 模型（透過 pyRevit MCP），再架鏡頭出渲染底圖 |
| [arch-elevation](arch-elevation/SKILL.md) | 從模型出立面圖：線寬層次、陰影、窗框、鄰房與植栽；整理手繪的開窗 |
| [arch-section](arch-section/SKILL.md) | 從模型出剖面圖：塗黑、遮擋、依深度分線寬、自動清線與檢查 |
| [arch-model-cutsheet](arch-model-cutsheet/SKILL.md) | 圖面 → 實體模型的零件、A4 紙樣或雷切 DXF、組裝順序 |

```
草圖 → arch-sketch-to-plan → arch-plan-to-revit ─┬→ arch-elevation
                                                 ├→ arch-section
                                                 └→ arch-model-cutsheet
```

`arch-plan-to-revit`、`arch-elevation`、`arch-section` 共用同一個工作資料夾，建議一起安裝。

## 安裝
把五個資料夾放進 `~/.claude/skills/`（Windows PowerShell）：

```powershell
git clone https://github.com/aKi-1201/arch-studio-skills.git
Copy-Item arch-studio-skills\arch-* "$HOME\.claude\skills\" -Recurse -Force
```

`-Force` 會蓋掉同名檔案；自己改過 skill 的話先備份。裝好後開新的對話，直接用平常的話說需求就會用到。

## 需要的東西
- Python 3 與套件：`pip install ezdxf shapely matplotlib numpy pymupdf`
- `arch-plan-to-revit`：Revit 與 pyRevit MCP，安裝方式見 [setup.md](arch-plan-to-revit/references/setup.md)

## 沒有附上的檔案
平面用的家具、衛浴 CAD 圖塊庫**沒有放進來**，因為來源不允許重新散布圖塊檔。
少了它，用到圖塊的指令（`d.lib()`、有水槽或爐台的 `counter()`）會出錯，牆、門窗、標註不受影響。
要補齊的話，照 [SOURCES.md](arch-sketch-to-plan/assets/blocks/SOURCES.md) 下載來源檔，再跑 `arch-sketch-to-plan/assets/blocks/build_library.py`。
