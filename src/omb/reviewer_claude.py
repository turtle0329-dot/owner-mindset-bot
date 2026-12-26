"""5-B: Claude 가 종목의 최신 사업보고서(10-K)를 읽고 0~1 점수를 매김. 가상 운용 전용.

- 그 날짜 이전에 공시된 가장 최근 10-K (SEC EDGAR) 에서 사업(Item 1), 위험(Item 1A), 경영진 분석(Item 7) 부분을 읽음
- 같은 보고서는 한 번만 평가하고 data/claude_reviews.json 에 저장 (다시 돈 안 씀)
- 월 예산(config claude.monthly_usd, 기본 $20)을 넘으면 그 달은 더 부르지 않고 None (숫자 규칙만으로 선정)
- 필요: pip install anthropic, 서버 .env 에 ANTHROPIC_API_KEY (없으면 5-B 는 5-A 와 똑같이 동작)
"""
from __future__ import annotations

import html
import json
import os
import re
from datetime import date

import pandas as pd

from . import data_sec
from .config import DATA

REVIEWS = DATA / "claude_reviews.json"
SPEND = DATA / "claude_spend.json"
MODEL = "claude-opus-5-6"
PRICE_IN, PRICE_OUT = 4.0 / 1e6, 20.0 / 1e6     # $/토큰 (Claude Opus 5.6)
SECTION_CHARS = 30000                            # 부분마다 최대 글자 수 (비용 상한용, 프롬프트에 발췌라고 명시)

SCHEMA = {
    "type": "object",
    "properties": {
        "moat": {"type": "integer", "description": "경쟁 우위(독점력, 브랜드, 전환 비용) 0~10"},
        "management": {"type": "integer", "description": "경영진의 자본 배분과 솔직함 0~10"},
        "growth": {"type": "integer", "description": "앞으로 3~5년 이익 성장 가능성 0~10"},
        "risk": {"type": "integer", "description": "사업을 크게 흔들 위험 0~10 (높을수록 위험)"},
        "summary": {"type": "string", "description": "판단 근거 한국어 두 문장"},
    },
    "required": ["moat", "management", "growth", "risk", "summary"],
    "additionalProperties": False,
}

PROMPT = """당신은 워런 버핏 방식으로 기업을 보는 애널리스트입니다. 아래는 {name}({ticker})의 {filed} 공시 사업보고서(10-K) 발췌입니다.
이 문서에 적힌 내용만 근거로, 장기 보유할 만한 사업인지 점수를 매기세요. 문서에 없는 최신 사건이나 주가는 고려하지 마세요.
발췌는 각 부분의 앞부분만 담고 있을 수 있습니다.

<document>
{text}
</document>"""


def _load(p):
    return json.loads(p.read_text()) if p.exists() else {}


def _clean(raw: str) -> str:
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t))


def _sections(text: str) -> str:
    """Item 1, 1A, 7 부분 발췌. 목차의 같은 제목을 피하려고 마지막으로 나온 제목 위치를 씀."""
    out = []
    for name, start, end in (("사업 (Item 1)", r"item\s*1\.?\s*business", r"item\s*1a\.?\s*risk"),
                             ("위험 요소 (Item 1A)", r"item\s*1a\.?\s*risk\s*factors", r"item\s*1b|item\s*2\.?\s*properties"),
                             ("경영진 분석 (Item 7)", r"item\s*7\.?\s*management", r"item\s*7a|item\s*8\.?\s*financial")):
        hits = [m.start() for m in re.finditer(start, text, re.I)]
        if not hits:
            continue

        def run_len(h):   # 그 제목부터 다음 'Item n' 제목까지 길이: 본문은 길고 목차/상호 참조는 짧음
            nxt = re.search(r"item\s*\d{1,2}[a-c]?\.?\s", text[h + 50:], re.I)
            return nxt.start() if nxt else len(text) - h
        s = max(hits, key=run_len)
        e = re.search(end, text[s + 200:], re.I)
        body = text[s: s + 200 + e.start()] if e else text[s: s + SECTION_CHARS]
        out.append(f"## {name}\n{body[:SECTION_CHARS]}")
    return "\n\n".join(out) if out else text[: SECTION_CHARS * 2]


