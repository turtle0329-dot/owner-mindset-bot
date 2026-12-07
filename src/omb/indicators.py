"""기술적 지표 (날짜 x 종목 표 단위로 한 번에 계산).

골든/데드크로스, MACD, OBV, 모멘텀, 볼린저밴드, 투자심리선, 봉 패턴, 차트 패턴(52주 돌파/이탈).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.rolling(n, min_periods=n).mean()


def ema(x: pd.DataFrame, n: int) -> pd.DataFrame:
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def macd(close: pd.DataFrame):
    line = ema(close, 12) - ema(close, 26)
    sig = line.ewm(span=9, adjust=False, min_periods=9).mean()
    return line, sig


def obv(close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    d = np.sign(close.diff()).fillna(0)
    return (d * volume.fillna(0)).cumsum().where(close.notna())


def bollinger_pctb(close: pd.DataFrame, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    m = sma(close, n)
    sd = close.rolling(n, min_periods=n).std()
    return (close - (m - k * sd)) / (2 * k * sd)


def psych_line(close: pd.DataFrame, n: int = 12) -> pd.DataFrame:
    up = (close.diff() > 0).astype(float).where(close.notna())
    return up.rolling(n, min_periods=n).mean()


def rsi(close: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    d = close.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    l = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + g / l)


def candles(o, h, l, c):
    """봉 패턴: +1 상승 신호(상승장악형, 망치형), -1 하락 신호(하락장악형, 유성형)."""
    po, pc = o.shift(1), c.shift(1)
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    down_trend = c < sma(c, 20)
    up_trend = c > sma(c, 20)
    bull_engulf = (pc < po) & (c > o) & (o <= pc) & (c >= po)
    bear_engulf = (pc > po) & (c < o) & (o >= pc) & (c <= po)
    hammer = down_trend & (lower >= 2 * body) & (upper <= 0.3 * body + 0.1 * rng)
    star = up_trend & (upper >= 2 * body) & (lower <= 0.3 * body + 0.1 * rng)
    return (bull_engulf | hammer).astype(int) - (bear_engulf | star).astype(int)


def tech_score(o, h, l, c, v) -> tuple[pd.DataFrame, dict]:
    """종합 기술 점수 (대략 -7 ~ +8). 높을수록 매수 유리, 낮을수록 매도."""
    s50, s200 = sma(c, 50), sma(c, 200)
    golden = (s50 > s200)
    cross_up = golden & ~golden.shift(1, fill_value=False)
    cross_dn = ~golden & golden.shift(1, fill_value=False)
    recent_up = cross_up.rolling(10, min_periods=1).max().astype(bool)
    recent_dn = cross_dn.rolling(10, min_periods=1).max().astype(bool)
    ml, ms = macd(c)
    ob = obv(c, v)
    ob_up = ob > sma(ob, 20)
    mom = c / c.shift(63) - 1
    pb = bollinger_pctb(c)
    pl = psych_line(c)
    cd = candles(o, h, l, c)
    hi52 = c.shift(1).rolling(252, min_periods=200).max()
    lo52 = c.shift(1).rolling(252, min_periods=200).min()
    trend_up = c > s200

    score = (
        np.where(golden, 1, -1) + np.where(recent_up, 1, 0) - np.where(recent_dn, 1, 0)
        + np.where(ml > ms, 1, -1)
        + np.where(ob_up, 1, -1)
        + np.where(mom > 0, 1, -1)
        + np.where((pb < 0) & trend_up, 1, 0) - np.where(pb > 1.05, 0.5, 0)
        + np.where(pl <= 0.25, 1, 0) - np.where(pl >= 0.75, 1, 0)
        + cd.values
        + np.where(c >= hi52, 1, 0) - np.where(c <= lo52, 1, 0)
    )
    score = pd.DataFrame(score, index=c.index, columns=c.columns).where(s200.notna())
    parts = {"sma50": s50, "sma200": s200, "macd": ml, "macd_sig": ms, "obv": ob, "mom63": mom,
             "pctb": pb, "psych": pl, "candle": cd, "golden": golden}
    return score, parts
