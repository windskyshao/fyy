# 介面範例（其他程式 ↔ fyy）

這裡每個 `.json` 是一則「對方實際會送來的請求」或「對方實際會回的內容」，
照對方程式碼抄下來的。`tests/test_contracts.py` 會逐一拿來打 fyy。

**要改介面格式時**：先改這裡的範例，再改 fyy；另一邊的對話拿同一份範例去對。
範例裡的佔位字（測試時各自替換，真的權杖不放進 repo）：
- `__FEEDBACK_TOKEN__` — 桌面版用的 `FEEDBACK_TOKEN`，只給 `/feedback`、`/cadastral_fail` 用。
- `__FYY_SUMMARY_TOKEN__` — fyy → landmap 用的 `FYY_SUMMARY_TOKEN`（`X-Fyy-Token` 標頭）。
- `__FYY_CALLBACK_TOKEN__` — landmap → fyy 用的 `FYY_CALLBACK_TOKEN`（`X-Fyy-Callback-Token` 標頭）。

> 2026-12-09 安全性分工：fyy 是**公開** repo，`FEEDBACK_TOKEN` 包在桌面版 exe 裡拆得出來，
> 所以伺服器對伺服器的呼叫**不能再用它**；兩個 FYY_* 權杖都只放在 Render / landmap 環境變數，不打包進任何發佈物。

| 檔案 | 誰送的 | 來源程式碼 |
|---|---|---|
| `feedback_desktop.json` | 地籍便民系統(意見回饋) | `landreg-desktop/main.py` 送 `FEEDBACK_URL` 那段 |
| `feedback_landmap.json` | 阿生地圖(緊急推播) | `landmap/server/landreg.py` `push_line()` |
| `report_push_daily.json` | 阿生地圖(每日檢查) | `landmap/server/owner_daily_check.py` |
| `report_push_watch.json` | 阿生地圖(守門員) | `landmap/tools/watch_site.py` `_push_watch_report()` |
| `cadastral_fail.json` | 地籍圖處理工具 | `landreg-desktop/cadastral_v03/fail_report.py` `send()` |
| `landmap_auth_company.json` | 阿生地圖回給 fyy | `landmap/server/app.py` `/api/auth/company` |
| `landmap_intel_line.json` | fyy 送給阿生地圖 | `fyy/app.py` `_intel_call()` → `landmap` `/api/intel/line` |

通訊錄三個端點(`/contacts/download`、`/meta`、`/upload`)的請求只有標頭沒有內容，
直接寫在 `tests/test_contacts.py`，對應 `landreg-desktop/main.py` 的 `_contacts_headers()`。

> 2026-12-23 資安：桌面版改送 `X-Landmap-Ticket`(阿生地圖 `POST /api/auth/fyy_ticket` 發的短效通行證，
> 只能拿去問 `/api/auth/company`、1 小時作廢)；fyy 問阿生地圖時把它放在 `X-Landmap-Ticket` 標頭(不當 cookie)。
> 舊版桌面送的 `X-Landmap-Session`(完整登入憑證)只收到 `LANDMAP_SESSION_LEGACY_UNTIL`(預設 2027-02-28)。**不要改回去送/收完整登入憑證。**
