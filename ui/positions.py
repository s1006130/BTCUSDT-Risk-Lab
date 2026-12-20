from decimal import Decimal as D

import streamlit as st

from src.domain import amount
from src.persistence import StorageError, decode
from src.tracking import portfolio, totals
from ui.calculator import evaluate, form, problem
from ui.common import S, catalog, fmt, interval, pct, quote_batch, shared, when, zone


def changed(msg):
    S.notice = msg
    st.rerun()


def details(repo, row):
    rec = decode(row)
    p = rec.position
    st.subheader(
        f"{p.symbol}　{p.side} · {'追蹤中' if row['state'] == 'OPEN' else '已關閉'}"
    )
    st.caption(
        f"手動紀錄　開倉 {when(row['opened_at'], True)}　最後編輯 {when(row['updated_at'], True)}　版本 {row['version']}"
    )
    st.write(
        f"均價 {fmt(p.entry)} USDT　數量 {fmt(p.quantity)} {p.symbol[:-4]}　槓桿 {fmt(p.leverage)}×　額外 M {fmt(p.extra)} USDT　費率 {pct(rec.fee.rate, 6)}"
    )
    if rec.notes:
        st.text(rec.notes)
    if row["state"] == "OPEN":
        action = st.segmented_control(
            "管理紀錄",
            ["風險與目標", "編輯", "記錄追加", "關閉"],
            default="風險與目標",
            required=True,
            key=f"action_{row['id']}",
        )
        if action == "風險與目標":
            evaluate(rec, repo, row)
        elif action == "編輯":
            c = catalog()
            if c and p.symbol in c.data:
                try:
                    update = form(
                        c.data[p.symbol], f"edit_{row['id']}_{row['version']}", rec
                    )
                    if update:
                        repo.edit(row, update)
                        changed("已保存編輯")
                except ValueError as e:
                    problem(str(e))
            else:
                st.warning("商品不可用，保留原始紀錄。")
        elif action == "記錄追加":
            with st.form(f"add_{row['id']}_{row['version']}", enter_to_submit=False):
                raw = st.text_input("已在交易所實際追加的金額 · USDT", max_chars=36)
                confirmed = st.checkbox("我已在交易所完成追加，確認更新手動紀錄 M")
                if st.form_submit_button("記錄實際追加") and confirmed:
                    try:
                        repo.add_margin(row, amount(raw))
                        changed("已更新 M 與追加事件。")
                    except ValueError as e:
                        problem(str(e))
        elif st.button(
            "確認關閉本地紀錄，不會在交易所平倉",
            key=f"close_{row['id']}_{row['version']}",
        ):
            repo.close(row)
            changed("已移至歷史。")
    else:
        st.info(f"已於 {when(row['closed_at'], True)} 關閉，歷史不隨行情重算。")
    with st.expander("紀錄事件與已保存方案"):
        events, plans = repo.history(row["id"])
        for ev in events:
            snap = ev["necessary_snapshot"]
            st.text(
                f"{when(ev['recorded_at'], True)}　{ev['event_type']}　v{snap['version']}　M {fmt_amount(snap['extra_margin'])} USDT"
            )
        for plan in plans:
            st.write(
                f"{when(plan['created_at'], True)} · {'目標' if plan['mode'] == 'target' else '壓力'} {fmt(plan['target_price'])}　估算追加 {fmt(plan['added_margin'])} USDT　LP {fmt(plan['resultant_lp'], 8)} USDT"
            )
            st.caption(
                f"當時版本 {plan['position_version']} · 行情 {when(plan['market_snapshot_at'], True)} · 規則 {plan['rule_snapshot_hash'][:12]} · 未自動補款"
            )
    with st.expander("永久刪除此筆紀錄"):
        with st.form(f"delete_{row['id']}_{row['version']}", enter_to_submit=False):
            yes = st.checkbox("確認一併刪除事件和方案，無法復原")
            if st.form_submit_button("永久刪除") and yes:
                repo.delete(row)
                changed("已刪除此筆紀錄與關聯資料。")


def fmt_amount(n):
    from decimal import Decimal

    return fmt(Decimal(n))


