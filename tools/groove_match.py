"""Score how close a song's groove is to a reference analysis (0-100), from analyze_track.py outputs.
  python3 tools/groove_match.py <reference analysis.json> <candidate analysis.json> [...]
The scoring itself lives in lab/kits.py (`match`), shared with the studio's `groove` job."""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lab import kits  # noqa: E402

match, tag_score = kits.match, kits.tag_score          # kept under their old names for callers of this module


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    ref = json.load(open(sys.argv[1]))
    for p in sys.argv[2:]:
        c = json.load(open(p))
        print(json.dumps({"song": c["title"], **match(ref, c), "bpm": c["groove"].get("bpm"),
                          "offbeat": c["groove"].get("offbeat_position"), "kick_pat": c["groove"].get("kick", {}).get("pattern"),
                          "bass_pat": c["groove"].get("bass", {}).get("pattern")}))
