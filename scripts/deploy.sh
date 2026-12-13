#!/bin/bash
# Deploy from the T14: scripts/deploy.sh  (copies board/ to /root/qibalance and installs the launcher app)
set -e
cd "$(dirname "$0")/.."
SSH="ssh -i $HOME/.ssh/pineacam -o BatchMode=yes root@10.221.33.93"
MAC=$($SSH cat /sys/class/net/wlan0/address)
[ "$MAC" = "cc:82:7b:33:67:fa" ] || { echo "wrong board ($MAC)"; exit 1; }
$SSH 'mkdir -p /root/qibalance/sessions /maixapp/apps/qibalance'
scp -i $HOME/.ssh/pineacam -o BatchMode=yes board/*.py board/run.sh root@10.221.33.93:/root/qibalance/
scp -i $HOME/.ssh/pineacam -o BatchMode=yes app/* root@10.221.33.93:/maixapp/apps/qibalance/
$SSH 'chmod +x /root/qibalance/run.sh; [ -f /root/qibalance/qibalance.env ] || echo "NOTE: create /root/qibalance/qibalance.env with MAP_API_KEY=... (chmod 600)"'
echo deployed
