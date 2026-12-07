"""한국투자증권 Open API (KIS Developers) - 미국 주식 모의투자 전용.

.env (저장소에 넣지 않음):
  KIS_APP_KEY=모의투자 앱키
  KIS_APP_SECRET=모의투자 앱시크리트
  KIS_ACCOUNT=12345678-01        # 모의투자 계좌 (앞 8자리-뒤 2자리)

실전 계좌는 막아 둠 (가상매매 원칙). 규격: github.com/koreainvestment/open-trading-api
"""
from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timedelta

import requests

from .config import DATA

PAPER_URL = "https://openapivts.koreainvestment.com:29443"
TOKEN_FILE = DATA / "kis_token.json"
EXCG_FILE = DATA / "kis_exchange.json"
PRICE_EXCD = {"NASD": "NAS", "NYSE": "NYS", "AMEX": "AMS"}   # 주문/잔고 코드 -> 시세 코드


class KISError(RuntimeError):
    pass


def configured() -> bool:
    return all(os.environ.get(k) for k in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT"))


def kis_symbol(t: str) -> str:
    return t.replace(".", "/").replace("-", "/")   # BRK.B -> BRK/B


class KIS:
    def __init__(self, min_interval: float = 0.6):
        if not configured():
            raise KISError(".env 에 KIS_APP_KEY, KIS_APP_SECRET, KIS_ACCOUNT 가 필요합니다 (모의투자용)")
        self.key = os.environ["KIS_APP_KEY"]
        self.secret = os.environ["KIS_APP_SECRET"]
        acct = os.environ["KIS_ACCOUNT"].replace("-", "")
        if len(acct) != 10:
            raise KISError("KIS_ACCOUNT 는 12345678-01 형식 (10자리)")
        self.cano, self.prdt = acct[:8], acct[8:]
        self.url = PAPER_URL
        self.min_interval = min_interval    # 모의투자 서버 초당 2건 제한
        self._last = 0.0
        self.s = requests.Session()
        self.token = self._token()
        self.excg: dict[str, str] = json.loads(EXCG_FILE.read_text()) if EXCG_FILE.exists() else {}

    # ---------- 공통 ----------
    def _token(self) -> str:
        if TOKEN_FILE.exists():
            d = json.loads(TOKEN_FILE.read_text())
            if d.get("app") == self.key[:6] and datetime.fromisoformat(d["expires"]) > datetime.now() + timedelta(minutes=30):
                return d["token"]
        r = requests.post(f"{self.url}/oauth2/tokenP", timeout=20, headers={"content-type": "application/json"},
                          data=json.dumps({"grant_type": "client_credentials", "appkey": self.key, "appsecret": self.secret}))
        if r.status_code != 200:
            raise KISError(f"토큰 발급 실패 {r.status_code}: {r.text[:200]}")
        j = r.json()
        exp = datetime.strptime(j["access_token_token_expired"], "%Y-%m-%d %H:%M:%S")
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(json.dumps({"app": self.key[:6], "token": j["access_token"], "expires": exp.isoformat()}))
        os.chmod(TOKEN_FILE, 0o600)
        return j["access_token"]

    def _call(self, method: str, path: str, tr_id: str, params: dict) -> dict:
        wait = self._last + self.min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        h = {"content-type": "application/json; charset=utf-8", "authorization": f"Bearer {self.token}",
             "appkey": self.key, "appsecret": self.secret, "tr_id": tr_id, "custtype": "P", "tr_cont": ""}
        if method == "GET":
            r = self.s.get(self.url + path, headers=h, params=params, timeout=20)
        else:
            r = self.s.post(self.url + path, headers=h, data=json.dumps(params), timeout=20)
        try:
            j = r.json()
        except ValueError:
            raise KISError(f"{tr_id} 응답 오류 {r.status_code}: {r.text[:200]}")
        if r.status_code != 200 or j.get("rt_cd") not in ("0", None):
            raise KISError(f"{tr_id} 실패 {r.status_code} {j.get('msg_cd', '')}: {j.get('msg1', r.text[:200])}")
        return j

    # ---------- 시세 ----------
    def price(self, t: str) -> tuple[float, str] | None:
        """현재가와 거래소 코드(NASD/NYSE/AMEX). 거래소는 처음 한 번 찾아 저장."""
        order = [self.excg[t]] if t in self.excg else list(PRICE_EXCD)
        for ex in order:
            try:
                j = self._call("GET", "/uapi/overseas-price/v1/quotations/price", "HHDFS00000300",
                               {"AUTH": "", "EXCD": PRICE_EXCD[ex], "SYMB": kis_symbol(t)})
            except KISError:
                continue
            last = (j.get("output") or {}).get("last", "")
            if last and float(last) > 0:
                if self.excg.get(t) != ex:
                    self.excg[t] = ex
                    EXCG_FILE.write_text(json.dumps(self.excg, indent=0, sort_keys=True))
                return float(last), ex
        return None

    # ---------- 계좌 ----------
    def holdings(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for ex in PRICE_EXCD:
            j = self._call("GET", "/uapi/overseas-stock/v1/trading/inquire-balance", "VTTS3012R",
                           {"CANO": self.cano, "ACNT_PRDT_CD": self.prdt, "OVRS_EXCG_CD": ex, "TR_CRCY_CD": "USD",
                            "CTX_AREA_FK200": "", "CTX_AREA_NK200": ""})
            for row in j.get("output1") or []:
                q = float(row.get("ovrs_cblc_qty") or 0)
                if q > 0:
                    t = row["ovrs_pdno"].replace("/", ".")
                    out[t] = {"qty": q, "excg": row.get("ovrs_excg_cd", ex),
                              "value": float(row.get("ovrs_stck_evlu_amt") or 0),
                              "avg": float(row.get("pchs_avg_pric") or 0)}
                    self.excg.setdefault(t, row.get("ovrs_excg_cd", ex))
        return out

    def cash(self, ref: str = "AAPL") -> float:
        """주문 가능 달러 (모의투자). 기준 종목 가격으로 조회."""
        p = self.price(ref)
        j = self._call("GET", "/uapi/overseas-stock/v1/trading/inquire-psamount", "VTTS3007R",
                       {"CANO": self.cano, "ACNT_PRDT_CD": self.prdt, "OVRS_EXCG_CD": p[1] if p else "NASD",
                        "OVRS_ORD_UNPR": f"{p[0] if p else 100:.2f}", "ITEM_CD": kis_symbol(ref)})
        o = j.get("output") or {}
        return float(o.get("ord_psbl_frcr_amt") or o.get("ovrs_ord_psbl_amt") or 0)

    # ---------- 주문 (지정가만: 모의투자 제약) ----------
    def order(self, t: str, side: str, qty: int, limit: float, excg: str) -> dict:
        if qty <= 0:
            raise KISError("수량 0")
        tr = "VTTT1002U" if side == "BUY" else "VTTT1001U"
        j = self._call("POST", "/uapi/overseas-stock/v1/trading/order", tr, {
            "CANO": self.cano, "ACNT_PRDT_CD": self.prdt, "OVRS_EXCG_CD": excg, "PDNO": kis_symbol(t),
            "ORD_QTY": str(int(qty)), "OVRS_ORD_UNPR": f"{limit:.2f}", "CTAC_TLNO": "", "MGCO_APTM_ODNO": "",
            "SLL_TYPE": "" if side == "BUY" else "00", "ORD_SVR_DVSN_CD": "0", "ORD_DVSN": "00"})
        return j.get("output") or {}


def plan_orders(weights: dict[str, float], holdings: dict[str, float], prices: dict[str, float],
                cash: float, band: float = 0.2, min_usd: float = 50.0) -> list[dict]:
    """목표 비중 -> 주문 목록 (매도 먼저). 목표와 차이가 목표의 band(20%) 미만이면 그대로 둠."""
    equity = cash + sum(holdings.get(t, 0) * prices.get(t, 0) for t in holdings)
    out = []
    for t in sorted(set(weights) | set(holdings)):
        px = prices.get(t)
        if not px:
            continue
        have = holdings.get(t, 0)
        want = math.floor(weights.get(t, 0) * equity / px)
        diff = want - have
        if diff == 0:
            continue
        if want > 0 and abs(diff) * px < max(min_usd, band * want * px):
            continue
        out.append({"ticker": t, "side": "BUY" if diff > 0 else "SELL", "qty": int(abs(diff)), "price": px,
                    "target_qty": int(want), "have": have})
    out.sort(key=lambda o: o["side"] != "SELL")
    return out
