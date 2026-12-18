"""工作 4：BTCUSDT 逐倉風險教學介面。所有計算交給工作 5。"""
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext
import re
import streamlit as st
import altair as alt
from src.risk_engine import calculate, compare, apply_margin
from src import rules

st.set_page_config(page_title="永續合約風險實驗室", page_icon="📊", layout="wide")
st.markdown("""<style>
.block-container {max-width: 1200px; padding-top: 2rem; padding-bottom: 3rem;}
[data-testid="stMetric"] {background:#fff;border:1px solid #d9e4ee;border-radius:12px;padding:15px;}
[data-testid="stMetricValue"] {font-size:1.65rem;}
h1 {letter-spacing:-.035em;font-size:2.4rem;}
h2 {font-size:1.45rem;letter-spacing:-.02em;}
[data-testid="stSidebar"] {border-right:1px solid #d9e4ee;}
</style>""", unsafe_allow_html=True)
S = st.session_state
DEFAULT = dict(direction="多", entry_price="100000", quantity="0.01",
               leverage="10", extra_margin="0", mark_price="90000")
for k,v in DEFAULT.items():
    S.setdefault(k,v)
S.setdefault("has_b",False)
S.setdefault("b_mode","槓桿")
S.setdefault("b_leverage","10")
S.setdefault("b_margin","0")
S.setdefault("confirm_apply",False)

def reset_b():
    S.has_b=False
    S.confirm_apply=False

def reset_all():
    for k,v in DEFAULT.items(): S[k]=v
    reset_b()

def plain_number(value):
    # UI 僅接受一般十進位小數；避免不受限的指數字串造成畫面格式化問題。
    return value if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)",value.strip()) else "invalid"

def input_a():
    return {k:S[k] if k=="direction" else plain_number(S[k]) for k in DEFAULT}

def copy_a():
    S.has_b=True
    S.b_leverage=S.leverage
    S.b_margin=S.extra_margin
    S.b_mode="槓桿"
    S.confirm_apply=False

def from_slider():
    S.mark_price=f"{S.mark_slider:.1f}"
    S.confirm_apply=False

def mark_change():
    S.confirm_apply=False

def change_mode():
    S.b_leverage=S.leverage
    S.b_margin=S.extra_margin

def use_margin():
    try:
        b=apply_margin(input_a())
        S.has_b=True
        S.b_mode="額外保證金"
        S.b_leverage=str(b["leverage"])
        S.b_margin=str(b["extra_margin"])
        S.confirm_apply=False
        S.apply_notice="已將反推方案寫入 B；A 保持不變。"
    except ValueError as exc:
        S.apply_notice=str(exc)

def fmt(n, digits=2, percent=False, signed=False):
    if not isinstance(n,Decimal): return "—"
    with localcontext() as ctx:
        ctx.prec=max(60, n.adjusted()+digits+10)
        if percent: n*=100
        n=n.quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
        if not n: n=abs(n)
        return ("+" if signed and n>0 else "")+f"{n:,.{digits}f}"

def status(r):
    if r["input_status"]!="OK":
        st.error(f"{r['input_status']}｜{r['error_message']}")
    elif r["stress_status"]=="觸及":
        st.error("觸及強平門檻")
    else:
        st.success("未觸及強平門檻")
        if r["error_message"] and r["post_status"]!="ERR_TIER":st.info(r["error_message"])

def show_result(r):
    status(r)
    a,b,c=st.columns(3)
    a.metric("預估強平價 · USDT/BTC",fmt(r["liquidation_price"]))
    b.metric("不利價格幅度",fmt(r["adverse_distance"],4,True)+("%" if r["adverse_distance"] is not None else ""))
    c.metric("配置總額 · USDT",fmt(r["allocated_margin"]))

