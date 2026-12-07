"""가격 데이터: Yahoo(현재 상장 종목) + Tiingo(상장폐지 종목), 로컬 CSV 캐시.

저장 형식 data/prices/<TICKER>.csv
  date, open, high, low, close (배당·분할 반영 수정가), volume, raw_close (실제 체결가, 시총 계산용)
"""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import http
from .config import DATA

PRICE_DIR = DATA / "prices"
MISSING = DATA / "prices_missing.json"
TIINGO_LOG = DATA / "tiingo_quota.json"
TIINGO_MONTHLY_LIMIT = 480  # 무료 500종목/월, 여유분


# 티커가 바뀐 회사: 옛 티커 -> 지금 티커 (같은 회사, Yahoo 에 전체 이력 있음)
RENAMES = {
    "ABC": "COR", "ANTM": "ELV", "BLL": "BALL", "ADS": "BFH", "FBHS": "FBIN", "FII": "FHI",
    "FLT": "CPAY", "GPS": "GAP", "HFC": "DINO", "JEC": "J", "KORS": "CPRI", "NLOK": "GEN",
    "SYMC": "GEN", "PEAK": "DOC", "HCP": "DOC", "PKI": "RVTY", "RE": "EG", "TMK": "GL",
    "WLTW": "WTW", "CTL": "LUMN", "MYL": "VTRS", "HRS": "LHX", "DWDP": "DD", "UTX": "RTX",
    "WYND": "TNL", "DDR": "SITC",
}


def yahoo_symbol(t: str) -> str:
    return t.replace(".", "-")


def _path(t: str) -> Path:
    return PRICE_DIR / f"{t.replace('/', '_')}.csv"


def load(t: str) -> pd.DataFrame | None:
    p = _path(t)
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["date"]).set_index("date")
    return df if len(df) else None


def _save(t: str, df: pd.DataFrame, source: str) -> None:
    PRICE_DIR.mkdir(parents=True, exist_ok=True)
    df = df.dropna(subset=["close"])
    df = df[df["close"] > 0]
    df["source"] = source
    df.index.name = "date"
    df.to_csv(_path(t))


def _missing() -> dict:
    return json.loads(MISSING.read_text()) if MISSING.exists() else {}


def _mark_missing(t: str, why: str) -> None:
    m = _missing()
    m[t] = why
    MISSING.parent.mkdir(parents=True, exist_ok=True)
    MISSING.write_text(json.dumps(m, indent=1, sort_keys=True))


def last_complete_session() -> pd.Timestamp:
    """뉴욕 기준 마지막으로 끝난 거래일 (16:30 이후면 오늘, 아니면 전 평일). 휴장일은 따로 안 봄."""
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("America/New_York"))
    d = pd.Timestamp(now.date())
    if now.weekday() >= 5 or (now.hour, now.minute) < (16, 30):
        d -= pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    return d


def source(t: str) -> str:
    p = _path(t)
    if not p.exists():
        return ""
    with p.open() as f:
        head = f.readline().strip().split(",")
        row = f.readline().strip().split(",")
    return row[head.index("source")] if "source" in head and len(row) == len(head) else ""


def fetch_yahoo(t: str, start: str = "2000-01-01") -> pd.DataFrame | None:
    p1 = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol(t)}"
    r = http.get(url, host_key="yahoo", min_interval=0.35,
                 params={"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits"})
    if r.status_code != 200:
        return None
    res = (r.json().get("chart") or {}).get("result")
    if not res:
        return None
    res = res[0]
    ts = res.get("timestamp")
    if not ts:
        return None
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose")
    idx = pd.to_datetime(ts, unit="s").normalize()
    df = pd.DataFrame({k: q.get(k) for k in ("open", "high", "low", "close", "volume")}, index=idx)
    df = df[~df.index.duplicated(keep="last")].astype(float)
    if adj is None:
        adj = df["close"].values
    adj = pd.Series(adj, index=idx[: len(adj)]).astype(float)
    adj = adj[~adj.index.duplicated(keep="last")]
    # Yahoo close 는 분할만 반영. raw_close = close * (이후 분할 누적배수)
    splits = (res.get("events") or {}).get("splits") or {}
    factor = pd.Series(1.0, index=df.index)
    for s in splits.values():
        d = pd.to_datetime(s["date"], unit="s").normalize()
        ratio = s["numerator"] / s["denominator"]
        factor[df.index < d] *= ratio
    raw = df["close"] * factor
    k = adj / df["close"]
    out = pd.DataFrame({
        "open": df["open"] * k, "high": df["high"] * k, "low": df["low"] * k,
        "close": adj, "volume": df["volume"] / factor, "raw_close": raw,
    })
    out = out[out.index <= last_complete_session()]   # 장중 미완성 봉은 버림 (종가로 오인 방지)
    return out.dropna(subset=["close"])


