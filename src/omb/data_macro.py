"""거시경제 (FRED 무료 CSV). 발표 지연을 반영해 시점을 늦춰서 사용."""
from __future__ import annotations

from io import StringIO

import pandas as pd

from . import http
from .config import DATA

SERIES = {
    "DGS10": 1,        # 미국 10년 금리 (일간, 1일 지연)
    "DGS2": 1,
    "T10Y2Y": 1,       # 장단기 금리차
    "VIXCLS": 1,       # VIX
    "BAMLH0A0HYM2": 1, # 하이일드 스프레드 (신용 위험)
    "DTWEXBGS": 1,     # 달러지수
    "UNRATE": 40,      # 실업률 (월간, 약 1달 지연)
    "CPIAUCSL": 45,    # 소비자물가
    "FEDFUNDS": 40,    # 기준금리
}
PATH = DATA / "macro.csv"


def download(refresh: bool = False) -> pd.DataFrame:
    if PATH.exists() and not refresh:
        return pd.read_csv(PATH, parse_dates=["date"]).set_index("date")
    cols = {}
    for sid, lag in SERIES.items():
        r = http.get("https://fred.stlouisfed.org/graph/fredgraph.csv", host_key="fred",
                     min_interval=0.5, params={"id": sid})
        if r.status_code != 200:
            continue
        df = pd.read_csv(StringIO(r.text))
        df.columns = ["date", sid]
        df["date"] = pd.to_datetime(df["date"])
        s = pd.to_numeric(df.set_index("date")[sid], errors="coerce").dropna()
        s.index = s.index + pd.Timedelta(days=lag)  # 그 날짜에 알 수 있었던 값으로 이동
        cols[sid] = s
    out = pd.DataFrame(cols).sort_index().ffill()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    out.index.name = "date"
    out.to_csv(PATH)
    return out
