"""전략 5 (통합, 경영자 마인드).

탑다운: 시장 국면 -> 주식 비중 (risk_on 100%, neutral 80%, risk_off 50%)
무엇을: 버핏 품질 통과 + 독점력(매출총이익률, 영업이익률 안정성, ROIC) + 단순함(영업권 비중 낮음)
지금 강한지: 12-1개월 모멘텀, 섹터 강도
몇 %: 효율적 투자선 (0.5/N ~ 2/N)
언제: 3번 분할매수 / 평균가 +20% 익절, -10% 손절, 펀더멘털 붕괴, 후보 이탈이면 전량 매도 (v2: 기술적 분할매도 끔)
v2 선정: 버핏 점수 상위 30개 중 12-1개월 모멘텀 상위 (config selection: blend 면 v1 합산 점수)
5-B 는 같은 규칙 + Claude 10-K 평가 (가상매매 전용, 백테스트 제외).
"""
from __future__ import annotations

import pandas as pd

from ..account import Order
from ..fundamental import broken, pct_rank
from ..optimize import max_sharpe
from .base import Strategy
from .s4_buffett import buffett_rank


class OwnerCombined(Strategy):
    key = "s5a"
    label = "우량+모멘텀"

    def __init__(self, cfg, reviewer=None):
        super().__init__(cfg)
        self.c = cfg["s5_combined"]
        self.reviewer = reviewer        # 5-B: Claude 평가 함수 (ticker -> 0~1 점수, None=보류)
        self.target: dict[str, float] = {}
        self.state: dict[str, dict] = {}
        self.cooldown: dict[str, int] = {}
        self.picks: list[str] = []

    def _apply_review(self, r: pd.DataFrame, c: dict, mkt, i) -> pd.DataFrame:
        """5-B: 최종 순위 상위 2배수에 Claude 점수(0~1)를 40% 반영. 점수 없으면(예산 초과 등) 숫자 순위 그대로."""
        if self.reviewer is None:
            return r
        r = r.copy()
        for t in r.nlargest(c["picks"] * 2, "total").index:
            sc = self.reviewer(t, mkt.idx[i])
            if sc is not None:
                r.loc[t, "total"] = 0.6 * r.loc[t, "total"] + 0.4 * sc
        return r

    # ----- 월초: 종목 선정과 목표 비중 -----
    def _select(self, i, mkt, acct, prices) -> list[Order]:
        c, c4 = self.c, self.cfg["s4_buffett"]
        tb = mkt.month_table(i)
        eq = acct.value(prices)
        expo = mkt.exposure(i)
        mode = c.get("expo_mode", "regime")      # regime: 거시 국면 / trend: SPY 200일선 / both: 둘 중 낮은 값
        if mode in ("trend", "both"):
            te = 1.0 if mkt.trend_ok(i) else c.get("trend_low", 0.3)
            expo = te if mode == "trend" else min(expo, te)
        orders: list[Order] = []
        rank = buffett_rank(tb, c4)
        if rank.empty:  # 재무 자료 없는 기간: SPY 를 국면 비중만큼
            self.target = {"SPY": eq * expo}
            self.picks = ["SPY"]
            for t in list(acct.shares):
                if t != "SPY":
                    orders.append(Order("sell_all", t, reason="재무 자료 부족 기간: SPY 대기"))
            orders.append(Order("target_value", "SPY", eq * expo, reason=f"SPY 대기 (국면 {mkt.regime.iloc[i]}, 주식 {expo:.0%})"))
            return orders
        if "SPY" in acct.shares:
            orders.append(Order("sell_all", "SPY", reason="재무 자료 확보: 종목 선정 시작"))
        r = rank.copy()
        moat = (pct_rank(r["gm"]) + pct_rank(r["om_stability"]) + pct_rank(r["roic"])
                + pct_rank(r["gw_ratio"], ascending=False)) / 4
        value = (pct_rank(r["ey"]) + pct_rank(r["fcf_yield"].fillna(r["ey"]))) / 2
        r["total"] = (0.35 * moat + 0.25 * value + 0.25 * pct_rank(r["mom"]) + 0.10 * r["sector_rank"]
                      + 0.05 * r["berkshire"].astype(float))
        if c.get("selection", "blend") == "buffett_momentum":
            # 버핏 점수 상위 pool 개(이미 score 순 정렬) 중 12-1개월 모멘텀 순. 후보 안에 있으면 보유 유지.
            pool = r.iloc[: c.get("pool", 30)].copy()
            pool["total"] = pct_rank(pool["mom"])
            r = self._apply_review(pool, c, mkt, i).sort_values("total", ascending=False)
            top = list(r.index[: c["picks"]])
            keep_zone = set(r.index)
        else:
            r = self._apply_review(r, c, mkt, i).sort_values("total", ascending=False)
            top = list(r.index[: c["picks"]])
            keep_zone = set(r.index[: c["picks"] * 2])
        brk = broken(tb.reindex(list(acct.shares))) if len(acct.shares) else pd.Series(dtype=bool)
        hold = []
        for t in list(acct.shares):
            if t == "SPY":
                continue
            if t not in tb.index:
                orders.append(Order("sell_all", t, reason="S&P500 편출"))
            elif bool(brk.get(t, False)):
                orders.append(Order("sell_all", t, reason="펀더멘털 붕괴: 전량 매도"))
            elif t not in keep_zone:
                orders.append(Order("sell_all", t, reason="통합 순위 하락 (후보 밖)"))
            else:
                hold.append(t)
        names = hold + [t for t in top if t not in hold and self.cooldown.get(t, -1) < i]
        names = names[: max(c["picks"], len(hold))]
        win = mkt.close[names].iloc[max(0, i - 252):i + 1].pct_change(fill_method=None).dropna(how="all")
        w = max_sharpe(win.dropna(axis=1, thresh=200).fillna(0), c["weight_min_mult"], c["weight_max_mult"])
        w = w.reindex(names).fillna(1.0 / len(names))
        w = w / w.sum()
        self.target = {t: float(eq * expo * w[t]) for t in names}
        self.picks = names
        for t in names:
            cur = acct.shares.get(t, 0.0) * prices.get(t, 0.0)
            tgt = self.target[t]
            if t not in acct.shares:
                rr = r.loc[t] if t in r.index else None
                why = "신규 1차 매수 (1/3)"
                if rr is not None:
                    why += f": 독점력 {moat.get(t, 0):.2f}, ROE5년 {rr['roe_avg5']:.0%}, PER {rr['per']:.1f}, 모멘텀 {rr['mom']:+.0%}, 국면 {mkt.regime.iloc[i]}"
                orders.append(Order("buy_value", t, tgt / c["tranches"], reason=why))
                self.state[t] = {"tranche": 1, "entry_i": i + 1, "first_px": prices.get(t), "last_sell": -999}
            elif cur > tgt * 1.5:
                orders.append(Order("target_value", t, tgt, reason="목표 비중 1.5배 초과: 분할 이익실현"))
        return orders

    # ----- 매일: 분할매수 / 분할매도 / 손절 -----
    def on_day(self, i, mkt, acct, prices):
        c = self.c
        orders: list[Order] = []
        if i in mkt.month_start:
            orders += self._select(i, mkt, acct, prices)
        selling = {o.ticker for o in orders if o.kind == "sell_all"}
        buying = {o.ticker for o in orders if o.kind in ("buy_value", "target_value")}
        tech = mkt.tech.iloc[i]
        for t in list(acct.shares):
            if t in selling or t in buying or t == "SPY":
                continue
            px = prices.get(t)
            if not px:
                continue
            st = self.state.setdefault(t, {"tranche": c["tranches"], "entry_i": i, "first_px": px, "last_sell": -999})
            avg = acct.avg_cost.get(t, px)
            s = tech.get(t)
            tgt = self.target.get(t, 0.0)
            cur = acct.shares[t] * px
            if px <= avg * (1 - c["stop_loss"]):
                orders.append(Order("sell_all", t, reason=f"손절: 평균가 대비 {px / avg - 1:.1%}"))
                self.cooldown[t] = i + c["rebuy_cooldown_days"]
                self.state.pop(t, None)
                continue
            tp = c.get("take_profit")
            if tp and px >= avg * (1 + tp):
                frac = c.get("take_profit_frac", 1.0)
                if frac >= 1.0:
                    orders.append(Order("sell_all", t, reason=f"익절: 평균가 대비 +{px / avg - 1:.1%}"))
                    self.cooldown[t] = i + c["rebuy_cooldown_days"]
                    self.state.pop(t, None)
                else:
                    orders.append(Order("sell_shares", t, acct.shares[t] * frac, reason=f"분할 익절 {frac:.0%}: +{px / avg - 1:.1%}"))
                    st["last_sell"] = i
                continue
            if c.get("tech_sell", True) and s == s and s is not None and s <= c.get("sell_score", self.cfg["s3_technical"]["sell_score"]) and i - st["last_sell"] >= c["sell_cooldown_days"]:
                orders.append(Order("sell_shares", t, acct.shares[t] * c["partial_sell"],
                                    reason=f"기술적 매도 신호 (점수 {s:.1f}): 1/3 분할매도"))
                st["last_sell"] = i
                continue
            if tgt <= 0 or cur >= tgt * 0.95:
                continue
            gap = tgt - cur
            step = tgt / c["tranches"]
            buy_s = self.cfg["s3_technical"]["buy_score"]
            sma50, sma200 = mkt.sma50.iat[i, mkt.col[t]], mkt.sma200.iat[i, mkt.col[t]]
            golden = sma50 == sma50 and sma200 == sma200 and sma50 > sma200 and px > sma50
            if st["tranche"] == 1 and ((s == s and s >= buy_s) or (st["first_px"] and px <= st["first_px"] * 0.95)):
                why = "2차 매수: 기술 점수 양호" if s == s and s >= buy_s else "2차 매수: 1차 대비 -5% 눌림"
                orders.append(Order("buy_value", t, min(step, gap), reason=why))
                st["tranche"] = 2
            elif st["tranche"] == 2 and golden:
                orders.append(Order("buy_value", t, min(step, gap), reason="3차 매수: 상승 추세 확인 (골든크로스, 50일선 위)"))
                st["tranche"] = 3
            elif st["tranche"] < c["tranches"] and i - st["entry_i"] >= c["tranche_timeout_days"] and sma200 == sma200 and px > sma200:
                orders.append(Order("buy_value", t, gap, reason="남은 분할매수 완료 (60일 경과, 200일선 위)"))
                st["tranche"] = c["tranches"]
            elif st["tranche"] >= c["tranches"] and s == s and s >= buy_s and i - st["last_sell"] >= c["sell_cooldown_days"] and cur < tgt * 0.8:
                orders.append(Order("buy_value", t, gap, reason="분할매도 후 재매수: 기술 점수 회복"))
        return orders


class OwnerCombinedClaude(OwnerCombined):
    """5-B: 5-A 와 같은 규칙 + Claude 가 사업보고서(10-K)를 읽고 매긴 점수. 가상 운용 전용 (백테스트 안 함:
    Claude 는 학습 시점까지의 일을 알고 있어 과거 시험이 공정하지 않음)."""
    key = "s5b"
    label = "우량+모멘텀+Claude"

    def __init__(self, cfg):
        from ..reviewer_claude import ClaudeReviewer
        rv = ClaudeReviewer(cfg)
        super().__init__(cfg, reviewer=rv.score if rv.ready else None)