def fetch_yahoo_any(t: str, start: str = "2000-01-01") -> pd.DataFrame | None:
    df = fetch_yahoo(t, start)
    if (df is None or len(df) <= 20) and t in RENAMES:
        df = fetch_yahoo(RENAMES[t], start)
    return df


def _tiingo_quota() -> tuple[str, set]:
    month = date.today().strftime("%Y-%m")
    d = json.loads(TIINGO_LOG.read_text()) if TIINGO_LOG.exists() else {}
    return month, set(d.get(month, []))


def _tiingo_use(t: str) -> None:
    month, used = _tiingo_quota()
    used.add(t)
    d = json.loads(TIINGO_LOG.read_text()) if TIINGO_LOG.exists() else {}
    d[month] = sorted(used)
    TIINGO_LOG.write_text(json.dumps(d))


TIINGO_ERRORS = DATA / "tiingo_errors.json"


def _tiingo_error(t: str, why: str) -> None:
    d = json.loads(TIINGO_ERRORS.read_text()) if TIINGO_ERRORS.exists() else {}
    d[t] = why
    TIINGO_ERRORS.write_text(json.dumps(d, indent=1))


def tiingo_remaining() -> int:
    _, used = _tiingo_quota()
    return TIINGO_MONTHLY_LIMIT - len(used)


TIINGO_INTERVAL = 75.0  # 무료: 시간당 50회, 하루 1000회


class TiingoRateLimit(RuntimeError):
    pass


def fetch_tiingo(t: str, start: str = "2000-01-01") -> pd.DataFrame | None:
    key = os.environ.get("TIINGO_API_KEY")
    if not key and not os.environ.get("TIINGO_VIA_PROXY"):
        return None
    if tiingo_remaining() <= 0:
        raise RuntimeError("Tiingo 이번 달 무료 한도(500종목) 소진: 다음 달에 이어서 받으세요")
    sym = t.replace(".", "-").lower()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Token {key}"
    r = http.get(f"https://api.tiingo.com/tiingo/daily/{sym}/prices", host_key="tiingo",
                 min_interval=TIINGO_INTERVAL, retries=1, headers=headers,
                 params={"startDate": start, "resampleFreq": "daily"})
    if r.status_code == 429:
        raise TiingoRateLimit("Tiingo 시간당 요청 한도 초과: 나중에 `fetch --tiingo-only` 로 이어 받으세요")
    _tiingo_use(t)
    if r.status_code != 200:
        _tiingo_error(t, f"{r.status_code} {r.text[:120]}")
        return None
    rows = r.json()
    if not rows:
        _tiingo_error(t, "200 empty")
        return None
    df = pd.DataFrame(rows)
    df.index = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    out = pd.DataFrame({
        "open": df["adjOpen"], "high": df["adjHigh"], "low": df["adjLow"], "close": df["adjClose"],
        "volume": df["adjVolume"], "raw_close": df["close"],
    }).astype(float)
    return out


