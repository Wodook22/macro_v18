# data/market.py — yfinance / CNN Fear&Greed
import requests
import pandas as pd
import streamlit as st

from core.utils import record


@st.cache_data(ttl=900, show_spinner=False)
def fetch_prices(tickers: tuple, period: str = "2y") -> tuple[pd.DataFrame, pd.DataFrame]:
    """일괄 다운로드 → (close, volume). 실패 티커는 결측으로 두고 상태 기록"""
    import yfinance as yf
    tickers = list(dict.fromkeys(tickers))
    df = yf.download(tickers, period=period, auto_adjust=True,
                     progress=False, threads=True, group_by="column")
    if df is None or df.empty:
        record("yfinance", False, "다운로드 실패")
        return pd.DataFrame(), pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        close = df["Close"].copy()
        volume = df["Volume"].copy() if "Volume" in df.columns.get_level_values(0) else pd.DataFrame()
    else:  # 단일 티커
        close = df[["Close"]].rename(columns={"Close": tickers[0]})
        volume = df[["Volume"]].rename(columns={"Volume": tickers[0]}) if "Volume" in df else pd.DataFrame()
    close.index = pd.to_datetime(close.index).tz_localize(None)
    if not volume.empty:
        volume.index = pd.to_datetime(volume.index).tz_localize(None)
    bad = [t for t in tickers if t not in close.columns or close[t].dropna().empty]
    record("yfinance", True, f"{len(tickers)-len(bad)}/{len(tickers)} 성공"
           + (f", 실패: {','.join(bad[:5])}" if bad else ""))
    return close.dropna(how="all"), volume


@st.cache_data(ttl=600, show_spinner=False)
def fetch_fear_greed() -> dict | None:
    try:
        r = requests.get(
            "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        r.raise_for_status()
        d = r.json().get("fear_and_greed", {})
        record("CNN F&G", True)
        return {"score": round(float(d.get("score", float("nan"))), 1),
                "rating": d.get("rating", "")}
    except Exception as e:                       # noqa: BLE001
        record("CNN F&G", False, str(e)[:80])
        return None


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_etf_pe(etfs: tuple) -> dict:
    """ETF trailing PER — .info는 자주 깨지므로 전부 개별 try (§10-3)"""
    import yfinance as yf
    out, fail = {}, []
    for t in etfs:
        try:
            pe = yf.Ticker(t).info.get("trailingPE")
            out[t] = float(pe) if pe else None
        except Exception:                        # noqa: BLE001
            out[t] = None
            fail.append(t)
    record("yfinance:PER", len(fail) < len(etfs),
           f"실패 {len(fail)}/{len(etfs)}" if fail else "전체 성공")
    return out
