"""Automatic take checks for OffBeat (stdlib only).

Signals: meters (true peak, clipping), duration vs the score plan, abrupt ending, long internal silence,
vocal level per section (is anything sung?), lyric match (ASR on the separated vocal vs the intended lyrics),
and syllable loops (runs of a repeated word/phrase in the timed transcript).

Tested locally: exact-repeat detection on YuE2 semantic tokens does NOT separate a looping take from a good one
(codec tokens never repeat exactly), so loops are found from the timed transcript instead.
Scores sort and flag takes; they never delete anything.
"""
import difflib, re, unicodedata

SUNG = ("verse", "chorus", "pre-chorus", "prechorus", "bridge", "hook", "refrain", "rap")


def _fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return s


_DEV_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o",
          "औ": "au"}
_DEV_M = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
          "ं": "n", "ँ": "n", "ः": "h", "्": ""}
_DEV_C = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
                  "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l".split()))
_DEV_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f"}     # letter + nukta, as people romanise it (ladka)
_NASAL = "ंँ"
_GURMUKHI = {**{c: c - 0x100 for c in range(0x0A01, 0x0A66)}, 0x0A70: 0x0902, 0x0A71: None}      # same layout, one block up


def _sing_word(word):
    """One Hindi word as people type it in Latin letters: sapne, dhadkan, mein, teri."""
    sounds = []                              # [consonant or "", vowel or "", nasal]; "\0" marks an inherent a
    chars = list(unicodedata.normalize("NFC", word))
    for i, c in enumerate(chars):
        if c in _DEV_C:
            sounds.append([_DEV_NUKTA.get(c, _DEV_C[c]) if chars[i + 1:i + 2] == ["़"] else _DEV_C[c], "\0", ""])
        elif c in _DEV_V:
            glide = "y" if c == "ए" and sounds and sounds[-1][1] else ""             # naye, liye
            sounds.append([glide, _DEV_V[c], ""])
        elif c in _DEV_M and sounds:
            if c in _NASAL:
                sounds[-1][2] = "n"
            elif c == "ः":
                sounds[-1][2] = "h"
            else:
                sounds[-1][1] = _DEV_M[c]
    last = len(sounds) - 1
    for i in range(last, 0, -1):             # the inherent a is silent at the end and between two voiced syllables
        if sounds[i][1] != "\0" or sounds[i][2]:
            continue
        joined = not sounds[i - 1][1]        # krishna, chandra keep theirs
        if i == last:
            if not (joined and sounds[i][0] in ("y", "r", "v", "n")):
                sounds[i][1] = ""
        elif not joined and not sounds[i - 1][2] and sounds[i + 1][0] and sounds[i + 1][1]:
            sounds[i][1] = ""
    out = ""
    for i, (con, vow, nasal) in enumerate(sounds):
        after = sounds[i + 1] if i < last else ["", "", ""]
        if vow == "\0":
            vow = "e" if i < last and after[0] == "h" and not after[1] else "a"      # rehta, pehle, yeh
        elif vow == "ee" and after[0] == "y":
            vow = "i"
        elif i == last and not nasal:
            vow = {"aa": "a", "ee": "i", "oo": "u"}.get(vow, vow)
        elif nasal == "n":
            vow = {"ee": "i", "e": "ei" if i == last else "e"}.get(vow, vow)         # nahin, mein
        if nasal == "n" and after[0][:1] in ("p", "b", "m") and after[0]:
            nasal = "m"
        out += con + vow + nasal
    return re.sub(r"([bcdgjkpt])h(?=\1h)", r"\1", out.replace("jn", "gy"))        # akkh, not akhkh


def romanise(text):
    """Hindi or Punjabi lyrics in the Latin spelling people sing from; everything else stays as it is."""
    text = re.sub("ੱ(.)", r"\1੍\1", text).translate(_GURMUKHI)
    text = text.replace("ॐ", "ओम").replace("।", ".")
    return re.sub("[ऀ-ॣ॰-ॿ]+", lambda m: _sing_word(m.group(0)), text)


