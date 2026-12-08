"""전략 4: 버핏 방식. 꾸준한 고ROE + 싼 가격(PER, FCF 수익률) + 버크셔 보유 가산점 + PER x PBR <= 22.5 가산점.

경영자 마인드: 한번 사면 순위가 20위 밖으로 밀리거나 펀더멘털이 깨질 때만 판다.
재무 자료(XBRL)가 없는 2005~2009년 초는 SPY로 대기 (결과표에 표시).
"""
from __future__ import annotations

import pandas as pd

from ..account import Order
from ..fundamental import broken, pct_rank, quality_pass
from .base import Strategy, trend_exit


def buffett_rank(tb: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    if "roe" not in tb or tb["roe"].notna().sum() < 30:
        return pd.DataFrame()
    ok = quality_pass(tb, tb["sector"], cfg)
    q = tb[ok].copy()
    if q.empty:
        return q
    q["score"] = (0.30 * pct_rank(q["ey"]) + 0.25 * pct_rank(q["fcf_yield"].fillna(q["ey"]))
                  + 0.25 * pct_rank(q["roe_avg5"]) + 0.10 * q["berkshire"].astype(float)
                  + 0.10 * (q["per_pbr"] <= cfg["graham_per_pbr"]).astype(float))
    return q.sort_values("score", ascending=False)


class BuffettQuality(Strategy):
    key = "s4"
    label = "버핏"

    def on_day(self, i, mkt, acct, prices):
        if i not in mkt.month_start:
            return []
        c = self.cfg["s4_buffett"]
        ex = trend_exit(c, i, mkt, acct, prices)
        if ex is not None:
            return ex
        tb = mkt.month_table(i)
        rank = buffett_rank(tb, c)
        eq = acct.value(prices)
        if rank.empty:
            if "SPY" in acct.shares:
                return []
            return [Order("sell_all", t, reason="SPY 대기로 전환") for t in acct.shares] + \
                   [Order("buy_value", "SPY", eq * 0.99, reason="재무 자료 부족 기간: SPY 대기")]
        orders = []
        if "SPY" in acct.shares:
            orders.append(Order("sell_all", "SPY", reason="재무 자료 확보: 종목 선정 시작"))
        pos = {t: k for k, t in enumerate(rank.index)}
        brk = broken(tb.reindex(list(acct.shares))) if "roe" in tb else pd.Series(dtype=bool)
        keep = []
        for t in acct.shares:
            if t == "SPY":
                continue
            if t not in tb.index:
                orders.append(Order("sell_all", t, reason="S&P500 편출"))
            elif bool(brk.get(t, False)):
                orders.append(Order("sell_all", t, reason="펀더멘털 붕괴 (적자/ROE 8% 미만/FCF 연속 적자)"))
            elif pos.get(t, 999) >= c["keep_rank"]:
                orders.append(Order("sell_all", t, reason=f"버핏 순위 {c['keep_rank']}위 밖"))
            else:
                keep.append(t)
                if acct.shares[t] * prices.get(t, 0) > eq * 2.0 / c["picks"]:
                    orders.append(Order("target_value", t, eq / c["picks"], reason="비중 2배 초과: 일부 이익실현"))
        slots = c["picks"] - len(keep)
        cap = c.get("sector_cap")
        sec_n: dict = {}
        for t in keep:
            sec_n[tb.at[t, "sector"] if t in tb.index else None] = sec_n.get(tb.at[t, "sector"] if t in tb.index else None, 0) + 1
        for t in rank.index:
            if slots <= 0:
                break
            if t in keep:
                continue
            if cap and sec_n.get(rank.at[t, "sector"], 0) >= cap:   # 같은 업종 최대 cap 개
                continue
            sec_n[rank.at[t, "sector"]] = sec_n.get(rank.at[t, "sector"], 0) + 1
            r = rank.loc[t]
            why = f"버핏 점수 {r['score']:.2f} (ROE5년 {r['roe_avg5']:.0%}, PER {r['per']:.1f}, PBR {r['pbr']:.1f}" \
                  + (", 버크셔 보유" if r["berkshire"] else "") + ")"
            orders.append(Order("buy_value", t, eq / c["picks"], reason=why))
            slots -= 1
        return orders
