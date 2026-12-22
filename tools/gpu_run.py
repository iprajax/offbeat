"""Run a command while holding the studio's engine lock, so it never overlaps a studio job or another model run.
  python3 tools/gpu_run.py engine/audiocpp_cli --task ... (any command)"""
import fcntl, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
f = open(os.path.join(ROOT, "outputs", ".engine.lock"), "w")
t0 = time.time()
fcntl.flock(f, fcntl.LOCK_EX)
w = time.time() - t0
if w > 1:
    print("[gpu_run] waited %.0f s for the engine" % w, file=sys.stderr)
try:
    sys.exit(subprocess.call(sys.argv[1:]))
finally:
    fcntl.flock(f, fcntl.LOCK_UN)
