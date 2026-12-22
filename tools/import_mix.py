"""Add a rendered mix to the library as a child song of <parent> (keeps score/lyrics/sections), print its id.
  python3 tools/import_mix.py <parent id> <mix.wav> <title> [note]"""
import json, os, shutil, sys, time, random
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audiolab, subprocess
par, wav, title = sys.argv[1], sys.argv[2], sys.argv[3]
note = sys.argv[4] if len(sys.argv) > 4 else ""
pd = os.path.join(ROOT, "outputs", "songs", par)
sid = time.strftime("%Y%m%d-%H%M%S-") + "%04x" % random.randrange(65536)
d = os.path.join(ROOT, "outputs", "songs", sid)
os.makedirs(d)
meta = json.load(open(os.path.join(pd, "meta.json")))
for k in ("has_analysis", "emotion", "qc", "favorite", "rating"):
    meta.pop(k, None)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-ar", "48000", "-c:a", "pcm_s16le", os.path.join(d, "song.wav")], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(d, "song.wav"), "-c:a", "aac", "-b:a", "192k", os.path.join(d, "song.m4a")], check=True)
for f in ("score.abc", "semantic.json", "lyrics.txt"):
    if os.path.exists(os.path.join(pd, f)):
        shutil.copy(os.path.join(pd, f), os.path.join(d, f))
meta.update({"id": sid, "title": title, "parent": par, "kind": "remix", "created": time.time(),
             "duration": round(audiolab.duration(os.path.join(d, "song.wav")), 1), "note": note})
json.dump(meta, open(os.path.join(d, "meta.json"), "w"), ensure_ascii=False, indent=1)
print(sid)
