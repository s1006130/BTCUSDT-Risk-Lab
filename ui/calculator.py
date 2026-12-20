import time
from datetime import datetime
from decimal import Decimal as D

import streamlit as st

from src.domain import MESSAGES, FeeInput, Position, amount, calculate, required_margin
from src.market import MarketError
from src.persistence import StorageError
from src.records import Record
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
from ui.dashboard import chart


def problem(code):
    st.warning(f"未知 · {code}　{MESSAGES.get(code, '請更新行情與規則後再試。')}")


def stamp(text):
    try:
        return (
            datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S")
            .replace(tzinfo=zone())
            .timestamp()
        )
    except (ValueError, OverflowError, OSError):
        raise ValueError("ERR_INPUT") from None


def field(n):
    return fmt(n).replace(",", "") if n is not None else ""


def form(spec, key="draft", old=None):
    p = old.position if old else None
    with st.form(key, enter_to_submit=False):
        st.markdown(f"**{spec.symbol}　·　逐倉條件**")
        side = st.radio(
            "方向",
            ["Long", "Short"],
            horizontal=True,
            index=int(bool(p and p.side == "Short")),
            format_func=lambda s: "做多 Long" if s == "Long" else "做空 Short",
        )
        left, right = st.columns(2)
        e = left.text_input(
            f"平均開倉價 · USDT / {spec.base}",
            field(p.entry) if p else "",
            max_chars=36,
        )
        q = right.text_input(
            f"數量 · {spec.base}", field(p.quantity) if p else "", max_chars=36
        )
        lev = left.text_input("槓桿 · 倍", field(p.leverage) if p else "", max_chars=36)
        extra = right.text_input(
            "既有額外保證金 M · USDT",
            field(p.extra) if p else "0",
            max_chars=36,
            help="僅填已額外追加的有效保證金，請勿填入初始本金、總保證金或累計入金。若受資金費影響無法確認，請先核對。",
        )
        fee = st.text_input(
            "本人抄錄的 taker 費率 · %",
            field(old.fee.rate * 100) if old else "",
            max_chars=20,
            help="輸入百分比數字，不含 % 符號。請確認適用於此合約。",
        )
        st.caption(f"時間以 {zone()} 填寫，格式 YYYY-MM-DD HH:MM:SS")
        now = when(time.time(), True)
        seen = st.text_input(
            "費率抄錄時間",
            when(old.fee.observed_at, True) if old else now,
            max_chars=19,
        )
        opened = st.text_input(
            "開倉時間", when(old.opened, True) if old else now, max_chars=19
        )
        with st.expander("選填 · 平台對照與備註"):
            hint = st.text_input(
                "平台風險級距 ID",
                str(p.tier_hint) if p and p.tier_hint else "",
                max_chars=9,
            )
            lp = st.text_input(
                "手動抄錄強平價 · USDT",
                field(old.manual_lp) if old else "",
                max_chars=36,
            )
            lp_at = st.text_input(
                "強平價抄錄時間",
                when(old.manual_at, True) if old and old.manual_at else now,
                max_chars=19,
            )
            notes = st.text_area("備註", old.notes if old else "", max_chars=500)
        confirmed = st.checkbox(
            "確認為 Bybit UTA 單向逐倉、無掛單、關閉自動追加，且已核對 M 與費率。"
        )
        if not st.form_submit_button(
            "保存編輯" if old else "套用條件並試算", type="primary", width="stretch"
        ):
            return None
    if not fee.strip():
        raise ValueError("ERR_FEE_UNKNOWN")
    if hint and (not hint.isascii() or not hint.isdecimal()):
        raise ValueError("ERR_INPUT")
    pos = Position(
        spec.symbol,
        side,
        amount(e),
        amount(q),
        amount(lev),
        amount(extra, True),
        confirmed,
        int(hint) if hint else None,
    )
    rec = Record(
        pos,
        FeeInput(amount(fee, True) / 100, stamp(seen)),
        stamp(opened),
        amount(lp) if lp else None,
        stamp(lp_at) if lp else None,
        notes,
    )
    rec.validate()
    return rec


