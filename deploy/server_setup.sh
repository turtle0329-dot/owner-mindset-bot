#!/bin/bash
# VM 시작 스크립트 (root). 몇 번 실행해도 같은 결과.
set -e
if [ ! -f /swapfile ]; then  # e2-micro(1GB) 메모리 부족 대비
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi
apt-get update -q && apt-get install -y -q python3-venv git cron
id omb >/dev/null 2>&1 || useradd -m -d /opt/omb omb
APP=/opt/omb/app
if [ -d $APP/.git ]; then sudo -u omb git -C $APP pull -q --ff-only || true
else sudo -u omb git clone -q https://github.com/turtle0329-dot/owner-mindset-bot.git $APP; fi
[ -d /opt/omb/venv ] || sudo -u omb python3 -m venv /opt/omb/venv
sudo -u omb /opt/omb/venv/bin/pip install -q -r $APP/requirements.txt lxml pytest
sudo -u omb mkdir -p $APP/logs
printf '%s\n' \
  "5 * * * * cd $APP && flock -n /tmp/omb.lock bash deploy/hourly.sh >> logs/hourly.log 2>&1" \
  "45 14 * * 1-5 cd $APP && flock -w 3000 /tmp/omb_daily.lock bash deploy/daily.sh >> logs/daily.log 2>&1" \
  "0 22 * * 2-6 cd $APP && flock -w 3000 /tmp/omb_daily.lock bash deploy/site.sh >> logs/site.log 2>&1" \
  "0 3 * * 0 cd $APP && flock -w 3000 /tmp/omb.lock bash deploy/weekly.sh >> logs/weekly.log 2>&1" \
  | crontab -u omb -
sudo -u omb touch $APP/.setup_done
