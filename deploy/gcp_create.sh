#!/bin/bash
# Google Cloud Shell 에서 실행: 서버(VM) 만들기 + Tiingo 키 입력
# 사용: bash <(curl -fsSL https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/gcp_create.sh)
set -euo pipefail
NAME=${OMB_VM:-omb}
ZONE=${OMB_ZONE:-us-central1-a}          # 무료 등급 지역 (us-central1/us-west1/us-east1)
TYPE=${OMB_TYPE:-e2-micro}               # 무료 등급 (메모리 1GB, 스왑 2GB 추가)
DISK_TYPE=${OMB_DISK_TYPE:-pd-standard}  # 무료 등급: 표준 디스크 30GB 까지
PROJECT=$(gcloud config get-value project 2>/dev/null)
[ -z "$PROJECT" ] && { echo "먼저 프로젝트 선택: gcloud config set project <프로젝트ID>"; exit 1; }
echo "프로젝트 $PROJECT, 서버 $NAME ($TYPE, $ZONE) 를 만듭니다."
gcloud services enable compute.googleapis.com
if ! gcloud compute instances describe "$NAME" --zone "$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$NAME" --zone "$ZONE" --machine-type "$TYPE" \
    --image-family debian-12 --image-project debian-cloud --boot-disk-size 30GB --boot-disk-type "$DISK_TYPE" \
    --metadata startup-script-url=https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/server_setup.sh
fi
echo "설치가 끝날 때까지 기다립니다 (3~5분)..."
for i in $(seq 1 40); do
  gcloud compute ssh "$NAME" --zone "$ZONE" --command "test -f /opt/omb/app/.setup_done" >/dev/null 2>&1 && break
  sleep 15
done
ENV=""
ask() {  # $1 변수명, $2 설명. 입력은 화면에 안 보임, 없으면 Enter
  echo "$2 (없으면 Enter):"; read -rs V; [ -n "$V" ] && ENV+="$1=$V"$'\n'; return 0
}
ask TIINGO_API_KEY "Tiingo 키"
ask KIS_APP_KEY "한투 모의투자 앱키"
ask KIS_APP_SECRET "한투 모의투자 앱시크리트"
ask KIS_ACCOUNT "한투 모의투자 계좌번호 (12345678-01 형식)"
if [ -n "$ENV" ]; then
  printf '%s' "$ENV" | gcloud compute ssh "$NAME" --zone "$ZONE" \
    --command "sudo tee /opt/omb/app/.env >/dev/null && sudo chown omb /opt/omb/app/.env && sudo chmod 600 /opt/omb/app/.env"
fi
echo "더 큰 서버로 바꾸기 (자료 유지): gcloud compute instances stop $NAME --zone $ZONE && gcloud compute instances set-machine-type $NAME --zone $ZONE --machine-type e2-small && gcloud compute instances start $NAME --zone $ZONE"
echo "완료. 진행 상황: gcloud compute ssh $NAME --zone $ZONE --command 'tail -20 /opt/omb/app/logs/hourly.log'"
