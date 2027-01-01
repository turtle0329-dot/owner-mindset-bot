#!/bin/bash
# 서버 점검: 결과를 그대로 복사해 Claude 에게 붙여 주세요. 키 값은 출력하지 않습니다 (이름만).
# 사용: curl -fsSL https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/doctor.sh | sudo bash
APP=/opt/omb/app
S() { echo; echo "## $1"; }
S "시각 / 서버"
date -u +"%F %T UTC"; uptime -p; nproc; free -m | awk 'NR<=3'; df -h / | tail -1
swapon --show 2>/dev/null | tail -n +2 || echo "스왑 없음"
S "코드"
cd $APP 2>/dev/null || { echo "$APP 없음: server_setup.sh 먼저"; exit 0; }
sudo -u omb git log -1 --format="%h %ci %s" 2>/dev/null
sudo -u omb git fetch -q 2>/dev/null && echo "원격과 차이: $(sudo -u omb git rev-list --count HEAD..origin/main 2>/dev/null) 커밋 뒤처짐"
sudo -u omb git status --short | head -5
S ".env 항목 (이름만)"
[ -f .env ] && cut -d= -f1 .env | tr '\n' ' ' && echo && stat -c "권한 %a 소유 %U" .env || echo ".env 없음"
S "자동 실행 (cron)"
crontab -u omb -l 2>/dev/null || echo "omb cron 없음"
systemctl is-active cron 2>/dev/null
S "지금 돌고 있는 작업"
ps -eo pid,etime,rss,args | grep -E "[o]mb\.(cli|site)|[h]ourly.sh|[d]aily.sh|[s]ite.sh|[w]eekly.sh" | cut -c1-150 || echo "없음"
ls -la /tmp/omb*.lock 2>/dev/null
S "자료"
echo "가격 파일 $(ls data/prices 2>/dev/null | wc -l)개, 재무 파일 $(ls data/fundamentals 2>/dev/null | wc -l)개"
[ -f data/.full_fetch_done ] && echo "전체 자료 받기 완료 $(stat -c %y data/.full_fetch_done | cut -c1-16)" || echo "전체 자료 받기 미완료"
/opt/omb/venv/bin/python - <<'EOF'
import json, os, glob, collections
p = "data/prices_missing.json"
m = json.load(open(p)) if os.path.exists(p) else {}
c = collections.Counter(m.values())
print(f"못 구한 종목 {len(m)}개: Tiingo 대기 {c.get('yahoo', 0)}, Tiingo 실패 {c.get('tiingo', 0)}")
q = json.load(open("data/tiingo_quota.json")) if os.path.exists("data/tiingo_quota.json") else {}
print("Tiingo 사용 (월별 종목 수):", {k: len(v) for k, v in q.items()})
e = json.load(open("data/tiingo_errors.json")) if os.path.exists("data/tiingo_errors.json") else {}
print("Tiingo 오류 종류:", dict(collections.Counter(v[:3] for v in e.values())))
src = collections.Counter()
last = collections.Counter()
for f in glob.glob("data/prices/*.csv"):
    with open(f, "rb") as fh:
        fh.seek(0, 2); fh.seek(max(0, fh.tell() - 300)); tail = fh.read().decode(errors="ignore").strip().splitlines()[-1]
    parts = tail.split(","); src[parts[-1]] += 1; last[parts[0][:10]] += 1
print("가격 출처:", dict(src))
print("가격 마지막 날짜 상위:", last.most_common(4))
fund = glob.glob("data/fundamentals/*[0-9].csv")
v2 = 0
for f in fund[:2000]:
    with open(f) as fh:
        v2 += "filed_v2" in fh.readline()
print(f"재무 파일 {len(fund)}개 중 새 형식 {v2}개")
print("가상 운용 시작일:", open("data/paper_start.txt").read().strip() if os.path.exists("data/paper_start.txt") else "없음")
if os.path.exists("data/verify.json"):
    v = json.load(open("data/verify.json"))
    print("판정:", [(r["name"], r["verdict"]) for r in v["rows"]], "실전:", v.get("live"))
EOF
S "백테스트 결과"
for d in reports/*/; do [ -f "$d/summary.json" ] && echo "$(basename $d)  $(stat -c %y $d/summary.json | cut -c1-16)"; done
[ -f reports/full_v2/summary.md ] && sed -n '/| 전략/,$p' reports/full_v2/summary.md
S "사이트"
ls -la /var/www/omb/site 2>/dev/null | head -8 || echo "/var/www/omb/site 없음"
[ -f /var/www/omb/site/paper.json ] && grep -o '"built": *"[^"]*"' /var/www/omb/site/paper.json
grep -o "<title>[^<]*" /var/www/omb/site/index.html 2>/dev/null
S "Caddy"
systemctl is-active caddy 2>/dev/null
grep -n "import omb.caddy" /etc/caddy/Caddyfile 2>/dev/null; head -2 /etc/caddy/omb.caddy 2>/dev/null
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tail -1
H=$(head -1 /etc/caddy/omb.caddy 2>/dev/null | sed 's/ *{.*//')
[ -n "$H" ] && echo "접속 응답: $(curl -s -o /dev/null -w '%{http_code}' https://$H/) (401 이면 로그인 요구 = 정상)"
S "로그 (마지막 줄과 오류)"
for f in logs/*.log; do
  echo "--- $f ($(stat -c %y $f | cut -c1-16))"
  tail -4 "$f" | cut -c1-160
  n=$(grep -E "Traceback|Error|Killed|MemoryError|실패" "$f" | grep -cvE "실패 0|실패: 0"); [ "$n" != "0" ] && echo "  오류 관련 줄 $n개, 마지막:" && grep -E "Traceback|Error|Killed|MemoryError|실패" "$f" | grep -vE "실패 0|실패: 0" | tail -3 | cut -c1-200
done
S "메모리 부족으로 강제 종료된 기록"
dmesg 2>/dev/null | grep -iE "killed process|out of memory" | tail -3 || journalctl -k 2>/dev/null | grep -iE "killed process" | tail -3
echo; echo "점검 끝"
