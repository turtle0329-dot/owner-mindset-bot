"""오너뷰 사이트 파일 만들기 (정적 파일, 웹서버는 Caddy).

python -m omb.site [출력 폴더]   (기본: $OMB_SITE 또는 ./site)
  index.html, data.json, px/*.json  : 백테스트 결과 (가장 최근 reports, full_v2 우선)
  signal.json                       : 오늘 5-A 목표 비중, 다음 장 주문과 이유, 최근 매매
  paper.json                        : 가상계좌 (data/paper_start.txt 날짜부터 $2,098 로 5-A 를 매일 그대로 따라감)
  kis 스냅샷이 있으면 paper.json 에 한투 모의계좌 현황도 포함
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from . import metrics, verify, viewer
from .backtest import run_strategy
from .config import DATA, load_config
from .market import Market
from .strategies import ALL, PAPER_ONLY

ROOT = Path(__file__).resolve().parents[2]
PAPER_START = DATA / "paper_start.txt"
KIS_SNAPSHOT = DATA / "kis_snapshot.json"
VERIFY = DATA / "verify.json"   # 실전 선정(live.py)이 읽음
KEY = "s5a"


def _latest_report() -> str | None:
    rep = ROOT / "reports"
    if (rep / "full_v2" / "summary.json").exists():
        return "full_v2"
    c = sorted((p for p in rep.glob("*") if (p / "summary.json").exists()), key=lambda p: p.stat().st_mtime)
    return c[-1].name if c else None


def _f(x, nd=2):
    return None if x is None or x != x else round(float(x), nd)


def signal(cfg: dict, log=print, mkt: Market | None = None) -> dict:
    """백테스트 시작일부터 오늘까지 5-A 를 돌려 오늘 장 마감 후 상태."""
    mkt = mkt or Market(cfg, cfg["backtest"]["start"], None, log=lambda *a: None, with_fundamentals=True)
    strat = ALL[KEY](cfg)
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    eq, trades, acct = run_strategy(strat, mkt, capital, cfg, log=lambda *a: None)
    i = len(mkt.idx) - 1
    px = lambda t: _f(mkt.closef.iat[i, mkt.col[t]], 4) if t in mkt.col else None
    sim = copy.deepcopy(acct)
    sim.execute(mkt.idx[i], acct.pending, px)
    last = {t: px(t) for t in sim.shares}
    val = sim.value({t: v or 0 for t, v in last.items()})
    w = sorted(((t, q * (last[t] or 0) / val) for t, q in sim.shares.items()), key=lambda x: -x[1])
    recent = trades[trades["date"] >= mkt.idx[max(0, i - 63)]] if len(trades) else trades
    return {
        "asof": str(mkt.idx[i].date()),
        "regime": str(mkt.regime.iloc[i]), "exposure": mkt.exposure(i),
        "weights": [{"t": t, "w": _f(x, 4), "px": last[t]} for t, x in w],
        "cash": _f(1 - sum(x for _, x in w), 4),
        "orders": [{"kind": o.kind, "t": o.ticker, "reason": o.reason} for o in acct.pending],
        "recent": [{"d": str(r.date.date()), "t": r.ticker, "side": r.side, "px": _f(r.price), "pnl": _f(r.pnl),
                    "reason": r.reason} for r in recent.itertuples()][::-1][:120],
    }


def paper(cfg: dict, base: Market | None = None) -> dict:
    """가상계좌: paper_start 부터 $2,098 로 각 전략을 매일 그대로 따라간 결과 (5-A 는 상세 포함)."""
    if not PAPER_START.exists():
        PAPER_START.parent.mkdir(parents=True, exist_ok=True)
        PAPER_START.write_text(date.today().isoformat())
    start = PAPER_START.read_text().strip()
    capital = cfg["capital_krw"] / cfg["usd_krw"]
    out = {"start": start, "capital": capital, "capital_krw": cfg["capital_krw"], "dates": [], "equity": [], "spy": [], "positions": [], "trades": []}
    # 1번 전략은 3년치 가격으로 비중을 계산하므로 앞 자료를 넉넉히 (4년)
    if base is not None:   # 이미 불러온 자료 재사용 (시작 위치만 바꿈): 무료 서버에서 시간 절반
        mkt = copy.copy(base)
        mkt.start_i = int(base.idx.searchsorted(pd.Timestamp(start)))
    else:
        mkt = Market(cfg, start, None, log=lambda *a: None, with_fundamentals=True, warm_days=1500)
    # 첫날도 월초처럼 매매: 월 1회 전략이 다음 달까지 현금으로 기다리지 않게
    mkt.month_start = set(mkt.month_start) | {mkt.start_i}
    if mkt.start_i < len(mkt.idx):
        eq, trades, acct = run_strategy(ALL[KEY](cfg), mkt, capital, cfg, log=lambda *a: None)
        spy = mkt.closef["SPY"].iloc[mkt.start_i:]
        spy = spy / spy.iloc[0] * capital
        out["dates"] = [d.strftime("%Y-%m-%d") for d in eq.index]
        out["equity"] = [_f(x) for x in eq]
        out["spy"] = [_f(x) for x in spy.reindex(eq.index)]
        out["summary"] = {k: v for k, v in metrics.summary(eq, trades).items() if k != "yearly"} if len(eq) > 1 else {}
        i = len(mkt.idx) - 1
        for t, q in acct.shares.items():
            p = _f(mkt.closef.iat[i, mkt.col[t]], 4)
            avg = acct.avg_cost.get(t, 0)
            out["positions"].append({"t": t, "qty": _f(q, 4), "avg": _f(avg), "px": p,
                                     "value": _f(q * (p or 0)), "ret": _f((p / avg - 1) if p and avg else None, 4)})
        out["cash_usd"] = _f(acct.cash)
        out["trades"] = [{"d": str(pd.Timestamp(r["date"]).date()), "t": r["ticker"], "side": r["side"],
                          "px": _f(r["price"]), "pnl": _f(r["pnl"]), "reason": r["reason"]} for r in acct.trades][::-1][:200]
        # 5개 전략 모두 같은 날 같은 금액으로 가상 운용 (순위 탭)
        out["all"] = {"SPY": {"label": "SPY 단순 보유", "equity": out["spy"]}}
        strats = dict(ALL)
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            strats.update(PAPER_ONLY)   # 5-B: Claude 키가 있을 때만 (가상 운용 전용)
        for k, S in strats.items():
            if k == KEY:
                e2, t2 = eq, trades
            else:
                e2, t2, _ = run_strategy(S(cfg), mkt, capital, cfg, log=lambda *a: None)
            sm = metrics.summary(e2, t2) if len(e2) > 1 else {}
            out["all"][k] = {"label": S.label, "equity": [_f(x) for x in e2.reindex(eq.index)],
                             "mdd": _f(sm.get("mdd"), 4), "trades": int(len(t2)),
                             "win_rate": _f(sm.get("win_rate"), 3)}
            sells = t2[t2["side"] == "SELL"] if len(t2) else t2   # 매도 1건 = 매매 1회, 비용 뺀 손익 > 0 이면 승 (참고)
            out["all"][k]["sells"] = int(len(sells))
            out["all"][k]["wins"] = int((sells["pnl"] > 0).sum()) if len(sells) else 0
            c, sl = cfg["fees"]["commission"], cfg["fees"]["slippage"]   # 매매 기록 (최근 40건, 화면 표시용)
            out["all"][k]["log"] = [{"d": str(pd.Timestamp(r["date"]).date()), "t": r["ticker"], "side": r["side"],
                                     "q": _f(r["shares"], 4), "px": _f(r["price"]), "v": _f(r["value"]),
                                     "cost": _f(r["value"] * (c + sl)), "pnl": _f(r["pnl"]) if r["side"] == "SELL" else None,
                                     "why": str(r["reason"])[:80]}
                                    for _, r in (t2.tail(40).iloc[::-1].iterrows() if len(t2) else [])]
        for k, v in out["all"].items():
            e = [x for x in v["equity"] if x is not None]
            v["final"] = e[-1] if e else capital
            v["ret"] = _f(v["final"] / capital - 1, 4)
            if "mdd" not in v:
                peak, mdd = -1e18, 0.0
                for x in e:
                    peak = max(peak, x); mdd = min(mdd, x / peak - 1)
                v["mdd"] = _f(mdd, 4)
    if KIS_SNAPSHOT.exists():
        out["kis"] = json.loads(KIS_SNAPSHOT.read_text())
    return out


PAPER_LOG = DATA / "paper_log.json"   # 가상 운용 평가금액 고정 기록 (한 번 적은 날짜는 다시 안 바꿈)


def _freeze_paper(pj: dict) -> None:
    """가상 운용은 매번 처음부터 다시 계산되므로, 나중에 코드를 고치면 지난 결과도 바뀜.
    날짜별 평가금액을 처음 계산된 값으로 고정 기록해 두고, 다시 계산한 값과 비교할 수 있게 함."""
    log = json.loads(PAPER_LOG.read_text()) if PAPER_LOG.exists() else {}
    dates = pj.get("dates") or []
    for i, d in enumerate(dates):
        if d in log:
            continue
        log[d] = {k: v["equity"][i] for k, v in (pj.get("all") or {}).items() if i < len(v.get("equity") or [])}
    tmp = PAPER_LOG.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(log.items()))))
    tmp.replace(PAPER_LOG)


def build(out: Path | None = None, log=print) -> Path:
    out = Path(out or os.environ.get("OMB_SITE") or ROOT / "site")
    cfg = load_config(None)
    tag = _latest_report()
    tmp = out.with_name(out.name + ".new")
    if tmp.exists():
        shutil.rmtree(tmp)
    if tag:
        v = viewer.build(tag, n_stocks=0)   # 종목 차트는 뺌 (간단하게)
        shutil.copytree(v, tmp)
    else:
        tmp.mkdir(parents=True)
        shutil.copy(viewer.TEMPLATE, tmp / "index.html")
        shutil.copy(viewer.LWC, tmp / "lwc.js")
    log("오늘 신호 계산...")
    log("자료 불러오는 중 (무료 서버는 10분 이상 걸릴 수 있음)...")
    mkt = Market(cfg, cfg["backtest"]["start"], None, log=lambda *a: None, with_fundamentals=True)
    (tmp / "signal.json").write_text(json.dumps(signal(cfg, mkt=mkt), ensure_ascii=False))
    log("가상계좌 계산...")
    pj = paper(cfg, base=mkt)
    pj["built"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    # 실전 투입 검증 (사이트와 실전 선정이 같은 판정 사용)
    past = {}
    if tag:
        eqdf = pd.read_csv(ROOT / "reports" / tag / "equity.csv", index_col=0, parse_dates=True)
    lw = cfg.get("live", {}).get("weights") or {}
    if tag:
        cs0 = verify.combo_series(eqdf, lw) if lw else pd.Series(dtype=float)
        if len(cs0):
            eqdf["LIVE"] = cs0
        past = verify.past_metrics(eqdf, max(len(pj.get("dates") or []) - 1, 0))
    if lw and pj.get("all") and pj.get("dates"):
        pe = pd.DataFrame({k: v["equity"] for k, v in pj["all"].items() if k in lw}, index=pd.to_datetime(pj["dates"]))
        if len(pe.columns) == len(lw) and len(pe.dropna()) > 1:
            cs = verify.combo_series(pe, lw)
            dd = (cs / cs.cummax() - 1).min()
            pj["all"]["LIVE"] = {"equity": [round(float(x), 2) for x in cs.reindex(pe.index)], "final": float(cs.iloc[-1]),
                                 "ret": float(cs.iloc[-1] / cs.iloc[0] - 1), "mdd": float(dd), "names": verify.live_name(lw)}
            # 실전 조합의 매매 건수/기록 = 구성 전략들의 것 (각 전략 300만 원 기준, 참고)
            sub = [pj["all"][k] for k in lw if k in pj["all"]]
            pj["all"]["LIVE"]["sells"] = sum(x.get("sells", 0) for x in sub)
            pj["all"]["LIVE"]["wins"] = sum(x.get("wins", 0) for x in sub)
            pj["all"]["LIVE"]["log"] = sorted((dict(r, why=f"[{verify.NAMES.get(k, (k,))[0]}] " + r["why"])
                                               for k in lw if k in pj["all"] for r in pj["all"][k].get("log", [])),
                                              key=lambda r: r["d"], reverse=True)[:40]
    if lw and "LIVE" in past:
        past["LIVE"]["names"] = verify.live_name(lw)
    # 실전 조합(LIVE)을 넣은 뒤에 저장: 사이트 카드와 그래프에 실전 조합 선이 나오게
    (tmp / "paper.json").write_text(json.dumps(pj, ensure_ascii=False))
    _freeze_paper(pj)
    if tag and "LIVE" in eqdf and (tmp / "data.json").exists():
        dj = json.loads((tmp / "data.json").read_text())
        lv = eqdf["LIVE"].reindex(pd.to_datetime(dj["dates"]))
        dj["equity"]["LIVE"] = [round(float(x), 1) if x == x else None for x in lv]
        (tmp / "data.json").write_text(json.dumps(dj, ensure_ascii=False, separators=(",", ":")))
    rows = verify.judge(past, pj, cfg.get("live", {}).get("min_paper_days", 60))
    vj = {"rows": rows, "past_from": verify.PAST_FROM, "report": tag,
          "live": {"enabled": bool(cfg.get("live", {}).get("enabled")),
                   "weights": lw,
                   "picks": verify.live_picks(rows, cfg.get("live", {}).get("max_strategies", 2), lw)}}
    ls, stop = DATA / "live_start.json", DATA / "LIVE_STOP"
    if ls.exists():
        vj["live"]["status"] = json.loads(ls.read_text())
    if stop.exists():
        vj["live"]["stopped"] = stop.read_text().strip()
    lr = DATA / "live_run.json"
    if lr.exists():
        vj["live"]["run"] = json.loads(lr.read_text())
    (tmp / "verify.json").write_text(json.dumps(vj, ensure_ascii=False))
    VERIFY.write_text(json.dumps(vj, ensure_ascii=False))
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)          # 다 만든 뒤 한 번에 교체 (보는 중 깨지지 않게)
    for p in [out, *out.rglob("*")]:
        p.chmod(0o755 if p.is_dir() else 0o644)
    try:
        from . import status
        status.write(out)
    except Exception as e:
        log(f"status.json 실패: {e}")
    log(f"사이트: {out} (백테스트 {tag or '없음'})")
    return out


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
