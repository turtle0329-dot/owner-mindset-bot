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

from .broker_kis import KIS, mark_sent, plan_orders, send_orders, sent_today
from .config import DATA
from .paper_kis import target_weights

STOP = DATA / "LIVE_STOP"
START = DATA / "live_start.json"   # 실전 시작 시점 기록 (평가금액, SPY 가격, 날짜)
BOT_TICKERS = DATA / "live_tickers.json"   # 봇이 주문한 적 있는 종목
LOG = DATA / "live_orders.csv"
VERIFY = DATA / "verify.json"
SENT = DATA / "live_sent.txt"      # 마지막으로 주문을 보낸 날짜
RUN = DATA / "live_run.json"       # 마지막 실행 결과 (사이트에 표시: 실패하면 중단 감시도 안 된 것)


def breach(start: dict, equity: float, spy_now: float, days: int, lc: dict) -> str | None:
    """실전 중단 기준 확인. 닿았으면 이유, 아니면 None."""
    ret = equity / start["equity"] - 1
    if ret <= -lc.get("stop_loss_pct", 0.20):
        return f"손실 한도: 실전 시작 대비 {ret:.1%} (기준 -{lc.get('stop_loss_pct', 0.20):.0%})"
    if lc.get("lag_action", "warn") == "stop" and lag_warning(start, equity, spy_now, days, lc):
        return lag_warning(start, equity, spy_now, days, lc)
    return None


def lag_warning(start: dict, equity: float, spy_now: float, days: int, lc: dict) -> str | None:
    """SPY 대비 부진 (기본은 경고만, lag_action: stop 이면 중단 기준)."""
    if not spy_now:
        return None
    ret, spy_ret = equity / start["equity"] - 1, spy_now / start["spy"] - 1
    if days >= lc.get("review_days", 20) and ret < spy_ret - lc.get("max_lag_vs_spy", 0.10):
        return f"SPY 대비 부진: 실전 {ret:+.1%}, 같은 기간 SPY {spy_ret:+.1%} (기준 -{lc.get('max_lag_vs_spy', 0.10):.0%}p)"
    return None


def picks(cfg: dict) -> list[str]:
    if not VERIFY.exists():
        return []
    return json.loads(VERIFY.read_text()).get("live", {}).get("picks", [])


def combined_weights(cfg: dict, keys: list[str], log=print) -> dict[str, float]:
    """전략별 목표 비중을 합침. config live.weights 가 있으면 그 비중(예: 모멘텀 0.6, 추세 0.4), 없으면 같은 비중."""
    lw = cfg.get("live", {}).get("weights") or {}
    share = {k: (lw[k] / sum(lw[x] for x in keys if x in lw)) if k in lw else 1 / len(keys) for k in keys}
    w: dict[str, float] = {}
    for k in keys:
        wk, asof, _ = target_weights(cfg, k, log=lambda *a: None)
        log(f"  {k} ({asof}): " + ", ".join(f"{t} {x:.0%}" for t, x in sorted(wk.items(), key=lambda kv: -kv[1])[:6]))
        for t, x in wk.items():
            w[t] = w.get(t, 0) + x * share[k]
    return w


