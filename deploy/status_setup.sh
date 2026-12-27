#!/bin/bash
# 점검용 https://<주소>/status.json 만 비밀번호 없이 열기 (나머지 사이트는 그대로 비밀번호).
# status.json 에는 금액, 종목, 수익률, 키 값이 없음 (src/omb/status.py).
# 사용: sudo bash /opt/omb/app/deploy/status_setup.sh
set -e
F=/etc/caddy/omb.caddy
CF=/etc/caddy/Caddyfile
[ -f $F ] || { echo "$F 없음: caddy_setup.sh 먼저"; exit 1; }
if grep -q "@locked" $F; then echo "이미 설정됨"; else
  cp $F $F.bak.status
  # basic_auth { -> @locked 경로에만 적용
  sed -i -E 's/^(\s*)(basic_auth|basicauth) \{/\1@locked not path \/status.json\n\1\2 @locked {/' $F
  if caddy validate --config $CF --adapter caddyfile >/dev/null 2>&1; then
    systemctl reload caddy && echo "Caddy 설정 완료"
  else
    cp $F.bak.status $F; echo "설정 검사 실패: 원래대로 되돌림"; caddy validate --config $CF --adapter caddyfile || true; exit 1
  fi
fi
cd /opt/omb/app && sudo -u omb git pull -q --ff-only || true
sudo -u omb env PYTHONPATH=src /opt/omb/venv/bin/python -m omb.status /var/www/omb/site
H=$(grep -m1 -oE '^[^ {]+' $F)
echo "확인: https://$H/status.json  (이 주소만 비밀번호 없이 열림)"
