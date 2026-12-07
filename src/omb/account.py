"""가상 계좌: 소수점 주식, 수수료/슬리피지, 평균 매수가, 매매일지(이유 포함)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Order:
    kind: str          # buy_value | sell_shares | sell_all | target_value
    ticker: str
    amount: float = 0.0
    reason: str = ""


@dataclass
class Account:
    cash: float
    commission: float = 0.001
    slippage: float = 0.0005
    shares: dict = field(default_factory=dict)
    avg_cost: dict = field(default_factory=dict)
    trades: list = field(default_factory=list)
    realized: float = 0.0

    def value(self, prices: dict) -> float:
        return self.cash + sum(s * prices.get(t, 0.0) for t, s in self.shares.items())

    def pos_value(self, t: str, price: float) -> float:
        return self.shares.get(t, 0.0) * price

    def _buy(self, date, t, value, price, reason):
        if value <= 1.0 or price <= 0:
            return
        value = min(value, self.cash / (1 + self.commission))
        if value <= 1.0:
            return
        px = price * (1 + self.slippage)
        q = value / px
        fee = value * self.commission
        old = self.shares.get(t, 0.0)
        self.avg_cost[t] = (self.avg_cost.get(t, 0.0) * old + value + fee) / (old + q)   # 매수 수수료 포함
        self.shares[t] = old + q
        self.cash -= value + fee
        self.trades.append({"date": date, "ticker": t, "side": "BUY", "shares": q, "price": px,
                            "value": value, "pnl": 0.0, "reason": reason})

    def _sell(self, date, t, q, price, reason):
        have = self.shares.get(t, 0.0)
        q = min(q, have)
        if q <= 1e-9 or price <= 0:
            return
        px = price * (1 - self.slippage)
        value = q * px
        fee = value * self.commission
        pnl = (px - self.avg_cost.get(t, px)) * q - fee
        self.realized += pnl
        self.cash += value - fee
        left = have - q
        if left <= 1e-9:
            self.shares.pop(t, None)
            self.avg_cost.pop(t, None)
        else:
            self.shares[t] = left
        self.trades.append({"date": date, "ticker": t, "side": "SELL", "shares": q, "price": px,
                            "value": value, "pnl": pnl, "reason": reason})

    def execute(self, date, orders: list[Order], price_of) -> None:
        """매도 먼저, 그다음 매수 (현금 부족하면 매수 금액을 비율로 줄임)."""
        sells, buys = [], []
        for o in orders:
            p = price_of(o.ticker)
            if p is None or p != p or p <= 0:
                continue
            if o.kind == "sell_all":
                sells.append((o.ticker, self.shares.get(o.ticker, 0.0), p, o.reason))
            elif o.kind == "sell_shares":
                sells.append((o.ticker, o.amount, p, o.reason))
            elif o.kind == "buy_value":
                buys.append((o.ticker, o.amount, p, o.reason))
            elif o.kind == "target_value":
                cur = self.shares.get(o.ticker, 0.0) * p
                diff = o.amount - cur
                if diff < 0:
                    sells.append((o.ticker, -diff / p, p, o.reason))
                elif diff > 0:
                    buys.append((o.ticker, diff, p, o.reason))
        for t, q, p, r in sells:
            self._sell(date, t, q, p, r)
        need = sum(b[1] for b in buys) * (1 + self.commission)
        scale = min(1.0, self.cash / need) if need > 0 else 1.0
        for t, v, p, r in buys:
            self._buy(date, t, v * scale, p, r)
