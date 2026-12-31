import json

from omb import broker_kis
from omb.broker_kis import plan_orders


def test_plan_orders_sell_first_and_band():
    w = {"AAPL": 0.5, "MSFT": 0.3}
    hold = {"AAPL": 10, "XOM": 5}
    px = {"AAPL": 100.0, "MSFT": 200.0, "XOM": 50.0}
    o = plan_orders(w, hold, px, cash=750.0)   # 평가 2000
    assert o[0]["side"] == "SELL" and o[0]["ticker"] == "XOM" and o[0]["qty"] == 5
    d = {x["ticker"]: x for x in o}
    assert d["MSFT"]["side"] == "BUY" and d["MSFT"]["qty"] == 3
    assert "AAPL" not in d        # 목표 10주 = 보유 10주


class _R:
    def __init__(self, j, code=200):
        self._j, self.status_code, self.text = j, code, json.dumps(j)

    def json(self):
        return self._j


def test_kis_client_paper_tr_ids(monkeypatch, tmp_path):
    monkeypatch.setattr(broker_kis, "TOKEN_FILE", tmp_path / "t.json")
    monkeypatch.setattr(broker_kis, "EXCG_FILE", tmp_path / "e.json")
    for k, v in {"KIS_APP_KEY": "k" * 10, "KIS_APP_SECRET": "s", "KIS_ACCOUNT": "12345678-01"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(broker_kis.requests, "post", lambda *a, **kw: _R(
        {"access_token": "T", "access_token_token_expired": "2099-01-01 00:00:00"}))
    calls = []

    class S:
        def get(self, url, headers, params, timeout):
            calls.append((headers["tr_id"], params))
            if headers["tr_id"] == "HHDFS00000300":
                return _R({"rt_cd": "0", "output": {"last": "190.5" if params["EXCD"] == "NAS" else ""}})
            return _R({"rt_cd": "0", "output1": [], "output": {"ord_psbl_frcr_amt": "100000"}})

        def post(self, url, headers, data, timeout):
            calls.append((headers["tr_id"], json.loads(data)))
            return _R({"rt_cd": "0", "output": {"ODNO": "1"}})

    monkeypatch.setattr(broker_kis.requests, "Session", lambda: S())
    k = broker_kis.KIS(min_interval=0)
    assert k.url.startswith("https://openapivts")
    assert k.price("AAPL") == (190.5, "NASD")
    assert k.cash() == 100000.0
    k.order("AAPL", "BUY", 3, 191.0, "NASD")
    k.order("AAPL", "SELL", 3, 189.0, "NASD")
    tr = [c[0] for c in calls]
    assert "VTTT1002U" in tr and "VTTT1001U" in tr and "VTTS3007R" in tr
    sell = [c[1] for c in calls if c[0] == "VTTT1001U"][0]
    assert sell["SLL_TYPE"] == "00" and sell["ORD_DVSN"] == "00" and sell["CANO"] == "12345678"


def test_send_orders_scales_buys_to_cash():
    class K:
        def __init__(self):
            self.sent = []

        def order(self, t, side, q, limit, ex):
            self.sent.append((t, side, q))
            return {"ODNO": "1"}

        def cash(self):
            return 1000.0

    k = K()
    orders = [{"ticker": "A", "side": "BUY", "qty": 10, "price": 100.0},
              {"ticker": "B", "side": "SELL", "qty": 2, "price": 50.0}]
    out = broker_kis.send_orders(k, orders, {"A": "NASD", "B": "NYSE"}, True, wait_after_sells=0, fill_wait=0)
    assert k.sent[0][1] == "SELL"                       # 매도 먼저
    assert k.sent[1] == ("A", "BUY", 9)                 # $1000 / $100.5 -> 9주로 축소
    assert out[1]["qty"] == 9


def test_live_breach_rules():
    from omb.live import breach, lag_warning
    lc = {"stop_loss_pct": 0.20, "lag_action": "warn", "max_lag_vs_spy": 0.10, "review_days": 20}
    st = {"equity": 2000.0, "spy": 600.0}
    assert breach(st, 1590.0, 600.0, 5, lc).startswith("손실 한도")        # -20.5%
    assert breach(st, 1700.0, 600.0, 5, lc) is None                         # -15%: 이제 멈추지 않음
    assert breach(st, 1900.0, 660.0, 25, lc) is None                        # SPY 대비 부진은 경고만
    assert lag_warning(st, 1900.0, 660.0, 25, lc).startswith("SPY 대비 부진")
    assert lag_warning(st, 1900.0, 660.0, 5, lc) is None                    # 20일 전에는 비교 안 함
    assert breach(st, 1900.0, 660.0, 25, {**lc, "lag_action": "stop"}).startswith("SPY 대비 부진")


def test_check_fills_marks_unfilled(monkeypatch):
    monkeypatch.setattr(broker_kis.time, "sleep", lambda s: None)

    class K:
        def holdings(self):
            return {"A": {"qty": 15}, "B": {"qty": 2}}   # A 10주 중 5주 체결, B 매도 미체결

    orders = [{"ticker": "A", "side": "BUY", "qty": 10, "have": 10, "result": "접수 1"},
              {"ticker": "B", "side": "SELL", "qty": 2, "have": 2, "result": "접수 2"},
              {"ticker": "C", "side": "BUY", "qty": 1, "have": 0, "result": "건너뜀"}]
    broker_kis.check_fills(K(), orders, 1, log=lambda *a: None)
    assert "일부 체결 5/10" in orders[0]["result"]
    assert "미체결" in orders[1]["result"]
    assert orders[2]["result"] == "건너뜀"


def test_breach_without_spy_and_sent_today(tmp_path):
    from omb.live import breach, lag_warning
    lc = {"stop_loss_pct": 0.20, "lag_action": "warn"}
    st = {"equity": 2000.0, "spy": 600.0}
    assert breach(st, 1500.0, None, 30, lc).startswith("손실 한도")   # SPY 시세 없어도 손실 한도는 확인
    assert lag_warning(st, 1500.0, None, 30, lc) is None
    f = tmp_path / "sent.txt"
    assert not broker_kis.sent_today(f)
    broker_kis.mark_sent(f)
    assert broker_kis.sent_today(f)


def test_kis_get_retries_rate_limit_once(monkeypatch, tmp_path):
    monkeypatch.setattr(broker_kis, "TOKEN_FILE", tmp_path / "t.json")
    monkeypatch.setattr(broker_kis, "EXCG_FILE", tmp_path / "e.json")
    monkeypatch.setattr(broker_kis.time, "sleep", lambda s: None)
    for k, v in {"KIS_APP_KEY": "k" * 10, "KIS_APP_SECRET": "s", "KIS_ACCOUNT": "12345678-01"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(broker_kis.requests, "post", lambda *a, **kw: _R(
        {"access_token": "T", "access_token_token_expired": "2099-01-01 00:00:00"}))
    n = {"get": 0}

    class S:
        def get(self, url, headers, params, timeout):
            n["get"] += 1
            if n["get"] == 1:
                return _R({"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수를 초과하였습니다."}, 500)
            return _R({"rt_cd": "0", "output": {"last": "190.5"}})

    k = broker_kis.KIS()
    assert k.min_interval == 1.0
    k.s = S()
    assert k.price("AAPL")[0] == 190.5 and n["get"] == 2
