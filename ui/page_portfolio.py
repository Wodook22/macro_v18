# ui/page_portfolio.py — 추천 포트폴리오 + 내 포트폴리오 (§1-2/1-3 수정 반영)
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.config import SECTOR_ETFS, SECTOR_STOCKS
from core.utils import get_val, parse_my_portfolio, fmt_pct
from data.market import fetch_prices
from engine.optimize import (estimate_mu_cov, slsqp_max_sharpe, mc_frontier,
                             calc_cash)
from engine.risk import portfolio_risk_diagnostics, stress_test
from ui.common import get_state, get_geo, scored_sectors


def _universe(mode: str, scored: pd.DataFrame, top_n: int) -> tuple[list, dict]:
    etf2name = {v: k for k, v in SECTOR_ETFS.items()}
    top_etfs = list(scored.head(top_n).index)
    groups = {}
    if mode == "Sector ETF Only":
        assets = top_etfs + ["TLT", "GLD"]
        groups = {etf2name.get(e, e): [e] for e in top_etfs}
    elif mode == "Stocks Only":
        assets, groups = [], {}
        for e in top_etfs:
            sec = etf2name.get(e, e)
            picks = SECTOR_STOCKS.get(sec, [])[:3]
            assets += picks
            groups[sec] = picks
        assets += ["TLT", "GLD"]
    else:  # Hybrid
        assets, groups = list(top_etfs), {etf2name.get(e, e): [e] for e in top_etfs}
        for e in top_etfs[:2]:
            sec = etf2name.get(e, e)
            picks = SECTOR_STOCKS.get(sec, [])[:2]
            assets += picks
            groups[sec] = groups.get(sec, []) + picks
        assets += ["TLT", "GLD"]
    return list(dict.fromkeys(assets)), groups


