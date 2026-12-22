#!/bin/zsh
# Studio state, running/queued jobs, engine memory.
cd "$(dirname "$0")"
PORT="${STUDIO_PORT:-7870}"
if [[ -f .studio.pid ]] && ps -p "$(cat .studio.pid)" -o command= 2>/dev/null | grep -q "songstudio.py"; then
  echo "Studio: running (pid $(cat .studio.pid)) → http://127.0.0.1:$PORT"
  curl -s --max-time 2 "http://127.0.0.1:$PORT/api/status" | python3 -c '
import sys, json
d = json.load(sys.stdin)
act = [j for j in d["jobs"] if j["status"] in ("running", "queued")]
print("Jobs:", ", ".join("%s %s (%s, %d%%)" % (j["kind"], j["status"], j["stage"], j["progress"]*100) for j in act) or "idle")'
else
  echo "Studio: not running"
fi
pid=$(pgrep -f "audiocpp_cli.*$PWD/models" | head -1)
[[ -n $pid ]] && echo "Engine: rendering (pid $pid, $(ps -o rss= -p $pid | awk '{printf "%.1f GB", $1/1048576}'))" || echo "Engine: idle (no memory used)"
echo "Songs: $(/bin/ls outputs/songs 2>/dev/null | wc -l | tr -d ' ')   Disk: $(du -sh outputs 2>/dev/null | cut -f1)"
memory_pressure 2>/dev/null | tail -1 | sed 's/System-wide memory free percentage/System: RAM free/'
