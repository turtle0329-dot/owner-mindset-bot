from __future__ import annotations

from ..account import Account, Order


class Strategy:
    key = "base"
    label = "기본"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def on_day(self, i: int, mkt, acct: Account, prices: dict) -> list[Order]:
        return []


def rebalance_to(targets: dict, acct: Account, prices: dict, equity: float, reason: str,
                 min_frac: float = 0.01, sell_reason: str = "목표에서 제외") -> list[Order]:
    """목표 금액으로 맞추는 주문. 목표 없는 보유 종목은 전량 매도. 작은 차이는 무시."""
    orders = []
    for t in list(acct.shares):
        if t not in targets:
            orders.append(Order("sell_all", t, reason=sell_reason))
    for t, v in targets.items():
        cur = acct.shares.get(t, 0.0) * prices.get(t, 0.0)
        if abs(v - cur) >= max(min_frac * equity, 5.0):
            orders.append(Order("target_value", t, v, reason))
    return orders