def price_chart(a,ra,b,rb):
    # 僅把已計算的結果轉成繪圖數值，不參與門檻判定。
    points=[]
    for name,value,kind in [("開倉價",Decimal(a["entry_price"]),"開倉價"),
                             ("標記價",Decimal(a["mark_price"]),"標記價"),
                             ("A 強平價",ra["liquidation_price"],"A 強平價"),
                             ("B 強平價",rb["liquidation_price"] if rb else None,"B 強平價")]:
        if value is not None and value>0:
            points.append({"價格":float(value),"項目":name,"類型":kind,"顯示":fmt(value)})
    if len(points)<2:return
    scale=alt.Scale(zero=False)
    chart=alt.Chart(alt.Data(values=points)).mark_point(filled=True,size=150).encode(
       x=alt.X("價格:Q",scale=scale,title="USDT / BTC",axis=alt.Axis(format=",.0f")),
       y=alt.Y("項目:N",sort=["開倉價","標記價","A 強平價","B 強平價"],title=None),
       color=alt.Color("類型:N",scale=alt.Scale(domain=["開倉價","標記價","A 強平價","B 強平價"],range=["#64748b","#ce7c24","#c04b56","#087f75"]),legend=None),
       tooltip=["項目:N","顯示:N"])
    st.altair_chart(chart.properties(height=175),width="stretch")

with st.sidebar:
    st.header("風險實驗室")
    st.caption("BTCUSDT · 線性永續 · 逐倉")
    st.markdown("**課堂模擬**  |  "+rules.RULE_VERSION)
    st.divider()
    st.subheader("原始情境 A")
    st.radio("方向",["多","空"],horizontal=True,key="direction",on_change=reset_b)
    st.text_input("開倉價 E（USDT/BTC）",key="entry_price",max_chars=40,on_change=reset_b)
    st.text_input("數量 Q（BTC）",key="quantity",max_chars=40,on_change=reset_b)
    st.text_input("槓桿 L（倍）",key="leverage",max_chars=40,on_change=reset_b)
    st.text_input("既有額外保證金 M（USDT）",key="extra_margin",max_chars=40,on_change=reset_b)
    st.button("還原展示案例",on_click=reset_all,width="stretch")
    with st.expander("支援範圍與輸入規格"):
        st.markdown("單一部位、第一級距、無掛單、單一時點。E/P 步長 0.1，Q 步長 0.001 且至少 0.001 BTC，名義價值至少 100 USDT；L 為 1–100 整數，M 步長 0.01。級距上限 2,000,000 USDT。")

st.title("永續合約強平與壓力測試")
st.caption("同一部位、不同配置。在模擬價格下理解強平門檻與保證金的關係。")
st.warning("僅供課堂教學：不是即時行情、交易建議或交易所實盤計算器。")
st.subheader("共用模擬標記價格")
st.text_input("標記價格 P（USDT/BTC）",key="mark_price",max_chars=40,on_change=mark_change)
try:
    p=Decimal(plain_number(S.mark_price)); e=Decimal(plain_number(S.entry_price))
    if p.is_finite() and e.is_finite() and 0<p<=Decimal("2000000000") and 0<e<=Decimal("2000000000") and p%Decimal(".1")==0:
        # 以 0.1 為網格，動態涵蓋當前手動輸入，滑桿可作近似操作。
        lo=max(0.1,float(min(p,e/2).quantize(Decimal(".1"),rounding=ROUND_HALF_UP)))
        hi=max(lo+0.1,float(max(p,e*Decimal("1.5")).quantize(Decimal(".1"),rounding=ROUND_HALF_UP)))
        S.mark_slider=float(p)
        st.slider("拖曳標記價格（A、B 同步）",min_value=lo,max_value=hi,step=0.1,key="mark_slider",on_change=from_slider)
except (DecimalException,ValueError,OverflowError):
    pass
a=input_a()
ra=calculate(**a)
if ra["input_status"]!="OK":
    reset_b()
st.header("F1 · 原案強平試算")
show_result(ra)
if ra["input_status"]=="OK":
    st.caption("多單：標記價格下跌至門檻；空單：標記價格上漲至門檻。等號也屬觸及。")
    with st.expander("計算明細與規則"):
        st.table([{"欄位":label,"數值":fmt(ra[key],digits)} for label,key,digits in [
          ("開倉名義價值 EQ","entry_notional",2),("標記名義價值 QP","mark_notional",2),
          ("初始本金","initial_principal",2),("預留平倉費","estimated_close_fee",2),
          ("配置總額","allocated_margin",2),("分子 N","numerator",8),
          ("分母 H","denominator",8),("強平門檻原值（摘要）","liquidation_price",10),
          ("判定殘差 USDT","residual",10)]])
        st.write("維持保證金率 0.5% · 扣減額 0 USDT · Taker 費率 0.055%")
        st.caption("顯示價格與金額取 2 位、百分比取 4 位；實際門檻以 Decimal 及 10 位殘差判定，不使用畫面取位值。")

