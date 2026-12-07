"""전략 1: 효율적 투자선 자산배분 (미국 ETF). 비중은 1년마다 과거 3년으로 계산, 매달 리밸런싱."""
from __future__ import annotations

from ..optimize import max_sharpe
from .base import Strategy, rebalance_to


class FrontierAllocation(Strategy):
    key = "s1"
    label = "1 자산배분"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.c = cfg["s1_frontier"]
        self.weights = None
        self.last_opt = None

    def on_day(self, i, mkt, acct, prices):
        if i not in mkt.month_start:
            return []
        date = mkt.idx[i]
        months = None if self.last_opt is None else (date.year - self.last_opt.year) * 12 + date.month - self.last_opt.month
        if self.weights is None or months >= self.c["reoptimize_months"]:
            lb = self.c["lookback_days"]
            assets = [a for a in self.c["assets"] if a in mkt.col]
            win = mkt.close[assets].iloc[max(0, i - lb):i + 1]
            win = win.loc[:, win.notna().sum() >= min(lb * 0.9, self.c.get("min_days", lb * 0.9))]
            rets = win.pct_change(fill_method=None).dropna(how="all")
            self.weights = max_sharpe(rets)
            self.last_opt = date
            self.why = "비중 재계산: " + ", ".join(f"{k} {v:.0%}" for k, v in self.weights.items())
        eq = acct.value(prices)
        targets = {t: eq * w for t, w in self.weights.items()}
        return rebalance_to(targets, acct, prices, eq, f"월 리밸런싱 ({self.why})")
