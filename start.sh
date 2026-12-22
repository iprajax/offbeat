#!/bin/zsh
# Start OffBeat in the background and open it in the browser.
#   ./start.sh            start, wait until ready, open browser
#   ./start.sh --no-open  same, without opening the browser
# Memory is only used while a song renders (~9 GB peak): the engine runs per job.
set -u
cd "$(dirname "$0")"
PORT="${STUDIO_PORT:-7870}"
URL="http://127.0.0.1:$PORT"
PIDFILE=".studio.pid"
LOG="logs/studio.log"

ok() { curl -s --max-time 2 "$URL/api/status" | grep -q '"ok": true'; }
openit() { [[ "${1:-}" != "--no-open" ]] && (open "$URL" >/dev/null 2>&1 &) ; }

if [[ -f $PIDFILE ]] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
  echo "Already running (pid $(cat $PIDFILE)) → $URL"; openit "${1:-}"; exit 0
fi
if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use — run ./stop.sh or set STUDIO_PORT." >&2; exit 1
fi
command -v audiocpp_cli >/dev/null || [[ -x /opt/homebrew/bin/audiocpp_cli ]] || {
  echo "audio.cpp is missing. Install it with:  brew tap 0xShug0/audio-cpp && brew install audio-cpp" >&2; exit 1; }
[[ -f models/Yue2-3B-GGUF/yue2-3b-q8_0.gguf ]] || ./download_models.sh || exit 1

mkdir -p logs
[[ -f $LOG ]] && mv "$LOG" "logs/studio.prev.log"
nohup python3 songstudio.py > "$LOG" 2>&1 &
echo $! > "$PIDFILE"
for i in {1..30}; do ok && break; sleep 0.5; done
ok || { echo "Failed to start — last log lines:" >&2; tail -20 "$LOG" >&2; exit 1; }
echo "OffBeat running (pid $(cat $PIDFILE)) → $URL   log: $LOG"
openit "${1:-}"
exit 0