def phonetic(text):
    """Loose romanised-phonetic key: tolerant of ASR spelling for Sanskrit/Hindi/English singing."""
    s = _fold(romanise(text or ""))
    s = re.sub(r"\[[^\]]*\]", " ", s)          # section tags
    s = re.sub(r"[^a-z\s]", " ", s)
    rules = [("sh", "s"), ("ch", "c"), ("ph", "f"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("gh", "g"), ("kh", "k"),
             ("jh", "j"), ("w", "v"), ("ee", "i"), ("oo", "u"), ("aa", "a"), ("ri", "r"), ("ru", "r"), ("y", "i"),
             ("z", "s"), ("q", "k"), ("x", "ks")]
    for a, b in rules:
        s = s.replace(a, b)
    s = re.sub(r"h", "", s)
    s = re.sub(r"(.)\1+", r"\1", s)              # doubled letters
    return re.sub(r"\s+", " ", s).strip()


def lyric_lines(lyrics):
    out, sec = [], None
    for line in (lyrics or "").splitlines():
        t = line.strip()
        m = re.match(r"^\[([^\]]+)\]$", t)
        if m:
            sec = m.group(1).strip().lower()
        elif t:
            out.append((sec, t))
    return out


def lyric_match(intended, heard):
    """0..100: how much of the intended lyric (phonetic) is present in what was heard, in order."""
    a = phonetic(" ".join(t for _, t in lyric_lines(intended)))
    b = phonetic(heard)
    if not a:
        return None
    if not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    matched = sum(bl.size for bl in sm.get_matching_blocks())
    return round(100.0 * matched / max(1, len(a)), 1)


def clean_words(words, min_run=8, max_spacing=0.15):
    """Drop ASR hallucination runs: the same token repeated many times at machine-gun spacing (< 0.15 s per word),
    which the ASR emits over instrumental passages. Real sung syllables are slower."""
    toks = [phonetic(w["word"]) for w in words]
    keep = [True] * len(words)
    i = 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and toks[j + 1] == toks[i] and toks[i]:
            j += 1
        n = j - i + 1
        if n >= min_run:
            span = words[j]["t1"] - words[i]["t0"]
            if span / n < max_spacing:
                for k in range(i, j + 1):
                    keep[k] = False
        i = j + 1
    return [w for w, k in zip(words, keep) if k]


def lyric_repeats(lyrics):
    """Phonetic phrases the writer repeats on purpose (e.g. 'ha u ha u ha u') -> max consecutive count."""
    toks = phonetic(" ".join(t for _, t in lyric_lines(lyrics))).split()
    rep = {}
    for g in (1, 2, 3):
        for i in range(len(toks) - g + 1):
            gram = toks[i:i + g]
            k = 1
            while toks[i + k * g:i + (k + 1) * g] == gram:
                k += 1
            key = " ".join(gram)
            rep[key] = max(rep.get(key, 1), k)
    return rep


def _allowed_count(phrase, allowed):
    best = 0
    for p, n in allowed.items():
        if p == phrase or difflib.SequenceMatcher(None, p, phrase).ratio() >= 0.75:
            best = max(best, n)
    return best


def find_loops(words, min_run=5, max_gram=3, allowed=None, after=0.0, min_span=4.0, max_pause=3.0):
    """Runs where the same 1..3-word phrase repeats >= min_run times in a row for >= min_span seconds, outside
    phrases the lyrics repeat on purpose and after the first sung section. words: [{word,t0,t1}]. A stuck singer does
    not pause: "Mmm" hummed now and then through an interlude is not a loop."""
    toks = [phonetic(w["word"]) for w in words]
    loops, i = [], 0
    while i < len(toks):
        best = None
        for g in range(1, max_gram + 1):
            if i + g > len(toks):
                break
            gram = toks[i:i + g]
            if not all(gram):
                continue
            k = 1
            while toks[i + k * g:i + (k + 1) * g] == gram and words[i + k * g]["t0"] - words[i + k * g - 1]["t1"] <= max_pause:
                k += 1
            if k >= min_run and (best is None or k * g > best[1] * best[0]):
                best = (g, k)
        if best:
            g, k = best
            end = i + g * k - 1
            phrase = " ".join(toks[i:i + g])
            span = words[end]["t1"] - words[i]["t0"]
            limit = 2 * _allowed_count(phrase, allowed or {}) + 1 if allowed else 0
            if k > max(limit, min_run - 1) and words[i]["t0"] >= after - 1 and span >= min_span:
                loops.append({"t0": words[i]["t0"], "t1": words[end]["t1"],
                              "phrase": " ".join(w["word"] for w in words[i:i + g]), "repeats": k})
            i = end + 1
        else:
            i += 1
    return loops


def words_from_aligner(raw, sr):
    out = []
    for w in raw or []:
        try:
            out.append({"word": w["word"], "t0": round(w["start_sample"] / float(sr), 2),
                        "t1": round(w["end_sample"] / float(sr), 2)})
        except Exception:
            continue
    return out


def line_timings(lyrics, words):
    """Map each intended lyric line to a start time by aligning phonetic words in order (for the lyric timeline)."""
    lines = lyric_lines(lyrics)
    heard = [(phonetic(w["word"]), w) for w in words if phonetic(w["word"])]
    flat = []
    for li, (_, text) in enumerate(lines):
        for tok in phonetic(text).split():
            flat.append((tok, li))
    if not flat or not heard:
        return [{"line": t, "section": s, "t": None} for s, t in lines]
    sm = difflib.SequenceMatcher(None, [f[0] for f in flat], [h[0] for h in heard], autojunk=False)
    times = {}
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            times.setdefault(flat[a + k][1], []).append(heard[b + k][1]["t0"])
    # the aligner may put a line's first word seconds early, in the break before it: start where the words run on
    first = {li: next((t for t, after in zip(ts, ts[1:]) if after - t <= 4), ts[-1]) for li, ts in times.items()}
    out = []
    for li, (s, t) in enumerate(lines):
        out.append({"line": t, "section": s, "t": first.get(li)})
    # fill gaps by interpolation so every line can be clicked
    known = [(i, o["t"]) for i, o in enumerate(out) if o["t"] is not None]
    for i, o in enumerate(out):
        if o["t"] is None and known:
            prev = [k for k in known if k[0] < i]
            nxt = [k for k in known if k[0] > i]
            if prev and nxt:
                (i0, t0), (i1, t1) = prev[-1], nxt[0]
                o["t"] = round(t0 + (t1 - t0) * (i - i0) / float(i1 - i0), 2)
                o["estimated"] = True
    return out


def evaluate(meta, meters, expected_seconds, tail_db, silences, vocal_sections, heard_text, words):
    """Combine signals into checks + score. vocal_sections: [{name,t0,t1,db}]"""
    checks = []

    def add(key, ok, msg, weight, level=None):
        checks.append({"key": key, "ok": bool(ok), "level": level or ("ok" if ok else "warn"), "msg": msg, "w": weight})

    dur = meters.get("duration") or 0
    if expected_seconds:
        ratio = dur / float(expected_seconds)
        add("length", ratio >= 0.85, "Length %.0f s of %.0f s planned (%.0f%%)." % (dur, expected_seconds, ratio * 100),
            15, None if ratio >= 0.85 else ("bad" if ratio < 0.6 else "warn"))
    if tail_db is not None:
        add("ending", tail_db < -28, "Ending %s (last second at %.0f dB)." % ("fades out" if tail_db < -28 else "is abrupt", tail_db), 8)
    long_sil = [s for s in silences if s[1] and (s[1] - s[0]) > 4 and s[0] > 3 and s[1] < dur - 3]
    add("silence", not long_sil, "No dropouts." if not long_sil else
        "Dropout%s: %s." % ("s" if len(long_sil) > 1 else "", ", ".join("%.0f–%.0f s" % s for s in long_sil[:3])), 10)
    tp = meters.get("true_peak")
    if tp is not None:
        add("peaks", tp <= -1.0, "True peak %.1f dBTP%s." % (tp, "" if tp <= -1.0 else " (master it before release)"), 4)
    sung = [v for v in vocal_sections if v.get("name", "").split()[0] in SUNG and v.get("db") is not None]
    if sung:
        quiet = [v for v in sung if v["db"] < -42]
        add("vocals", not quiet, "Vocals present in every sung section." if not quiet else
            "Little or no voice in: %s." % ", ".join("%s @%.0fs" % (v["name"], v["t0"]) for v in quiet[:4]), 20,
            None if not quiet else ("bad" if len(quiet) == len(sung) else "warn"))
    words = clean_words(words or [])
    if words and len(words) >= len((heard_text or "").split()) * 0.5:
        heard_text = " ".join(w["word"] for w in words)
    lm = lyric_match(meta.get("lyrics"), heard_text) if meta.get("lyrics") else None
    if lm is not None:
        add("lyrics", lm >= 55, "Lyric match %.0f%% (heard vs written, phonetic)." % lm, 25,
            None if lm >= 55 else ("bad" if lm < 30 else "warn"))
    first_sung = min([v["t0"] for v in sung], default=0.0)
    loops = find_loops(words, allowed=lyric_repeats(meta.get("lyrics")), after=first_sung)
    add("loops", not loops, "No stuck syllables." if not loops else
        "Stuck on “%s” ×%d from %.0f s." % (loops[0]["phrase"], loops[0]["repeats"], loops[0]["t0"]), 18,
        None if not loops else "bad")
    total = sum(c["w"] for c in checks) or 1
    got = sum(c["w"] for c in checks if c["ok"])
    score = round(100.0 * got / total)
    if lm is not None:
        score = round(0.7 * score + 0.3 * lm)
    worst = "bad" if any(c["level"] == "bad" for c in checks) else ("warn" if any(c["level"] == "warn" for c in checks) else "ok")
    fix = None
    if loops:
        fix = {"kind": "loop", "at": max(0.0, loops[0]["t0"] - 1.5)}
    else:
        quiet = [c for c in checks if c["key"] == "vocals" and not c["ok"]]
        if quiet and vocal_sections:
            q = [v for v in sung if v["db"] < -42]
            if q and q[0]["t0"] > 4:
                fix = {"kind": "silent", "at": max(0.0, q[0]["t0"] - 1.0)}
    return {"score": score, "verdict": worst, "checks": checks, "lyric_match": lm, "loops": loops, "fix": fix,
            "clean_words": words}
