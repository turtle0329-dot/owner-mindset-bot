#!/bin/bash
# 서버 안에서 실행: 키를 /opt/omb/app/.env 에 저장 (화면에 안 보임, 없으면 Enter = 기존 값 유지)
# 사용: sudo bash /opt/omb/app/deploy/set_keys.sh
set -e
F=/opt/omb/app/.env
touch $F
for pair in "TIINGO_API_KEY|Tiingo 키" "KIS_APP_KEY|한투 모의투자 앱키" "KIS_APP_SECRET|한투 모의투자 앱시크리트" "KIS_ACCOUNT|한투 모의투자 계좌번호 (12345678-01)" "ANTHROPIC_API_KEY|Claude API 키 (5-B 사업보고서 평가, 월 \$20 상한)"; do
  k=${pair%%|*}; d=${pair#*|}
  echo "$d (없으면 Enter):"; read -rs v < /dev/tty
  if [ -n "$v" ]; then grep -v "^$k=" $F > $F.tmp || true; echo "$k=$v" >> $F.tmp; mv $F.tmp $F; echo "  저장"; fi
done
chown omb $F && chmod 600 $F
echo "저장된 항목: $(cut -d= -f1 $F | tr '\n' ' ')"