def run(cfg: dict, send: bool = False, log=print) -> list[dict]:
    lc = cfg.get("live", {})
    keys = picks(cfg)
    log(f"실전 후보 선정: {keys or '없음'} (설정 enabled={lc.get('enabled')}, 최대 {lc.get('max_strategies')}개)")
    auto_stopped = STOP.exists() and STOP.read_text().startswith("AUTO")
    if not keys and not auto_stopped:   # 자동 중단 뒤 남은 종목 정리는 후보가 없어도 계속
        log("실전 후보가 없어 주문하지 않음 (가상 운용 60거래일과 검증 조건을 통과해야 함)")
        return []
    if send and not lc.get("enabled"):
        log("config live.enabled 가 false: 계획만 출력")
        send = False
    liquidate = False
    if STOP.exists():
        if STOP.read_text().startswith("AUTO"):
            liquidate = True   # 중단 기준으로 멈춘 상태: 남은 종목이 다 팔릴 때까지 매도만
            log(f"자동 중단 상태 ({STOP.read_text().strip()}): 남은 종목 매도만")
        elif send:
            log(f"{STOP} 있음: 실전 중지 상태 (직접 멈춤), 계획만 출력")
            send = False
    budget = lc.get("capital_krw", 3000000) / cfg["usd_krw"]
    w = combined_weights(cfg, keys, log) if keys else {}
    k = KIS(mode="real")
    hrows = k.holdings()
    hold = {t: h["qty"] for t, h in hrows.items()}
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
    # 시세를 못 받은 종목은 잔고의 평가금액으로 (0 으로 세면 손실 한도에 잘못 걸려 전량 매도될 수 있음)
    nopx = [t for t in hold if t not in prices]
    if nopx:
        log(f"시세 없음 {nopx}: 잔고 평가금액으로 계산, 이 종목은 오늘 주문 안 함")
    equity = cash + sum(q * prices[t] if t in prices else hrows[t].get("value", 0) for t, q in hold.items())
    st0 = json.loads(START.read_text()) if START.exists() else {}
    bot_equity = equity - st0.get("offset", 0.0)   # 계좌에 운용 상한보다 많이 있던 현금은 빼고 봇 몫만
    spy = k.price("SPY")
    # 중단 기준: 실전 시작 뒤 매일 확인
    # 손실 한도는 SPY 시세가 없어도 확인 (감시가 꺼지지 않게)
    if START.exists():
        st = json.loads(START.read_text())
        today = datetime.now().date().isoformat()
        if st.get("last") != today:   # 같은 날 다시 실행해도 하루로 셈
            st["days"], st["last"] = st.get("days", 0) + 1, today
        spy_now = spy[0] if spy else None
        why = breach(st, bot_equity, spy_now, st["days"], lc)
        if why and any(not hrows[t].get("value") for t in nopx):
            log(f"손실 한도처럼 보이지만 시세/평가금액 없는 종목 {nopx} 가 있어 오늘은 판단 보류: {why}")
            why = None
        warn = lag_warning(st, bot_equity, spy_now, st["days"], lc)
        st["warning"] = warn
        START.write_text(json.dumps(st))
        if warn and not why:
            log(f"경고 (매도 안 함): {warn}")
        log(f"실전 {st['days']}일째: 봇 몫 평가 ${bot_equity:,.0f} (시작 ${st['equity']:,.0f}), "
            + (f"SPY {spy[0] / st['spy'] - 1:+.1%}" if spy else "SPY 시세 없음 (손실 한도만 확인)"))
        if why and not liquidate:
            log(f"중단 기준 도달 -> 전량 매도 후 중지: {why}")
            liquidate = True
            if send:
                STOP.write_text(f"AUTO {datetime.now().isoformat(timespec='minutes')} {why}\n")
    if liquidate:
        w = {}   # 목표 비중 없음 = 전량 매도 (매수 주문은 생기지 않음)
    orders = plan_orders(w, hold, prices, cash, budget=budget)
    biggest = max((o["qty"] * o["price"] for o in orders if o["side"] == "BUY"), default=0)   # 매도(청산)는 막지 않음
    if biggest > budget * lc.get("max_order_share", 0.4):
        log(f"주문 1건 ${biggest:,.0f} 가 운용 금액 ${budget:,.0f} 의 {lc.get('max_order_share', 0.4):.0%} 초과: 전체 중단")
        send = False
    log(f"운용 금액 상한 ${budget:,.0f}, 주문가능 ${cash:,.0f}, 보유 {len(hold)}종목, 주문 {len(orders)}건, 전송={send}")
    if send and sent_today(SENT) and not liquidate:
        log("오늘 이미 주문을 보냄: 계획만 출력 (중복 주문 방지)")
        send = False
    if send:   # 주문 전에 기록 (주문 후 오류가 나도 다음 실행에서 내 종목으로 인식)
        BOT_TICKERS.write_text(json.dumps(sorted(known | {o["ticker"] for o in orders})))
        if not START.exists() and spy and orders:   # 첫 실전 주문 날 = 실전 시작
            start_eq = min(equity, budget)
            START.write_text(json.dumps({"date": datetime.now().date().isoformat(), "equity": start_eq,
                                         "offset": equity - start_eq, "spy": spy[0], "days": 0}))
    if send and orders:
        mark_sent(SENT)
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
