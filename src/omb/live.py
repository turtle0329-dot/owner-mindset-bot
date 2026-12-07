"""실전 (한투 실계좌): 검증을 통과한 전략 중 상위 몇 개를 골라 같은 비중으로 합쳐 운용.

잠금 4개가 모두 풀려야 주문이 나감:
  1) config live.enabled: true
  2) 서버 .env 에 KIS_ALLOW_REAL=1 과 실전 키 (KIS_REAL_APP_KEY / KIS_REAL_APP_SECRET / KIS_REAL_ACCOUNT)
  3) 명령에 --send
  4) data/LIVE_STOP 파일이 없음 (만들면 즉시 멈춤)
안전장치:
  - 봇 전용 계좌만 사용: 봇이 한 번도 주문하지 않은 종목이 계좌에 있으면 전체 중단 (내 주식을 팔지 않게)
  - 운용 금액 상한(capital_krw), 주문 1건이 운용 금액의 max_order_share 넘으면 전체 중단
  - 매도 먼저, 매도 대금 반영 후 주문가능 금액 안에서만 매수
"""
from __future__ import annotations

import csv
import json
from datetime import datetime

from .broker_kis import KIS, plan_orders, send_orders
from .config import DATA
from .paper_kis import target_weights

STOP = DATA / "LIVE_STOP"
BOT_TICKERS = DATA / "live_tickers.json"   # 봇이 주문한 적 있는 종목
LOG = DATA / "live_orders.csv"
VERIFY = DATA / "verify.json"


def picks(cfg: dict) -> list[str]:
    if not VERIFY.exists():
        return []
    return json.loads(VERIFY.read_text()).get("live", {}).get("picks", [])


def combined_weights(cfg: dict, keys: list[str], log=print) -> dict[str, float]:
    w: dict[str, float] = {}
    for k in keys:
        wk, asof, _ = target_weights(cfg, k, log=lambda *a: None)
        log(f"  {k} ({asof}): " + ", ".join(f"{t} {x:.0%}" for t, x in sorted(wk.items(), key=lambda kv: -kv[1])[:6]))
        for t, x in wk.items():
            w[t] = w.get(t, 0) + x / len(keys)
    return w


def run(cfg: dict, send: bool = False, log=print) -> list[dict]:
    lc = cfg.get("live", {})
    keys = picks(cfg)
    log(f"실전 후보 선정: {keys or '없음'} (설정 enabled={lc.get('enabled')}, 최대 {lc.get('max_strategies')}개)")
    if not keys:
        log("실전 후보가 없어 주문하지 않음 (가상 운용 60거래일과 검증 조건을 통과해야 함)")
        return []
    if send and not lc.get("enabled"):
        log("config live.enabled 가 false: 계획만 출력")
        send = False
    if send and STOP.exists():
        log(f"{STOP} 있음: 실전 중지 상태, 계획만 출력")
        send = False
    budget = lc.get("capital_krw", 3000000) / cfg["usd_krw"]
    w = combined_weights(cfg, keys, log)
    k = KIS(mode="real")
    hold = {t: h["qty"] for t, h in k.holdings().items()}
    known = set(json.loads(BOT_TICKERS.read_text())) if BOT_TICKERS.exists() else set()
    foreign = sorted(t for t in hold if t not in known)
    if foreign:
        log(f"봇이 산 적 없는 종목이 계좌에 있음 {foreign}: 봇 전용 계좌를 쓰세요. 전체 중단")
        send = False
    prices, excg = {}, {}
    for t in set(w) | set(hold):
        p = k.price(t)
        if p:
            prices[t], excg[t] = p
    cash = k.cash()
    orders = plan_orders(w, hold, prices, cash, budget=budget)
    biggest = max((o["qty"] * o["price"] for o in orders), default=0)
    if biggest > budget * lc.get("max_order_share", 0.4):
        log(f"주문 1건 ${biggest:,.0f} 가 운용 금액 ${budget:,.0f} 의 {lc.get('max_order_share', 0.4):.0%} 초과: 전체 중단")
        send = False
    log(f"운용 금액 상한 ${budget:,.0f}, 주문가능 ${cash:,.0f}, 보유 {len(hold)}종목, 주문 {len(orders)}건, 전송={send}")
    if send:   # 주문 전에 기록 (주문 후 오류가 나도 다음 실행에서 내 종목으로 인식)
        BOT_TICKERS.write_text(json.dumps(sorted(known | {o["ticker"] for o in orders})))
    orders = send_orders(k, orders, excg, send, log)
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["time", "strategies", "ticker", "side", "qty", "limit", "sent", "result"])
        for o in orders:
            log(f"  {o['side']:4s} {o['ticker']:6s} {o['qty']:>5d}주 @ {o['limit']:,.2f} {o['result']}")
            wr.writerow([datetime.now().isoformat(timespec="seconds"), "+".join(keys), o["ticker"], o["side"],
                         o["qty"], f"{o['limit']:.2f}", int(send), o["result"]])
    return orders
