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
    a = p.parse_args()
    cfg = load_config(a.config)
    {"fetch": cmd_fetch, "backtest": cmd_backtest}[a.cmd](a, cfg)


if __name__ == "__main__":
    main()
