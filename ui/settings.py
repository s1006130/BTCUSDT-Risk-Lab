import streamlit as st

from ui.account import logout
from ui.common import S


def render(repo):
    st.subheader("設定與說明")
    st.caption("偏好設定僅在本次連線有效。")
    S.zone = st.selectbox(
        "顯示時區", ["Asia/Taipei", "UTC"], index=int(S.get("zone") == "UTC")
    )
    S.interval = st.select_slider(
        "自動更新間隔（秒）", [10, 15, 20, 30], value=S.get("interval", 10)
    )
    S.alert = st.slider("距離提醒（%）", 1, 50, S.get("alert", 5))
    st.write(
        "距離以標記價為分母。提醒僅在頁面開啟及資料有效時顯示，預設 5% 僅供介面提示。"
    )
    st.markdown(
        "[Bybit 強平公式](https://www.bybit.com/en/help-center/article/UTA-Trading-Rules-Liquidation-Process)　·　[風險級距](https://bybit-exchange.github.io/docs/v5/market/risk-limit)"
    )
    st.write(
        "行情取自 Bybit V5 公開主網。只支援 UTA 單向 USDT 線性永續逐倉，無活動掛單、關閉 AMR。費率和部位需本人核對，估算可能受資金費與平倉費影響。"
    )
    st.subheader("個人資料")
    st.write(
        "登入後儲存辨識碼、觀察清單、手動持倉、方案與事件，供本人追蹤。保留至主動刪除。關閉僅封存，刪除會清除關聯紀錄。供應商備份依其保存期限輪替。"
    )
    if repo:
        st.download_button(
            "匯出我的持倉與歷史 CSV",
            repo.export(),
            "positions.csv",
            "text/csv",
            on_click="ignore",
        )
        with st.form("erase_all", enter_to_submit=False):
            yes = st.checkbox("永久刪除本站本人的所有資料並登出，無法復原")
            if st.form_submit_button("確認刪除全部資料") and yes:
                repo.erase()
                logout()
    else:
        st.info("尚未登入或未設定私人服務。")
