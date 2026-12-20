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
    return S.get("interval", 10) if not S.get("paused") else 5


def catalog():
    c = shared().read("instruments-info")
    if not c.valid(time.time()):
        st.error("商品目錄暫不可用，停止選取與試算。" + c.error)
        return None
    return c


def symbols(c):
    return [s for s in POPULAR if s in c.data] + sorted(set(c.data) - set(POPULAR))


def quote_batch():
    force = S.pop("refresh", False)
    if S.get("paused") and not force and "_frozen" in S:
        b = S._frozen
    else:
        b = shared().read("tickers", force=force)
        S._frozen = b
    if not b.valid(time.time()):
        st.error(
            "停止更新 · "
            + (b.error or "行情過期")
            + "。舊資料僅供參考，風險判定與反推暫停。"
        )
    else:
        if S.get("paused"):
            st.caption("⏸ 暫停自動更新 · 舊快照將於 30 秒後失效")
        else:
            st.html(
                f'<div class="feed"><b>●　快照有效</b> Bybit 主網　交易所 {when(b.exchange_time, True)}　最近成功 {when(b.retrieved_at)}　資料年齡 {max(0, time.time() - b.exchange_time):.1f} 秒 · {zone()}</div>'
            )
            return b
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
    .brand:before{content:"";display:block;width:2rem;height:2rem;border-radius:8px;background:linear-gradient(115deg,#073347 0 38%,#57dbbe 38% 49%,#073347 49% 56%,#57dbbe 56% 66%,#073347 66% 100%)}
    .feed{color:#506a79;font-size:.86rem;line-height:1.7}
    .feed b{color:#007768;margin-right:1rem}
    .quotes{display:grid;grid-template-columns:1.4fr 1fr 1fr 1fr;gap:16px;color:#536979;font-size:.85rem;}
    .quotes strong{display:block;color:#102b3d;font-size:clamp(1.2rem,2.1vw,1.85rem);font-variant-numeric:tabular-nums;font-weight:600;line-height:1.45;overflow-wrap:anywhere}
    .quotes .rise{color:#007669}.quotes .fall{color:#b33a43}
    .quotes .change{font-size:.85rem;font-weight:600}
    .brand small{color:#087568;font-size:.7rem;letter-spacing:.04em;background:#d9f3ea;border-radius:5px;padding:3px 6px}
    .st-key-board,.st-key-ticket,.st-key-summary{background:white}
    @media(max-width:720px){.quotes{grid-template-columns:1fr 1fr;gap:10px}.feed{font-size:.78rem}.block-container{padding:3.6rem 1rem 2rem}.brand{font-size:1.1rem}}
    </style>
    <div class="brand">
    Crypto Risk Lab <small>2.0</small></div>""")


def controls():
    with st.container(horizontal=True, vertical_alignment="center"):
        st.toggle("暫停更新", key="paused")
        if st.button("立即更新", icon=":material/refresh:"):
            S.refresh = True
        st.caption(
            "行情已暫停"
            if S.get("paused")
            else f"每 {S.get('interval', 10)} 秒更新　·　USDT 永續"
        )
