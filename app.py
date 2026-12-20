import streamlit as st

from ui import dashboard
from ui.common import S, controls, header

st.set_page_config(page_title="Crypto Risk Lab 2.0", page_icon="📈", layout="wide")
header()
if "jump" in S:
    S.chart_symbol = S.pop("jump")
controls()
dashboard.render()
st.caption(
    "市場快照來源 Bybit 主網 · 估算與實際清算可能有差異 · 無自動交易或全天候提醒"
)
