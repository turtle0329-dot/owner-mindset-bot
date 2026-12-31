"""한국투자증권 Open API (KIS Developers) - 미국 주식 모의투자 전용.

.env (저장소에 넣지 않음):
  KIS_APP_KEY=모의투자 앱키
  KIS_APP_SECRET=모의투자 앱시크리트
  KIS_ACCOUNT=12345678-01        # 모의투자 계좌 (앞 8자리-뒤 2자리)

실전 계좌 (mode="real"): KIS_REAL_APP_KEY / KIS_REAL_APP_SECRET / KIS_REAL_ACCOUNT 와
KIS_ALLOW_REAL=1 이 모두 있어야 열림 (config live.enabled 는 live.py 에서 한 번 더 확인).
규격: github.com/koreainvestment/open-trading-api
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
REAL_URL = "https://openapi.koreainvestment.com:9443"
TOKEN_FILE = DATA / "kis_token.json"
# 모의 / 실전 TR ID (해외주식 미국)
TR = {"paper": {"bal": "VTTS3012R", "ps": "VTTS3007R", "buy": "VTTT1002U", "sell": "VTTT1001U"},
      "real": {"bal": "TTTS3012R", "ps": "TTTS3007R", "buy": "TTTT1002U", "sell": "TTTT1006U"}}
ENV = {"paper": ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT"),
       "real": ("KIS_REAL_APP_KEY", "KIS_REAL_APP_SECRET", "KIS_REAL_ACCOUNT")}
EXCG_FILE = DATA / "kis_exchange.json"
PRICE_EXCD = {"NASD": "NAS", "NYSE": "NYS", "AMEX": "AMS"}   # 주문/잔고 코드 -> 시세 코드


class KISError(RuntimeError):
    pass


def configured(mode: str = "paper") -> bool:
    ok = all(os.environ.get(k) for k in ENV[mode])
    return ok and (mode == "paper" or os.environ.get("KIS_ALLOW_REAL") == "1")


def kis_symbol(t: str) -> str:
    return t.replace(".", "/").replace("-", "/")   # BRK.B -> BRK/B


class KIS:
    def __init__(self, min_interval: float | None = None, mode: str = "paper"):
        if mode not in TR:
            raise KISError("mode 는 paper 또는 real")
        if not configured(mode):
            raise KISError(f".env 에 {', '.join(ENV[mode])} 가 필요합니다" + (" + KIS_ALLOW_REAL=1" if mode == "real" else " (모의투자용)"))
        self.mode, self.tr = mode, TR[mode]
        self.key = os.environ[ENV[mode][0]]
        self.secret = os.environ[ENV[mode][1]]
        acct = os.environ[ENV[mode][2]].replace("-", "")
        if len(acct) != 10:
            raise KISError("KIS_ACCOUNT 는 12345678-01 형식 (10자리)")
        self.cano, self.prdt = acct[:8], acct[8:]
        self.url = PAPER_URL if mode == "paper" else REAL_URL
        self.token_file = TOKEN_FILE if mode == "paper" else TOKEN_FILE.with_name("kis_token_real.json")
        # 모의투자 서버는 호출 제한이 빡빡함: 1초 간격 (실전 0.6초)
        self.min_interval = min_interval if min_interval is not None else (1.0 if mode == "paper" else 0.6)
        self._last = 0.0
        self.s = requests.Session()
        self.token = self._token()
        self.excg: dict[str, str] = json.loads(EXCG_FILE.read_text()) if EXCG_FILE.exists() else {}

    # ---------- 공통 ----------
    def _token(self) -> str:
        if self.token_file.exists():
            d = json.loads(self.token_file.read_text())
            if d.get("app") == self.key[:6] and datetime.fromisoformat(d["expires"]) > datetime.now() + timedelta(minutes=30):
                return d["token"]
        body = json.dumps({"grant_type": "client_credentials", "appkey": self.key, "appsecret": self.secret})
        for attempt in range(2):   # 토큰은 1분에 1번만 발급됨: 막히면 61초 뒤 한 번 더
            r = requests.post(f"{self.url}/oauth2/tokenP", timeout=20, headers={"content-type": "application/json"}, data=body)
            if r.status_code == 200 or attempt or not ("EGW00133" in r.text or "1분" in r.text):
                break
            time.sleep(61)
        if r.status_code != 200:
            raise KISError(f"토큰 발급 실패 {r.status_code}: {r.text[:200]}")
        j = r.json()
        exp = datetime.strptime(j["access_token_token_expired"], "%Y-%m-%d %H:%M:%S")
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(json.dumps({"app": self.key[:6], "token": j["access_token"], "expires": exp.isoformat()}))
        os.chmod(self.token_file, 0o600)
        return j["access_token"]

    def _call(self, method: str, path: str, tr_id: str, params: dict) -> dict:
        wait = self._last + self.min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        h = {"content-type": "application/json; charset=utf-8", "authorization": f"Bearer {self.token}",
             "appkey": self.key, "appsecret": self.secret, "tr_id": tr_id, "custtype": "P", "tr_cont": ""}
        for attempt in range(2):   # 초당 호출 수 초과(EGW00201)면 잠깐 쉬고 한 번 더 (주문은 다시 보내지 않음)
            if method == "GET":
                r = self.s.get(self.url + path, headers=h, params=params, timeout=20)
            else:
                r = self.s.post(self.url + path, headers=h, data=json.dumps(params), timeout=20)
            if method != "GET" or attempt or "EGW00201" not in r.text:
                break
            time.sleep(1.5)
            self._last = time.time()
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
            j = self._call("GET", "/uapi/overseas-stock/v1/trading/inquire-balance", self.tr["bal"],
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
        j = self._call("GET", "/uapi/overseas-stock/v1/trading/inquire-psamount", self.tr["ps"],
                       {"CANO": self.cano, "ACNT_PRDT_CD": self.prdt, "OVRS_EXCG_CD": p[1] if p else "NASD",
                        "OVRS_ORD_UNPR": f"{p[0] if p else 100:.2f}", "ITEM_CD": kis_symbol(ref)})
        o = j.get("output") or {}
        return float(o.get("ord_psbl_frcr_amt") or o.get("ovrs_ord_psbl_amt") or 0)

    # ---------- 주문 (지정가만: 모의투자 제약) ----------
    def order(self, t: str, side: str, qty: int, limit: float, excg: str) -> dict:
        if qty <= 0:
            raise KISError("수량 0")
        tr = self.tr["buy"] if side == "BUY" else self.tr["sell"]
        j = self._call("POST", "/uapi/overseas-stock/v1/trading/order", tr, {
            "CANO": self.cano, "ACNT_PRDT_CD": self.prdt, "OVRS_EXCG_CD": excg, "PDNO": kis_symbol(t),
            "ORD_QTY": str(int(qty)), "OVRS_ORD_UNPR": f"{limit:.2f}", "CTAC_TLNO": "", "MGCO_APTM_ODNO": "",
            "SLL_TYPE": "" if side == "BUY" else "00", "ORD_SVR_DVSN_CD": "0", "ORD_DVSN": "00"})
        return j.get("output") or {}


def sent_today(path) -> bool:
    """오늘 이미 주문을 보냈는지. 같은 날 다시 실행해도 주문이 두 번 나가지 않게 (잔고 반영이 늦을 때 중복 매수 방지)."""
    return path.exists() and path.read_text().strip() == datetime.now().date().isoformat()


def mark_sent(path) -> None:
    path.write_text(datetime.now().date().isoformat())


def plan_orders(weights: dict[str, float], holdings: dict[str, float], prices: dict[str, float],
                cash: float, band: float = 0.2, min_usd: float = 50.0, budget: float | None = None) -> list[dict]:
    """목표 비중 -> 주문 목록 (매도 먼저). 목표와 차이가 목표의 band(20%) 미만이면 그대로 둠.
    budget: 운용 금액 상한 (실전: 계좌에 돈이 더 있어도 이 금액 기준으로만 비중 계산)."""
    equity = cash + sum(holdings.get(t, 0) * prices.get(t, 0) for t in holdings)
    if budget is not None:
        equity = min(equity, budget)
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


def send_orders(k: "KIS", orders: list[dict], excg: dict[str, str], send: bool, log=print,
                wait_after_sells: float = 30.0, fill_wait: float = 60.0) -> list[dict]:
    """매도 먼저 보내고, 매도 대금이 들어올 시간을 준 뒤 주문가능 금액을 다시 읽어 매수 수량을 맞춤.
    각 주문에 limit, result 를 채워 돌려줌."""
    sells = [o for o in orders if o["side"] == "SELL"]
    buys = [o for o in orders if o["side"] == "BUY"]
    for o in sells + buys:
        o["limit"] = round(o["price"] * (1.005 if o["side"] == "BUY" else 0.995), 2)
        o["result"] = "계획만"
    if not send:
        return sells + buys
    for o in sells:
        try:
            out = k.order(o["ticker"], "SELL", o["qty"], o["limit"], excg[o["ticker"]])
            o["result"] = f"접수 {out.get('ODNO', '')}"
        except Exception as e:  # 한 종목 실패해도 나머지는 계속
            o["result"] = f"실패: {e}"
    if sells and buys and wait_after_sells:
        time.sleep(wait_after_sells)
    cash = k.cash() if buys else 0.0
    for o in buys:
        q = min(o["qty"], math.floor(cash / o["limit"])) if o["limit"] > 0 else 0
        if q <= 0:
            o["result"] = f"건너뜀: 주문가능 ${cash:,.0f} 부족"
            continue
        if q < o["qty"]:
            o["result"] = f"{o['qty']}주 -> {q}주로 축소 (주문가능 금액), "
            o["qty"] = q
        else:
            o["result"] = ""
        try:
            out = k.order(o["ticker"], "BUY", q, o["limit"], excg[o["ticker"]])
            o["result"] += f"접수 {out.get('ODNO', '')}"
            cash -= q * o["limit"]
        except Exception as e:
            o["result"] += f"실패: {e}"
    if fill_wait:
        check_fills(k, sells + buys, fill_wait, log)
    return sells + buys


def check_fills(k: "KIS", orders: list[dict], wait: float = 60.0, log=print) -> None:
    """주문 뒤 잔고를 다시 읽어 체결 여부를 결과에 붙임. '접수' 를 '샀다' 로 착각하지 않게.
    미체결은 지정가 당일 주문이라 장 마감에 사라지고, 다음 실행 때 잔고 기준으로 다시 계산됨 (중복 주문 없음)."""
    sent = [o for o in orders if "접수" in o.get("result", "")]
    if not sent:
        return
    time.sleep(wait)
    try:
        now = {t: h["qty"] for t, h in k.holdings().items()}
    except Exception as e:
        log(f"체결 확인 실패 (잔고 조회): {e}")
        return
    for o in sent:
        want = o["have"] + (o["qty"] if o["side"] == "BUY" else -o["qty"])
        got = now.get(o["ticker"], 0)
        done = abs(got - o["have"])
        if (o["side"] == "BUY" and got >= want) or (o["side"] == "SELL" and got <= want):
            o["result"] += ", 체결 확인"
        elif done > 0:
            o["result"] += f", 일부 체결 {done:.0f}/{o['qty']}주 (나머지는 다음 실행에서 다시)"
        else:
            o["result"] += ", 아직 미체결 (잔고 반영 지연일 수 있음. 다음 실행에서 잔고 기준으로 다시)"
