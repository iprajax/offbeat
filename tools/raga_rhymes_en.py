"""Build lab/data/rhymes_en.txt for the lyric lab: common English words with their rhyme part and syllable count.

  uv run --python 3.12 --with cmudict --with wordfreq python tools/raga_rhymes_en.py [N]

Takes the N most frequent English words (wordfreq, default 15000) that the CMU Pronouncing Dictionary knows, drops
proper names (/usr/share/dict/propernames) and a short list of slurs, and writes one line per word:
  word <TAB> rhyme part (ARPAbet from the last stressed vowel, stress marks removed) <TAB> syllables
Sources: CMUdict (BSD-2-Clause), wordfreq word ranks (code Apache-2.0, data CC BY-SA 4.0). Run once; the server only
reads the text file.
"""
import os, re, sys

import cmudict
import wordfreq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "lab", "data", "rhymes_en.txt")
BLOCK = {"nigga", "nigger", "niggas", "faggot", "fag", "retard", "retarded", "spic", "chink", "kike", "tranny",
         "cunt", "whore", "slut", "rape", "raped", "rapist"}


def rhyme_part(phones):
    idx = [i for i, p in enumerate(phones) if p[-1] == "1"]
    if not idx:
        idx = [i for i, p in enumerate(phones) if p[-1] == "2"]
    if not idx:
        idx = [i for i, p in enumerate(phones) if p[-1].isdigit()]
    if not idx:
        return None
    return " ".join(re.sub(r"\d", "", p) for p in phones[idx[-1]:])


def main(argv):
    n = int(argv[1]) if len(argv) > 1 else 15000
    d = cmudict.dict()
    names = set()
    try:
        with open("/usr/share/dict/propernames") as f:
            names = {w.strip().lower() for w in f}
    except OSError:
        pass
    rows, seen = [], set()
    for w in wordfreq.top_n_list("en", n * 2):
        if len(rows) >= n:
            break
        if not re.fullmatch(r"[a-z]+'?[a-z]*", w) or w in seen or w in BLOCK or w in names:
            continue
        if len(w) == 1 and w not in ("a", "i"):
            continue
        prons = d.get(w)
        if not prons:
            continue
        ph = prons[0]
        rp = rhyme_part(ph)
        if not rp:
            continue
        syl = sum(1 for p in ph if p[-1].isdigit())
        rows.append("%s\t%s\t%d" % (w, rp, syl))
        seen.add(w)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# English rhyme list for lab/lyriclab.py: word, rhyme part (CMUdict ARPAbet from the last stressed "
                "vowel), syllables. Built by tools/raga_rhymes_en.py from CMUdict (BSD-2-Clause) and wordfreq ranks "
                "(CC BY-SA 4.0).\n")
        f.write("\n".join(rows) + "\n")
    print("wrote %d words to %s" % (len(rows), OUT))


if __name__ == "__main__":
    main(sys.argv)
