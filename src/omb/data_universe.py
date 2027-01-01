"""과거 S&P500 구성 종목 (상장폐지·편출 종목 포함).

출처: github.com/fja05680/sp500 (1996~, 위키백과 변경 내역으로 갱신되는 공개 데이터셋)
그 날짜에 실제로 지수에 있던 종목만 후보로 써서 생존 편향을 막는다.
"""
from __future__ import annotations

from urllib.parse import quote

import pandas as pd

from . import http
from .config import DATA

URL = ("https://raw.githubusercontent.com/fja05680/sp500/master/"
       + quote("S&P 500 Historical Components & Changes (Updated).csv"))
PATH = DATA / "sp500_history.csv"
WIKI = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def download(refresh: bool = False) -> pd.DataFrame:
    if refresh or not PATH.exists():
        r = http.get(URL, host_key="github")
        if r.status_code != 200 and PATH.exists():
            # 2026-12 출처 저장소가 파일 이름을 바꿈 (새 파일은 그 날 쓰던 티커로 바뀌어 가격 파일과 안 맞음).
            # 받은 파일(2026-12 까지)을 그대로 쓰고, 그 뒤 변경은 위키백과 현재 목록으로 보정 -> 주간 갱신이 멈추지 않게
            print(f"S&P500 구성 이력 갱신 실패 ({r.status_code}): 저장된 파일 사용")
        else:
            r.raise_for_status()
            PATH.parent.mkdir(parents=True, exist_ok=True)
            PATH.write_bytes(r.content)
    if refresh:
        _append_current(log=print)
    df = pd.read_csv(PATH, parse_dates=["date"])
    df["tickers"] = df["tickers"].str.split(",")
    return df.sort_values("date").reset_index(drop=True)


def _append_current(log=print) -> None:
    """저장된 이력의 마지막 날짜 뒤 변경을 위키백과 현재 목록으로 보정: 다르면 오늘 날짜 줄을 추가 (지난 날짜는 안 바꿈)."""
    try:
        cur = current_from_wikipedia()
    except Exception as e:
        log(f"위키백과 현재 구성 확인 실패: {e}")
        return
    if len(cur) < 480:   # 표를 잘못 읽은 경우 방어
        log(f"위키백과 구성 {len(cur)}개: 이상해서 보정 안 함")
        return
    df = pd.read_csv(PATH)
    last = set(str(df["tickers"].iloc[-1]).split(","))
    if set(cur) == last:
        return
    today = pd.Timestamp.today().normalize()
    if pd.Timestamp(df["date"].iloc[-1]) >= today:
        return
    add, rem = sorted(set(cur) - last), sorted(last - set(cur))
    with PATH.open("a") as f:
        f.write(f'{today.date()},"{",".join(sorted(cur))}"\n')
    log(f"S&P500 구성 보정 ({today.date()}): 추가 {add}, 제외 {rem}")


def current_from_wikipedia() -> list[str]:
    """최신 구성 종목 (데이터셋 마지막 날짜 이후 변경 보정용)."""
    from io import StringIO
    r = http.get(WIKI, host_key="wiki")
    r.raise_for_status()
    tables = pd.read_html(StringIO(r.text))
    return sorted(tables[0]["Symbol"].astype(str).tolist())


class Universe:
    def __init__(self, hist: pd.DataFrame):
        self.hist = hist
        self.dates = pd.DatetimeIndex(hist["date"])

    @classmethod
    def load(cls, refresh: bool = False) -> "Universe":
        return cls(download(refresh))

    def members(self, d) -> list[str]:
        d = pd.Timestamp(d)
        i = self.dates.searchsorted(d, side="right") - 1
        if i < 0:
            i = 0
        return list(self.hist["tickers"].iloc[i])

    def all_since(self, start) -> list[str]:
        start = pd.Timestamp(start)
        i = max(0, self.dates.searchsorted(start, side="right") - 1)
        s: set[str] = set()
        for lst in self.hist["tickers"].iloc[i:]:
            s.update(lst)
        return sorted(s)

    def membership(self, index: pd.DatetimeIndex, tickers: list[str]) -> pd.DataFrame:
        """날짜 x 종목 bool 표 (그날 지수 구성 종목이면 True)."""
        rows = []
        pos = self.dates.searchsorted(index, side="right") - 1
        pos[pos < 0] = 0
        col = {t: j for j, t in enumerate(tickers)}
        import numpy as np
        m = np.zeros((len(index), len(tickers)), dtype=bool)
        cache: dict[int, list[int]] = {}
        for r, p in enumerate(pos):
            if p not in cache:
                cache[p] = [col[t] for t in self.hist["tickers"].iloc[p] if t in col]
            m[r, cache[p]] = True
        del rows
        return pd.DataFrame(m, index=index, columns=tickers)
