"""Add a rendered mix to the library as a child song of <parent> (keeps score/lyrics/sections), print its id.
  python3 tools/import_mix.py <parent id> <mix.wav> <title> [note]"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import songstudio as S  # noqa: E402

if len(sys.argv) < 4:
    raise SystemExit(__doc__)
par, wav, title = sys.argv[1:4]
print(S.derive_song(None, par, wav, title, note=sys.argv[4] if len(sys.argv) > 4 else "", extra={"has_stems": False, "stems": []}))
