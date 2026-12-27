"""실전 투입 검증: 전략마다 판정 (실전 후보 / 검증 중 / 보류).

백테스트 수치는 2010-06 이후만 사용 (4번, 5번이 재무 자료 부족으로 2005~2009년엔 SPY 만 들고 있었으므로 공정하게).
실전 후보 조건 (모두 만족):
  1) 가상 운용 min_days(60) 거래일 이상
  2) 가상 수익이 SPY 보다 2%p 넘게 뒤지지 않음
  3) 백테스트 최대낙폭이 -40% 보다 작음
  4) 2010년 이후 SPY 를 이긴 해가 절반 이상, 또는 샤프가 SPY 이상 (방어형)
  5) 가상 운용 20거래일 이상이면, 가상 수익이 백테스트(2010-06~)의 같은 길이 구간 수익 중 하위 5% 이상
     (2026-12-27 재판 4 판결로 가상 운용 결과를 보기 전에 정한 기준. docs/experiments.md)
참고 열 '최근 1년' 은 설정을 고를 때 이미 쓴 자료라 검증이 아님. 판정에 쓰지 않고 보여주기만 함.
"""
from __future__ import annotations

import pandas as pd

from . import metrics

PAST_FROM = "2010-06-01"
LOW_PCT = 0.05        # 가상 수익 이상 기준: 백테스트 같은 길이 구간의 하위 5%
LOW_MIN_DAYS = 20     # 이보다 짧으면 이 기준은 안 씀
NAMES = {
    "s1": ("자산배분", "ETF 7개(주식, 채권, 금, 원자재) 비중을 위험 대비 수익이 가장 좋게 맞추고 매달 조정"),
    "s2": ("모멘텀", "대형주 50개 중 최근 1년 많이 오른 5개 (같은 업종은 1개만), 매달 교체"),
    "s3": ("기술적", "대형주 50개를 차트 신호 점수로 최대 10개 매매"),
    "s4": ("버핏", "꾸준히 돈 잘 벌고 싼 우량주 20개 (같은 업종 4개까지), 순위가 크게 밀릴 때만 교체"),
    "s5a": ("우량+모멘텀", "버핏 방식으로 고른 우량주 50개 중 최근 많이 오른 8개. 시장 나쁘면 주식 비중 축소, -10% 손절, +20% 익절"),
    "s6": ("그리드", "SPY, QQQ를 3% 간격 10칸으로 나눠 한 칸 내려가면 사고, 산 가격보다 한 칸 오르면 팜"),
    "s7": ("공격형", "대형주 200개 중 최근 1년 가장 많이 오른 3개 (같은 업종 1개), 매달 교체. 고위험"),
    "s8": ("추세 자산배분", "ETF 6개(주식, 채권, 금, 원자재)를 같은 비중으로, 매달 200일 평균선 아래인 것은 단기채로 옮김. 방어형"),
    "s5b": ("우량+모멘텀+Claude", "우량+모멘텀과 같은 규칙에, Claude 가 사업보고서(10-K)를 읽고 매긴 점수를 40% 반영. 가상 운용 전용"),
    "SPY": ("SPY", "S&P500 지수 단순 보유 (기준)"),
}


