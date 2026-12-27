"""백테스트/가상매매에 필요한 모든 자료를 날짜 기준으로 정렬해 담는 상자."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import data_macro, data_prices, data_sec, fundamental
from .data_sec import SECTOR_ETF
from .data_universe import Universe
from .indicators import sma, tech_score

ETF_EXTRA = ["SPY", "QQQ", "TLT", "IEF", "GLD", "DBC", "SHY", "BIL"]


class Market:
    def __init__(self, cfg: dict, start: str, end: str | None, log=print, with_fundamentals: bool = True,
                 warm_days: int = 420):
        self.cfg = cfg
        self.log = log
        warm = (pd.Timestamp(start) - pd.Timedelta(days=warm_days)).strftime("%Y-%m-%d")
        uni = Universe.load()
        self.universe = uni
        stocks = uni.all_since(start)
        etfs = sorted(set(ETF_EXTRA + cfg["s1_frontier"]["assets"] + SECTOR_ETF))
        spy = data_prices.load("SPY")
        idx = spy.loc[warm:end].index if end else spy.loc[warm:].index
        self.idx = idx
        self.start_i = int(idx.searchsorted(pd.Timestamp(start)))
        have = [t for t in stocks if data_prices.load(t) is not None]
        self.stock_coverage = len(have) / max(1, len(stocks))
        self.stocks_all, self.stocks = stocks, have
        self.etfs = [t for t in etfs if data_prices.load(t) is not None]
        tick = sorted(set(have) | set(self.etfs))
        P = {f: data_prices.panel(tick, f, idx) for f in ("open", "high", "low", "close", "volume", "raw_close")}
        self.open, self.high, self.low, self.close, self.volume, self.raw = (
            P["open"], P["high"], P["low"], P["close"], P["volume"], P["raw_close"])
        self.tickers = list(self.close.columns)
        self.col = {t: j for j, t in enumerate(self.tickers)}
        lv = self.close.notna().values[::-1].argmax(axis=0)
        self.last_i = {t: len(idx) - 1 - lv[j] for j, t in enumerate(self.tickers)}
        self.closef = self.close.ffill()
        # 지수 구성 여부 (그날 실제 S&P500 종목 + 가격 있음)
        self.member = uni.membership(idx, have).reindex(columns=self.tickers, fill_value=False)
        self.member &= self.close.ffill(limit=5).notna()
        # 기술 점수
        log("기술적 지표 계산 중...")
        self.tech, self.parts = tech_score(self.open, self.high, self.low, self.close, self.volume)
        self.sma50 = self.parts["sma50"]
        self.sma200 = self.parts["sma200"]
        self.mom12_1 = self.closef.shift(21) / self.closef.shift(252) - 1
        # 거래대금: Yahoo 는 실제 주가 x 실제 거래량, Tiingo 는 조정 주가 x 조정 거래량 (분할 배수가 상쇄)
        tiingo = [t for t in self.tickers if data_prices.source(t) == "tiingo"]
        dv = self.raw * self.volume
        if tiingo:
            dv[tiingo] = self.close[tiingo] * self.volume[tiingo]
        self.adv60 = dv.rolling(60, min_periods=20).mean()
        self.vol252 = self.close.pct_change(fill_method=None).rolling(252, min_periods=120).std() * np.sqrt(252)
        # 월초 (첫 거래일)
        m = idx.to_period("M")
        self.month_start = set(np.where(np.r_[True, m[1:] != m[:-1]])[0])
        # 거시 + 국면
        self.macro = data_macro.download().reindex(idx, method="ffill")
        self.regime = self._regime()
        # 섹터 강도 (6개월 수익률 순위)
        sec = [s for s in SECTOR_ETF if s in self.col]
        r6 = self.closef[sec] / self.closef[sec].shift(126) - 1
        self.sector_rank = r6.rank(axis=1, pct=True)
        self.with_fund = with_fundamentals
        self.cik = {}
        self.sector = pd.Series("XLI", index=self.tickers)
        self.snap = pd.DataFrame()
        self.f13: list[tuple[pd.Timestamp, set]] = []
        if with_fundamentals:
            self._load_fundamentals()

    # ---------- 탑다운: 시장 국면 ----------
    def _regime(self) -> pd.Series:
        spy = self.closef["SPY"]
        mac = self.macro
        score = np.where(spy > sma(spy.to_frame(), 200)["SPY"], 1.0, -1.0)
        if "VIXCLS" in mac:
            v = mac["VIXCLS"]
            score += np.where(v < 20, 0.5, 0) - np.where(v > 30, 1, 0)
        if "BAMLH0A0HYM2" in mac:
            hy = mac["BAMLH0A0HYM2"]
            score -= np.where(hy > hy.rolling(252, min_periods=60).mean() + 1.0, 1, 0)
        if "UNRATE" in mac:
            u3 = mac["UNRATE"].rolling(63, min_periods=20).mean()
            sahm = u3 - u3.rolling(252, min_periods=60).min()
            score -= np.where(sahm >= 0.5, 1, 0)
        lab = np.where(score >= 1, "risk_on", np.where(score <= -1.5, "risk_off", "neutral"))
        return pd.Series(lab, index=self.idx)

    def exposure(self, i: int) -> float:
        return float(self.cfg["regime"]["exposure"][self.regime.iloc[i]])

    def trend_ok(self, i: int, days: int = 200) -> bool:
        """시장 추세 필터: S&P500(SPY) 이 200일 평균선 위면 True."""
        if not hasattr(self, "_spy_trend"):
            spy = self.closef["SPY"]
            self._spy_trend = (spy > spy.rolling(days, min_periods=days // 2).mean()).values
        return bool(self._spy_trend[i])

    # ---------- 재무 ----------
    def _load_fundamentals(self):
        self.log("재무제표(SEC) 정리 중...")
        self.cik = data_sec.cik_map(self.stocks, log=self.log)
        meta = data_sec.company_meta(sorted(set(self.cik.values())), log=self.log)
        for t, c in self.cik.items():
            if t in self.sector.index:
                self.sector[t] = data_sec.sic_to_sector(meta.get(str(c), {}).get("sic"))
        ms = sorted(self.month_start)
        mdates = self.idx[ms]
        data_sec.ensure_fundamentals(sorted({self.cik[t] for t in self.stocks if t in self.cik}), log=self.log)
        snap = fundamental.monthly_snapshots(mdates, self.cik, [t for t in self.stocks if t in self.cik])
        self.snap = snap
        try:
            f13 = data_sec.berkshire_13f(log=self.log)
            f13 = data_sec.match_13f_to_tickers(f13, meta, self.cik)
            for filed, g in f13.groupby("filed"):
                self.f13.append((pd.Timestamp(filed), set(g["ticker"].dropna())))
            self.f13.sort()
        except Exception as e:
            self.log(f"13F 건너뜀: {e}")

    def berkshire_at(self, date) -> set:
        cur: set = set()
        for d, s in self.f13:
            if d <= date:
                cur = s
            else:
                break
        return cur

    # ---------- 월초 후보표 ----------
    def month_table(self, i: int) -> pd.DataFrame:
        """그 날 S&P500 종목의 크기(시총), 재무, 밸류에이션, 모멘텀, 섹터 강도."""
        date = self.idx[i]
        mem = self.member.iloc[i]
        names = mem[mem].index
        df = pd.DataFrame(index=names)
        df["raw"] = self.raw.iloc[i][names]
        df["adv"] = self.adv60.iloc[i][names]
        df["mom"] = self.mom12_1.iloc[i][names]
        df["tech"] = self.tech.iloc[i][names]
        df["vol"] = self.vol252.iloc[i][names]
        df["sector"] = self.sector.reindex(names).values
        sr = self.sector_rank.iloc[i]
        df["sector_rank"] = df["sector"].map(sr).fillna(0.5)
        sd = None
        if len(self.snap):   # 그 날 이전 가장 최근 월초 재무 (가상 운용 첫날처럼 월초가 아닌 날도)
            sdates = self.snap.index.get_level_values(0).unique().sort_values()
            j = sdates.searchsorted(date, side="right") - 1
            sd = sdates[j] if j >= 0 else None
        if sd is not None:
            s = self.snap.loc[sd].reindex(names)
            df = df.join(s)
            # 공시 당시 시총 x 이후 주가 수익률: 액면분할 후 옛 주식수 x 새 주가로 시총이 1/10 되는 문제 방지
            pos = self.idx.searchsorted(pd.to_datetime(df["sh_filed"]).fillna(date), side="right") - 1
            pos = np.clip(pos, 0, i)
            cols = [self.col[t] for t in df.index]
            raw_f = self.raw.values[pos, cols]
            adj_f = self.closef.values[pos, cols]
            adj_n = self.closef.values[i, cols]
            df["mcap"] = df["shares"] * raw_f * (adj_n / adj_f)
        else:
            df["mcap"] = np.nan
        # 시총 없는 종목은 거래대금으로 추정
        ok = df["mcap"].notna() & df["adv"].notna() & (df["adv"] > 0)
        ratio = (df.loc[ok, "mcap"] / df.loc[ok, "adv"]).median() if ok.sum() > 20 else 150.0
        df["size"] = df["mcap"].fillna(df["adv"] * ratio)
        if "net_income" in df:
            df = fundamental.add_valuation(df.drop(columns=["mcap"]), df["mcap"])
        df["berkshire"] = df.index.isin(self.berkshire_at(date))
        return df

    def price(self, i: int, t: str, field: str = "close") -> float | None:
        j = self.col.get(t)
        if j is None:
            return None
        v = getattr(self, field).iat[i, j]
        return None if v != v else float(v)
