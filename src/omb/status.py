"""점검용 status.json: 비밀번호 없이 열리는 서버 상태 요약 (Claude 가 직접 확인용).

금액, 보유 종목, 수익률, 키 값은 넣지 않음. 들어가는 것: 실행 시각, 오류 여부, 가상 운용 일수, 전략별 판정과 매매 여부,
백테스트 상태, Tiingo 남은 수, 키 등록 여부(있다/없다만), 디스크/메모리 여유.
사용: python -m omb.status [사이트 폴더]   (기본: $OMB_SITE 또는 ./site). 매시간 cron 과 사이트 생성 끝에 실행.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA, ROOT

BT_PATHS = ["src/omb/strategies", "src/omb/backtest.py", "src/omb/market.py", "src/omb/fundamental.py",
            "src/omb/data_sec.py", "src/omb/metrics.py", "config.yaml"]
LOGS = ["hourly", "daily", "site", "weekly"]


def _git(*a) -> str:
    try:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def _json(p: Path):
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def _log(name: str) -> dict | None:
    """마지막 실행 시각과, 그 실행에 오류가 있었는지 (마지막 오류 한 줄)."""
    p = ROOT / "logs" / f"{name}.log"
    if not p.exists():
        return None
    with p.open("rb") as f:
        f.seek(max(0, p.stat().st_size - 200_000))
        lines = f.read().decode("utf-8", "replace").splitlines()
    start = max((i for i, x in enumerate(lines) if x.startswith("== ")), default=None)
    if start is None:
        return {"last": None}
    run = lines[start:]
    errs = [x for x in run if ("Traceback" in x or "Error" in x or "실패" in x) and "실패 0" not in x and "실패: 0" not in x]
    out = {"last": run[0][3:].strip(), "lines": len(run) - 1, "error": bool(errs)}
    if errs:
        out["error_line"] = errs[-1].strip()[:200]
    return out


def collect(site: Path) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    st: dict = {"time": now}
    st["code"] = {"commit": _git("log", "-1", "--format=%h %ci %s")[:120]}
    # 사이트, 가상 운용
    pj = _json(site / "paper.json") or {}
    dates = pj.get("dates") or []
    st["site"] = {"built": pj.get("built"), "paper_start": pj.get("start"), "paper_days": len(dates),
                  "last_date": dates[-1] if dates else None}
    plog = _json(DATA / "paper_log.json") or {}
    if plog and dates and dates[-1] in plog:   # 고정 기록과 지금 다시 계산한 값이 다르면 코드 변경이 지난 결과를 바꾼 것
        cur = {k: v["equity"][-1] for k, v in (pj.get("all") or {}).items() if v.get("equity")}
        old = plog[dates[-1]]
        st["site"]["paper_log_days"] = len(plog)
        st["site"]["paper_changed_by_code"] = sorted(k for k in cur if k in old and old[k] and cur[k]
                                                     and abs(cur[k] / old[k] - 1) > 0.001)
    vj = _json(DATA / "verify.json") or {}
    st["strategies"] = [{"k": r.get("k"), "name": r.get("name"), "verdict": r.get("verdict"),
                         "traded": r.get("pret") not in (None, 0, 0.0),
                         "backtest": r.get("cagr") is not None} for r in vj.get("rows") or []]
    # 백테스트
    code = _git("log", "-1", "--format=%H", "--", *BT_PATHS)
    rep = ROOT / "reports"
    sm = _json(rep / "full_v2" / "summary.json") or {}
    done = (rep / "full_v2" / "code.txt").read_text().strip() if (rep / "full_v2" / "code.txt").exists() else ""
    st["backtest"] = {"report": vj.get("report"), "end": sm.get("end"),
                      "strategies": sorted((sm.get("results") or {}).keys()),
                      "up_to_date": bool(code) and done == code,
                      "running": (rep / ".bt_running").exists()}
    lc = _json(rep / "full_v2" / "live_check.json")
    if lc:   # 재판 8 판결 조건: 실전 조합 vs SPY (최신 코드, -20% 규칙, 세금)
        st["live_check"] = {k: lc.get(k) for k in ("verdict", "clearly_smaller_mdd", "after_tax_ok", "live", "spy")}
        st["live_check"]["stop_rate"] = (lc.get("stop_test") or {}).get("stop_rate")
    cc = _json(rep / "cost_check.json")
    if cc:   # 재판 14: 실제 한투 비용으로 다시 계산 (참고, 3월 판정 아님)
        st["cost_check"] = {k: cc.get(k) for k in ("note", "commission", "live", "spy")}
    miss = _json(DATA / "prices_missing.json") or {}
    st["tiingo_left"] = sum(v == "yahoo" for v in miss.values()) if isinstance(miss, dict) else None
    # 실전, 키 (있다/없다만)
    lv = vj.get("live") or {}
    run = _json(DATA / "live_run.json")
    st["live"] = {"enabled": lv.get("enabled"), "picks": lv.get("picks"), "stopped": bool(lv.get("stopped")),
                  "days": (lv.get("status") or {}).get("days"), "last_run_ok": run.get("ok") if run else None,
                  "last_run": run.get("time") if run else None}
    names = set()
    envf = ROOT / ".env"
    if envf.exists():
        names = {ln.split("=", 1)[0].strip() for ln in envf.read_text().splitlines() if "=" in ln and not ln.startswith("#")}
    st["keys"] = {k: (k in names) for k in ("TIINGO_API_KEY", "KIS_APP_KEY", "KIS_ALLOW_REAL", "ANTHROPIC_API_KEY")}
    # 실행 기록, 자원
    st["logs"] = {n: _log(n) for n in LOGS}
    du = shutil.disk_usage("/")
    st["disk_free_gb"] = round(du.free / 1e9, 1)
    try:
        mem = dict(ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines())
        st["mem_avail_mb"] = int(mem["MemAvailable"].split()[0]) // 1024
    except Exception:
        st["mem_avail_mb"] = None
    return st


def write(site: Path | None = None) -> Path:
    site = Path(site or os.environ.get("OMB_SITE") or ROOT / "site")
    site.mkdir(parents=True, exist_ok=True)
    p = site / "status.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(collect(site), ensure_ascii=False, indent=1))
    tmp.chmod(0o644)
    tmp.replace(p)
    return p


if __name__ == "__main__":
    print(write(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
