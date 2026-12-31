"""실전 조합 점검 (재판 8 판결 조건): 백테스트 결과로 실전 조합을 SPY 와 비교.

1) 2010-06 이후 연복리 / 최대낙폭 / 샤프 (실전 조합 vs SPY)
2) -20% 손실 전량 매도 규칙: 매달 시작하는 2년 구간마다, 시작 평가금액 대비 -20% 에 닿으면 그날 팔고 현금으로 끝냄
3) 세금: 해외주식 양도소득세 22% (연 250만 원 공제). 전략은 매년 번 돈을 모두 실현했다고 보고(보수적) 해마다 과세,
   SPY 도 매년 250만 원 공제를 쓰도록 팔고 다시 산다고 봄 (공정 비교). 300만 원 시작.
사용: python -m omb.live_check [백테스트 이름]   (기본 full_v2, 없으면 가장 최근) -> reports/<이름>/live_check.json
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from . import metrics, verify
from .config import ROOT, load_config

TAX, DEDUCT = 0.22, 2_500_000


def _stop_windows(s: pd.Series, spy: pd.Series, stop: float, years: int = 2) -> dict:
    out = []
    starts = s.index[s.index.to_series().dt.month.diff().fillna(1) != 0]
    for d0 in starts:
        d1 = d0 + pd.DateOffset(years=years)
        if d1 > s.index[-1]:
            break
        w = s.loc[d0:d1] / s.loc[d0]
        sp = spy.loc[d0:d1] / spy.loc[d0]
        hit = w[w <= 1 - stop]
        end = float(hit.iloc[0]) if len(hit) else float(w.iloc[-1])
        out.append({"stopped": bool(len(hit)), "ret": end - 1, "ret_nostop": float(w.iloc[-1]) - 1, "spy": float(sp.iloc[-1]) - 1})
    if not out:
        return {}
    df = pd.DataFrame(out)
    return {"windows": len(df), "stop_rate": float(df["stopped"].mean()), "avg_ret": float(df["ret"].mean()),
            "avg_ret_nostop": float(df["ret_nostop"].mean()), "avg_spy": float(df["spy"].mean()),
            "beat_spy_rate": float((df["ret"] > df["spy"]).mean()), "worst": float(df["ret"].min()), "worst_spy": float(df["spy"].min())}


def _after_tax(s: pd.Series, capital: float, yearly_realize: bool) -> float:
    """세후 연복리 (원화 기준 단순 계산, 환율 변화는 무시: SPY 도 같은 조건)."""
    y = s.resample("YE").last()
    y = pd.concat([s.iloc[:1], y]).pct_change().dropna()
    v = capital
    if yearly_realize:
        for r in y:
            gain = v * r
            v += gain - TAX * max(0.0, gain - DEDUCT)
    else:
        v = capital * float(s.iloc[-1] / s.iloc[0])
        v -= TAX * max(0.0, v - capital - DEDUCT)
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return (v / capital) ** (1 / yrs) - 1


def check(tag: str | None = None) -> dict:
    cfg = load_config(None)
    rep = ROOT / "reports"
    if tag is None:
        tag = "full_v2" if (rep / "full_v2" / "equity.csv").exists() else \
            sorted((p for p in rep.glob("*") if (p / "equity.csv").exists()), key=lambda p: p.stat().st_mtime)[-1].name
    eq = pd.read_csv(rep / tag / "equity.csv", index_col=0, parse_dates=True)
    lw = cfg.get("live", {}).get("weights") or {}
    combo = verify.combo_series(eq, lw)
    out = {"report": tag, "weights": lw}
    if not len(combo):
        out["error"] = f"백테스트에 실전 조합 전략 {list(lw)} 이 모두 있지 않음"
        return out
    lc = cfg.get("live", {})
    stop = lc.get("stop_loss_pct", 0.20)
    capital = cfg.get("capital_krw", 3_000_000)
    s = combo.loc[verify.PAST_FROM:].dropna()
    spy = eq["SPY"].reindex(s.index).ffill()
    for k, x in (("live", s), ("spy", spy)):
        m = metrics.summary(x)
        out[k] = {"cagr": m["cagr"], "mdd": m["mdd"], "sharpe": m["sharpe"]}
    out["live"]["after_tax_cagr"] = _after_tax(s, capital, True)
    out["spy"]["after_tax_cagr"] = _after_tax(spy, capital, True)
    out["spy"]["after_tax_cagr_hold"] = _after_tax(spy, capital, False)   # 끝까지 안 팔고 마지막에 한 번 과세
    out["stop_test"] = {"stop": stop, "years": 2, **_stop_windows(s, spy, stop)}
    # 참고 (재판 13, 판정에 안 씀): 가장 잘된 달 1~2개를 0% 로 바꿔도 결과가 유지되는가
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    for k, x in (("live", s), ("spy", spy)):
        mr = x.resample("ME").last().pct_change().dropna()
        mr = pd.concat([pd.Series([x.resample("ME").last().iloc[0] / x.iloc[0] - 1], index=[mr.index[0] - pd.offsets.MonthEnd()]), mr])
        out[k]["best_months"] = [{"month": str(d.date())[:7], "ret": float(r)} for d, r in mr.nlargest(2).items()]
        for n in (1, 2):
            m2 = mr.copy()
            m2[mr.nlargest(n).index] = 0.0
            out[k][f"cagr_wo_best{n}"] = float((1 + m2).prod() ** (1 / yrs) - 1)
    # 판결 기준: 실전 조합의 최대낙폭이 SPY 보다 확실히 작은가 (5%p 이상) + 세후 수익이 SPY 이상인가
    out["clearly_smaller_mdd"] = bool(out["live"]["mdd"] > out["spy"]["mdd"] + 0.05)
    out["after_tax_ok"] = bool(out["live"]["after_tax_cagr"] >= out["spy"]["after_tax_cagr"])
    out["verdict"] = "실전 조합 유지" if out["clearly_smaller_mdd"] and out["after_tax_ok"] else "SPY 단순 보유 권고 (재판 8 판결)"
    return out


def write(tag: str | None = None) -> dict:
    r = check(tag)
    p = ROOT / "reports" / r["report"] / "live_check.json"
    p.write_text(json.dumps(r, ensure_ascii=False, indent=1, default=lambda x: float(x) if isinstance(x, np.floating) else str(x)))
    return r


if __name__ == "__main__":
    print(json.dumps(write(sys.argv[1] if len(sys.argv) > 1 else None), ensure_ascii=False, indent=1))
