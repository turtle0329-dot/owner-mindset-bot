#!/bin/bash
# 매주 일요일 (cron 일 03:00 UTC = 한국 12:00): 재무제표/S&P500 구성/13F 갱신, 백테스트가 30일 넘었으면 다시 돌림
cd /opt/omb/app
export PYTHONPATH=src OMB_SITE=/var/www/omb/site
PY=/opt/omb/venv/bin/python
echo "== $(date -u +%F' '%H:%M) UTC"
[ -f data/.full_fetch_done ] || { echo "전체 자료 받기 전: 건너뜀"; exit 0; }
$PY -u -m omb.cli update --weekly
if [ -f reports/full_v2/summary.json ] && [ -n "$(find reports/full_v2/summary.json -mtime +30)" ]; then
  TAG=bt_$(date -u +%Y%m)
  CODE=$(git log -1 --format=%H -- src/omb/strategies src/omb/backtest.py src/omb/market.py src/omb/fundamental.py src/omb/data_sec.py src/omb/metrics.py config.yaml)
  touch reports/.bt_running
  $PY -u -m omb.cli backtest --tag $TAG && echo "$CODE" > reports/$TAG/code.txt \
    && rm -rf reports/full_v2.old && mv reports/full_v2 reports/full_v2.old && mv reports/$TAG reports/full_v2 \
    && { $PY -m omb.live_check full_v2 >/dev/null || true; }
  rm -f reports/.bt_running   # code.txt 를 남겨야 hourly 가 같은 백테스트를 또 돌리지 않음
fi
[ -d /var/www/omb ] && $PY -u -m omb.site
