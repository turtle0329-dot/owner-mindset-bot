"""SEC EDGAR (무료): 재무제표(XBRL companyfacts), 회사 정보(SIC 업종), 버크셔 13F.

시점 원칙: 모든 값은 실제 공시일(filed) 이후에만 쓴다 (미래 정보 금지).
XBRL 재무 데이터는 2009~2011년부터 있음 -> 재무 기반 전략은 그 이후부터 의미가 있음.
"""
from __future__ import annotations

from . import data_prices

import json
import os
import re
import xml.etree.ElementTree as ET
from io import StringIO

import numpy as np
import pandas as pd

from . import http
from .config import DATA

FUND_DIR = DATA / "fundamentals"
META = DATA / "sec_meta.json"
CIKMAP = DATA / "sec_cik_map.json"
F13_PATH = DATA / "berkshire_13f.csv"
BERKSHIRE_CIK = 1067983

CONCEPTS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"],
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "rnd": ["ResearchAndDevelopmentExpense"],
}
INSTANT = {
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],
    "goodwill": ["Goodwill"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
}
ANNUAL_FORMS = {"10-K", "10-K/A", "10-K405", "10-KT", "20-F", "40-F"}


def _ua() -> dict:
    return {"User-Agent": os.environ.get("SEC_USER_AGENT", "OwnerMindsetBot/0.1 (personal research)")}


def sec_get(url: str):
    return http.get(url, host_key="sec", min_interval=0.12, headers=_ua())


# ---------- 종목코드 -> CIK ----------

def _norm_name(s: str) -> str:
    s = s.upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    stop = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "PLC", "THE", "DEL", "NEW", "HOLDINGS",
            "HOLDING", "GROUP", "LLC", "LP", "SA", "NV", "COM", "CL", "A", "B", "INCORPORATED", "DE", "MD"}
    return " ".join(w for w in s.split() if w not in stop)


def cik_map(tickers: list[str], refresh: bool = False, log=print) -> dict[str, int]:
    """현재 종목은 SEC company_tickers.json, 상장폐지 종목은 위키백과 변경표의 회사명 -> EDGAR 검색."""
    m: dict[str, int] = json.loads(CIKMAP.read_text()) if CIKMAP.exists() and not refresh else {}
    todo = [t for t in tickers if t not in m]
    if not todo:
        return m
    r = sec_get("https://www.sec.gov/files/company_tickers.json")
    r.raise_for_status()
    cur = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
    names = _removed_names()
    for t in todo:
        key = t.upper().replace(".", "-")
        if key in cur:
            m[t] = cur[key]
        elif t.upper().replace(".", "") in cur:
            m[t] = cur[t.upper().replace(".", "")]
        elif t in data_prices.RENAMES and data_prices.RENAMES[t] in cur:
            m[t] = cur[data_prices.RENAMES[t]]
        elif t in names:
            cik = _search_cik(names[t])
            if cik:
                m[t] = cik
    CIKMAP.parent.mkdir(parents=True, exist_ok=True)
    CIKMAP.write_text(json.dumps(m, indent=0, sort_keys=True))
    log(f"  CIK 매핑 {len([t for t in tickers if t in m])}/{len(tickers)}")
    return m


def _removed_names() -> dict[str, str]:
    """위키백과 S&P500 변경 내역 표: 편출 종목코드 -> 회사명."""
    try:
        r = http.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", host_key="wiki")
        tables = pd.read_html(StringIO(r.text))
    except Exception:
        return {}
    out: dict[str, str] = {}
    for tb in tables[1:]:
        cols = [" ".join(map(str, c)) if isinstance(c, tuple) else str(c) for c in tb.columns]
        tb.columns = cols
        tcol = [c for c in cols if "Removed" in c and "Ticker" in c]
        ncol = [c for c in cols if "Removed" in c and ("Security" in c or "Name" in c)]
        if tcol and ncol:
            for t, n in zip(tb[tcol[0]], tb[ncol[0]]):
                if isinstance(t, str) and isinstance(n, str):
                    out[t.strip()] = n.strip()
    return out


