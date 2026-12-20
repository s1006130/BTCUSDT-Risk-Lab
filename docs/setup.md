# 新測試站的部署與資料保護

## 1　保留 1.0，確認開發分支

原專案 [s1006130/BTCUSDT-Risk-Lab](https://github.com/s1006130/BTCUSDT-Risk-Lab) 的 main 及原 Streamlit app 保持不動。新分支為 feature/risk-lab-v2。若使用交付包的 Git bundle，在解壓後的目錄將分支還原到**新目錄**。

```bash
git clone --branch feature/risk-lab-v2 risk-lab-v2.bundle risk-lab-v2
cd risk-lab-v2
git status --short --branch
git log --oneline -7
git remote rename origin bundle
git remote add origin https://github.com/s1006130/BTCUSDT-Risk-Lab.git
```

已有原始開發 checkout 就略過還原。確認可公開程式、無私人資料、GitHub 已授予該專案內容寫入及工作流程權限後，才執行 `git push -u origin feature/risk-lab-v2`。若連接器回 403，請先檢查連線帳號與授權，保留本機提交，不強制推送。推送後到 GitHub 確認 branch 與最新提交，查看 Actions 驗證結果。

## 2　建立全新的 Streamlit Community Cloud 測試站

1. 管理員確認部署後，登入 [Streamlit Community Cloud](https://share.streamlit.io/)，選 Create app / Deploy a public app from GitHub。選取上述 repository、**feature/risk-lab-v2**、入口 **app.py**，進階設定選 Python 3.12。新 app 使用新的唯一網址。先留空 Secrets。
2. 開站後查看「行情總覽」，核對標記價、來源、台灣時間、兩輪更新及兩類 K 線。切換 BTC、ETH、SOL 與另外兩個交易對。若 API 拒絕當地存取或限流，記錄 HTTP 狀態或 retCode，停止上線驗收。不得改 IP、切換至測試行情或填入固定價格。
3. 先記下新站完整 HTTPS 網址，下方請以實際網域取代範本。使用私人測試環境時，須確認 OIDC 提供者可將瀏覽器導回該地址。Codex 私人預覽只供檢視，不能當正式回呼網址。

## 3　外部 PostgreSQL

1. 選擇能提供受信任 TLS 憑證與一般 PostgreSQL 連線的服務，例如 Neon 或 Supabase。專案建立者控制地區、費用、備份及帳號。使用新資料庫，建議 PostgreSQL 16，優先選直接或 session 連線。不要將管理密碼放在 Streamlit。
2. 用具建表和建角色權限的遷移帳號，在供應商 SQL 編輯器對新資料庫完整執行 [001_init.sql](../migrations/001_init.sql) 一次。此遷移用 transaction 建立 lab schema、五張表、索引、跨表複合外鍵、RLS 與不具登入權的 risk_lab_app。角色為叢集範圍，另建同叢集資料庫前要核對同名角色。若供應商不准建角色，請由管理員先處理權限。
3. 使用平台的角色介面建立專用登入角色 lab_web，以密碼管理器保管隨機密碼。確認它不擁有表、不具管理員、CREATEDB、CREATEROLE、BYPASSRLS 或其他管理角色權限。管理員執行以下授權，再用 lab_web 連入檢查。

```sql
GRANT risk_lab_app TO lab_web;
SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
FROM pg_roles WHERE rolname=current_user;
SELECT count(*) FROM lab.positions;
```

最後一行在未建立當次登入身分的 session 中應為 0。任何異常請停止。角色需 INHERIT。程式會在每個交易設定受驗證的 issuer / sub，RLS 依這一組值查內部 UUID。SQL 另有 owner_id 條件。RLS 可防漏寫擁有人條件，無法防範應用帳密被竊後攻擊者自行設定交易變數，因此禁止對外提供 DB 連線。

4. 連線字串選用 **lab_web**，密碼中的特殊字元做 URL percent-encoding。設定 `sslmode=verify-full&sslrootcert=system`。若為自有 CA，請將 sslrootcert 指向安全安裝的受信任根憑證檔，保留主機名稱驗證。請勿使用明文或停用驗證。資料庫主機須允許測試站的合規連線。
5. 正式開放前先對獨立的拋棄式測試資料庫跑一次相同遷移。用安全的環境變數方式設定 LAB_TEST_DSN 為受限角色的測試 DSN，執行 `python -m pytest -q tests/test_postgres.py`。這兩項測試建立並刪除隨機測試身分的資料，禁止使用正式資料庫。

## 4　Google OIDC

1. 在 [Google Cloud Console](https://console.cloud.google.com/) 建立或選擇專案。Google Auth Platform 中設定 Branding、Audience、聯絡資訊及必要的登入同意畫面。測試時將兩個由組長控制的 Google 帳號加入 Test users。只需基本 OIDC 身分。
2. 在 Clients 建立 Web application 類型 OAuth client。Authorized redirect URIs 填入 `https://新站網域/oauth2callback`，與 Secrets 完全相同，不要尾斜線。獨立開發客戶端可用 `http://localhost:8501/oauth2callback`。不要將 1.0 站台改為 2.0 的回呼網址。
3. 在新站的 Settings → Secrets，以 [.streamlit/secrets.example.toml](../.streamlit/secrets.example.toml) 為範本填入 client_id、client_secret、redirect_uri、server_metadata_url、lab.issuer、lab.database_url 與獨立 cookie_secret。可在自己可信任電腦用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 產生隨機 cookie_secret。不得傳到聊天、Git 或截圖。沒有交易所 API key 欄位。
4. 本機只放在忽略的 .streamlit/secrets.toml。伺服器可用 **LAB_DATABASE_URL** 覆蓋 lab.database_url。**LAB_TEST_DSN** 只在測試執行器使用。儲存後重新啟動新站，以兩個獨立瀏覽器設定檔登入。確認 Google 回傳 iss、sub、exp。過期時重新登入，同一瀏覽器已開啟的其他分頁請一併登出關閉。

[Streamlit OIDC 官方說明](https://docs.streamlit.io/develop/concepts/connections/authentication) · [Cloud Secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## 5　驗收、資料管理與復原

- 用 A 帳號核對自己可公開測試的資料，在「強平試算」確認後新增一筆。重新整理、保存目標、檢查少一步及原 M。再登入、重啟測試站後都應存在。B 不得看到 A 的部位、清單、事件或匯出。使用不同裝置同時編輯時，舊版本應失敗或要求重載。不要向開發者提供真實交易紀錄。
- 若只顯示「登入未設定」，先核對 Secrets 欄名、HTTPS、資料庫 TLS 參數與登入 client 設定。redirect_uri_mismatch 請核對完整網域與結尾。ERR_DB 請檢查驅動、TLS 信任、RLS、角色、網路及遷移。重新載入確認實際寫入狀態，避免重複操作。ERR_TIER_UNSUPPORTED 請檢查平台級距、槓桿及目標所屬區間，勿強行改用最低級距。
- 僅保存登入識別碼、手動紀錄、清單、必要異動事件與方案。備註只用純文字。不寫入公開 log，關閉伺服器的 SQL 參數紀錄及詳細錯誤輸出。CSV 只包含本人持倉與歷史，防護公式注入。永久刪除持倉時連同事件與方案刪除，刪除全部資料會連同使用者及清單移除，避免留下可識別的 DELETE 事件。重新登入會重新建立空帳號。
- 部署者需設定供應商備份、加密、存取權及輪替天數，並先向使用者揭露。刪除線上資料無法同時抹去供應商既有備份或已下載的 CSV。還原前停止寫入，將備份還原到隔離庫，重套已受理的刪除要求、驗證版本與 RLS、執行兩帳號驗收後才切換新站的 DSN。回退僅切換新站到已驗收的 v2 提交，保留 1.0 站台。
