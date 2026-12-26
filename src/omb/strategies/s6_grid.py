"""전략 6: 그리드. 지수 ETF(SPY, QQQ)를 가격 계단으로 나눠, 한 칸 내려가면 1칸어치 사고 산 가격보다 한 칸 오르면 판다.

- 자산마다 자본을 levels 칸으로 나눔 (1칸 = 자산 몫 / levels)
- 기준가: 마지막으로 사거나 판 가격. 보유가 없을 때 가격이 한 칸 넘게 오르면 기준가를 따라 올림 (위로 놓치지 않게)
- 칸을 다 쓰면 더 사지 않음 (계속 내려가면 손실, 그리드의 한계)
장 마감 후 판단, 다음 날 시가 체결 (다른 전략과 같음).
"""
from __future__ import annotations

from ..account import Order
from .base import Strategy


class GridTrader(Strategy):
    key = "s6"
    label = "그리드"
    section = "s6_grid"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.c = cfg[self.section]
        self.ref: dict[str, float] = {}      # 기준가
        self.lots: dict[str, list[float]] = {}  # 산 칸들의 매수 기준 가격 (낮은 것이 뒤)

    def on_day(self, i, mkt, acct, prices):
        c = self.c
        assets = [a for a in c["assets"] if a in mkt.col]
        if not assets:
            return []
        eq0 = self.cfg["capital_krw"] / self.cfg["usd_krw"]
        step, n = c["step"], c["levels"]
        orders = []
        for t in assets:
            p = prices.get(t)
            if not p:
                continue
            unit = eq0 / len(assets) / n * (acct.value(prices) / eq0 if c.get("compound", True) else 1.0)
            lots = self.lots.setdefault(t, [])
            if t not in self.ref:
                self.ref[t] = p
                # 시작할 때 절반만큼 미리 사 둠 (범위 가운데서 출발)
                k = n // 2
                orders.append(Order("buy_value", t, unit * k, reason=f"그리드 시작: {n}칸 중 {k}칸 매수 (한 칸 {step:.0%})"))
                lots.extend([p] * k)
                continue
            have = acct.shares.get(t, 0.0)
            # 팔기: 가장 낮게 산 칸이 한 칸 올랐으면 1칸 매도
            if lots and have > 0 and p >= lots[-1] * (1 + step):
                q = have / len(lots)
                orders.append(Order("sell_shares", t, q, reason=f"그리드 매도: {lots[-1]:.2f} 에 산 칸이 +{p / lots[-1] - 1:.1%}"))
                lots.pop()
                self.ref[t] = p
                continue
            # 사기: 기준가보다 한 칸 내려갔고 남은 칸이 있으면 1칸 매수
            if p <= self.ref[t] * (1 - step) and len(lots) < n:
                orders.append(Order("buy_value", t, unit, reason=f"그리드 매수: 기준가 대비 {p / self.ref[t] - 1:.1%} ({len(lots) + 1}/{n}칸)"))
                lots.append(p)
                self.ref[t] = p
                continue
            # 보유 없이 위로 달아나면 기준가를 따라 올림
            if not lots and p >= self.ref[t] * (1 + step):
                self.ref[t] = p
        return orders
