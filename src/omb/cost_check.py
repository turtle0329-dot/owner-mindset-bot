"""비용 점검 (재판 14, 참고용, 3월 판정 아님): 실제 한투 비용으로 실전 조합을 따로 다시 계산.

원래 config.yaml 과 가상 운용 고정 기록은 건드리지 않음: 설정을 복사해 비용 값만 바꾸고, 결과는 reports/cost_check.json 에만 씀.
확인한 비용 (2026-12-31, 공식 페이지가 아니라 비교 자료 기준, 실전 전에 한투 공식 '시장별 매매안내'로 다시 확인):
  - 한투 미국주식 온라인 수수료 기본 0.25% (이벤트 0.07~0.1%), 매도 때 SEC 수수료 0.00206%
  - 환전 스프레드 약 1%, 우대 90~95% 면 0.05~0.1% (원화 -> 달러 한 번, 끝에 달러 -> 원화 한 번)
  - 슬리피지(호가 차이): 공식 자료 없음. 대형주/ETF 라 지금 가정 0.05% 유지
사용: python -m omb.cost_check [수수료=0.0025]
"""
from __future__ import annotations

import copy
import json
import sys

import pandas as pd

from . import metrics, verify
from .backtest import ALL, run_strategy
from .config import ROOT, load_config
from .market import Market

FX = 0.001   # 환전 한 번 비용 (우대 90% 가정, 보수적으로)


def run(commission: float = 0.0025) -> dict:
    cfg0 = load_config(None)
    cfg = copy.deepcopy(cfg0)   # 복사본만 바꿈
    cfg["fees"]["commission"] = commission + 0.0000206 / 2   # 매도 SEC 수수료를 왕복 평균으로
    lw = cfg.get("live", {}).get("weights") or {}
    mkt = Market(cfg, cfg["backtest"]["start"], None, log=lambda *a: None, with_fundamentals=True)
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    eq = {}
    for k in list(lw) + ["SPY"]:
        if k == "SPY":
            s = mkt.closef["SPY"].iloc[mkt.start_i:]
            eq[k] = s / s.iloc[0] * capital
        else:
            e, _, _ = run_strategy(ALL[k](cfg), mkt, capital, cfg, log=lambda *a: None)
            eq[k] = e
    df = pd.DataFrame(eq)
    combo = verify.combo_series(df, lw)
    out = {"note": "참고, 3월 판정 아님. 원래 설정은 안 바꿈", "commission": commission, "fx_once": FX,
           "slippage": cfg["fees"]["slippage"], "base_commission": cfg0["fees"]["commission"]}
    for k, x in (("live", combo), ("spy", df["SPY"])):
        x = x.loc[verify.PAST_FROM:].dropna()
        x = x * (1 - FX)   # 처음 환전 한 번 (끝 환전은 아래에서)
        m = metrics.summary(x)
        yrs = (x.index[-1] - x.index[0]).days / 365.25
        out[k] = {"cagr": m["cagr"], "mdd": m["mdd"], "sharpe": m["sharpe"],
                  "cagr_after_fx": float(((x.iloc[-1] * (1 - FX)) / (x.iloc[0] / (1 - FX))) ** (1 / yrs) - 1)}
    p = ROOT / "reports" / "cost_check.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    print(json.dumps(run(float(sys.argv[1]) if len(sys.argv) > 1 else 0.0025), ensure_ascii=False, indent=1))