class ClaudeReviewer:
    def __init__(self, cfg: dict):
        cc = cfg.get("claude", {})
        self.cap = float(cc.get("monthly_usd", 20.0))
        self.cik: dict[str, int] = {}
        self.client = None
        self.ready = False
        if not os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return
        try:
            import anthropic
            self.client = anthropic.Anthropic()
            self.anthropic = anthropic
            self.ready = True
        except ImportError:
            return
        m = data_sec.CIKMAP
        self.cik = json.loads(m.read_text()) if m.exists() else {}
        self._subs: dict[int, dict] = {}   # 이번 실행 동안 공시 목록 재사용 (SEC 요청 줄이기)

    # ---------- 예산 ----------
    def spent(self) -> float:
        return float(_load(SPEND).get(date.today().strftime("%Y-%m"), 0.0))

    def _add_spend(self, usd: float) -> None:
        d = _load(SPEND)
        k = date.today().strftime("%Y-%m")
        d[k] = round(float(d.get(k, 0.0)) + usd, 4)
        SPEND.write_text(json.dumps(d))

    # ---------- 10-K 찾기 ----------
    def _latest_10k(self, cik: int, asof: pd.Timestamp) -> dict | None:
        if cik not in self._subs:
            r = data_sec.sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
            self._subs[cik] = r.json() if r.status_code == 200 else {}
        j = self._subs[cik]
        rec = j.get("filings", {}).get("recent", {})
        best = None
        for form, acc, filed, doc in zip(rec.get("form", []), rec.get("accessionNumber", []),
                                         rec.get("filingDate", []), rec.get("primaryDocument", [])):
            if form == "10-K" and pd.Timestamp(filed) <= asof and (best is None or filed > best["filed"]):
                best = {"acc": acc, "filed": filed, "doc": doc, "name": j.get("name", "")}
        return best

    # ---------- 점수 ----------
    def score(self, ticker: str, asof) -> float | None:
        if not self.ready:
            return None
        cik = self.cik.get(ticker)
        if not cik:
            return None
        asof = pd.Timestamp(asof)
        f = self._latest_10k(int(cik), asof)
        if not f:
            return None
        key = f"{cik}:{f['acc']}"
        cache = _load(REVIEWS)
        if key in cache:
            return cache[key]["score"]
        if self.spent() >= self.cap:
            return None   # 이번 달 예산 소진: 숫자 규칙만으로
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['acc'].replace('-', '')}/{f['doc']}"
        doc = data_sec.sec_get(url)
        if doc.status_code != 200:
            return None
        text = _sections(_clean(doc.text))
        try:
            resp = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=4000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{"role": "user", "content": PROMPT.format(name=f["name"], ticker=ticker, filed=f["filed"], text=text)}],
            )
        except self.anthropic.APIStatusError as e:
            print(f"  Claude 오류 {ticker}: {e.status_code} {getattr(e, 'message', '')}")
            return None
        except self.anthropic.APIConnectionError:
            print(f"  Claude 연결 오류 {ticker}")
            return None
        u = resp.usage
        cost = (u.input_tokens + (getattr(u, "cache_creation_input_tokens", 0) or 0) * 1.25
                + (getattr(u, "cache_read_input_tokens", 0) or 0) * 0.1) * PRICE_IN + u.output_tokens * PRICE_OUT
        self._add_spend(cost)
        if resp.stop_reason != "end_turn":   # refusal, max_tokens, schema_enforcement_failed: 쓰지 않음
            print(f"  Claude 평가 못 씀 {ticker}: {resp.stop_reason}")
            return None
        try:
            out = json.loads(next(b.text for b in reversed(resp.content) if b.type == "text"))
        except (StopIteration, ValueError):
            return None
        clip = lambda x: max(0, min(10, int(x)))
        sc = (clip(out["moat"]) + clip(out["management"]) + clip(out["growth"]) + (10 - clip(out["risk"]))) / 40
        cache[key] = {"ticker": ticker, "filed": f["filed"], "score": round(sc, 3), "moat": out["moat"],
                      "management": out["management"], "growth": out["growth"], "risk": out["risk"],
                      "summary": out["summary"], "usd": round(cost, 4), "model": resp.model}
        REVIEWS.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
        return sc
