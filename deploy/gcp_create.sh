#!/bin/bash
# Google Cloud Shell 에서 실행: 서버(VM) 만들기 + Tiingo 키 입력
# 사용: bash <(curl -fsSL https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/gcp_create.sh)
set -euo pipefail
NAME=${OMB_VM:-omb}
ZONE=${OMB_ZONE:-asia-northeast3-a}      # 서울
TYPE=${OMB_TYPE:-e2-small}               # 메모리 2GB
PROJECT=$(gcloud config get-value project 2>/dev/null)
[ -z "$PROJECT" ] && { echo "먼저 프로젝트 선택: gcloud config set project <프로젝트ID>"; exit 1; }
echo "프로젝트 $PROJECT, 서버 $NAME ($TYPE, $ZONE) 를 만듭니다."
gcloud services enable compute.googleapis.com
if ! gcloud compute instances describe "$NAME" --zone "$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$NAME" --zone "$ZONE" --machine-type "$TYPE" \
    --image-family debian-12 --image-project debian-cloud --boot-disk-size 20GB \
    --metadata startup-script-url=https://raw.githubusercontent.com/turtle0329-dot/owner-mindset-bot/main/deploy/server_setup.sh
fi
echo "설치가 끝날 때까지 기다립니다 (3~5분)..."
for i in $(seq 1 40); do
  gcloud compute ssh "$NAME" --zone "$ZONE" --command "test -f /opt/omb/app/.setup_done" >/dev/null 2>&1 && break
  sleep 15
done
echo "Tiingo 키를 입력하세요 (화면에 안 보입니다, 없으면 그냥 Enter):"
read -rs KEY
if [ -n "$KEY" ]; then
  printf 'TIINGO_API_KEY=%s\n' "$KEY" | gcloud compute ssh "$NAME" --zone "$ZONE" \
    --command "sudo tee /opt/omb/app/.env >/dev/null && sudo chown omb /opt/omb/app/.env && sudo chmod 600 /opt/omb/app/.env"
fi
echo "완료. 진행 상황: gcloud compute ssh $NAME --zone $ZONE --command 'tail -20 /opt/omb/app/logs/hourly.log'"
