"""재무 지표: 공시일 기준으로 '그 달에 알 수 있던' 값만 매달 스냅샷.

ROE(5년), PER, PBR, PER x PBR, 잉여현금흐름, 부채비율, 매출총이익률, 영업이익률 안정성(독점력),
ROIC, 영업권 비중(인수합병이 적을수록 단순한 사업).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import data_sec


def per_company_rows(a: pd.DataFrame) -> pd.DataFrame:
    a = a.sort_values("end").reset_index(drop=True).copy()
    eq = a["equity"]
    avg_eq = (eq + eq.shift(1)) / 2
    avg_eq = avg_eq.fillna(eq)
    a["roe"] = a["net_income"] / avg_eq.where(avg_eq > 0)
    a["roe_pass_n"] = (a["roe"] >= 0.12).astype(float).rolling(5, min_periods=1).sum()
    a["roe_years"] = a["roe"].notna().astype(float).rolling(5, min_periods=1).sum()
    a["roe_avg5"] = a["roe"].rolling(5, min_periods=3).mean()
    a["om"] = a["op_income"] / a["revenue"]
    a["gm"] = a["gross_profit"] / a["revenue"]
    om_mean = a["om"].rolling(5, min_periods=3).mean()
    om_std = a["om"].rolling(5, min_periods=3).std()
    a["om_stability"] = om_mean / (om_std + 0.02)
    a["fcf"] = a["ocf"] - a["capex"].fillna(0)
    a["fcf_prev"] = a["fcf"].shift(1)
    liab = a["liabilities"].fillna(a["assets"] - a["equity"])
    a["de"] = liab / eq.where(eq > 0)
    a["gw_ratio"] = a["goodwill"].fillna(0) / a["assets"]
    a["roic"] = a["op_income"] * 0.79 / (eq.clip(lower=0) + a["lt_debt"].fillna(0)).replace(0, np.nan)
    a["ni_growth3"] = a["net_income"] / a["net_income"].shift(3) - 1
    return a


def monthly_snapshots(dates: pd.DatetimeIndex, cikmap: dict[str, int], tickers: list[str]) -> pd.DataFrame:
    """반환: MultiIndex(date, ticker) 재무 스냅샷 (시총 무관 지표). 결산 18개월 넘은 자료는 버림."""
    frames = []
    d = pd.DataFrame({"date": dates}).sort_values("date")
    for t in tickers:
        c = cikmap.get(t)
        if not c:
            continue
        got = data_sec.fundamentals(c)
        if got is None:
            continue
        a, sh = got
        if a.empty or "net_income" not in a:
            continue
        rows = per_company_rows(a).dropna(subset=["filed"]).sort_values("filed")
        m = pd.merge_asof(d, rows, left_on="date", right_on="filed", direction="backward")
        m = m[(m["date"] - m["end"]).dt.days <= 550]
        if sh is not None and len(sh):
            sh = sh.dropna()
            sh = sh[sh["shares"] >= 1e6].sort_values("filed")   # 1주 같은 잘못된 표지 주식수 제외
            m = pd.merge_asof(m.sort_values("date"), sh[["filed", "shares"]].rename(columns={"filed": "sh_filed"}),
                              left_on="date", right_on="sh_filed", direction="backward")
        else:
            m["shares"] = np.nan
            m["sh_filed"] = pd.NaT
        m["ticker"] = t
        frames.append(m)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    keep = ["date", "ticker", "end", "net_income", "equity", "revenue", "fcf", "fcf_prev", "roe", "roe_pass_n",
            "roe_years", "roe_avg5", "om", "gm", "om_stability", "de", "gw_ratio", "roic", "ni_growth3", "shares", "sh_filed"]
    return out[keep].set_index(["date", "ticker"]).sort_index()


def add_valuation(snap: pd.DataFrame, mcap: pd.Series) -> pd.DataFrame:
    """그날 시가총액으로 PER, PBR, 수익률 계산."""
    s = snap.copy()
    s["mcap"] = mcap
    s["per"] = s["mcap"] / s["net_income"].where(s["net_income"] > 0)
    s["pbr"] = s["mcap"] / s["equity"].where(s["equity"] > 0)
    s["per_pbr"] = s["per"] * s["pbr"]
    s["ey"] = s["net_income"] / s["mcap"]
    s["fcf_yield"] = s["fcf"] / s["mcap"]
    return s


def quality_pass(s: pd.DataFrame, sector: pd.Series, cfg: dict) -> pd.Series:
    """버핏 기준 통과: ROE 12%+를 5년 중 4년(자료 3년 이상), 흑자, 부채 적정, FCF 흑자(금융 제외)."""
    fin = sector.reindex(s.index).eq("XLF") | sector.reindex(s.index).eq("XLRE")
    need = np.minimum(cfg["roe_years_pass"], s["roe_years"].fillna(0))
    ok = (s["roe_years"] >= 3) & (s["roe_pass_n"] >= need) & (s["net_income"] > 0)
    ok &= fin | (s["de"].fillna(99) <= cfg["max_debt_to_equity"])
    ok &= fin | (s["fcf"] > 0)
    return ok.fillna(False)


def broken(s: pd.DataFrame) -> pd.Series:
    """펀더멘털 붕괴: 적자 전환, ROE 8% 미만, 또는 FCF 2년 연속 적자."""
    b = (s["net_income"] <= 0) | (s["roe"] < 0.08) | ((s["fcf"] < 0) & (s["fcf_prev"] < 0))
    return b.fillna(False)


def pct_rank(x: pd.Series, ascending: bool = True) -> pd.Series:
    return x.rank(pct=True, ascending=ascending).fillna(0.0)
