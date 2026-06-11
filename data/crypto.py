# data/crypto.py — CoinGecko (도미넌스 + 스테이블코인 시총)  §5-2
import pandas as pd
import streamlit as st

from core.config import STABLECOINS
from core.utils import record


def _cg():
    from pycoingecko import CoinGeckoAPI
    return CoinGeckoAPI()


@st.cache_data(ttl=600, show_spinner=False)
def fetch_global() -> dict | None:
    try:
        g = _cg().get_global()
        g = g.get("data", g)
        out = {
            "btc_dominance": g["market_cap_percentage"].get("btc"),
            "eth_dominance": g["market_cap_percentage"].get("eth"),
            "total_mcap_bn": g["total_market_cap"].get("usd", 0) / 1e9,
        }
        record("CoinGecko:global", True)
        return out
    except Exception as e:                       # noqa: BLE001
        record("CoinGecko:global", False, str(e)[:80])
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_stablecoin_mcap(days: int = 90) -> pd.Series | None:
    """USDT+USDC+DAI 시총 합계 일간 시계열 ($bn).
    증가 = 크립토 시장으로 신규 달러 유입 (도미넌스보다 직접적 유동성 프록시)"""
    cg = _cg()
    total = None
    try:
        for cid in STABLECOINS:
            d = cg.get_coin_market_chart_by_id(cid, "usd", days=days)
            mc = pd.DataFrame(d["market_caps"], columns=["ts", cid])
            mc["ts"] = pd.to_datetime(mc["ts"], unit="ms").dt.normalize()
            s = mc.groupby("ts")[cid].last() / 1e9
            total = s if total is None else total.add(s, fill_value=0)
        total = total.dropna()
        record("CoinGecko:stablecoin", True, f"{len(total)}일")
        return total
    except Exception as e:                       # noqa: BLE001
        record("CoinGecko:stablecoin", False, str(e)[:80])
        return None
