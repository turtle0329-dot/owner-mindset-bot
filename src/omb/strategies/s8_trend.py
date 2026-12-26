"""전략 8: 추세 자산배분. ETF 여러 개를 같은 비중으로 나눠, 매달 초 200일 평균선 위에 있는 ETF 만 들고 아래면 단기채(SHY)로.

널리 알려진 추세추종 자산배분 방식. 하락장에서 주식이 평균선 아래로 내려가면 자연히 채권/현금으로 비켜남.
장 마감 후 판단, 다음 날 시가 체결 (다른 전략과 같음).
"""
from __future__ import annotations

from .base import Strategy, rebalance_to


class TrendAllocation(Strategy):
    key = "s8"
    label = "추세 자산배분"

    def on_day(self, i, mkt, acct, prices):
        if i not in mkt.month_start:
            return []
        c = self.cfg["s8_trend"]
        assets = [a for a in c["assets"] if a in mkt.col]
        safe = c.get("safe", "SHY")
        days = c.get("sma_days", 200)
        if not assets:
            return []
        eq = acct.value(prices) * 0.995
        w = eq / len(assets)
        targets, why = {}, []
        for a in assets:
            s = mkt.closef[a].iloc[max(0, i - days + 1):i + 1]
            px = mkt.closef[a].iat[i]
            if len(s.dropna()) >= days * 0.8 and px > s.mean():
                targets[a] = targets.get(a, 0) + w
                why.append(f"{a} 위")
            else:
                targets[safe] = targets.get(safe, 0) + w
                why.append(f"{a} 아래")
        return rebalance_to(targets, acct, prices, acct.value(prices), "월 리밸런싱 (200일선: " + ", ".join(why) + ")",
                            sell_reason="200일선 아래로: 단기채로 이동")
