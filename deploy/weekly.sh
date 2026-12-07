#!/bin/bash
# 매주 일요일 (cron 일 03:00 UTC = 한국 12:00): 재무제표/S&P500 구성/13F 갱신, 백테스트가 30일 넘었으면 다시 돌림
cd /opt/omb/app
export PYTHONPATH=src OMB_SITE=/var/www/omb/site
PY=/opt/omb/venv/bin/python
echo "== $(date -u +%F' '%H:%M) UTC"
[ -f data/.full_fetch_done ] || { echo "전체 자료 받기 전: 건너뜀"; exit 0; }
$PY -u -m omb.cli update --weekly
LAST=$(ls -td reports/*/ 2>/dev/null | head -1)
if [ -f reports/full_v2/summary.md ] && { [ -z "$LAST" ] || [ -n "$(find "$LAST" -maxdepth 0 -mtime +30)" ]; }; then
  TAG=bt_$(date -u +%Y%m)
  $PY -u -m omb.cli backtest --tag $TAG && rm -rf reports/full_v2.old && mv reports/full_v2 reports/full_v2.old && mv reports/$TAG reports/full_v2
fi
[ -d /var/www/omb ] && $PY -u -m omb.site
