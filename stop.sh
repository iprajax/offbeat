#!/bin/zsh
# Stop OffBeat and any song still rendering.
cd "$(dirname "$0")"
PIDFILE=".studio.pid"
# the saved pid counts only while it is still our server: after a reboot another program can own that number
running() { [[ -f $PIDFILE ]] && ps -p "$(cat $PIDFILE)" -o command= 2>/dev/null | grep -q "songstudio.py"; }
if running; then
  kill "$(cat $PIDFILE)"            # songstudio.py stops its running audiocpp_cli on SIGTERM
  for i in {1..10}; do kill -0 "$(cat $PIDFILE)" 2>/dev/null || break; sleep 0.5; done
  kill -0 "$(cat $PIDFILE)" 2>/dev/null && kill -9 "$(cat $PIDFILE)"
  echo "Stopped studio (pid $(cat $PIDFILE))."
else
  pkill -f "python3 songstudio.py" 2>/dev/null && echo "Stopped studio."
fi
rm -f "$PIDFILE"
if pgrep -f "audiocpp_cli.*$PWD/models" >/dev/null; then
  pkill -f "audiocpp_cli.*$PWD/models"; sleep 1; pkill -9 -f "audiocpp_cli.*$PWD/models" 2>/dev/null
  echo "Stopped a running render."
fi
echo "OffBeat is not running."
