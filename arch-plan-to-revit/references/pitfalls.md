# 踩過的坑

## IronPython 2.7 與 API
| 現象 | 原因、解法 |
|---|---|
| 模組裡的中文變亂碼 | workspace 模組的中文字串用 `_u(u"…")`；從 JSON 讀的沒問題 |
| `ElementId` 多載不明 | `DB.ElementId(Int64(i))`（rvkit 的 `eid`） |
| `long is not JSON serializable` | 編號先轉 `int()` |
| 迴圈中途 iterator 失效 | 改模型前先 `list(collector)` |
| 找不到一般牆類型 | 用 `IsVerticallyHomogeneous()` 判斷；`IsVerticallyCompound` 對一般牆也是真 |
| 沒有 3D 視圖，窗找不到牆 | `rv_windows` 會自己建一個「<KEY> work 3D」 |
| 名稱建立失敗 | 視圖、類型名稱不能有 `:` 等符號 |
| `cp950` 編碼錯誤（一般 Python） | 一律 `python -B -X utf8` |

## 整批退回
- 「無法保持接合元素」：在接合的牆上開洞常見。`rvkit.run` 已經處理：警告消掉、有預設解法的照預設解。自己寫交易時也要用 `rvkit.run`。
- **dry_run 通過不代表 commit 會過**：失敗處理發生在 commit。重要步驟看報告的 `committed`。

## 幾何
- 牆帶和板邊的細縫會被當成板邊，長出假的小梁 → modelkit 會先收縮再膨脹。
- 樓梯只有兩三級時，梯板底面會退化 → 程式改成實心。
- 地面實體把地下室的洞填滿 → `set_site` 要扣掉地下室範圍。
- 內建玻璃欄杆嵌板寬度固定，轉角會有空隙 → 用自己的 `glass`，會平均分配。
- 編號在重跑後全部換新，不要寫死在程式裡；用標記或位置找。

## 手改保護（真的發生過）
- 整個重建把使用者手調的牆洗掉過一次。之後才有 snapshot／diff／protect。
- 保護一道牆時，**垂直相交**的牆不能被當成重複；使用者搬走的元素，**原位置**不能補建。這兩點 `blocked()` 和 `user_keep.json` 已處理，
  改這兩段程式時，要重測「搬一道牆、刪一塊平台、移一扇窗 → protect → 全部重跑」，數量必須一樣。
- 使用者用滑鼠拖走的窗，原來的洞還在、新位置沒有洞。請他說位置，由 `window_spec.py` 改。

## 立面與模型不同步
窗進了模型之後使用者又加了窗，重畫立面時要用**最新的**清單和重新抽的模型，否則會少窗。
先跑 `rv_elev_extract`，再畫；數量跟模型裡的窗對一次。
