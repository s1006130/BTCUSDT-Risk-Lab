import streamlit as st

from src.domain import MESSAGES
from src.persistence import StorageError
from ui import account, calculator, dashboard, positions, settings
from ui.common import S, controls, header

st.set_page_config(page_title="Crypto Risk Lab 2.0", page_icon="📈", layout="wide")
with st.container(
    horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"
):
    header()
    repo = account.session()
if "jump" in S:
    S.chart_symbol = S.pop("jump")
pages = {
    "行情總覽": dashboard.render,
    "強平試算": calculator.render,
    "我的持倉": positions.render,
    "設定": settings.render,
}
with st.container(
    horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"
):
    page = st.segmented_control(
        "功能",
        list(pages),
        default="行情總覽",
        required=True,
        label_visibility="collapsed",
        key="page",
        width="content",
    )
    if page != "設定":
        with st.container(width="content"):
            controls()
if "notice" in S:
    st.success(S.pop("notice"))
try:
    pages[page](repo)
except StorageError as exc:
    st.error(MESSAGES.get(str(exc), str(exc)))
st.caption(
    "市場快照來源 Bybit 主網 · 估算與實際清算可能有差異 · 無自動交易或全天候提醒"
)
