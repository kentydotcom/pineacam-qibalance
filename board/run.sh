#!/bin/bash
# Run Qi Balance from SSH (the board-menu launcher entry is the other way to start it).
# Holds the shared camera lock; Harness must not be running. The launcher owns the display, so it is
# stopped while the app runs and restarted on exit.
export LD_LIBRARY_PATH=/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib
cd /root/qibalance
if pgrep -x o5-harness-rs >/dev/null; then echo "Harness (o5-harness-rs) is running and holds the camera; stop it first."; exit 1; fi
RESTART=0
if [[ " $* " != *" --selftest "* ]] && systemctl is-active --quiet launcher; then
  systemctl stop launcher; RESTART=1; sleep 1
fi
trap '[ $RESTART = 1 ] && systemctl start launcher' EXIT
flock -w 120 /tmp/pineacam-camera.lock python3 -u /root/qibalance/main.py "$@"