def ensure(tickers: list[str], *, start: str = "2000-01-01", refresh: bool = False,
           use_tiingo: bool = True, log=print) -> dict:
    """가격을 받아 캐시. 반환: {"yahoo": n, "tiingo": n, "missing": [..]}"""
    stats = {"cached": 0, "yahoo": 0, "tiingo": 0, "missing": []}
    miss = _missing()
    for i, t in enumerate(tickers):
        if not refresh and _path(t).exists():
            stats["cached"] += 1
            continue
        if not refresh and t in miss and not (use_tiingo and miss[t] == "yahoo" and
                                               (os.environ.get("TIINGO_API_KEY") or os.environ.get("TIINGO_VIA_PROXY"))):
            stats["missing"].append(t)
            continue
        df = fetch_yahoo_any(t, start)
        if df is not None and len(df) > 20:
            _save(t, df, "yahoo")
            stats["yahoo"] += 1
        else:
            got = None
            if use_tiingo:
                try:
                    got = fetch_tiingo(t, start)
                except RuntimeError as e:
                    log(str(e))
                    use_tiingo = False
                    _mark_missing(t, "yahoo")  # Tiingo 미시도로 남겨 다음에 재시도
                    stats["missing"].append(t)
                    continue
            if got is not None and len(got) > 20:
                _save(t, got, "tiingo")
                stats["tiingo"] += 1
            else:
                _mark_missing(t, "tiingo" if use_tiingo and os.environ.get("TIINGO_API_KEY") else "yahoo")
                stats["missing"].append(t)
        if (i + 1) % 50 == 0:
            log(f"  가격 {i + 1}/{len(tickers)}")
    return stats


def ensure_tiingo(tickers: list[str], *, start: str = "2000-01-01", log=print) -> dict:
    """Yahoo 에 없는 종목만 Tiingo 로 받기 (요청 간격 75초)."""
    stats = {"tiingo": 0, "fail": 0, "left": 0}
    miss = _missing()
    todo = [t for t in tickers if not _path(t).exists() and miss.get(t) == "yahoo"]
    log(f"Tiingo 대상 {len(todo)}개, 예상 {len(todo) * TIINGO_INTERVAL / 3600:.1f}시간")
    for i, t in enumerate(list(todo)):  # Yahoo 재시도 (일시 오류, 티커 변경)
        df = fetch_yahoo_any(t, start)
        if df is not None and len(df) > 20:
            _save(t, df, "yahoo")
            todo.remove(t)
            stats["yahoo"] = stats.get("yahoo", 0) + 1
    log(f"Yahoo 재시도로 {stats.get('yahoo', 0)}개 확보, Tiingo 대상 {len(todo)}개")
    for i, t in enumerate(todo):
        try:
            got = fetch_tiingo(t, start)
        except RuntimeError as e:
            log(str(e))
            stats["left"] = len(todo) - i
            break
        if got is not None and len(got) > 20:
            _save(t, got, "tiingo")
            stats["tiingo"] += 1
        else:
            _mark_missing(t, "tiingo")
            stats["fail"] += 1
        log(f"  Tiingo {i + 1}/{len(todo)} {t} {'ok' if got is not None else 'fail'}")
    return stats


def update_recent(tickers: list[str], *, start: str = "2000-01-01", log=print) -> int:
    """Yahoo 로 받은 종목 중 최근 가격이 오래된 것만 다시 받기 (매일 가상매매용, Tiingo 안 씀)."""
    cutoff = last_complete_session()
    n = 0
    for i, t in enumerate(tickers):
        p = _path(t)
        if not p.exists():
            continue
        old = pd.read_csv(p, index_col=0, parse_dates=True)
        if "source" in old and str(old["source"].iloc[-1]) != "yahoo":
            continue
        if old.index[-1] >= cutoff:
            continue
        df = fetch_yahoo_any(t, start)
        if df is not None and len(df) > 20 and df.index[-1] > old.index[-1]:
            _save(t, df, "yahoo")
            n += 1
        if (i + 1) % 100 == 0:
            log(f"  가격 갱신 {i + 1}/{len(tickers)}")
    return n


def panel(tickers: list[str], field: str = "close", index: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    cols = {}
    for t in tickers:
        df = load(t)
        if df is not None and field in df:
            cols[t] = df[field]
    out = pd.DataFrame(cols)
    if index is not None:
        out = out.reindex(index)
    return out.sort_index()


def ohlcv(t: str) -> pd.DataFrame | None:
    return load(t)


def coverage(tickers: list[str]) -> float:
    have = sum(1 for t in tickers if _path(t).exists())
    return have / max(1, len(tickers))


__all__ = ["ensure", "load", "panel", "coverage", "tiingo_remaining", "np"]
