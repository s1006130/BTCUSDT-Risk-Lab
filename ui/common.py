import time
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import streamlit as st

from src.market import POPULAR, Market

S = st.session_state


@st.cache_resource
def shared():
    return Market()


def zone():
    return ZoneInfo(S.get("zone", "Asia/Taipei"))


def when(ts, full=False):
    if not ts:
        return "—"
    dt = ts if isinstance(ts, datetime) else datetime.fromtimestamp(ts, UTC)
    return dt.astimezone(zone()).strftime("%Y-%m-%d %H:%M:%S" if full else "%H:%M:%S")


def fmt(n, places=None):
    if n is None:
        return "—"
    if places is not None:
        return f"{n:,.{places}f}"
    return f"{n:,f}".rstrip("0").rstrip(".") if "." in f"{n:f}" else f"{n:,f}"


def pct(r, places=2):
    return "—" if r is None else f"{r * 100:+.{places}f}%"


def interval():
    return None if S.get("paused") else S.get("interval", 10)


def catalog():
    c = shared().read("instruments-info")
    if not c.valid(time.time()):
        st.error("商品目錄暫不可用，停止選取與試算。" + c.error)
        return None
    return c


def symbols(c):
    return [s for s in POPULAR if s in c.data] + sorted(set(c.data) - set(POPULAR))


def quote_batch():
    b = shared().read("tickers", force=S.pop("refresh", False))
    if not b.valid(time.time()):
        st.error(
            "停止更新 · "
            + (b.error or "行情過期")
            + "。舊資料僅供參考，風險判定與反推暫停。"
        )
    else:
        st.badge("快照有效", icon=":material/check_circle:", color="green")
    if b.exchange_time:
        st.caption(
            f"Bybit 主網　交易所 {when(b.exchange_time, True)}　最近成功 {when(b.retrieved_at)}　資料年齡 {max(0, time.time() - b.exchange_time):.1f} 秒 · {zone()}"
        )
    return b


def header():
    st.html("""<style>
    .block-container{max-width:1320px;padding:2.5rem 3vw 3rem}
    body,p,table{font-variant-numeric:tabular-nums}
    .brand{display:flex;align-items:center;gap:12px;font-size:1.32rem;font-weight:760;letter-spacing:-.04em}
    .brand small{color:#087568;font-size:.7rem;letter-spacing:.04em;background:#d9f3ea;border-radius:5px;padding:3px 6px}
    .st-key-board,.st-key-ticket,.st-key-summary{background:white}
    @media(max-width:600px){.block-container{padding:3.6rem 1rem 2rem}.brand{font-size:1.1rem}}
    </style>
    <div class="brand"><svg width="36" height="36" viewBox="0 0 36 36">
    <rect width="36" height="36" rx="10" fill="#0c3042"/><path d="M5 21H11L15 10L21 27L25 15L28 21H31" stroke="#54e4c4" fill="none" stroke-width="2.6" stroke-linejoin="round"/></svg>
    Crypto Risk Lab <small>2.0</small></div>""")


def controls():
    with st.container(horizontal=True, vertical_alignment="center"):
        st.toggle("暫停更新", key="paused")
        if st.button("立即更新", icon=":material/refresh:"):
            S.refresh = True
        st.caption(f"每 {S.get('interval', 10)} 秒更新　·　Bybit 主網　·　USDT 永續")
