# Crypto Risk Lab 2.0｜永續合約風險追蹤台

以 Bybit 主網公開快照追蹤使用者手動記錄的單向逐倉部位。估算清算門檻、標記價距離和未實現盈虧，或計算指定強平價所需的最小新增保證金。無下單、入金、錢包、交易所帳戶同步與全天候通知功能。

[模型與依據](docs/model.md) · [驗收結果](docs/acceptance.md) · [部署與資料保護](docs/setup.md) · [1.0 說明](legacy/README.md)

![Bybit 公開快照驗收畫面，歷史截圖](docs/evidence/market.png)

## 啟動

Python 3.12。在包含 app.py 的目錄執行。公開行情和試算不需要 Secrets 或交易所金鑰。沒有登入與資料庫設定時，私人持倉功能會關閉。

macOS / Linux

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -c requirements.lock
python -m pytest -q
python -m streamlit run app.py
```

Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements.lock
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run app.py
```

開啟終端機顯示的本機 URL。測試條件為 Linux + Python 3.12.14，Windows 與 macOS 指令尚未在實機驗證。requirements.lock 為 Linux 版本約束，其他平台的額外相依套件由 pip 解析。

## 操作

1. 在「行情總覽」搜尋合約，切換 K 線類型和週期。K 線屬歷史資料。即時區的標記價、最新成交價與指數價各自獨立。下方可排序、點選資料列及編輯觀察清單。
2. 到「強平試算」選定交易對，填寫方向、平均開倉價、基礎幣數量、槓桿、已追加的有效額外保證金 M，以及本人帳戶的 taker 費率百分比和時間。M 不含初始本金。若受資金費影響而無法核對，請暫停試算。提交前請核對時間。
3. 確認為 Bybit UTA、USDT 線性永續、逐倉、單向、無活動掛單、AMR 關閉，按「套用條件並試算」。未提交的草稿不影響右側結果。平台 LP 可作手動對照，不代表 API 已驗證。
4. 在結果下方指定目標強平價，或改用壓力標記價。檢查原始 LP、最小追加額、重算結果及少一步測試。目標模式允許相等，壓力模式不允許。若已觸及，請核對實際部位狀態。
5. 完成登入及資料庫設定後，核對試算結果，再勾選確認並按「新增至我的持倉」。每人每合約只允許一筆開啟中紀錄。重新整理後可看風險、選取紀錄、編輯、保存方案、確認已追加、關閉或刪除。保存方案不會更動 M。歷史只保存手動紀錄與事件，未重建過去行情。關閉只封存本地紀錄。
6. 「設定」可切換台北時間與 UTC、更新間隔、提醒百分比，匯出自己的持倉和已關閉紀錄，或刪除本人資料。時間及提醒偏好僅在本次連線有效。CSV 請妥善保管。

## 適用範圍

- 僅讀取 https://api.bybit.com/v5/market/ 下的 instruments-info、tickers、risk-limit、mark-price-kline 及 kline。ticker 是批次快照，回應時間不代表每個商品最後一筆成交時間。前端活動時預設每 10 秒更新，伺服器各程序各自共用公開快取。手動更新亦受最短間隔與限流保護。
- ticker 快取 7 秒，資料最長 30 秒。合約目錄快取 10 分、風險表 3 分，兩者最長 15 分。K 線快取 40 秒，最多 120 秒。暫停行情後仍檢查過期。斷線、資料不全或規則失效時停算，不使用備用價格。單一工具調用最多重試一次，403 暫停至少 10 分鐘，429 遵守 Retry-After。
- 數字為一般十進位，最多 18 位小數，個別金額及量的運算上限 10¹⁵，費率比值在 [0,1)。支援當前標記、目標和推算門檻均落在同一個核實級距的情形，未支援跨級距、全倉或組合保證金。新合約規則若使舊資料失效，保留紀錄並顯示未知。強平價與盈虧皆為估算，不構成投資建議。

## 維護與測試

- 2.0 入口為 app.py，UI 在 ui/，公開資料與風控在 src/market.py、src/domain.py、src/tracking.py。src/auth.py、src/records.py、src/persistence.py 與 migrations/001_init.sql 處理登入和手動紀錄。版本差異詳見模型文件。
- 1.0 入口為 legacy/app.py。從專案根目錄執行 `python -m streamlit run legacy/app.py`。保留原始程式、固定參數及原部署 zip，該 zip 只適用於 1.0。2.0 不引用原始固定規則。
- `python -m pytest -q` 預設離線，未設定 LAB_TEST_DSN 時跳過兩項 PostgreSQL 測試。詳見 [資料庫程序](docs/setup.md)。`python -m scripts.live` 另行讀取公開主網，約半分鐘，會列印時間、價格、規格及兩種 K 線筆數。請在允許連線的地區執行。
- 開發環境改安裝 `python -m pip install -r requirements-dev.txt -c requirements.lock`。接著執行 `ruff check .`、`ruff format --check .`、`mypy src/auth.py src/domain.py src/market.py src/persistence.py src/records.py src/tracking.py`。Git checkout 可用 `python -m scripts.scan` 掃描追蹤檔。CI 使用隔離的臨時 PostgreSQL，不讀正式密鑰。