def _search_cik(name: str) -> int | None:
    url = "https://www.sec.gov/cgi-bin/browse-edgar"
    q = re.sub(r"[^A-Za-z0-9 &]", " ", name).strip()
    try:
        r = http.get(url, host_key="sec", min_interval=0.12, headers=_ua(),
                     params={"company": q, "type": "10-K", "owner": "include", "count": "10",
                             "action": "getcompany", "output": "atom"})
        mm = re.findall(r"<cik>(\d+)</cik>", r.text)
        if mm:
            return int(mm[0])
        cikm = re.search(r"CIK=(\d{10})", r.text)
        return int(cikm.group(1)) if cikm else None
    except Exception:
        return None


# ---------- 회사 정보 (업종) ----------

def company_meta(ciks: list[int], log=print) -> dict:
    meta = json.loads(META.read_text()) if META.exists() else {}
    for i, c in enumerate(ciks):
        if str(c) in meta:
            continue
        r = sec_get(f"https://data.sec.gov/submissions/CIK{c:010d}.json")
        if r.status_code != 200:
            meta[str(c)] = {"name": "", "sic": None, "former": []}
            continue
        d = r.json()
        meta[str(c)] = {"name": d.get("name", ""), "sic": int(d["sic"]) if d.get("sic") else None,
                        "sic_desc": d.get("sicDescription", ""),
                        "former": [f["name"] for f in d.get("formerNames", [])],
                        "tickers": d.get("tickers", [])}
        if (i + 1) % 100 == 0:
            META.write_text(json.dumps(meta))
            log(f"  회사정보 {i + 1}/{len(ciks)}")
    META.write_text(json.dumps(meta))
    return meta


SECTOR_ETF = ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLRE", "XLC"]


def sic_to_sector(sic: int | None) -> str:
    """SIC 코드 -> 섹터 ETF (대략적 매핑)."""
    if not sic:
        return "XLI"
    s = int(sic)
    if 2833 <= s <= 2836 or 3841 <= s <= 3851 or s in (5047, 5122, 6324) or 8000 <= s < 8100:
        return "XLV"
    if 1300 <= s < 1400 or 2900 <= s < 3000 or s in (4610, 4612, 4613, 4922, 4923):
        return "XLE"
    if 4900 <= s < 5000:
        return "XLU"
    if s == 6798 or 6500 <= s < 6600:
        return "XLRE"
    if 6000 <= s < 6800:
        return "XLF"
    if 4800 <= s < 4900 or s in (2711, 2721, 7812, 7819, 7822, 7829, 7841):
        return "XLC"
    if 3570 <= s <= 3579 or 3660 <= s <= 3679 or 3820 <= s <= 3829 or 7370 <= s < 7380 or s in (3695, 3812):
        return "XLK"
    if 2000 <= s < 2200 or 2840 <= s <= 2844 or 5140 <= s <= 5149 or 5400 <= s < 5500 or s in (5331, 5399, 5912):
        return "XLP"
    if 5000 <= s < 6000 or 7000 <= s < 8000 or 3710 <= s < 3720 or s in (2300, 2320, 3021, 3942, 3944, 3949, 3630, 3651, 2510, 2511, 2520, 1531):
        return "XLY"
    if 1000 <= s < 1500 or 2400 <= s < 2700 or 2800 <= s < 2900 or 3200 <= s < 3400:
        return "XLB"
    return "XLI"


# ---------- 재무제표 ----------

def _fy_rows(units: list[dict], instant: bool) -> pd.DataFrame:
    rows = []
    for e in units:
        if e.get("form") not in ANNUAL_FORMS:
            continue
        end = e.get("end")
        if not end:
            continue
        if instant:
            if "start" in e:
                continue
        else:
            st = e.get("start")
            if not st:
                continue
            dur = (pd.Timestamp(end) - pd.Timestamp(st)).days
            if not 340 <= dur <= 380:
                continue
        rows.append((end, e["filed"], float(e["val"])))
    if not rows:
        return pd.DataFrame(columns=["end", "filed", "val"])
    df = pd.DataFrame(rows, columns=["end", "filed", "val"])
    # 같은 결산일은 가장 먼저 공시된 값(최초 공시)만: 사후 정정 값은 그 당시 몰랐던 정보
    return df.sort_values("filed").drop_duplicates("end", keep="first")


