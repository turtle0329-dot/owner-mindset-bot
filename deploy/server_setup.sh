#!/bin/bash
# VM 시작 스크립트 (root). 몇 번 실행해도 같은 결과.
set -e
apt-get update -q && apt-get install -y -q python3-venv git cron
id omb >/dev/null 2>&1 || useradd -m -d /opt/omb omb
APP=/opt/omb/app
if [ -d $APP/.git ]; then sudo -u omb git -C $APP pull -q --ff-only || true
else sudo -u omb git clone -q https://github.com/turtle0329-dot/owner-mindset-bot.git $APP; fi
[ -d /opt/omb/venv ] || sudo -u omb python3 -m venv /opt/omb/venv
sudo -u omb /opt/omb/venv/bin/pip install -q -r $APP/requirements.txt lxml pytest
sudo -u omb mkdir -p $APP/logs
echo "5 * * * * cd $APP && flock -n /tmp/omb.lock bash deploy/hourly.sh >> logs/hourly.log 2>&1" | crontab -u omb -
sudo -u omb touch $APP/.setup_done
