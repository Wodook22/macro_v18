# ui/page_backtest.py — 섹터 로테이션 백테스트 (§1-4: 실거래와 같은 스코어 함수)
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.config import SECTOR_ETFS, DEFAULT_SCORE_W
from core.utils import fmt_pct
from data.market import fetch_prices
from engine.backtest import run_backtest


def render():
    st.title("⏪ 백테스트 — 섹터 로테이션")

    c1, c2, c3 = st.columns(3)
    years = c1.slider("기간 (년)", 2, 10, 5)
    top_n = c2.slider("보유 섹터 수", 1, 6,
                      int(st.session_state.get("top_n") or 3))
    cost_bps = c3.number_input("왕복 거래비용 (bp)", 0.0, 50.0,
                               float(st.session_state.get("cost_bps") or 5.0),
                               step=1.0)

    period = f"{years + 1}y"  # 룩백(스코어 계산 200일) 여유분 +1년
    with st.spinner("가격 데이터 로드/시뮬레이션 중..."):
        close, _ = fetch_prices(tuple(list(SECTOR_ETFS.values()) + ["SPY"]),
                                period)
        if close.empty:
            st.error("가격 데이터 로드 실패")
            return
        start = (pd.Timestamp.today() - pd.DateOffset(years=years)) \
            .strftime("%Y-%m-%d")
        w = st.session_state.get("score_weights", DEFAULT_SCORE_W)
        res = run_backtest(close, start=start, top_n=top_n,
                           bench="SPY", cost_bps=cost_bps, weights=w)

    if res is None:
        st.error("백테스트 실패 — 기간이 너무 짧거나 데이터 부족")
        return

    st.warning(res["note"])

    # ── 에쿼티 커브
    eq, beq = res["equity"], res["bench_equity"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=eq.index, y=eq, name=f"전략 (Top {top_n})",
                             line=dict(color="#4da6ff", width=2)))
    fig.add_trace(go.Scatter(x=beq.index, y=beq, name="SPY (Buy&Hold)",
                             line=dict(color="#888", width=1.5, dash="dot")))
    fig.update_layout(height=420, margin=dict(t=30, b=10),
                      yaxis_title="누적수익 (배)", hovermode="x unified",
                      legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")

    # ── 성과 비교표
    rows = []
    for k in res["stats"]:
        s, b = res["stats"][k], res["bench_stats"].get(k)
        if isinstance(s, float) and abs(s) < 5:  # 비율류 지표
            rows.append({"지표": k, "전략": fmt_pct(s) if "샤프" not in k
                         else f"{s:.2f}",
                         "SPY": (fmt_pct(b) if "샤프" not in k
                                 else f"{b:.2f}") if b is not None else "—"})
        else:
            rows.append({"지표": k, "전략": f"{s:.2f}",
                         "SPY": f"{b:.2f}" if b is not None else "—"})
    st.subheader("성과 요약")
    st.dataframe(pd.DataFrame(rows), width="stretch",
                 hide_index=True)

    # ── 보유 이력
    with st.expander("월별 보유/거래비용 이력"):
        h = res["holdings"]
        if h.empty:
            st.caption("이력 없음")
        else:
            st.dataframe(h, width="stretch", hide_index=True)
            st.caption(f"평균 회전비용 {h['비용(bp)'].mean():.1f}bp/월 · "
                       f"총 리밸런싱 {len(h)}회")
