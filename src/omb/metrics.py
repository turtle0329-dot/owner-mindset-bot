from __future__ import annotations

import numpy as np
import pandas as pd


def summary(equity: pd.Series, trades: pd.DataFrame | None = None) -> dict:
    e = equity.dropna()
    if len(e) < 2:
        return {}
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    r = e.pct_change().dropna()
    dd = e / e.cummax() - 1
    out = {
        "start": str(e.index[0].date()), "end": str(e.index[-1].date()),
        "final": float(e.iloc[-1]), "total_return": float(e.iloc[-1] / e.iloc[0] - 1),
        "cagr": float((e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1) if yrs > 0 else 0.0,
        "mdd": float(dd.min()), "vol": float(r.std() * np.sqrt(252)),
        "sharpe": float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0,
    }
    out["calmar"] = out["cagr"] / abs(out["mdd"]) if out["mdd"] < 0 else 0.0
    yearly = e.resample("YE").last()
    yearly = pd.concat([e.iloc[:1], yearly]).pct_change().dropna()
    out["yearly"] = {str(k.year): float(v) for k, v in yearly.items()}
    if trades is not None and len(trades):
        sells = trades[trades["side"] == "SELL"]
        out["trades"] = int(len(trades))
        out["win_rate"] = float((sells["pnl"] > 0).mean()) if len(sells) else 0.0
    return out