st.divider()
st.header("F2 · A/B 情境比較")
st.button("複製 A 為 B",key="copy",on_click=copy_a,disabled=ra["input_status"]!="OK")
b=rb=None
if S.has_b:
    st.caption(f"共同條件：{'做多' if a['direction']=='多' else '做空'} · E {a['entry_price']} · Q {a['quantity']} BTC · P {a['mark_price']}")
    st.radio("B 調整變因",["槓桿","額外保證金"],horizontal=True,key="b_mode",on_change=change_mode)
    col1,col2=st.columns(2)
    col1.text_input("B 槓桿 L",key="b_leverage",disabled=S.b_mode!="槓桿",max_chars=40)
    col2.text_input("B 既有額外保證金 M",key="b_margin",disabled=S.b_mode!="額外保證金",max_chars=40)
    b=dict(a,leverage=plain_number(S.b_leverage),extra_margin=plain_number(S.b_margin))
    rb=calculate(**b)
    l,r=st.columns(2)
    for box,label,data in [(l,"A · 原始情境",ra),(r,"B · 比較情境",rb)]:
        with box:
            with st.container(border=True):
                st.subheader(label)
                status(data)
                st.metric("預估強平價",fmt(data["liquidation_price"]))
                st.write("配置總額 (USDT)：",fmt(data["allocated_margin"]))
                st.write("不利幅度：",fmt(data["adverse_distance"],4,True)+("%" if data["adverse_distance"] is not None else ""))
    if rb["input_status"]=="OK":
        d=compare(a,b)
        x,y,z=st.columns(3)
        x.metric("B−A 配置總額 (USDT)",fmt(d["allocated_margin"],signed=True))
        y.metric("B−A 強平價",fmt(d["liquidation_price"],signed=True))
        z.metric("B−A 不利幅度（百分點）",fmt(d["adverse_distance"],4,True,True))
        distance=d["adverse_distance"]
        if distance==0:st.info("兩案強平門檻相同。")
        else:st.info(("A" if distance>0 else "B")+" 的不利幅度較小；在相同方向的不利價格移動中，較早觸及門檻。")
else:
    st.info("先複製 A，再針對 B 改變一項配置；修改 A 部位條件會清除 B。")
if ra["input_status"]=="OK":
    price_chart(a,ra,b,rb if rb and rb["input_status"]=="OK" else None)

st.divider()
st.header("F3 · 事前保證金反推")
st.caption("以 A 的原始部位為基準，在同一模擬標記價求最小新增保證金。")
amount=ra["min_extra_margin"]
if ra["input_status"]=="OK" and isinstance(amount,Decimal):
    c1,c2,c3=st.columns(3)
    c1.metric("最小新增額 · USDT",fmt(amount))
    c2.metric("追加後總 M · USDT",fmt(Decimal(a["extra_margin"])+amount))
    c3.metric("追加後預估強平價",fmt(ra["post_liquidation_price"]))
    st.write(f"追加後：**{ra['post_status']}**　｜　少 0.01 USDT：**{ra['one_step_less_status']}**")
    if amount==0: st.info("原案在本次情境已未觸及，無須新增。")
    st.checkbox("確認以 A 的槓桿與追加後 M 覆蓋 B",key="confirm_apply")
    st.button("套用反推至 B",key="apply",type="primary",disabled=not S.confirm_apply,on_click=use_margin)
    if "apply_notice" in S:st.success(S.pop("apply_notice"))
else:
    st.error("目前不可反推或套用："+str(ra["error_message"] or "請先修正原案輸入"))
st.caption("新增保證金是事前配置，不是強平後救回部位。未觸及只表示本次模擬尚未達門檻。")
with st.expander("模型限制與資料來源"):
    st.markdown("採 Bybit UTA BTCUSDT 逐倉公式的課堂固定版本 SIM-20261209；費率、步長、級距與槓桿為模擬設定，並非即時商品快照。排除跨倉、資金費累積、滑價、掛單及部分減倉。參考工作 2 文獻與工作 3 基準試算表。")
    st.markdown("[Bybit 官方逐倉清算規則](https://www.bybit.com/en/help-center/article/UTA-Trading-Rules-Liquidation-Process)")
