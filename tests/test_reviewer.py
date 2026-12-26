import json
from types import SimpleNamespace

from omb import reviewer_claude as rc


class _R:
    def __init__(self, j=None, text="", code=200):
        self._j, self.text, self.status_code = j, text, code

    def json(self):
        return self._j


def _setup(monkeypatch, tmp_path, reply):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(rc, "REVIEWS", tmp_path / "rev.json")
    monkeypatch.setattr(rc, "SPEND", tmp_path / "spend.json")
    cikmap = tmp_path / "cik.json"
    cikmap.write_text(json.dumps({"AAA": 123}))
    monkeypatch.setattr(rc.data_sec, "CIKMAP", cikmap)
    subs = {"name": "AAA Corp", "filings": {"recent": {
        "form": ["10-Q", "10-K", "10-K"], "accessionNumber": ["0-1", "0-2", "0-3"],
        "filingDate": ["2026-11-01", "2026-02-10", "2025-02-10"], "primaryDocument": ["q.htm", "k26.htm", "k25.htm"]}}}
    calls = {"sec": [], "claude": 0}

    def sec_get(url):
        calls["sec"].append(url)
        if "submissions" in url:
            return _R(subs)
        return _R(text="<html>Item 1. Business We sell widgets. Item 1A. Risk Factors competition. Item 2. Properties</html>")
    monkeypatch.setattr(rc.data_sec, "sec_get", sec_get)
    r = rc.ClaudeReviewer({"claude": {"monthly_usd": 20}})

    def create(**kw):
        calls["claude"] += 1
        assert kw["model"] == "claude-opus-5-6" and kw["output_config"]["format"]["type"] == "json_schema"
        return SimpleNamespace(stop_reason="end_turn", model=kw["model"],
                               usage=SimpleNamespace(input_tokens=10000, output_tokens=200),
                               content=[SimpleNamespace(type="text", text=json.dumps(reply))])
    r.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    return r, calls


def test_reviewer_scores_and_caches(monkeypatch, tmp_path):
    r, calls = _setup(monkeypatch, tmp_path, {"moat": 8, "management": 6, "growth": 7, "risk": 3, "summary": "좋음"})
    assert r.ready
    assert r.score("AAA", "2026-12-01") == (8 + 6 + 7 + 7) / 40
    assert any("k26.htm" in u for u in calls["sec"])          # 그 날짜 이전 가장 최근 10-K
    assert r.score("AAA", "2026-12-15") == 0.7                # 같은 보고서는 다시 안 부름
    assert calls["claude"] == 1
    assert abs(r.spent() - (10000 * 4 + 200 * 20) / 1e6) < 1e-9


def test_reviewer_budget_cap(monkeypatch, tmp_path):
    r, calls = _setup(monkeypatch, tmp_path, {"moat": 5, "management": 5, "growth": 5, "risk": 5, "summary": "-"})
    r.cap = 0.0
    assert r.score("AAA", "2026-12-01") is None and calls["claude"] == 0
    assert r.score("ZZZ", "2026-12-01") is None              # CIK 없는 종목
