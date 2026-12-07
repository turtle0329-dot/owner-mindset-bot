"""전략 3: 기술적 분석. 점수 높으면 매수, 매도 신호(점수 하락)면 바로 전량 매도."""
from __future__ import annotations

from ..account import Order
from .base import Strategy


class TechnicalTrader(Strategy):
    key = "s3"
    label = "3 기술적 분석"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.pool: list[str] = []

    def on_day(self, i, mkt, acct, prices):
        c = self.cfg["s3_technical"]
        if i in mkt.month_start or not self.pool:
            tb = mkt.month_table(i)
            self.pool = list(tb.nlargest(c["top_by_size"], "size").index)
        tech = mkt.tech.iloc[i]
        orders = []
        for t in list(acct.shares):
            s = tech.get(t)
            if s == s and s is not None and s <= c["sell_score"]:
                orders.append(Order("sell_all", t, reason=f"기술적 매도 신호 (점수 {s:.1f})"))
        held_after = len(acct.shares) - len(orders)
        slots = c["max_positions"] - held_after
        if slots > 0:
            eq = acct.value(prices)
            cand = tech.reindex(self.pool).dropna()
            cand = cand[(cand >= c["buy_score"]) & ~cand.index.isin(list(acct.shares))]
            for t, s in cand.sort_values(ascending=False).head(slots).items():
                orders.append(Order("buy_value", t, eq / c["max_positions"],
                                    reason=f"기술적 매수 신호 (점수 {s:.1f})"))
        return orders
