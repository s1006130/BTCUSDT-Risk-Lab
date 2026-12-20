import streamlit as st

from ui import calculator, dashboard
from ui.common import S, controls, header

st.set_page_config(page_title="Crypto Risk Lab 2.0", page_icon="📈", layout="wide")
header()
if "jump" in S:
    S.chart_symbol = S.pop("jump")
controls()
page = st.radio("功能", ["行情總覽", "強平試算"], horizontal=True)
if page == "行情總覽":
    dashboard.render()
else:
    calculator.render()
st.caption(
    "市場快照來源 Bybit 主網 · 估算與實際清算可能有差異 · 無自動交易或全天候提醒"
)
