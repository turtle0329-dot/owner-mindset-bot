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
from .broker_kis import KIS, mark_sent, plan_orders, send_orders, sent_today
from .config import DATA
from .market import Market

LOG = DATA / "kis_orders.csv"
SNAP = DATA / "kis_snapshot.json"


def target_weights(cfg: dict, key: str = "s5a", log=print) -> tuple[dict[str, float], str, list[str]]:
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    mkt = Market(cfg, cfg["backtest"]["start"], None, log=log, with_fundamentals=key in ("s2", "s4", "s5a", "s5b", "s7"))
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
    if key == "live":   # 실전 조합(config live.weights)을 모의계좌로 그대로 연습
        from .live import combined_weights
        lw = cfg.get("live", {}).get("weights") or {}
        if not lw:
            raise SystemExit("config live.weights 가 비어 있음")
        w = combined_weights(cfg, list(lw), log)
        asof, reasons = "실전 조합 " + "+".join(f"{k} {x:.0%}" for k, x in lw.items()), []
    else:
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
    sent_file = DATA / f"kis_sent_{key}.txt"
    if send and sent_today(sent_file):
        log("오늘 이미 주문을 보냄: 계획만 출력 (중복 주문 방지)")
        send = False
    if send and orders:
        mark_sent(sent_file)
    orders = send_orders(k, orders, excg, send, log)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["time", "strategy", "ticker", "side", "qty", "limit", "sent", "result"])
        for o in orders:
            log(f"  {o['side']:4s} {o['ticker']:6s} {o['qty']:>5d}주 @ {o['limit']:,.2f} (보유 {o['have']:.0f} -> 목표 {o['target_qty']}) {o['result']}")
            wr.writerow([datetime.now().isoformat(timespec="seconds"), key, o["ticker"], o["side"], o["qty"],
                         f"{o['limit']:.2f}", int(send), o["result"]])
    SNAP.write_text(json.dumps({   # 오너뷰 사이트용 (주문 직전 잔고 + 이번 주문)
        "time": datetime.now().isoformat(timespec="minutes"), "asof": asof, "cash": round(cash, 2),
        "equity": round(equity, 2),
        "holdings": [{"t": t, "qty": h["qty"], "avg": h["avg"], "px": prices.get(t), "value": round(h["qty"] * prices.get(t, 0), 2)}
                     for t, h in hold.items()],
        "orders": orders}, ensure_ascii=False))
    return orders