def combo_series(equity: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    """전략 평가금액들을 비중대로 섞은 계좌 (매년 첫 거래일에 비중 다시 맞춤)."""
    keys = [k for k in weights if k in equity.columns]
    if not keys or len(keys) < len(weights):   # 하나라도 빠지면 판정하지 않음 (다른 조합으로 판정되는 것 방지)
        return pd.Series(dtype=float)
    tot = sum(weights[k] for k in keys)
    w = {k: weights[k] / tot for k in keys}
    e = equity[keys].dropna()
    r = e.pct_change().fillna(0)
    start = float(e.iloc[0].mean())
    hold, out, prev = {k: start * x for k, x in w.items()}, [], None
    for d, row in r.iterrows():
        if prev is not None and d.year != prev.year:
            t = sum(hold.values())
            hold = {k: t * x for k, x in w.items()}
        hold = {k: v * (1 + row[k]) for k, v in hold.items()}
        out.append(sum(hold.values()))
        prev = d
    return pd.Series(out, index=e.index)


def live_name(weights: dict[str, float]) -> tuple[str, str]:
    parts = [f"{NAMES.get(k, (k,))[0]} {round(x * 100)}" for k, x in weights.items()]
    return "실전 조합", " + ".join(parts) + " (%), 매년 1월 비중 다시 맞춤. 실전은 이 조합으로 판정"


def past_metrics(equity: pd.DataFrame, window: int = 0) -> dict:
    """window: 가상 운용 거래일 수. LOW_MIN_DAYS 이상이면 같은 길이 구간 수익의 하위 LOW_PCT 값(low)을 계산."""
    out = {}
    e = equity.loc[PAST_FROM:]
    spy_y = None
    for k in e.columns:
        s = e[k].dropna()
        if len(s) < 2:
            continue
        m = metrics.summary(s)
        out[k] = {"cagr": m["cagr"], "mdd": m["mdd"], "sharpe": m["sharpe"], "yearly": m.get("yearly", {}),
                  "r1": float(s.iloc[-1] / s.iloc[-253] - 1) if len(s) > 252 else None}
        if window >= LOW_MIN_DAYS and len(s) > window * 2:
            out[k]["low"] = float((s / s.shift(window) - 1).dropna().quantile(LOW_PCT))
    spy_y = out.get("SPY", {}).get("yearly", {})
    for k, m in out.items():
        ys = [y for y in m["yearly"] if y in spy_y]
        m["beat"] = sum(m["yearly"][y] > spy_y[y] for y in ys)
        m["years"] = len(ys)
    return out


def judge(past: dict, paper: dict | None, min_days: int = 60) -> list[dict]:
    allp = (paper or {}).get("all") or {}
    days = len((paper or {}).get("dates") or [])
    spy_p, spy_b = allp.get("SPY"), past.get("SPY")
    rows = []
    keys = ["s1", "s2", "s3", "s4", "s5a", "s6", "s7", "s8", "s5b"] + [k for k in ("LIVE",) if k in past or k in allp] + ["SPY"]
    for k in keys:
        b, p = past.get(k), allp.get(k)
        if b is None and p is None and k != "SPY":
            continue
        nm = NAMES.get(k) or (p or {}).get("names") or (b or {}).get("names") or ("실전 조합", "")
        r = {"k": k, "name": nm[0], "desc": nm[1],
             "pret": p.get("ret") if p else None, "pmdd": p.get("mdd") if p else None,
             "cagr": b["cagr"] if b else None, "mdd": b["mdd"] if b else None, "sharpe": b["sharpe"] if b else None,
             "beat": b.get("beat") if b else None, "years": b.get("years") if b else None, "days": days,
             "r1": b.get("r1") if b else None}
        if k == "SPY":
            r["verdict"], r["why"] = "기준", ""
            rows.append(r)
            continue
        if k == "s5b":   # 백테스트가 없어 실전 판정 대상 아님
            r["verdict"], r["why"] = "가상 전용", f"가상 운용 {days}일째, 과거 시험 불가 (Claude 가 미래를 알고 있음)"
            rows.append(r)
            continue
        fail, notes = [], []
        if spy_p and r["pret"] is not None and r["pret"] < spy_p["ret"] - 0.02:
            fail.append("가상 수익이 SPY보다 2%p 넘게 낮음")
        low = b.get("low") if b else None
        if low is not None and days >= LOW_MIN_DAYS and r["pret"] is not None and r["pret"] < low:
            fail.append(f"가상 수익 {r['pret']:.1%} 가 백테스트 {days}일 구간 하위 5% ({low:.1%}) 아래")
        if r["mdd"] is not None and r["mdd"] <= -0.40:
            fail.append(f"백테스트 최대낙폭 {r['mdd']:.0%}")
        if b and r["years"]:
            defensive = spy_b is not None and r["sharpe"] >= spy_b["sharpe"]
            if r["beat"] / r["years"] < 0.5:
                if defensive:
                    notes.append("방어형")
                else:
                    fail.append(f"SPY 이긴 해 {r['beat']}/{r['years']}, 샤프 {r['sharpe']:.2f} < SPY {spy_b['sharpe']:.2f}")
        if fail:
            r["verdict"] = "보류"
        elif days < min_days:
            r["verdict"] = "검증 중"
            notes.insert(0, f"가상 운용 {days}/{min_days}일")
        else:
            r["verdict"] = "실전 후보"
        r["why"] = ", ".join(fail or notes)
        rows.append(r)
    return rows


def live_picks(rows: list[dict], n: int, weights: dict | None = None) -> list[str]:
    """weights 가 있으면 실전 조합(LIVE) 이 실전 후보일 때만 그 전략들. 없으면 실전 후보 중 가상 수익 높은 순으로 n 개."""
    if weights:
        ok = any(r["k"] == "LIVE" and r["verdict"] == "실전 후보" for r in rows)
        return list(weights) if ok else []
    c = [r for r in rows if r["verdict"] == "실전 후보"]
    c.sort(key=lambda r: (r["pret"] if r["pret"] is not None else -9), reverse=True)
    return [r["k"] for r in c[:n]]
