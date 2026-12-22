"""Groove transplant from the command line: rebuild a song's drums and bass on a reference groove (step grids +
swing + mix balance measured by analyze_track.py), keep its vocal and melodic stems, master the result.

  python3 tools/groove_beat.py <reference analysis.json | template id> <song id> <out.wav>
                               [--kit synth] [--offset auto] [--seed 1] [--swing 0.59] [--humanize 5] [--no-bass]

Nothing from the reference recording is used: only its rhythm template and balance. The engine lives in
lab/kits.py (`build_groove`), shared with the studio's `groove` job; this is a thin wrapper. No model runs here
(the song must already have stems), so it needs no engine lock. `--offset auto` (default) locks the new beat to the
song's own kick; give seconds (the old tool used 1.4) to force the score-to-audio offset instead.
"""
import argparse, json, os, shutil, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio  # noqa: E402,F401  (hands its score timing to the lab modules)
from lab import kits  # noqa: E402

step_pos, root_hz, build = kits.step_pos, kits.root_hz, kits.build_groove       # old names, still importable


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ref", help="analysis.json of the reference, or a template id (song:<id>, genre:<slug>, analysis:<folder>)")
    ap.add_argument("song", help="library song id (needs stems)")
    ap.add_argument("out", help="output wav")
    ap.add_argument("--kit", default="synth")
    ap.add_argument("--offset", default="auto")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--swing", type=float, default=None)
    ap.add_argument("--humanize", type=float, default=5.0)
    ap.add_argument("--no-bass", action="store_true", help="keep the song's own bass stem instead of a new bass line")
    ap.add_argument("--no-master", action="store_true")
    a = ap.parse_args()
    d = os.path.join(kits.SONGS, a.song)
    meta = json.load(open(os.path.join(d, "meta.json")))
    work = tempfile.mkdtemp(prefix="groove-")
    try:
        res = kits.build_groove(d, meta, kits.load_template(a.ref), kits.load_kit(a.kit), os.path.abspath(a.out), work,
                                bass=not a.no_bass, swing=a.swing, humanize=a.humanize, master=not a.no_master, seed=a.seed,
                                offset=None if a.offset == "auto" else float(a.offset))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(res["info"]))
    print(json.dumps(res["groove_score"]))
