import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from omb.account import Account, Order  # noqa: E402
from omb.fundamental import per_company_rows, quality_pass  # noqa: E402
from omb.optimize import max_sharpe  # noqa: E402


def test_account_fees_and_avg_cost():
    a = Account(cash=1000, commission=0.001, slippage=0.0)
    a.execute("d1", [Order("buy_value", "X", 500)], lambda t: 10.0)
    assert abs(a.shares["X"] - 50) < 1e-9
    a.execute("d2", [Order("buy_value", "X", 200)], lambda t: 20.0)
    assert abs(a.avg_cost["X"] - 700 * 1.001 / 60) < 1e-9   # 평균단가에 매수 수수료 포함
    a.execute("d3", [Order("sell_shares", "X", 20)], lambda t: 20.0)
    assert abs(a.shares["X"] - 40) < 1e-9
    assert a.trades[-1]["pnl"] > 0
    assert a.cash < 1000


def test_buys_scaled_to_cash():
    a = Account(cash=100, commission=0.0, slippage=0.0)
    a.execute("d", [Order("buy_value", "A", 100), Order("buy_value", "B", 100)], lambda t: 1.0)
    assert abs(a.shares["A"] - 50) < 1e-6 and a.cash >= -1e-9


def test_max_sharpe_bounds():
    rng = np.random.default_rng(0)
    r = pd.DataFrame(rng.normal(0.0005, 0.01, (500, 4)), columns=list("ABCD"))
    w = max_sharpe(r)
    assert abs(w.sum() - 1) < 1e-6
    assert (w >= 0.5 / 4 - 1e-6).all() and (w <= 2 / 4 + 1e-6).all()


def test_quality_pass_roe_rule():
    a = pd.DataFrame({
        "end": pd.date_range("2015-12-31", periods=6, freq="YE"), "filed": pd.date_range("2016-02-15", periods=6, freq="12MS"),
        "net_income": [15, 16, 17, 18, 19, 20.0], "equity": [100.0] * 6, "revenue": [200.0] * 6,
        "op_income": [30.0] * 6, "gross_profit": [100.0] * 6, "ocf": [25.0] * 6, "capex": [5.0] * 6,
        "assets": [300.0] * 6, "liabilities": [150.0] * 6, "goodwill": [0.0] * 6, "lt_debt": [50.0] * 6,
    })
    rows = per_company_rows(a).iloc[[-1]]
    rows.index = ["X"]
    assert bool(quality_pass(rows, pd.Series({"X": "XLK"}), {"roe_years_pass": 4, "max_debt_to_equity": 2.0})["X"])


def test_verify_low_rule():
    import numpy as np
    import pandas as pd
    from omb import verify
    idx = pd.bdate_range("2010-01-01", periods=1500)
    eq = pd.DataFrame({"s2": 100 * np.exp(np.linspace(0, 1, 1500)), "SPY": 100 * np.exp(np.linspace(0, 0.8, 1500))}, index=idx)
    p = verify.past_metrics(eq, 59)
    assert p["s2"]["low"] > 0 and p["s2"]["r1"] is not None
    pa = {"dates": list(range(60)), "all": {"SPY": {"ret": -0.05, "mdd": -0.05}, "s2": {"ret": -0.04, "mdd": -0.04}}}
    r = {x["k"]: x for x in verify.judge(p, pa)}
    assert r["s2"]["verdict"] == "보류" and "하위 5%" in r["s2"]["why"]
    p0 = verify.past_metrics(eq, 10)
    assert "low" not in p0["s2"]


def test_live_check_tax_and_stop():
    import pandas as pd
    from omb import live_check
    idx = pd.bdate_range("2010-01-01", "2013-12-31")
    s = pd.Series(range(len(idx)), index=idx, dtype=float) * 0.01 + 100
    # 작은 금액은 연 250만 원 공제 안이라 세금 없음 -> 세후 = 세전
    assert abs(live_check._after_tax(s, 3_000_000, True) - ((s.iloc[-1] / s.iloc[0]) ** (1 / ((idx[-1] - idx[0]).days / 365.25)) - 1)) < 1e-9
    crash = s.copy()
    crash.iloc[300:] = crash.iloc[300:] * 0.7
    r = live_check._stop_windows(crash, s, 0.20)
    assert r["stop_rate"] > 0 and r["worst"] >= -0.31
