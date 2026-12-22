"""Reference mastering with Matchering 2.0 (GPL-3.0), run as a subprocess via uv:
   uv run --with matchering python tools/match_master.py <target.wav> <reference.wav> <out.wav>
Matches the target's level, tone and width to the reference; output 24-bit WAV."""
import sys
import matchering as mg

target, reference, out = sys.argv[1:4]
mg.log(print)
mg.process(target=target, reference=reference, results=[mg.pcm24(out)])
print("ok", out)
