# Phase 0 盤點與設計

基線為 s1006130/BTCUSDT-Risk-Lab 的 main，f41f8ee2f1ac1bd73a6baa50391aab3fe81c7609。開發分支 feature/risk-lab-v2。原 app.py 與說明逐位元複製到 legacy/，原 src/risk_engine.py、src/rules.py 不變。用 python -m streamlit run legacy/app.py 啟動課堂版。基線及部署 zip 均沒有 tests，pytest 收集 0 件，無從驗證歷史 222 項。tests/test_legacy.py 是本次新增。

|1.0 SIM-20261209|2.0 Bybit UTA|
|---|---|
|BTC，手動 P 與固定示例|Trading USDT 線性永續，批次 ticker.markPrice，30 秒內|
|E/P 0.1，Q 0.001，最低 100 USDT，1–100 倍整數|instruments-info 價格區間、tick、數量、最低名義及槓桿步長。成交均價及官方 mark 可有額外小數|
|MMR 0.005，扣減 0，200 萬上限|risk-limit 每幣獨立，按 qP 選級距、回查 qLP 與 qT|
|費率 0.00055|逐筆由本人抄錄並註記時間，未確認拒算|
|F1、F2 A/B、F3 壓力價，距離相對 E|距離相對 P，壓力價與目標 LP 分開，另有手動追蹤。A/B 留在原版|

## 資料流與安全邊界

```mermaid
flowchart LR
  Bybit[Bybit V5 公開 GET] --> Cache[公開快照與限流]
  Cache --> UI[Streamlit 行情與試算]
  Cache --> Risk[純函式正算及反推]
  UI --> Risk
  OIDC --> Identity[issuer + subject]
  Identity --> Repo[交易與擁有人檢查]
  Repo <--> DB[(PostgreSQL + RLS)]
  Repo --> UI
```

訪客可看行情、查詢合約與試算。個人功能要有 OIDC 與外部 TLS PostgreSQL，無設定拒絕私人讀寫。只有手動確認才建立、編輯或關閉紀錄。帳戶級資料不進共享快取。只支援單向逐倉、無掛單、AMR 關閉，無資產匯總或交易行為。缺資料、過期、未知費率及不支援級距停止相應計算。UTC 保存，介面預設台北。Python 3.12，桌面與手機均需測試。

## 官方依據與版本

2026-12-20 UTC 讀取下列官方文件，公式版 UTA-2026-10-15。文件日期不等於實際商品規則時間。

- [UTA 強平流程，2026-10-15](https://www.bybit.com/en/help-center/article/UTA-Trading-Rules-Liquidation-Process)。僅採 USDT 逐倉。觸發依標記價，費用可能造成差異。官方多單例 40,000 × 1、50 倍、追加 3,000、MMR 0.5%、taker 0.055% 得 36,380.25。
- [保證金調整，2026-06-18](https://www.bybit.com/en/help-center/article/Understanding-the-Adjustment-and-Impact-of-the-New-Margin-Calculation)。2025-09-02 起逐步套用，逐倉 IM 用開倉價，MM 及持倉級距依標記價，另需考慮掛單。
- [維持保證金，2026-04-16](https://www.bybit.com/en/help-center/article/Maintenance-Margin-USDT-Contract)。上界含等號，D 累加前級上限乘 MMR 差。文件範例表不可當現行參數。
- [V5 risk-limit](https://bybit-exchange.github.io/docs/v5/market/risk-limit)。逐幣用 id、riskLimitValue、maintenanceMargin、initialMargin、maxLeverage、mmDeduction。只在 isLowestRisk=1 或相鄰 MMR 相同且前級扣減為零時按累加公式將空扣減解作 0。當前與未來 LP 跨級距的實盤處理未完整驗證，拒算。
- [合約](https://bybit-exchange.github.io/docs/v5/market/instrument)、[行情](https://bybit-exchange.github.io/docs/v5/market/tickers)、[標記 K 線](https://bybit-exchange.github.io/docs/v5/market/mark-kline)、[成交 K 線](https://bybit-exchange.github.io/docs/v5/market/kline)、[限流](https://bybit-exchange.github.io/docs/v5/rate-limit)。

令 s 為多單 −1，空單 +1。C=qE，A=1+sf，B=q(1+sr)。LP=[C+s(C/L+M/A+D)]/B，距離=s(LP−P)/P，PnL=−sq(P−E)。所需總額=A[s(TB−C)−C/L−D]。目標允許等號，壓力價排除等號。追加量以 0.01 USDT 作估算步長，與入金規格無關。正算復核本步及前一步。未納入資金費、滑價、已結算盈虧或帳戶變化，請自行對照交易所。