def render(repo):
    st.subheader("我的持倉")
    if not repo:
        st.info(
            "需要登入並連接資料庫才能查看、保存與匯出私人持倉。行情和強平試算仍可使用。"
        )
        return
    rows = repo.positions()
    if not rows:
        st.info("尚無紀錄。請至「強平試算」套用條件，確認後新增。")
        return
    with st.expander("篩選紀錄"):
        a, b, c = st.columns(3)
        sym = a.multiselect("合約", sorted({r["symbol"] for r in rows}))
        direction = b.multiselect("方向", ["Long", "Short"])
        risk = c.multiselect(
            "風險與狀態", ["已觸及", "接近", "未觸及", "未知", "已關閉"]
        )
        op, cl = st.columns(2)
        opened = op.date_input("開倉日期範圍", value=())
        closed = cl.date_input("關閉日期範圍", value=())

    def in_dates(ts, bounds):
        if not bounds:
            return True
        return bool(ts and bounds[0] <= ts.astimezone(zone()).date() <= bounds[-1])

    @st.fragment(run_every=interval())
    def overview():
        try:
            current = repo.positions()
        except StorageError:
            st.error("讀取失敗，請重新登入或檢查資料庫。")
            return
        ticks = quote_batch()
        results = portfolio(current, shared(), ticks, D(str(S.get("alert", 5))) / 100)
        near, touched, unknown, total = totals(results)
        a, b, c, d = st.columns(4)
        a.metric("追蹤中", len(results))
        b.metric("接近 / 已觸及", f"{near} / {touched}")
        c.metric("未知", unknown)
        d.metric("估算未實現盈虧 · USDT", fmt(total, 2))
        st.caption(
            "合計涵蓋所有未關閉的手動紀錄，未計資金費等費用。任一筆未知時不加總，篩選只影響下表。"
        )
        if touched:
            st.error(
                "有紀錄已觸及模型門檻。請核對平台成交、減倉與保證金變化，更新手動紀錄。"
            )
        if near:
            st.warning(f"有 {near} 筆進入 {S.get('alert', 5)}% 提醒範圍。")
        table = []
        ids = []
        for row in current:
            r = results.get(row["id"])
            status = r.status if r else "已關閉"
            if (
                (sym and row["symbol"] not in sym)
                or (direction and row["side"] not in direction)
                or (risk and status not in risk)
                or not in_dates(row["opened_at"], opened)
                or not in_dates(row["closed_at"], closed)
            ):
                continue
            ids.append(row["id"])
            table.append(
                {
                    "合約": row["symbol"],
                    "方向": row["side"],
                    "風險": status,
                    "標記價": fmt(r.mark) if r else "—",
                    "估算強平價": fmt(r.display) if r else "—",
                    "距離": pct(r.distance) if r else "—",
                    "盈虧 USDT": fmt(r.pnl, 4) if r else "—",
                    "目標 LP": fmt(row["target_lp"]),
                    "開倉價": fmt(row["entry_price"]),
                    "數量": fmt(row["quantity"]),
                    "槓桿": fmt(row["leverage"]),
                    "M USDT": fmt(row["extra_margin"]),
                    "費率": pct(row["fee_rate"], 6),
                    "更新": when(
                        r.snapshot_at if r and r.ok else row["updated_at"], True
                    ),
                    "資料": r.reason_code if r else "歷史",
                    "開倉": when(row["opened_at"], True),
                    "關閉": when(row["closed_at"], True),
                }
            )
        if table:
            st.caption("點選資料列查看下方明細 · 價格單位 USDT / 基礎幣")
            ev = st.dataframe(
                table,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                width="stretch",
                key=f"holdings_{hash(tuple(ids))}_{S.get('selected_id', '')}",
            )
            if ev.selection.rows and ev.selection.rows[0] < len(ids):
                selected = ids[ev.selection.rows[0]]
                if S.get("selected_id") != selected:
                    S.jump_row = selected
                    st.rerun()
        else:
            st.info("沒有符合條件的紀錄。")

    overview()
    choices = {r["id"]: r for r in rows}
    if S.get("jump_row") in choices:
        S.detail = S.pop("jump_row")
        S.selected_id = S.detail
    pick = st.selectbox(
        "查看紀錄",
        list(choices),
        key="detail",
        format_func=lambda key: (
            f"{choices[key]['symbol']} · {choices[key]['state']} · {when(choices[key]['opened_at'], True)}"
        ),
    )
    details(repo, choices[pick])
