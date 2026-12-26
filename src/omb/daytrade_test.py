"""단타 규칙 시험 (인스타 'AI 단타' 방식 검증용, court 재판 3 판결 조건 2).

매일 시가에 5종목 같은 금액 매수 -> 장중 +3% 닿으면 익절, -1.5% 닿으면 손절, 아니면 종가 매도 (하루 안에 끝냄).
일봉만 있으므로 같은 날 익절선과 손절선이 둘 다 닿으면 어느 쪽이 먼저인지 모름:
  보수적 = 손절로 처리, 낙관적 = 익절로 처리. 진실은 그 사이.
종목 고르기 (뉴스 기준은 공개 안 됨 -> 대신):
  momentum: 전날 기준 12-1개월 모멘텀 상위 / gainer: 전날 상승률 상위 (뉴스 급등주 대용) / random: 무작위 (기준선)
후보는 그날 S&P500 종목 중 거래대금 상위 100개.

    PYTHONPATH=src python -m omb.daytrade_test
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import metrics
from .config import load_config
from .market import Market


def run(mkt: Market, pick: str, tp: float = 0.03, sl: float = 0.015, n: int = 5, cost_rt: float = 0.003,
        pessimistic: bool = True, seed: int = 1, start: str | None = None) -> dict:
    o, h, l, c = mkt.open.values, mkt.high.values, mkt.low.values, mkt.close.values
    closef = mkt.closef.values
    mem = mkt.member.values
    adv = mkt.adv60.values
    mom = mkt.mom12_1.values
    rng = np.random.default_rng(seed)
    i0 = mkt.start_i if start is None else int(mkt.idx.searchsorted(pd.Timestamp(start)))
    eq, val, trades = [], 1.0, []
    for i in range(max(i0, 2), len(mkt.idx)):
        j = i - 1   # 전날 장 마감 정보로 고름
        ok = mem[j] & np.isfinite(o[i]) & np.isfinite(h[i]) & np.isfinite(l[i]) & np.isfinite(c[i]) & (o[i] > 0)
        cand = np.where(ok & np.isfinite(adv[j]))[0]
        if len(cand) < n:
            eq.append(val)
            continue
        cand = cand[np.argsort(-adv[j][cand])][:100]
        if pick == "momentum":
            s = mom[j][cand]
            cand = cand[np.isfinite(s)]
            sel = cand[np.argsort(-mom[j][cand])][:n]
        elif pick == "gainer":
            r1 = closef[j][cand] / closef[j - 1][cand] - 1
            keep = np.isfinite(r1)
            sel = cand[keep][np.argsort(-r1[keep])][:n]
        else:
            sel = rng.choice(cand, n, replace=False)
        if len(sel) == 0:
            eq.append(val)
            continue
        rets = []
        for k in sel:
            op, hi, lo, cl = o[i][k], h[i][k], l[i][k], c[i][k]
            hit_tp, hit_sl = hi >= op * (1 + tp), lo <= op * (1 - sl)
            if hit_tp and hit_sl:
                r = -sl if pessimistic else tp
            elif hit_sl:
                r = -sl
            elif hit_tp:
                r = tp
            else:
                r = cl / op - 1
            rets.append(r - cost_rt)
            trades.append(r - cost_rt)
        day = float(np.mean(rets))   # 하루 최대 손실 = -1.5% - 비용 (하루 -5% 정지는 걸릴 일이 없음)
        val *= 1 + day
        eq.append(val)
    e = pd.Series(eq, index=mkt.idx[max(i0, 2):])
    s = metrics.summary(e)
    t = np.array(trades)
    return {"cagr": s["cagr"], "mdd": s["mdd"], "sharpe": s["sharpe"], "win": float((t > 0).mean()),
            "avg": float(t.mean()), "n": len(t), "eq": e}


def main():
    cfg = load_config(None)
    mkt = Market(cfg, cfg["backtest"]["start"], None, log=lambda *a: None, with_fundamentals=False)
    spy = mkt.closef["SPY"].iloc[mkt.start_i:]
    sm = metrics.summary(spy)
    print(f"SPY 단순 보유: 연복리 {sm['cagr']:.1%}, 최대낙폭 {sm['mdd']:.1%}, 샤프 {sm['sharpe']:.2f}")
    print("| 종목 고르기 | 비용(왕복) | 같은 날 둘 다 닿으면 | 연복리 | 최대낙폭 | 샤프 | 승률 | 1회 평균 | 매매 수 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for pick in ("momentum", "gainer", "random"):
        for cost in (0.0, 0.003, 0.006):
            for pess in (True, False):
                r = run(mkt, pick, cost_rt=cost, pessimistic=pess)
                print(f"| {pick} | {cost:.1%} | {'손절' if pess else '익절'} | {r['cagr']:.1%} | {r['mdd']:.1%} | "
                      f"{r['sharpe']:.2f} | {r['win']:.0%} | {r['avg']:+.2%} | {r['n']:,} |", flush=True)


if __name__ == "__main__":
    main()
