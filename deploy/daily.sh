#!/bin/bash
# 평일 미국 장중 (cron 14:45 UTC = 뉴욕 9:45~10:45): 가격 갱신 -> 한투 모의계좌를 실전 조합 목표 비중에 맞춤
cd /opt/omb/app
export PYTHONPATH=src
PY=/opt/omb/venv/bin/python
echo "== $(date -u +%F' '%H:%M) UTC"
[ -f data/.full_fetch_done ] || { echo "전체 자료 받기 전: 건너뜀"; exit 0; }
$PY -u -m omb.cli update
if grep -q "^KIS_APP_KEY=" .env 2>/dev/null; then
  $PY -u -m omb.cli kis-paper --strategy live --send   # 실전과 같은 조합으로 모의 주문 연습
else
  echo "한투 키 없음: 건너뜀"
fi
if grep -q "^KIS_ALLOW_REAL=1" .env 2>/dev/null; then
  $PY -u -m omb.cli kis-live --send    # config live.enabled 가 false 면 계획만 출력
fi
[ -d /var/www/omb ] && OMB_SITE=/var/www/omb/site $PY -u -m omb.site   # 한투 주문 결과를 사이트에 반영
