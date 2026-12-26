"""전략 2: 모멘텀 대장주. S&P500 시총 상위 50 중 12-1개월 수익률 상위 5개, 매달 교체."""
from __future__ import annotations

from ..account import Order
from .base import Strategy, rebalance_to, trend_exit


class MomentumLeaders(Strategy):
    key = "s2"
    label = "모멘텀"
    section = "s2_momentum"

    def on_day(self, i, mkt, acct, prices):
        c = self.cfg[self.section]
        if c.get("stop_loss") and i not in mkt.month_start:   # 종목별 손절 (매일 확인)
            out = []
            for t in list(acct.shares):
                px, avg = prices.get(t), acct.avg_cost.get(t)
                if px and avg and px <= avg * (1 - c["stop_loss"]):
                    out.append(Order("sell_all", t, reason=f"손절: 평균가 대비 {px / avg - 1:.1%}"))
            return out
        if i not in mkt.month_start:
            return []
        ex = trend_exit(c, i, mkt, acct, prices)
        if ex is not None:
            return ex
        tb = mkt.month_table(i)
        big = tb.nlargest(c["top_by_size"], "size")
        ranked = big[big["mom"] > 0].sort_values("mom", ascending=False)
        # 리스크 거르기 (설정 있을 때만): 변동성 너무 큰 종목, 최근 한 달 급락한 종목 제외
        if c.get("max_vol_pct") and "vol" in ranked:
            lim = big["vol"].quantile(c["max_vol_pct"])
            ranked = ranked[ranked["vol"].fillna(0) <= lim]
        if c.get("min_ret_1m") is not None:
            r1 = mkt.closef.iloc[i][ranked.index] / mkt.closef.iloc[max(0, i - 21)][ranked.index] - 1
            ranked = ranked[r1.reindex(ranked.index).fillna(0) >= c["min_ret_1m"]]
        cap = c.get("sector_cap")
        if cap and "sector" in ranked and ranked["sector"].nunique() <= 1 and len(ranked) > c["picks"]:
            cap = None   # 업종 정보가 없으면(전부 같은 값) 제한하지 않음: 1종목만 남는 사고 방지
        if cap:  # 같은 업종 최대 cap 개 (반도체 5종목 몰림 같은 위험 줄이기)
            keep_i, cnt = [], {}
            for t in ranked.index:
                sec = ranked.at[t, "sector"] if "sector" in ranked else None
                if cnt.get(sec, 0) < cap:
                    keep_i.append(t)
                    cnt[sec] = cnt.get(sec, 0) + 1
            ranked = ranked.loc[keep_i]
        pick = ranked.head(c["picks"])
        keep = c.get("keep_rank")
        if keep:  # 보유 종목이 상위 keep 위 안이면 유지 (잦은 교체 줄이기)
            zone = list(ranked.index[:keep])
            hold = [t for t in acct.shares if t in zone]
            new = [t for t in ranked.index if t not in hold][: max(0, c["picks"] - len(hold))]
            pick = ranked.loc[hold + new]
        eq = acct.value(prices)
        if pick.empty:
            return rebalance_to({}, acct, prices, eq, "", sell_reason="모멘텀 전부 음수 -> 현금")
        expo = mkt.exposure(i) if c.get("regime") else 1.0   # 시장 국면별 주식 비중 (5-A 와 같은 규칙)
        w = eq * expo / c["picks"]
        targets = {t: w for t in pick.index}
        why = {t: f"대장주 모멘텀 상위 (12-1개월 {pick.loc[t, 'mom']:+.0%})" for t in pick.index}
        orders = rebalance_to(targets, acct, prices, eq, "", sell_reason="모멘텀 순위 탈락")
        for o in orders:
            if o.ticker in why and o.kind != "sell_all":
                o.reason = why[o.ticker]
        return orders


class AggressiveMomentum(MomentumLeaders):
    """전략 7: 공격형. 대형주 100개 중 최근 1년 가장 많이 오른 3개 (같은 업종 1개), 매달 교체."""
    key = "s7"
    label = "공격형"
    section = "s7_aggressive"
