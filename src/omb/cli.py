"""명령어: python -m omb.cli <fetch|backtest> ..."""
from __future__ import annotations

import argparse
import json

from . import data_macro, data_prices, data_sec
from .config import load_config, load_dotenv
from .data_universe import Universe
from .market import ETF_EXTRA
from .data_sec import SECTOR_ETF


def cmd_fetch(a, cfg):
    uni = Universe.load(refresh=a.refresh)
    stocks = uni.all_since(cfg["backtest"]["start"])
    etfs = sorted(set(ETF_EXTRA + cfg["s1_frontier"]["assets"] + SECTOR_ETF))
    print(f"과거 S&P500 종목 {len(stocks)}개 + ETF {len(etfs)}개")
    if a.tiingo_only:
        st = data_prices.ensure_tiingo(stocks, start="2003-01-01")
        print(f"Tiingo: 받음 {st['tiingo']}, 실패 {st['fail']}, 남음 {st['left']}")
        return
    st = data_prices.ensure(etfs + stocks, start="2003-01-01", use_tiingo=not a.no_tiingo)
    print(f"가격: 캐시 {st['cached']}, Yahoo {st['yahoo']}, Tiingo {st['tiingo']}, 못 구함 {len(st['missing'])}")
    print(f"Tiingo 이번 달 남은 종목 수: {data_prices.tiingo_remaining()}")
    print("거시경제(FRED)...")
    data_macro.download(refresh=a.refresh)
    if not a.prices_only:
        have = [t for t in stocks if data_prices.load(t) is not None]
        cik = data_sec.cik_map(stocks)
        data_sec.company_meta(sorted({cik[t] for t in have if t in cik}))
        n = data_sec.ensure_fundamentals(sorted({cik[t] for t in have if t in cik}))
        print(f"재무제표 확보 회사 {n}개")
        data_sec.berkshire_13f()


def cmd_update(a, cfg):
    """매일: 현재 S&P500 + ETF 가격만 최신으로 (Tiingo 안 씀), 거시 갱신."""
    import pandas as pd
    uni = Universe.load()
    cur = uni.members(pd.Timestamp.today().normalize())
    etfs = sorted(set(ETF_EXTRA + cfg["s1_frontier"]["assets"] + SECTOR_ETF))
    n = data_prices.update_recent(etfs + sorted(cur), start="2003-01-01")
    data_macro.download(refresh=True)
    print(f"가격 갱신 {n}종목, 거시경제 갱신")
    if a.weekly:
        # 주 1회: S&P500 구성 변경, 현재 종목 재무제표(새 분기 공시), 버크셔 13F
        uni = Universe.load(refresh=True)
        cur = uni.members(pd.Timestamp.today().normalize())
        data_prices.ensure(sorted(cur), start="2003-01-01", use_tiingo=False)   # 새로 편입된 종목 가격
        cik = data_sec.cik_map(sorted(cur))
        ciks = sorted({cik[t] for t in cur if t in cik})
        data_sec.company_meta(ciks)
        ok = 0
        for i, c in enumerate(ciks):
            try:
                ok += data_sec.fundamentals(c, refresh=True) is not None
            except Exception as e:
                print(f"  재무 오류 CIK {c}: {e}")
            if (i + 1) % 100 == 0:
                print(f"  재무제표 갱신 {i + 1}/{len(ciks)}")
        data_sec.berkshire_13f(refresh=True)
        print(f"주간 갱신: S&P500 {len(cur)}종목, 재무제표 {ok}개사, 13F")


def cmd_kis_check(a, cfg):
    from .broker_kis import KIS
    k = KIS()
    print(f"[읽기 전용 점검: 주문 안 함] {k.mode} 서버 연결, 토큰 정상. 주문가능 ${k.cash():,.2f}")
    for t, h in k.holdings().items():
        print(f"  {t:6s} {h['qty']:>6.0f}주  평가 ${h['value']:,.0f}  평단 {h['avg']:.2f}")
    print(f"AAPL 시세: {k.price('AAPL')}")


def cmd_kis_paper(a, cfg):
    from . import paper_kis
    paper_kis.run(cfg, a.strategy, send=a.send)


def cmd_kis_live(a, cfg):
    import json
    from datetime import datetime
    from . import live
    t = datetime.now().isoformat(timespec="minutes")
    try:
        live.run(cfg, send=a.send)
    except Exception as e:   # 실패를 사이트에 표시: 이 날은 중단 감시도 안 된 것
        live.RUN.write_text(json.dumps({"time": t, "ok": False, "msg": f"{type(e).__name__}: {e}"[:300]}, ensure_ascii=False))
        raise
    live.RUN.write_text(json.dumps({"time": t, "ok": True}))


def cmd_backtest(a, cfg):
    from .backtest import run
    keys = a.only.split(",") if a.only else None
    if a.stop is not None:
        cfg["s5_combined"]["stop_loss"] = a.stop
    res = run(cfg, keys, a.start, a.end, tag=a.tag)
    print(open(res["dir"] + "/summary.md", encoding="utf-8").read())
    print("결과 폴더:", res["dir"])


def main():
    load_dotenv()
    p = argparse.ArgumentParser(prog="omb")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="자료 받기 (가격, 재무제표, 거시, 13F)")
    f.add_argument("--refresh", action="store_true")
    f.add_argument("--no-tiingo", action="store_true")
    f.add_argument("--prices-only", action="store_true")
    f.add_argument("--tiingo-only", action="store_true", help="Yahoo 에 없는 종목만 Tiingo 로 (75초 간격)")
    b = sub.add_parser("backtest")
    b.add_argument("--only", help="s1,s2,s3,s4,s5a")
    b.add_argument("--start")
    b.add_argument("--end")
    b.add_argument("--stop", type=float, help="통합 전략 손절폭 (예: 0.15)")
    b.add_argument("--tag")
    u = sub.add_parser("update", help="매일 가격/거시 갱신 (현재 S&P500 + ETF)")
    u.add_argument("--weekly", action="store_true", help="재무제표, S&P500 구성, 13F 까지 갱신")
    sub.add_parser("kis-check", help="한투 모의투자 연결 확인 (토큰, 잔고, 시세)")
    k = sub.add_parser("kis-paper", help="한투 모의계좌를 전략 목표 비중에 맞추기 (기본: 계획만)")
    k.add_argument("--strategy", default="live", help="live = 실전 조합 (config live.weights), 또는 s1~s8")
    k.add_argument("--send", action="store_true", help="실제로 모의투자 주문 전송")
    lv = sub.add_parser("kis-live", help="실전: 검증 통과 상위 전략을 한투 실계좌로 (기본: 계획만, 잠금 4개)")
    lv.add_argument("--send", action="store_true")
    a = p.parse_args()
    cfg = load_config(a.config)
    {"fetch": cmd_fetch, "backtest": cmd_backtest, "update": cmd_update,
     "kis-check": cmd_kis_check, "kis-paper": cmd_kis_paper, "kis-live": cmd_kis_live}[a.cmd](a, cfg)


if __name__ == "__main__":
    main()