def rules_info(r):
    spec = r.spec
    st.caption(
        f"價格步長 {spec.tick}　數量步長 {spec.qty_step}　最低 {spec.min_qty} {spec.base} / {spec.min_notional} USDT　槓桿 {spec.min_leverage}–{spec.max_leverage}×，步長 {spec.leverage_step}"
    )
    with st.expander("合約限制與風險級距"):
        st.write(
            f"價格區間 {spec.min_price}–{spec.max_price} USDT / {spec.base}。平均成交價及標記價可有額外小數。"
        )
        st.caption(
            f"Bybit instruments-info + risk-limit · {when(r.retrieved_at, True)} · {r.revision} · {r.version[:12]}"
        )
        st.dataframe(
            [
                {
                    "ID": t.id,
                    "上限 USDT": fmt(t.cap),
                    "MMR": pct(t.mmr, 4),
                    "IMR": pct(t.imr, 4),
                    "扣減 USDT": fmt(t.deduction),
                    "最大槓桿": fmt(t.max_leverage),
                }
                for t in r.tiers
            ],
            hide_index=True,
            width="stretch",
            height=200,
        )


def evaluate(rec, repo=None, row=None):
    p = rec.position
    s = p.symbol

    @st.fragment(run_every=interval())
    def results():
        try:
            if row and repo.get(row["id"])["version"] != row["version"]:
                st.warning("持倉已有更新，請重新載入。")
                return
            show_result()
        except StorageError as exc:
            st.error(MESSAGES.get(str(exc), str(exc)))

    def show_result():
        b = quote_batch()
        try:
            rules = shared().rules(shared().read("instruments-info"), s)
        except MarketError as exc:
            problem(str(exc))
            return
        t = b.ticker(s, time.time())
        args = (p, t, rules, rec.fee)
        risk = calculate(*args, now=time.time(), alert=D(str(S.get("alert", 5))) / 100)
        if not risk.ok:
            problem(risk.reason_code)
            return
        st.subheader(f"{s}　{'多' if p.side == 'Long' else '空'}　{fmt(p.leverage)}×")
        st.caption(
            f"已套用 · 開倉 {fmt(p.entry)}　數量 {fmt(p.quantity)} {rules.spec.base}　M {fmt(p.extra)} USDT　費率 {pct(rec.fee.rate, 6)}（{rec.fee.source} {when(rec.fee.observed_at, True)}）"
        )
        if risk.status == "已觸及":
            st.error("已觸及模型門檻，請核對交易所部位。系統不會自動關閉紀錄。")
        elif risk.status == "接近":
            st.warning("接近模型門檻，已進入自訂提醒範圍。")
        else:
            st.success("未觸及模型門檻")
        a, bx = st.columns(2)
        a.metric("估算強平價 · USDT", fmt(risk.display))
        bx.metric("標記價 · USDT", fmt(risk.mark))
        a.metric("距離門檻", pct(risk.distance, 4))
        bx.metric("估算未實現盈虧 · USDT", fmt(risk.pnl, 4))
        st.caption(
            f"級距 ID {risk.tier_id} · 未扣資金費等費用。結果僅供估算，實際清算以平台為準。"
        )
        if rec.manual_lp:
            st.write(
                f"手動對照 {fmt(rec.manual_lp)} USDT（{when(rec.manual_at, True)}）· 估算減對照 {fmt(risk.lp - rec.manual_lp, 6)} USDT，未經 API 驗證。"
            )
        with st.expander("查看計算明細"):
            tier = next(i for i in rules.tiers if i.id == risk.tier_id)
            st.write(
                f"開倉名義 {fmt(p.entry * p.quantity)} USDT　標記名義 {fmt(t.mark * p.quantity)} USDT　初始本金 {fmt(p.entry * p.quantity / p.leverage, 6)} USDT"
            )
            st.write(
                f"按標記名義選級距，MMR {pct(tier.mmr, 4)}，扣減 {tier.deduction} USDT。門檻與目標均須在同級距。"
            )
            st.code(
                "s = 多 −1 / 空 +1\nC = 開倉價 × 數量\nLP = [C + s(C/L + M/(1+sf) + D)] / [q(1+sr)]\n距離 = s(LP − 標記價) / 標記價",
                language=None,
            )
            st.caption(
                f"規則 {rules.version[:12]} · {when(rules.retrieved_at, True)} · 以未取位數值判定"
            )
        st.divider()
        st.subheader("追加保證金反推")
        mode = st.radio("計算條件", ["目標強平價", "壓力標記價"], horizontal=True)
        target_mode = mode == "目標強平價"
        st.caption(
            (
                "多單 LP ≤ 目標，空單 LP ≥ 目標。允許相等。"
                if target_mode
                else "多單 LP < 壓力價，空單 LP > 壓力價。相等即觸及。"
            )
            + "估算步長 0.01 USDT。"
        )
        old = row["target_lp"] if row and target_mode else None
        raw = st.text_input(
            mode + " · USDT / " + rules.spec.base,
            field(old),
            max_chars=36,
            key=f"goal_{s}_{mode}_{row['id'] if row else 'draft'}",
        )
        if raw:
            try:
                target = amount(raw)
            except ValueError:
                problem("ERR_INPUT")
                return
            plan = required_margin(
                *args, target, "target" if target_mode else "stress", now=time.time()
            )
            if not plan.ok:
                problem(plan.reason_code)
                return
            if not plan.added:
                st.info("已符合，不需要追加，0 USDT。這不保證未來安全。")
            x, y = st.columns(2)
            x.metric("最小新增額 · USDT", fmt(plan.added, 2))
            y.metric("追加後 M · USDT", fmt(plan.total))
            st.write(
                f"正算 LP {fmt(plan.original_lp, 10)} → {fmt(plan.resultant_lp, 10)} USDT　目標 {fmt(plan.target)} 已達成"
            )
            st.caption(
                ("少 0.01 USDT 未達標" if plan.added else "少一步不適用")
                + "　·　快照 "
                + when(plan.ticker_at)
                + "　規則 "
                + when(rules.retrieved_at)
                + "　僅供規劃，未補款。"
            )
            if repo and row and st.button("保存方案，不變更 M"):
                repo.plan(row, plan)
                S.notice = "已保存方案，原有 M 不變。"
                st.rerun()
        if st.checkbox("查看標記 K 線與強平線"):
            chart(s, "標記價", "15m", t, True, risk.lp)
        if not row:
            if repo:
                with st.form("confirm_new"):
                    ok = st.checkbox("確認以上條件為本人實際持倉，新增手動紀錄")
                    if st.form_submit_button("新增至我的持倉") and ok:
                        repo.create(rec)
                        S.pop("draft", None)
                        S.notice = "已新增手動持倉。"
                        st.rerun()
            else:
                st.caption("登入並連接資料庫後可新增至我的持倉。")

    results()


def render(repo=None):
    cat = catalog()
    if not cat:
        return
    s = st.selectbox("試算交易對", symbols(cat), key="calc_symbol")
    try:
        rules_info(shared().rules(cat, s))
    except MarketError as exc:
        problem(str(exc))
        return
    if S.get("draft") and S.draft.position.symbol != s:
        S.pop("draft")
    left, right = st.columns([1, 1.25], gap="large")
    with left:
        try:
            rec = form(cat.data[s], "draft_" + s)
            if rec:
                S.draft = rec
        except ValueError as exc:
            S.pop("draft", None)
            problem(str(exc))
    with right:
        if S.get("draft"):
            evaluate(S.draft, repo)
        else:

            @st.fragment(run_every=interval())
            def preview():
                b = quote_batch()
                if b.valid(time.time()) and s in b.data:
                    st.metric(s + " 標記價 · USDT", fmt(b.data[s].mark))
                st.info(
                    "請輸入已核對的持倉條件並套用。可在試算結果指定目標強平價或壓力價。"
                )
                st.caption(
                    "行情不會自動填入開倉價。修改表單後請重新套用，右側僅反映上次提交的條件。"
                )

            preview()
