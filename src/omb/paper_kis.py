"""한투 모의투자 계좌를 전략의 오늘 목표 비중에 맞추기.

1) 전략을 시작일~오늘까지 돌려 마지막 날 장 마감 후 주문까지 반영한 목표 보유 비중을 구함
   (백테스트와 같은 규칙: 국면 비중, 분할매수, 손절, 펀더멘털 붕괴 매도 등)
2) 한투 모의계좌(평가금액 + 주문가능 달러)를 그 비중으로 맞추는 지정가 주문 (매도 먼저)
기본은 계획만 출력, --send 일 때만 주문. 주문 기록: data/kis_orders.csv
"""
from __future__ import annotations

import copy
import csv
import json
from datetime import datetime

from .backtest import ALL, run_strategy
from .broker_kis import KIS, plan_orders
from .config import DATA
from .market import Market

LOG = DATA / "kis_orders.csv"
SNAP = DATA / "kis_snapshot.json"


def target_weights(cfg: dict, key: str = "s5a", log=print) -> tuple[dict[str, float], str, list[str]]:
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    mkt = Market(cfg, cfg["backtest"]["start"], None, log=log, with_fundamentals=key in ("s4", "s5a"))
    strat = ALL[key](cfg)
    eq, trades, acct = run_strategy(strat, mkt, capital, cfg, log=lambda *a: None)
    i = len(mkt.idx) - 1
    last = {t: float(mkt.closef.iat[i, mkt.col[t]]) for t in mkt.col if mkt.closef.iat[i, mkt.col[t]] == mkt.closef.iat[i, mkt.col[t]]}
    sim = copy.deepcopy(acct)
    reasons = [f"{o.kind} {o.ticker}: {o.reason}" for o in acct.pending]
    sim.execute(mkt.idx[i], acct.pending, lambda t: last.get(t))
    value = sim.value(last)
    w = {t: q * last[t] / value for t, q in sim.shares.items() if q > 0 and t in last}
    return w, str(mkt.idx[i].date()), reasons


def run(cfg: dict, key: str = "s5a", send: bool = False, log=print) -> list[dict]:
    w, asof, reasons = target_weights(cfg, key, log)
    log(f"[{key}] {asof} 장 마감 기준 목표 비중 (현금 {1 - sum(w.values()):.1%}):")
    for t, x in sorted(w.items(), key=lambda kv: -kv[1]):
        log(f"  {t:6s} {x:6.1%}")
    for r in reasons:
        log(f"  오늘 신호: {r}")
    k = KIS()
    hold = k.holdings()
    prices, excg = {}, {}
    for t in set(w) | set(hold):
        p = k.price(t)
        if p:
            prices[t], excg[t] = p
        else:
            log(f"  {t}: 한투 시세 없음 -> 건너뜀")
    cash = k.cash()
    qty = {t: h["qty"] for t, h in hold.items()}
    equity = cash + sum(qty[t] * prices.get(t, 0) for t in qty)
    log(f"한투 모의계좌: 주문가능 ${cash:,.0f}, 평가 합계 ${equity:,.0f}, 보유 {len(qty)}종목")
    orders = plan_orders(w, qty, prices, cash)
    if not orders:
        log("주문 없음 (목표와 차이 작음)")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["time", "strategy", "ticker", "side", "qty", "limit", "sent", "result"])
        for o in orders:
            # 지정가: 매수 +0.5%, 매도 -0.5% (모의투자는 지정가만 가능, 체결 쉽게)
            limit = o["price"] * (1.005 if o["side"] == "BUY" else 0.995)
            res = "계획만"
            if send:
                try:
                    out = k.order(o["ticker"], o["side"], o["qty"], limit, excg[o["ticker"]])
                    res = f"접수 {out.get('ODNO', '')}"
                except Exception as e:  # 한 종목 실패해도 나머지는 계속
                    res = f"실패: {e}"
            log(f"  {o['side']:4s} {o['ticker']:6s} {o['qty']:>5d}주 @ {limit:,.2f} (보유 {o['have']:.0f} -> 목표 {o['target_qty']}) {res}")
            wr.writerow([datetime.now().isoformat(timespec="seconds"), key, o["ticker"], o["side"], o["qty"],
                         f"{limit:.2f}", int(send), res])
            o["limit"], o["result"] = round(limit, 2), res
    SNAP.write_text(json.dumps({   # 오너뷰 사이트용 (주문 직전 잔고 + 이번 주문)
        "time": datetime.now().isoformat(timespec="minutes"), "asof": asof, "cash": round(cash, 2),
        "equity": round(equity, 2),
        "holdings": [{"t": t, "qty": h["qty"], "avg": h["avg"], "px": prices.get(t), "value": round(h["qty"] * prices.get(t, 0), 2)}
                     for t, h in hold.items()],
        "orders": orders}, ensure_ascii=False))
    return orders