def _pick(facts: dict, names: list[str], instant: bool, unit: str = "USD") -> pd.DataFrame:
    best = None
    for n in names:
        u = facts.get(n, {}).get("units", {}).get(unit)
        if not u:
            continue
        df = _fy_rows(u, instant)
        if best is None:
            best = df
        else:  # 빈 연도는 다음 후보 개념으로 채움
            best = pd.concat([best, df[~df["end"].isin(best["end"])]])
    return best if best is not None else pd.DataFrame(columns=["end", "filed", "val"])


def fundamentals(cik: int, refresh: bool = False) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """반환: (연간 재무표, 주식수 시계열). 캐시 data/fundamentals/."""
    fa, fs = FUND_DIR / f"{cik}.csv", FUND_DIR / f"{cik}_shares.csv"
    if not refresh and fa.exists():
        a = pd.read_csv(fa, parse_dates=["end", "filed"])
        if a.empty or ("filed_v2" in a.columns and a["filed_v2"].iloc[0] == 3):   # 항목별 공시일 반영. 옛 캐시는 다시 받음
            s = pd.read_csv(fs, parse_dates=["end", "filed"]) if fs.exists() else pd.DataFrame(columns=["end", "filed", "shares"])
            return a, s
    r = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
    FUND_DIR.mkdir(parents=True, exist_ok=True)
    if r.status_code != 200:
        pd.DataFrame(columns=["end", "filed"]).to_csv(fa, index=False)
        return None
    facts = r.json().get("facts", {})
    g = facts.get("us-gaap", {}) or facts.get("ifrs-full", {})
    base = _pick(g, CONCEPTS["net_income"], False)
    if base.empty:
        pd.DataFrame(columns=["end", "filed"]).to_csv(fa, index=False)
        return None
    table = base.rename(columns={"val": "net_income"})
    for k, names in {**CONCEPTS, **INSTANT}.items():
        if k == "net_income":
            continue
        d = _pick(g, names, k in INSTANT).drop_duplicates("end")
        table = table.merge(d[["end", "val", "filed"]].rename(columns={"val": k, "filed": f"_f_{k}"}), on="end", how="left")
    # 순이익과 같은 보고서(공시 120일 안)에 처음 나온 항목만 사용. 나중 보고서에서야 나온 값은 비워 둠
    # (그 값을 순이익 공시일부터 쓰면 미래 자료를 미리 보는 셈)
    fcols = [c for c in table.columns if c.startswith("_f_")]
    base_f = pd.to_datetime(table["filed"])
    kept = [base_f]
    for c in fcols:
        fd = pd.to_datetime(table[c])
        late = fd > base_f + pd.Timedelta(days=120)
        table.loc[late, c[3:]] = np.nan
        kept.append(fd.where(~late))
    # 행을 쓸 수 있는 날 = 남긴 항목 중 가장 늦게 처음 공시된 날 (최대 120일 늦어짐)
    table["filed"] = pd.concat(kept, axis=1).max(axis=1)
    table = table.drop(columns=fcols)
    table["filed_v2"] = 3
    table["eps"] = table["end"].map(
        _pick(g, ["EarningsPerShareDiluted", "EarningsPerShareBasic"], False, "USD/shares").set_index("end")["val"])
    table = table.sort_values("end")
    table.to_csv(fa, index=False)
    # 주식수: dei 표지 주식수(분기마다), 없으면 희석 가중평균 주식수
    sh = []
    for src, unit in ((facts.get("dei", {}).get("EntityCommonStockSharesOutstanding"), "shares"),
                      (g.get("WeightedAverageNumberOfDilutedSharesOutstanding"), "shares")):
        if src and src.get("units", {}).get(unit):
            for e in src["units"][unit]:
                sh.append((e["end"], e["filed"], float(e["val"])))
            break
    s = pd.DataFrame(sh, columns=["end", "filed", "shares"]).sort_values("filed")
    s.to_csv(fs, index=False)
    return pd.read_csv(fa, parse_dates=["end", "filed"]), pd.read_csv(fs, parse_dates=["end", "filed"])


