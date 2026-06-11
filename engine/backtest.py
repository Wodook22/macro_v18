# engine/backtest.py — 섹터 로테이션 백테스트 (§1-4 수정)
# 핵심: engine/scoring.score_assets와 "같은 함수" 사용 (가격 5축).
# 룩어헤드 방지: t월말까지 데이터로 스코어 → t+1월 첫 거래일부터 보유
import numpy as np
import pandas as pd

from core.utils import perf_stats
from engine.scoring import score_assets, PRICE_AXES


def run_backtest(close: pd.DataFrame, start: str, top_n: int = 3,
                 bench: str = "SPY", cost_bps: float = 5.0,
                 weights: dict | None = None) -> dict | None:
    close = close.dropna(how="all").loc[start:]
    if close.empty or bench not in close.columns:
        return None
    # 스코어 계산엔 룩백(최대 200일)이 필요하므로 전체 close를 받고 시작일 이전 데이터도 활용
    rebal_dates = close.resample("ME").last().index
    rebal_dates = [d for d in rebal_dates if d >= pd.Timestamp(start)]
    if len(rebal_dates) < 6:
        return None

    daily = close.pct_change()
    port_ret = pd.Series(0.0, index=close.index)
    prev_w: dict = {}
    holdings_log = []

    for i, t in enumerate(rebal_dates[:-1]):
        hist = close.loc[:t]                          # ← t 시점까지의 데이터만
        if len(hist) < 130:
            continue
        scored = score_assets(hist, volume=None, weights=weights, bench=bench)
        scored = scored[[c for c in scored.columns if c in PRICE_AXES + ["score"]]]
        picks = list(scored.head(top_n).index)
        new_w = {p: 1.0 / top_n for p in picks}

        nxt = rebal_dates[i + 1]
        period = daily.loc[t:nxt].iloc[1:]            # t 다음 거래일부터
        if period.empty:
            continue
        r = period[picks].mean(axis=1)

        turnover = sum(abs(new_w.get(a, 0) - prev_w.get(a, 0))
                       for a in set(new_w) | set(prev_w))
        cost = turnover * cost_bps / 10000.0
        if len(r):
            r.iloc[0] -= cost                         # 리밸런싱 직후 첫 거래일 차감
        port_ret.loc[r.index] = r
        prev_w = new_w
        holdings_log.append({"date": t.date(), "보유": ", ".join(picks),
                             "비용(bp)": round(turnover * cost_bps, 1)})

    port_ret = port_ret.loc[rebal_dates[0]:]
    eq = (1 + port_ret).cumprod()
    bench_eq = (1 + daily[bench].loc[eq.index].fillna(0)).cumprod()
    return {
        "equity": eq, "bench_equity": bench_eq,
        "stats": perf_stats(eq), "bench_stats": perf_stats(bench_eq),
        "holdings": pd.DataFrame(holdings_log),
        "note": ("⚠️ 백테스트는 가격 기반 5축(RS1M/RS3M/추세/저변동/낙폭)만 검증합니다. "
                 "거래량·레짐적합·밸류에이션 축은 과거 시점 재구성이 어려워 제외 — "
                 "실거래 스코어와 동일 함수를 사용하되 축이 줄어든 버전임을 유의하세요. "
                 "종목(개별주) 백테스트는 생존편향 때문에 제공하지 않습니다."),
    }