def render():
    st.title("💼 포트폴리오")
    state = get_state()
    reg, liq, macro = state["regime"], state["liq"], state["macro"]
    geo_score, geo_label, _ = get_geo()

    mode = st.radio("구성 방식", ["Sector ETF Only", "Stocks Only", "Hybrid ETF + Stocks"],
                    horizontal=True)
    scored = scored_sectors(state)
    if scored.empty:
        st.error("섹터 스코어 계산 실패")
        return
    assets, groups = _universe(mode, scored, st.session_state.get("top_n", 3))

    close, _ = fetch_prices(tuple(assets + ["SPY"]), st.session_state.get("period", "2y"))
    avail = [a for a in assets if a in close.columns and close[a].dropna().shape[0] > 130]
    if len(avail) < 3:
        st.error("최적화 가능한 자산 부족")
        return
    rets = close[avail].pct_change().dropna()
    mu, cov = estimate_mu_cov(rets)

    # 동적 현금 (§4 지정학 자동점수 연동)
    hy = get_val(macro, "HY_1M_Chg")
    nfci = get_val(macro, "NFCI")
    cash_w = calc_cash(state["vix"], reg["label"], liq["state"],
                       credit_stress=(hy is not None and hy > 0.1),
                       nfci_tight=(nfci is not None and nfci > 0),
                       geo_score=geo_score)

    max_asset = st.session_state.get("max_asset", 0.25)
    max_sector = st.session_state.get("max_sector", 0.45)
    rf = st.session_state.get("rf", 0.04)

    w_risky = slsqp_max_sharpe(mu, cov, rf=rf, max_asset=max_asset,
                               sector_groups=groups, max_sector=max_sector)
    weights = (w_risky * (1 - cash_w)).round(4).to_dict()
    weights["CASH"] = round(cash_w, 4)
    st.session_state["_rec_weights"] = weights

    c1, c2 = st.columns([1, 1])
    with c1:
        st.subheader("추천 비중 (SLSQP Max-Sharpe)")
        wdf = (pd.Series(weights).sort_values(ascending=False)
               .rename("비중").to_frame())
        wdf["비중"] = wdf["비중"].map(lambda x: fmt_pct(x, 1))
        st.dataframe(wdf, width="stretch")
        st.caption(f"현금 {cash_w*100:.0f}% — VIX/레짐/유동성/신용/지정학({geo_label}) 반영. "
                   f"단일자산 ≤ {max_asset*100:.0f}%, 단일섹터 ≤ {max_sector*100:.0f}% "
                   "**제약이 실제로 강제됨** (v17.1 버그 수정)")
        st.warning("Max-Sharpe는 기대수익 추정오차에 민감합니다. 결과는 '정답'이 아니라 "
                   "출발점이며, 데이터 1~2주 차이로 비중이 흔들릴 수 있습니다.", icon="⚠️")
    with c2:
        st.subheader("효율적 프론티어 (시각화용 MC)")
        fr = mc_frontier(mu, cov, rf=rf, max_asset=max_asset)
        pr = float(w_risky @ mu)
        pv = float((w_risky @ cov @ w_risky) ** 0.5)
        fig = go.Figure()
        fig.add_scatter(x=fr["vol"], y=fr["ret"], mode="markers",
                        marker=dict(size=4, color=fr["sharpe"], colorscale="Viridis",
                                    showscale=True, colorbar=dict(title="Sharpe")),
                        name="시뮬레이션")
        fig.add_scatter(x=[pv], y=[pr], mode="markers",
                        marker=dict(size=14, color="red", symbol="star"),
                        name="SLSQP 최적해")
        fig.update_layout(height=380, xaxis_title="변동성", yaxis_title="기대수익",
                          margin=dict(t=20, b=10))
        st.plotly_chart(fig, width="stretch")

    # 추천 포트 리스크 진단
    diag = portfolio_risk_diagnostics(close, weights)
    if diag:
        st.subheader("리스크 진단 (추천 포트폴리오)")
        m = st.columns(5)
        m[0].metric("연환산 변동성", fmt_pct(diag["연환산 변동성"]))
        m[1].metric("SPY 베타", f"{diag.get('SPY 베타', float('nan')):.2f}")
        m[2].metric("일간 VaR95", fmt_pct(diag["일간 VaR95"], 2))
        m[3].metric("일간 CVaR95", fmt_pct(diag["일간 CVaR95"], 2))
        m[4].metric("집중도 HHI", f"{diag['HHI']:.3f}")

    st.divider()

    # ── 내 포트폴리오
    st.subheader("👤 내 포트폴리오 vs 추천")
    txt = st.text_area("보유 입력 (티커:비중%, 줄바꿈 구분)", "NVDA:20\nQQQ:30\nTLT:20\nCASH:30",
                       height=120)
    total_value = st.number_input("총 평가금액 ($)", value=10000, step=1000)
    mine = parse_my_portfolio(txt)
    if mine:
        st.session_state["_my_weights"] = mine
        all_assets = sorted(set(mine) | set(weights))
        comp = pd.DataFrame({
            "내 비중": [mine.get(a, 0) for a in all_assets],
            "추천 비중": [weights.get(a, 0) for a in all_assets]}, index=all_assets)
        comp["차이"] = comp["추천 비중"] - comp["내 비중"]
        comp["리밸런싱 금액 ($)"] = (comp["차이"] * total_value).round(0)
        comp_show = comp.copy()
        for c in ["내 비중", "추천 비중", "차이"]:
            comp_show[c] = comp_show[c].map(lambda x: fmt_pct(x, 1))
        st.dataframe(comp_show, width="stretch")

        my_tickers = [a for a in mine if a != "CASH"]
        cl2, _ = fetch_prices(tuple(set(my_tickers + ["SPY"])), "1y")
        d2 = portfolio_risk_diagnostics(cl2, mine) if not cl2.empty else None
        if d2:
            st.session_state["_my_var95"] = d2["일간 VaR95"]
            k = st.columns(4)
            k[0].metric("내 포트 변동성", fmt_pct(d2["연환산 변동성"]))
            k[1].metric("내 포트 베타", f"{d2.get('SPY 베타', float('nan')):.2f}")
            k[2].metric("내 포트 VaR95", fmt_pct(d2["일간 VaR95"], 2))
            k[3].metric("내 포트 HHI", f"{d2['HHI']:.3f}")

        st.subheader("스트레스 테스트 (내 포트폴리오)")
        stx = stress_test(mine)
        stx_show = stx.copy()
        stx_show["포트폴리오 손익"] = stx_show["포트폴리오 손익"].map(lambda x: fmt_pct(x, 1))
        st.dataframe(stx_show, width="stretch")
        st.caption("시나리오 충격은 자산군 단순 매핑 기반 추정치입니다. 정밀 분석이 아닌 "
                   "방향성 점검용으로만 사용하세요.")
