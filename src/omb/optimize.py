"""효율적 투자선: 비중 범위(0.5/N ~ 2/N) 안에서 샤프지수 최대 비중."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize


def max_sharpe(returns: pd.DataFrame, lo_mult: float = 0.5, hi_mult: float = 2.0,
               periods: int = 252) -> pd.Series:
    r = returns.dropna(axis=1, how="any")
    n = r.shape[1]
    if n == 0:
        return pd.Series(dtype=float)
    if n == 1:
        return pd.Series(1.0, index=r.columns)
    mu = r.mean().values * periods
    cov = r.cov().values * periods + np.eye(n) * 1e-8
    lo, hi = min(lo_mult / n, 1.0 / n), min(1.0, max(hi_mult / n, 1.0 / n))

    def neg_sharpe(w):
        v = np.sqrt(w @ cov @ w)
        return -(w @ mu) / v if v > 0 else 0.0

    w0 = np.full(n, 1.0 / n)
    res = minimize(neg_sharpe, w0, method="SLSQP", bounds=[(lo, hi)] * n,
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}],
                   options={"maxiter": 300})
    w = res.x if res.success else w0
    w = np.clip(w, 0, None)
    return pd.Series(w / w.sum(), index=r.columns)


def frontier(returns: pd.DataFrame, points: int = 30, periods: int = 252) -> pd.DataFrame:
    """화면용 효율적 투자선 곡선 (위험, 수익)."""
    r = returns.dropna(axis=1, how="any")
    n = r.shape[1]
    mu = r.mean().values * periods
    cov = r.cov().values * periods
    out = []
    for target in np.linspace(mu.min(), mu.max(), points):
        res = minimize(lambda w: w @ cov @ w, np.full(n, 1 / n), method="SLSQP", bounds=[(0, 1)] * n,
                       constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1},
                                    {"type": "eq", "fun": lambda w, t=target: w @ mu - t}])
        if res.success:
            out.append({"risk": float(np.sqrt(res.x @ cov @ res.x)), "ret": float(target)})
    return pd.DataFrame(out)
