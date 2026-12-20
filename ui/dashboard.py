import time
from datetime import datetime

import plotly.graph_objects as go
import streamlit as st

from src.market import INTERVALS, POPULAR
from ui.common import (
    S,
    catalog,
    fmt,
    interval,
    pct,
    quote_batch,
    shared,
    symbols,
    when,
    zone,
)


def chart(s, kind, period, t, show_mark, lp=None):
    path = "mark-price-kline" if kind == "標記價" else "kline"
    key = (path, s, period)
    if S.get("paused") and S.get("_kkey") == key:
        k = S._kline
    else:
        k = shared().read(path, s, INTERVALS[period])
        S._kkey = key
        S._kline = k
    if not k.valid(time.time()):
        st.warning("歷史 K 線暫不可用　" + k.error)
        return
    x = [datetime.fromtimestamp(a, zone()).replace(tzinfo=None) for a in k.data]
    o, h, low, c = zip(*k.data.values(), strict=True)
    fig = go.Figure(
        go.Candlestick(
            x=x,
            open=o,
            high=h,
            low=low,
            close=c,
            increasing_line_color="#008674",
            decreasing_line_color="#d64a50",
            name=kind,
        )
    )
    if t and show_mark:
        fig.add_hline(
            y=float(t.mark),
            line_dash="dot",
            line_color="#007d70",
            annotation_text=f"標記 {fmt(t.mark)}",
            annotation_position="top left",
        )
    if lp is not None:
        fig.add_hline(
            y=float(lp),
            line_dash="dash",
            line_color="#c23845",
            annotation_text="估算強平",
        )
    fig.update_layout(
        height=340,
        margin=dict(l=0, r=70, b=46, t=18),
        yaxis_automargin=True,
        xaxis_automargin=True,
        xaxis_rangeslider_visible=False,
        yaxis_side="right",
        dragmode=False,
        xaxis_showgrid=False,
        yaxis_gridcolor="#e8eef1",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#536779",
    )
    st.plotly_chart(
        fig,
        theme=None,
        config={"displayModeBar": False, "scrollZoom": False},
        width="stretch",
    )
    st.caption(
        f"歷史{kind} K 線 · {period} · {zone()} · 取得於 {when(k.retrieved_at)}　最後一根可能尚未收盤"
    )


def render(repo=None):
    c = catalog()
    if not c:
        return
    options = symbols(c)
    a, b, d = st.columns([2, 2, 2])
    s = a.selectbox("搜尋交易對", options, key="chart_symbol")
    kind = b.segmented_control(
        "歷史價格",
        ["標記價", "成交價"],
        default="標記價",
        selection_mode="single",
        required=True,
    )
    period = d.segmented_control("週期", list(INTERVALS), default="15m", required=True)

    @st.fragment(run_every=interval())
    def screen():
        cat = catalog()
        if not cat or s not in cat.data:
            st.warning("合約已不可用，請重新選取")
            return
        ticks = quote_batch()
        t = ticks.ticker(s, time.time())
        if t:
            with st.container(border=True, key="board"):
                color = "rise" if t.change >= 0 else "fall"
                arrow = "▲" if t.change >= 0 else "▼"
                st.html(f"""<div class="quotes">
                    <div>{s} · 標記價<strong>{fmt(t.mark)}</strong><span class="change {color}">{arrow} {pct(t.change)}　24h</span></div>
                    <div>最新成交價<strong>{fmt(t.last)}</strong></div>
                    <div>指數價<strong>{fmt(t.index)}</strong></div>
                    <div>資金費率<strong>{pct(t.funding, 5)}</strong>下次 {when(t.next_at, True)}</div></div>""")
                with st.container(
                    horizontal=True,
                    horizontal_alignment="distribute",
                    vertical_alignment="center",
                ):
                    st.caption(
                        f"{s}　{kind} · {period}　價格單位 USDT / {cat.data[s].base}"
                    )
                    show = st.checkbox("顯示最新標記線", value=True)
                chart(s, kind, period, t if ticks.valid(time.time()) else None, show)
        else:
            st.warning("此商品缺少完整行情")
        st.subheader("市場動態")
        selected = S.get("watch", [a for a in POPULAR if a in cat.data])
        scope = st.radio(
            "顯示範圍",
            ["觀察清單", "全部合約"],
            horizontal=True,
            label_visibility="collapsed",
        )
        data = selected if scope == "觀察清單" else sorted(cat.data)
        rows = []
        for sym in data:
            q = ticks.data.get(sym)
            if q and sym in cat.data:
                rows.append(
                    {
                        "交易對": sym,
                        "標記價": float(q.mark),
                        "最新成交價": float(q.last),
                        "指數價": float(q.index),
                        "24h %": round(float(q.change * 100), 4),
                        "資金費率 %": float(q.funding * 100)
                        if q.funding is not None
                        else None,
                        "下次資金費": when(q.next_at, True),
                        "更新": when(q.exchange_time),
                    }
                )
        if not rows:
            st.info("目前無完整行情，請檢查清單或稍後再試。")
            return
        st.caption("單位 USDT / 基礎幣 · 點欄名排序，選取資料列切換圖表。")
        ev = st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key=f"markets_{scope}_{s}_{hash(tuple(row['交易對'] for row in rows))}",
        )
        if ev.selection.rows and ev.selection.rows[0] < len(rows):
            choice = rows[ev.selection.rows[0]]["交易對"]
            if choice != s:
                S.jump = choice
                st.rerun()

    screen()
    with st.expander("編輯觀察清單"):
        watch = st.multiselect(
            "追蹤合約",
            options,
            default=[a for a in S.get("watch", POPULAR) if a in options],
            max_selections=40,
        )
        if st.button("儲存清單"):
            if repo:
                repo.save_watch(watch)
            S.watch = watch
            st.rerun()
        st.caption("登入後可跨裝置保存，訪客僅本次連線有效。")
