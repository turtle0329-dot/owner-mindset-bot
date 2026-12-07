#!/bin/bash
# 오너뷰를 기존 Caddy 사이트의 /omb 경로에 비밀번호와 함께 연결
# 사용: sudo bash /opt/omb/app/deploy/caddy_setup.sh
set -e
CF=/etc/caddy/Caddyfile
SITE=/var/www/omb
command -v caddy >/dev/null || { echo "caddy 없음"; exit 1; }
mkdir -p $SITE && chown omb:omb $SITE && chmod 755 $SITE
read -rp "오너뷰 로그인 아이디 [owner]: " U < /dev/tty; U=${U:-owner}
while true; do
  read -rsp "비밀번호 (화면에 안 보임, 8자 이상): " P < /dev/tty; echo
  read -rsp "비밀번호 다시: " P2 < /dev/tty; echo
  [ "$P" = "$P2" ] && [ ${#P} -ge 8 ] && break
  echo "일치하지 않거나 8자 미만입니다. 다시 입력하세요."
done
H=$(caddy hash-password --plaintext "$P")
AUTH=basic_auth
caddy version | grep -qE '^v2\.[0-7]\.' && AUTH=basicauth
cat > /etc/caddy/omb.caddy <<EOT
redir /omb /omb/
handle_path /omb/* {
	$AUTH {
		$U $H
	}
	root * $SITE
	header Cache-Control "no-cache"
	file_server
}
EOT
chmod 644 /etc/caddy/omb.caddy
if grep -q "import omb.caddy" $CF; then
  echo "Caddyfile 에 이미 연결되어 있음"
else
  cp $CF $CF.bak.omb
  # 전역 옵션 블록({ 로 시작)이 아닌 첫 사이트 블록 안에 import 추가
  awk 'BEGIN{done=0} { print } !done && $0 !~ /^[[:space:]]*#/ && $0 ~ /^[^[:space:]{][^{]*\{[[:space:]]*$/ { print "\timport omb.caddy"; done=1 }' $CF.bak.omb > $CF
  grep -q "import omb.caddy" $CF || { cp $CF.bak.omb $CF; echo "사이트 블록을 못 찾음: $CF 의 사이트 블록 안에 'import omb.caddy' 한 줄을 직접 넣으세요"; exit 1; }
fi
if caddy validate --config $CF --adapter caddyfile >/dev/null 2>&1; then
  systemctl reload caddy
  HOST=$(grep -m1 -E '^[^[:space:]#{][^{]*\{' $CF | sed 's/[[:space:]]*{.*//')
  echo "완료: https://${HOST%%,*}/omb/  (아이디 $U)"
else
  [ -f $CF.bak.omb ] && cp $CF.bak.omb $CF
  echo "설정 검사 실패: 원래대로 되돌림. 아래 오류를 알려 주세요."; caddy validate --config $CF --adapter caddyfile || true
  exit 1
fi
