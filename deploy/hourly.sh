#!/bin/bash
# 매시간 (cron): 코드 갱신 -> 최초 1회 전체 자료 -> Tiingo 이어 받기 -> 다 받으면 백테스트 1회
cd /opt/omb/app
export PYTHONPATH=src
PY=/opt/omb/venv/bin/python
echo "== $(date -u +%F' '%H:%M) UTC"
git pull -q --ff-only || true
if [ ! -f data/.full_fetch_done ]; then
  $PY -u -m omb.cli fetch --no-tiingo && touch data/.full_fetch_done
fi
$PY -u -m omb.cli fetch --tiingo-only
LEFT=$($PY -c "import json,os;p='data/prices_missing.json';print(sum(v=='yahoo' for v in json.load(open(p)).values()) if os.path.exists(p) else 0)")
echo "Tiingo 남은 종목 $LEFT"
if [ "$LEFT" = "0" ] && [ ! -f reports/full_v2/summary.md ]; then
  $PY -u -m omb.cli fetch --no-tiingo        # 새로 받은 상장폐지 종목의 재무제표
  $PY -u -m omb.cli backtest --tag full_v2 && $PY -m omb.viewer full_v2
fi
