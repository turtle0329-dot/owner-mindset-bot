"""전략 2: 모멘텀 대장주. S&P500 시총 상위 50 중 12-1개월 수익률 상위 5개, 매달 교체."""
from __future__ import annotations

from .base import Strategy, rebalance_to


class MomentumLeaders(Strategy):
    key = "s2"
    label = "2 모멘텀"

    def on_day(self, i, mkt, acct, prices):
        if i not in mkt.month_start:
            return []
        c = self.cfg["s2_momentum"]
        tb = mkt.month_table(i)
        big = tb.nlargest(c["top_by_size"], "size")
        ranked = big[big["mom"] > 0].sort_values("mom", ascending=False)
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
