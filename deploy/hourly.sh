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
[ -d /var/www/omb/site ] && $PY -m omb.status /var/www/omb/site >/dev/null || true   # 점검용 status.json
# 백테스트에 영향 주는 코드의 마지막 커밋. 바뀌면 백테스트 다시 (전략 추가, 버그 수정 반영)
CODE=$(git log -1 --format=%H -- src/omb/strategies src/omb/backtest.py src/omb/market.py src/omb/fundamental.py src/omb/data_sec.py src/omb/metrics.py config.yaml)
if [ "$LEFT" = "0" ] && [ ! -f reports/full_v2/summary.md ]; then
  $PY -u -m omb.cli fetch --no-tiingo        # 새로 받은 상장폐지 종목의 재무제표
  touch reports/.bt_running; [ -d /var/www/omb/site ] && $PY -m omb.status /var/www/omb/site >/dev/null
  $PY -u -m omb.cli backtest --tag full_v2 && $PY -m omb.viewer full_v2 && echo "$CODE" > reports/full_v2/code.txt
  $PY -m omb.live_check full_v2 >/dev/null || true   # 재판 8: 실전 조합 vs SPY (손절 규칙, 세금)
  rm -f reports/.bt_running
elif [ "$LEFT" = "0" ] && [ "$(cat reports/full_v2/code.txt 2>/dev/null)" != "$CODE" ]; then
  echo "코드 바뀜: 백테스트 다시"
  touch reports/.bt_running; [ -d /var/www/omb/site ] && $PY -m omb.status /var/www/omb/site >/dev/null
  $PY -u -m omb.cli backtest --tag full_new && $PY -m omb.viewer full_new && echo "$CODE" > reports/full_new/code.txt \
    && rm -rf reports/full_v2.old && mv reports/full_v2 reports/full_v2.old && mv reports/full_new reports/full_v2 \
    && { $PY -m omb.live_check full_v2 >/dev/null || true; }
  rm -f reports/.bt_running
fi
# 실전 조합 점검이 없거나 백테스트보다 오래됐으면 다시 (재판 8)
if [ -f reports/full_v2/equity.csv ] && { [ ! reports/full_v2/live_check.json -nt reports/full_v2/equity.csv ] || ! grep -q cagr_wo_best1 reports/full_v2/live_check.json; }; then
  $PY -m omb.live_check full_v2 >/dev/null || true
fi
[ -d /var/www/omb/site ] && $PY -m omb.status /var/www/omb/site >/dev/null || true
