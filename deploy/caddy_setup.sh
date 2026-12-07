#!/bin/bash
# 오너뷰를 기존 사이트와 별도 주소로 연결 (기존 사이트 설정은 건드리지 않음)
#   예: 기존 136-86-249-206.sslip.io  ->  오너뷰 https://omb.136-86-249-206.sslip.io/
# 사용: sudo bash /opt/omb/app/deploy/caddy_setup.sh [주소]
set -e
CF=/etc/caddy/Caddyfile
SITE=/var/www/omb/site
command -v caddy >/dev/null || { echo "caddy 없음"; exit 1; }
mkdir -p $SITE && chown -R omb:omb /var/www/omb && chmod 755 /var/www/omb $SITE

HOST=$1
if [ -z "$HOST" ]; then
  IP=$(curl -fsS -H "Metadata-Flavor: Google" \
    http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip 2>/dev/null || true)
  [ -n "$IP" ] && HOST="omb.${IP//./-}.sslip.io"
fi
read -rp "오너뷰 주소 [$HOST]: " H < /dev/tty; HOST=${H:-$HOST}
[ -z "$HOST" ] && { echo "주소가 필요합니다"; exit 1; }

read -rp "로그인 아이디 [owner]: " U < /dev/tty; U=${U:-owner}
while true; do
  read -rsp "비밀번호 (화면에 안 보임, 8자 이상): " P < /dev/tty; echo
  read -rsp "비밀번호 다시: " P2 < /dev/tty; echo
  [ "$P" = "$P2" ] && [ ${#P} -ge 8 ] && break
  echo "일치하지 않거나 8자 미만입니다. 다시 입력하세요."
done
HASH=$(caddy hash-password --plaintext "$P")
AUTH=basic_auth
caddy version | grep -qE '^v2\.[0-7]\.' && AUTH=basicauth

cat > /etc/caddy/omb.caddy <<EOT
$HOST {
	$AUTH {
		$U $HASH
	}
	root * $SITE
	header Cache-Control "no-cache"
	file_server
}
EOT
chmod 644 /etc/caddy/omb.caddy
cp $CF $CF.bak.omb
grep -q "import omb.caddy" $CF || printf '\nimport omb.caddy\n' >> $CF   # 맨 끝에 별도 사이트로 추가
if caddy validate --config $CF --adapter caddyfile >/dev/null 2>&1; then
  systemctl reload caddy
  echo "완료: https://$HOST/  (아이디 $U). 처음 접속 때 인증서 발급으로 10~30초 걸릴 수 있습니다."
  [ -f $SITE/index.html ] || echo "사이트 파일이 아직 없습니다. 첫 생성 명령을 실행하세요."
else
  cp $CF.bak.omb $CF
  echo "설정 검사 실패: 원래대로 되돌림. 아래 오류를 알려 주세요."
  caddy validate --config $CF --adapter caddyfile || true
  exit 1
fi