def ensure_fundamentals(ciks: list[int], log=print) -> int:
    n = 0
    for i, c in enumerate(ciks):
        try:
            if fundamentals(c) is not None:
                n += 1
        except Exception as e:  # 개별 회사 오류는 건너뜀
            log(f"  재무 오류 CIK {c}: {e}")
        if (i + 1) % 50 == 0:
            log(f"  재무제표 {i + 1}/{len(ciks)}")
    return n


# ---------- 버크셔 13F ----------

def berkshire_13f(refresh: bool = False, log=print) -> pd.DataFrame:
    """버크셔 해서웨이 13F 보유 종목 (2013년 이후 XML). 컬럼: filed, period, issuer, cusip, value."""
    if F13_PATH.exists() and not refresh:
        return pd.read_csv(F13_PATH, parse_dates=["filed", "period"])
    r = sec_get(f"https://data.sec.gov/submissions/CIK{BERKSHIRE_CIK:010d}.json")
    r.raise_for_status()
    d = r.json()
    blocks = [d["filings"]["recent"]]
    for f in d["filings"].get("files", []):
        rr = sec_get(f"https://data.sec.gov/submissions/{f['name']}")
        if rr.status_code == 200:
            blocks.append(rr.json())
    rows = []
    for b in blocks:
        for form, acc, filed, period in zip(b["form"], b["accessionNumber"], b["filingDate"], b["reportDate"]):
            if form not in ("13F-HR", "13F-HR/A"):
                continue
            accn = acc.replace("-", "")
            idx = sec_get(f"https://www.sec.gov/Archives/edgar/data/{BERKSHIRE_CIK}/{accn}/index.json")
            if idx.status_code != 200:
                continue
            files = [x["name"] for x in idx.json()["directory"]["item"]]
            xmls = [f for f in files if f.lower().endswith(".xml") and "primary" not in f.lower()]
            if not xmls:
                continue
            x = sec_get(f"https://www.sec.gov/Archives/edgar/data/{BERKSHIRE_CIK}/{accn}/{xmls[0]}")
            if x.status_code != 200:
                continue
            try:
                root = ET.fromstring(x.content)
            except ET.ParseError:
                continue
            for it in root.iter():
                if it.tag.endswith("infoTable"):
                    vals = {c.tag.split("}")[-1]: (c.text or "") for c in it}
                    rows.append((filed, period, vals.get("nameOfIssuer", ""), vals.get("cusip", ""),
                                 float(vals.get("value") or 0), form))
    df = pd.DataFrame(rows, columns=["filed", "period", "issuer", "cusip", "value", "form"])
    df = df[df["form"] == "13F-HR"].drop(columns="form")
    df.to_csv(F13_PATH, index=False)
    log(f"  버크셔 13F {df['filed'].nunique()}회 공시")
    return pd.read_csv(F13_PATH, parse_dates=["filed", "period"])


def match_13f_to_tickers(f13: pd.DataFrame, meta: dict, ciks: dict[str, int]) -> pd.DataFrame:
    """13F 회사명 -> 종목코드 (SEC 회사명/과거 회사명과 이름 매칭). 컬럼 ticker 추가."""
    lookup: dict[str, str] = {}
    for t, c in ciks.items():
        m = meta.get(str(c), {})
        for n in [m.get("name", "")] + m.get("former", []):
            k = _norm_name(n)
            if k:
                lookup.setdefault(k, t)
                lookup.setdefault(" ".join(k.split()[:2]), t)
    def find(name: str):
        k = _norm_name(name)
        return lookup.get(k) or lookup.get(" ".join(k.split()[:2])) or lookup.get(k.split()[0] if k else "")
    f13 = f13.copy()
    f13["ticker"] = f13["issuer"].map(find)
    return f13


__all__ = ["cik_map", "company_meta", "ensure_fundamentals", "fundamentals", "berkshire_13f",
           "match_13f_to_tickers", "sic_to_sector", "SECTOR_ETF", "np"]
