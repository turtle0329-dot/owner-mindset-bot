"""백테스트 결과를 차트 화면(Lightweight Charts)용 파일로 내보내기.

python -m omb.viewer <reports 폴더 이름>  ->  reports/<tag>/view/ (index.html, data.json, px/*.json)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pandas as pd

from . import data_prices

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
TEMPLATE = Path(__file__).with_name("viewer_template.html")
LWC = Path(__file__).with_name("static") / "lwc.js"   # TradingView Lightweight Charts 4.1.3 (Apache-2.0)
STRATS = ["s1", "s2", "s3", "s4", "s5a", "s6", "s7", "s8"]
CHART_STRATS = ["s2", "s4", "s5a", "s3"]   # 종목 차트에 매매 표시할 전략


def _r(x: float, nd: int = 4) -> float:
    return float(f"{x:.{nd}g}") if x == x else None


def build(tag: str, n_stocks: int = 80) -> Path:
    src = REPORTS / tag
    out = src / "view"
    if out.exists():
        shutil.rmtree(out)
    (out / "px").mkdir(parents=True)
    summ = json.loads((src / "summary.json").read_text())
    eq = pd.read_csv(src / "equity.csv", index_col=0, parse_dates=True)

    trades = {}
    for k in STRATS:
        p = src / f"trades_{k}.csv"
        if p.exists():
            trades[k] = pd.read_csv(p, parse_dates=["date"])

    # 매매가 많은 종목 (ETF 전략 s1 제외, s3 는 가중치 낮게)
    cnt: dict[str, float] = {}
    for k in CHART_STRATS:
        if k in trades:
            w = 0.2 if k == "s3" else 1.0
            for t, n in trades[k]["ticker"].value_counts().items():
                cnt[t] = cnt.get(t, 0) + n * w
    tickers = [t for t, _ in sorted(cnt.items(), key=lambda x: -x[1])][:n_stocks]

    start = eq.index[0] - pd.Timedelta(days=200)
    stock_list = []
    for t in tickers:
        df = data_prices.load(t)
        if df is None:
            continue
        df = df[df.index >= start]
        bars = [[d.strftime("%Y-%m-%d"), _r(o), _r(h), _r(l), _r(c), int(v) if v == v else 0]
                for d, o, h, l, c, v in zip(df.index, df["open"], df["high"], df["low"], df["close"], df["volume"])]
        marks = {}
        for k in CHART_STRATS:
            if k not in trades:
                continue
            tr = trades[k][trades[k]["ticker"] == t]
            if len(tr):
                marks[k] = [[d.strftime("%Y-%m-%d"), s[0], _r(p), str(rs), _r(pnl, 3)]
                            for d, s, p, rs, pnl in zip(tr["date"], tr["side"], tr["price"], tr["reason"], tr["pnl"])]
        src_name = str(df["source"].iloc[-1]) if "source" in df else ""
        (out / "px" / f"{t}.json").write_text(json.dumps({"bars": bars, "marks": marks}, separators=(",", ":")))
        stock_list.append({"t": t, "n": int(cnt[t]), "src": src_name,
                           "last": bars[-1][0] if bars else ""})

    dd = eq / eq.cummax() - 1
    data = {
        "tag": tag, "start": summ["start"], "end": str(eq.index[-1].date()),
        "capital": summ["capital_usd"], "coverage": summ["coverage"],
        "results": {k: {kk: v for kk, v in r.items() if kk != "yearly"} | {"yearly": r.get("yearly", {})}
                    for k, r in summ["results"].items()},
        "dates": [d.strftime("%Y-%m-%d") for d in eq.index],
        "equity": {k: [round(float(x), 1) if x == x else None for x in eq[k]] for k in eq.columns},
        "dd": {k: [round(float(x) * 100, 2) if x == x else None for x in dd[k]] for k in dd.columns},
        "stocks": stock_list,
    }
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    shutil.copy(TEMPLATE, out / "index.html")
    shutil.copy(LWC, out / "lwc.js")
    return out


if __name__ == "__main__":
    print(build(sys.argv[1]))
