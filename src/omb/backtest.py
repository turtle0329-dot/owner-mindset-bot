"""백테스트 엔진: 장 마감 후 판단 -> 다음 날 시가 체결 (미래 정보 금지).

상장폐지/거래 종료 종목은 마지막 가격에 강제 청산 (파산이면 마지막 가격이 이미 0 근처).
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd

from . import metrics
from .account import Account
from .config import REPORTS
from .market import Market
from .strategies import ALL


def run_strategy(strat, mkt: Market, capital: float, cfg: dict, log=print):
    acct = Account(cash=capital, commission=cfg["fees"]["commission"], slippage=cfg["fees"]["slippage"])
    eq = []
    pending = []
    col = mkt.col
    close_v = mkt.close.values
    closef_v = mkt.closef.values
    open_v = mkt.open.values
    for i in range(mkt.start_i, len(mkt.idx)):
        date = mkt.idx[i]
        if pending:
            def px(t, i=i):
                j = col.get(t)
                if j is None:
                    return None
                v = open_v[i, j]
                if v != v:
                    v = close_v[i, j]
                return None if v != v else float(v)
            acct.execute(date, pending, px)
            pending = []
        for t in list(acct.shares):
            li = mkt.last_i.get(t, -1)
            if li < i and li < len(mkt.idx) - 6:  # 데이터 종료 = 상장폐지 (최근 5일 공백은 갱신 누락일 수 있어 제외)
                last = closef_v[li, col[t]]
                acct._sell(mkt.idx[mkt.last_i[t]], t, acct.shares[t], float(last), "상장폐지/거래 종료: 마지막 가격 청산")
        prices = {t: float(closef_v[i, col[t]]) for t in acct.shares}
        val = acct.value(prices)
        eq.append((date, val))
        need = set()
        try:
            orders = strat.on_day(i, mkt, acct, _Prices(prices, closef_v, col, i))
        except Exception as e:
            log(f"[{strat.key}] {date.date()} 오류: {e}")
            raise
        pending = orders
        del need
    equity = pd.Series(dict(eq))
    trades = pd.DataFrame(acct.trades)
    acct.pending = pending  # 마지막 날 장 마감 후 낸 주문 (다음 날 체결 예정) - 가상매매용
    return equity, trades, acct


class _Prices(dict):
    """보유 종목 외 가격도 필요할 때 꺼내 쓰는 dict."""
    def __init__(self, base, closef_v, col, i):
        super().__init__(base)
        self._v, self._c, self._i = closef_v, col, i

    def get(self, t, default=None):
        if t in self:
            return dict.get(self, t)
        j = self._c.get(t)
        if j is None:
            return default
        v = self._v[self._i, j]
        return default if v != v else float(v)


def run(cfg: dict, keys: list[str] | None = None, start=None, end=None, log=print, tag: str | None = None) -> dict:
    start = start or cfg["backtest"]["start"]
    end = end or cfg["backtest"]["end"]
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    keys = keys or list(ALL)
    need_fund = any(k in ("s2", "s4", "s5a", "s5b", "s7") for k in keys)   # 업종(회사 정보)도 여기서 불러옴
    mkt = Market(cfg, start, end, log=log, with_fundamentals=need_fund)
    out_dir = REPORTS / (tag or datetime.now().strftime("backtest_%Y%m%d_%H%M"))
    out_dir.mkdir(parents=True, exist_ok=True)
    curves, results = {}, {}
    bench = mkt.closef["SPY"].iloc[mkt.start_i:]
    curves["SPY"] = bench / bench.iloc[0] * capital
    results["SPY"] = {"label": "SPY 단순 보유", **metrics.summary(curves["SPY"])}
    for k in keys:
        strat = ALL[k](cfg)
        log(f"백테스트: {strat.label}")
        eq, trades, acct = run_strategy(strat, mkt, capital, cfg, log)
        curves[k] = eq
        results[k] = {"label": strat.label, **metrics.summary(eq, trades)}
        if len(trades):
            trades.to_csv(out_dir / f"trades_{k}.csv", index=False)
        log(f"  CAGR {results[k]['cagr']:.1%}  MDD {results[k]['mdd']:.1%}  샤프 {results[k]['sharpe']:.2f}")
    pd.DataFrame(curves).to_csv(out_dir / "equity.csv")
    cov = {"stock_price_coverage": mkt.stock_coverage, "stocks_total": len(mkt.stocks_all),
           "stocks_with_prices": len(mkt.stocks),
           "fundamental_coverage": (len(set(mkt.snap.index.get_level_values(1))) / max(1, len(mkt.stocks))) if len(mkt.snap) else 0.0}
    res = {"capital_usd": capital, "start": start, "end": end, "coverage": cov, "results": results,
           "regime_share": mkt.regime.iloc[mkt.start_i:].value_counts(normalize=True).to_dict()}
    (out_dir / "summary.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    (out_dir / "summary.md").write_text(to_markdown(res), encoding="utf-8")
    res["dir"] = str(out_dir)
    return res


def to_markdown(res: dict) -> str:
    c = res["coverage"]
    lines = [f"# 백테스트 결과 ({res['start']} ~ {res['end'] or '현재'})", "",
             f"- 시작 금액: ${res['capital_usd']:,.0f} (300만 원)",
             f"- 과거 S&P500 종목 {c['stocks_total']}개 중 가격 확보 {c['stocks_with_prices']}개 ({c['stock_price_coverage']:.0%})",
             f"- 재무제표 확보 비율 {c['fundamental_coverage']:.0%}", "",
             "| 전략 | 연복리 | 총수익 | MDD | 샤프 | 매매 수 | 승률 |", "|---|---|---|---|---|---|---|"]
    for k, r in res["results"].items():
        if not r.get("cagr") and r.get("cagr") != 0:
            continue
        lines.append(f"| {r['label']} | {r['cagr']:.1%} | {r['total_return']:.0%} | {r['mdd']:.1%} | {r['sharpe']:.2f} | "
                     f"{r.get('trades', '-')} | {r['win_rate']:.0%} |" if "win_rate" in r else
                     f"| {r['label']} | {r['cagr']:.1%} | {r['total_return']:.0%} | {r['mdd']:.1%} | {r['sharpe']:.2f} | - | - |")
    return "\n".join(lines) + "\n"
