#!/bin/bash
# 매일 한국 07:00 (22:00 UTC, 화~토): 가격 갱신 -> 오너뷰 사이트 다시 만들기
cd /opt/omb/app
export PYTHONPATH=src OMB_SITE=/var/www/omb/site
PY=/opt/omb/venv/bin/python
echo "== $(date -u +%F' '%H:%M) UTC"
[ -f data/.full_fetch_done ] || { echo "전체 자료 받기 전: 건너뜀"; exit 0; }
[ -d /var/www/omb ] || { echo "/var/www/omb 없음: caddy_setup.sh 먼저"; exit 0; }
$PY -u -m omb.cli update && $PY -u -m omb.site
