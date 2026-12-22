"""Listening notes: a music-understanding model hears the whole song and answers focused questions (genre, instruments,
vocals, mood, structure, production, what works, what does not). Its prose is parsed into fields, and its tempo, key
and instrument claims are checked against the studio's own measurements. Contract: docs/LAB.md section 4;
how-to and measurements: docs/lab/listen.md."""
import os, re, shutil, time

S = None

MODEL_FILE = os.path.join("Audio-Flamingo-GGUF", "music-flamingo-2601-q8_0.gguf")
MODEL_NAME = "Music Flamingo 2601 (Q8, 9.3 GB)"
LICENSE = ("NVIDIA non-commercial licence (see the model card): the notes are analysis text for your own use, "
           "not for publication; they never become part of the audio")
MAX_SECONDS = 20 * 60
# Measured on the M5 Air (docs/lab/listen.md): every question re-encodes and re-reads the song (about 0.17 s per second
# of audio), then the answer is written at about 10 tokens a second.
LOAD_S, PER_QUESTION_S, PER_AUDIO_S, TOKENS_PER_S = 12.0, 3.0, 0.18, 10.0
ASK_TOKENS = 220

# One topic per question, a strict answer shape, and a token cap: the model drifts into long captions otherwise.
QUESTIONS = [
    {"id": "summary", "label": "What is this track, in two sentences?", "max_tokens": 100,
     "instruct": "In two short sentences, say what kind of music this track is and how it feels."},
    {"id": "genre", "label": "What genre is it?", "max_tokens": 90,
     "instruct": "What genre is this track? Answer in exactly three lines.\nPrimary genre: one genre\n"
                 "Sub-genres: up to three, separated by commas\n"
                 "Fusion elements: other styles or traditions blended in, separated by commas, or none"},
    {"id": "mood", "label": "What is the mood?", "max_tokens": 40,
     "instruct": "List up to six single words that describe the mood and emotion of this track, most fitting first, "
                 "separated by commas. Words only."},
    {"id": "instruments", "label": "Which instruments and sounds are in it?", "max_tokens": 90,
     "instruct": "List the instruments and sound sources you hear in this track, most prominent first, separated by "
                 "commas. Names only, no descriptions."},
    {"id": "tempo_key", "label": "What are the tempo, metre, key and rhythmic feel?", "max_tokens": 70,
     "instruct": "Answer in exactly four lines.\nTempo: a number in BPM\nTime signature: beats per bar\n"
                 "Key: tonic and major or minor\nRhythmic feel: a few words"},
    {"id": "vocals", "label": "What are the vocals like?", "max_tokens": 110,
     "instruct": "Describe the vocals in two sentences: who sings (male, female, group), the language, the delivery "
                 "and any processing. If there are no vocals, answer: No vocals."},
    {"id": "structure", "label": "How is the song structured?", "max_tokens": 230,
     "instruct": "This track is {dur} long. List its sections in order, one per line: the start time as "
                 "minutes:seconds, the section name, then a few words on what happens there."},
    {"id": "production", "label": "How good are the production and mix?", "max_tokens": 180,
     "instruct": "Critique the production and mix of this track in four sentences: the low end, the clarity of the "
                 "vocal or lead, the stereo width, and the brightness and loudness."},
    {"id": "strengths", "label": "What works best?", "max_tokens": 120,
     "instruct": "Name the three strongest things about this track, as a producer would. One sentence each, on its "
                 "own line, starting with a dash."},
    {"id": "weaknesses", "label": "What holds it back?", "max_tokens": 120,
     "instruct": "Name the three weakest things about this track, or things that sound unfinished or artificial. "
                 "One sentence each, on its own line, starting with a dash."},
    {"id": "suggestions", "label": "What would improve it?", "max_tokens": 170,
     "instruct": "Give three concrete suggestions that would improve this track: arrangement, mix or performance. "
                 "One sentence each, on its own line, starting with a dash."},
]
QUICK = ("summary", "genre", "mood")
BY_ID = dict((q["id"], q) for q in QUESTIONS)


def register(studio):
    global S
    S = studio


def model_path():
    return os.path.join(S.MODELS, MODEL_FILE)


def CAPS():
    return {"installed": os.path.exists(model_path()), "model": MODEL_NAME, "license": LICENSE,
            "install": "audiocpp_model_manager install music_flamingo_2601_q8_0",
            "limits": "songs up to 20 minutes; one model load answers every question; needs most of this Mac's memory, "
                      "so it waits for other jobs",
            "depths": {"quick": list(QUICK), "full": [q["id"] for q in QUESTIONS]},
            "questions": [{"id": q["id"], "label": q["label"]} for q in QUESTIONS],
            "seconds": {"load": LOAD_S, "per_question_for_a_3_minute_song": round(question_seconds(180, 110))},
            "memory_gb": 16}


# ---- parsing the model's prose ----------------------------------------------------------------------------------------

NONE_WORDS = ("none", "n/a", "na", "nil", "no", "nothing", "not applicable", "unknown", "-", "none.")
_BULLET = re.compile(r"^\s*(?:[-*•–—]+|\d{1,2}[.)])\s*")


def tidy(text):
    """Strip chat leftovers and whitespace; drop a sentence the token cap cut in half (when at least one whole one stays)."""
    t = re.sub(r"<\|[^>]*\|>|</?s>", " ", text or "")
    t = re.sub(u"[\u00a0\u2007\u2009\u202f]", " ", t)            # the model likes no-break spaces and hyphens
    t = re.sub(u"[\u2010\u2011]", "-", t)
    t = "\n".join(l.rstrip() for l in t.replace("\r", "").split("\n")).strip()
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    if t and "\n" not in t and t[-1] not in ".!?\"')" and re.search(r"[.!?]\s", t):
        t = t[:max(m.end() for m in re.finditer(r"[.!?](?=\s)", t))].strip()
    return t


def _clean_item(s, max_words):
    s = re.sub(r"\([^)]*\)", " ", s)                      # parenthetical remarks
    s = re.split(r"\s+[-–—]\s+|:\s", s, maxsplit=1)[0]              # trailing descriptions
    s = re.sub(r"^(?:and|or|with|plus|also|a|an|the|some)\s+", "", s.strip(" .;,*\"'"), flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" .;,*\"'")
    if not s or s.lower() in NONE_WORDS or len(s.split()) > max_words:
        return None
    return s


def split_list(text, max_items=12, max_words=5, lower=False, use_and=True):
    """A comma list, a bulleted list or 'a, b and c' prose -> clean unique items."""
    out, seen = [], set()
    for line in tidy(text).replace(";", ",").split("\n"):
        line = _BULLET.sub("", line)
        for part in re.split(r",|\band\b|/|&" if use_and else r",|/", line):
            item = _clean_item(part, max_words)
            if not item:
                continue
            if lower:
                item = item.lower()
            if item.lower() not in seen:
                seen.add(item.lower())
                out.append(item)
    return out[:max_items]


def split_points(text, max_items=4):
    """Dashed or numbered lines (or, failing that, sentences) -> short points. A last point that the token cap cut
    in half is dropped."""
    lines = [l.strip() for l in (text or "").split("\n") if l.strip()]
    pts = [_BULLET.sub("", l).strip() for l in lines if _BULLET.match(l)]
    if len(pts) < 2:
        flat = " ".join(_BULLET.sub("", l) for l in lines)
        pts = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", flat) if s.strip()]
    out = []
    for pt in pts:
        pt = re.sub(r"^\*\*|\*\*$", "", pt).strip(" -")
        if len(pt) > 3 and pt.lower().strip(".") not in NONE_WORDS and pt not in out:
            out.append(pt)
    ends = [pt[-1] in ".!?)\"'”’" for pt in out]
    if len(out) > 1 and not ends[-1] and all(ends[:-1]):
        out.pop()
    return out[:max_items]


_AMOUNT = r"(?:(\d{1,2}):(\d{2})|(\d+(?:\.\d+)?)\s*(seconds?|minutes?))"
_DURATION = re.compile(r"(?i)(?:\b(?:duration|length|lasts?|runs?)\b[^.\n]{0,40}?%s|%s\s+(?:long\b|in (?:length|duration)))" % (_AMOUNT, _AMOUNT))


def find_duration(text):
    """A stated track length in seconds, or None ('The duration of the piece is 59.99 seconds', 'is 3:25 long')."""
    m = _DURATION.search(text or "")
    if not m:
        return None
    g = [x for x in m.groups()]
    mm, ss, num, unit = g[0:4] if (g[0] or g[2]) else g[4:8]
    if mm:
        return int(mm) * 60.0 + int(ss)
    return float(num) * (60.0 if unit.lower().startswith("min") else 1.0)


def first_sentences(text, n=2):
    """The first n whole sentences of the first paragraph, without the model's habit of reciting the track length."""
    t = tidy(text)
    para = re.split(r"\n\s*\n|\n(?=[A-Z][\w &/]{2,40}:)", t, maxsplit=1)[0].replace("\n", " ")
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'“])", para) if x.strip()]
    whole = [x for x in sents if x[-1] in ".!?\"'”" and not _DURATION.search(x)]
    return " ".join(whole[:n]) if whole else (sents[0] if sents else "")


def fmt_time(seconds):
    return "%d:%02d" % (int(seconds) // 60, int(seconds) % 60)


_STAMP = re.compile(r"^\s*(?:[-*•]\s*)?\[?(\d{1,2}):(\d{2})")


def clean_structure(text, duration=None):
    """-> (text without sections that start after the song has ended, how many were dropped, latest stamp in seconds)."""
    keep, dropped, latest = [], 0, None
    for line in tidy(text).split("\n"):
        m = _STAMP.match(line)
        if m:
            t = int(m.group(1)) * 60 + int(m.group(2))
            latest = t if latest is None else max(latest, t)
            if duration and t >= duration:
                dropped += 1
                continue
        if line.strip():
            keep.append(line.strip())
    return "\n".join(keep), dropped, latest


def _labelled(text, names):
    """Value of a 'Label: value' line whose label matches one of the names (regex alternatives)."""
    m = re.search(r"(?im)^[\s*\-•]*(?:%s)\s*\**\s*[:=\-–]\s*\**\s*(.+?)\s*$" % "|".join(names), text or "")
    return m.group(1).strip() if m else None


def parse_genre(text):
    """-> {"primary": str, "sub": [], "fusion": []} from labelled lines, or from prose when the model ignores the shape."""
    t = tidy(text)
    primary = _labelled(t, [r"primary(?:\s+genre)?", r"main(?:\s+genre)?", r"genre"])
    sub = _labelled(t, [r"sub[\s\-]?genres?", r"secondary(?:\s+genres?)?", r"styles?"])
    fusion = _labelled(t, [r"fusion(?:\s+elements?)?", r"fused\s+with", r"influences?", r"blend(?:ed)?(?:\s+with)?"])
    if primary is None:
        flat = " ".join(t.split())
        m = re.search(r"\b(?:is|as|of)\s+an?\s+([A-Za-z0-9&'/\- ]{3,60}?)\s+(?:track|song|piece|tune|number|composition|instrumental|production)\b", flat)
        if m:
            primary = m.group(1)
        else:
            first = re.split(r"[.\n]", t.strip(), maxsplit=1)[0]
            items = split_list(first, max_items=6)
            if items:
                primary, rest = items[0], items[1:]
                if sub is None and rest:
                    sub = ", ".join(rest)
    p = split_list(primary or "", max_items=4, max_words=6, use_and=False)
    out = {"primary": p[0] if p else "", "sub": split_list(sub or "", max_items=4, use_and=False),
           "fusion": split_list(fusion or "", max_items=4, max_words=7, use_and=False)}
    if len(p) > 1:                                         # "Primary genre: house, deep house"
        out["sub"] = (p[1:] + [x for x in out["sub"] if x.lower() not in [y.lower() for y in p]])[:4]
    low = out["primary"].lower()
    out["sub"] = [x for x in out["sub"] if x.lower() != low]
    out["fusion"] = [x for x in out["fusion"] if x.lower() != low and x.lower() not in [y.lower() for y in out["sub"]]]
    return out


def parse_mood(text):
    v = _labelled(text or "", [r"moods?", r"emotions?"]) or (text or "")
    return split_list(v, max_items=6, max_words=2, lower=True)


def parse_instruments(text):
    v = _labelled(text or "", [r"instruments?(?:\s+and\s+sound\s+sources)?", r"instrumentation"]) or (text or "")
    v = re.sub(r"(?i)^\s*(?:the\s+)?(?:track|song|music|piece)\s+(?:features|includes|contains|uses)\s*:?\s*", "", v.strip())
    v = re.sub(r"(?i)^\s*i\s+(?:can\s+)?hear\s*:?\s*", "", v)
    return split_list(v.rstrip("."), max_items=12, max_words=4, lower=True)


PITCH = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PC_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_KEY_LONG = re.compile(r"\b([A-G])[ \-]?(#|♯|b|♭|sharp|flat)?[ \-]?(major|minor|maj|min)\b")
_KEY_SHORT = re.compile(r"\b([A-G])(#|♯|b|♭)?(m)?\b(?![#♯'’/])")


def parse_key(text, loose=False):
    """'B-flat minor', 'F# major', 'Bbm' -> (pitch class 0-11, 'major' | 'minor' | None), or None.
    loose also accepts a bare tonic ('Key: C', 'Bbm'); use it only on text known to be a key."""
    t = re.sub(u"[\u00a0\u2007\u2009\u202f]", " ", text or "")
    m = _KEY_LONG.search(t)
    mode = None
    if m:
        mode = "minor" if m.group(3).lower().startswith("min") else "major"
    elif loose:
        m = _KEY_SHORT.search(t)
        if m:
            mode = "minor" if m.group(3) else None
    if not m:
        return None
    acc = (m.group(2) or "").lower()
    pc = PITCH[m.group(1)] + (1 if acc in ("#", "♯", "sharp") else -1 if acc in ("b", "♭", "flat") else 0)
    return pc % 12, mode


def key_name(k):
    return "" if not k else PC_NAMES[k[0]] + (" " + k[1] if k[1] else "")


_BPM = re.compile(r"(?<![\d.])(\d{2,3}(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d{2,3}(?:\.\d+)?))?\s*(?:bpm\b|beats\s+per\s+minute)", re.I)
_TEMPO_LABEL = re.compile(r"(?im)\btempo\b[^\n\d]{0,24}?(\d{2,3}(?:\.\d+)?)(?!\s*/)")
_METER = re.compile(r"(?<![\d/:])(\d{1,2})\s*/\s*(2|4|8|16)(?![\d/])")


def find_bpms(text):
    """Every tempo the text states, as floats (a range counts as its middle)."""
    out = []
    for m in _BPM.finditer(text or ""):
        v = float(m.group(1))
        if m.group(2):
            v = (v + float(m.group(2))) / 2.0
        out.append(v)
    if not out:
        out = [float(m.group(1)) for m in _TEMPO_LABEL.finditer(text or "")]
    return [v for v in out if 30 <= v <= 300]


def parse_tempo_key(text):
    """-> {"bpm": float | None, "meter": "4/4" | None, "key": (pc, mode) | None, "feel": str}"""
    t = tidy(text)
    bpms = find_bpms(t)
    kv = _labelled(t, [r"key(?:\s+signature)?", r"musical\s+key"])
    key = parse_key(kv, loose=True) if kv else None
    if key is None:
        key = parse_key(t)
    mv = _labelled(t, [r"time\s+signature", r"met(?:er|re)"]) or t
    mm = _METER.search(mv)
    feel = _labelled(t, [r"rhythmic\s+feel", r"feel", r"groove", r"rhythm"]) or ""
    return {"bpm": bpms[0] if bpms else None, "meter": "%s/%s" % (mm.group(1), mm.group(2)) if mm else None,
            "key": key, "feel": feel.strip(" .")}


def tempo_feel_line(tk):
    parts = []
    if tk.get("bpm"):
        parts.append("%g BPM" % round(tk["bpm"], 1))
    if tk.get("meter"):
        parts.append(tk["meter"])
    if tk.get("key"):
        parts.append(key_name(tk["key"]))
    if tk.get("feel"):
        parts.append(tk["feel"])
    return " · ".join(parts)


# ---- cross-checks against analysis.json -------------------------------------------------------------------------------

STEM_WORDS = [   # first match wins: "bass drum" is drums, "bass guitar" is bass
    ("vocals", r"vocal|voice|singer|singing|choir|chorus|chant|rap|humming|harmonies"),
    ("drums", r"drum|kick|snare|hi-?hat|\bhats?\b|cymbal|percussion|clap|tabla|dhol|conga|bongo|shaker|tambourine|rim|tom|djembe|cajon|808 kick"),
    ("bass", r"bass|\bsub\b|808"),
    ("guitar", r"guitar"),
    ("piano", r"piano|keys\b|keyboard|rhodes|wurlitzer"),
]
STEM_PRESENT_DB, STEM_ABSENT_DB = -40.0, -55.0   # whole-song RMS of the separated stem
TAG_MIN = 0.08
LANGS = ("hindi", "punjabi", "urdu", "english", "sanskrit", "tamil", "telugu", "bengali", "marathi", "gujarati", "spanish",
         "french", "portuguese", "arabic", "korean", "japanese", "mandarin", "chinese", "german", "italian")


def stem_for(instrument):
    low = instrument.lower()
    for stem, pat in STEM_WORDS:
        if re.search(pat, low):
            return stem
    return None


def measured_key(analysis):
    k = (analysis or {}).get("key")
    return parse_key(k, loose=True) if k else None


def check_tempo(claim, measured, where=""):
    if not claim or not measured:
        return None
    c = {"topic": "tempo", "claim": "%g BPM" % round(claim, 1), "measured": "%g BPM" % round(measured, 1), "agrees": False}
    tol = max(2.0, 0.03 * measured)
    if abs(claim - measured) <= tol:
        c["agrees"] = True
    elif abs(claim - 2 * measured) <= 2 * tol:
        c["note"] = "Double-time reading of the same pulse: the notes count twice as fast as the measured beat."
    elif abs(claim - measured / 2.0) <= tol / 2.0 + 1:
        c["note"] = "Half-time reading of the same pulse: the notes count half as fast as the measured beat."
    else:
        c["note"] = "Listening models often guess tempo; the measured value comes from the drum onsets."
    if where:
        c["source"] = where
    return c


def check_key(claim, measured, where=""):
    if not claim or not measured:
        return None
    c = {"topic": "key", "claim": key_name(claim), "measured": key_name(measured), "agrees": False}
    (cp, cm), (mp, mm) = claim, measured
    if cp == mp and (cm == mm or cm is None or mm is None):
        c["agrees"] = True
    elif cp == mp:
        c["note"] = "Same home note, but major against minor."
    elif (cm, mm) == ("major", "minor") and (mp + 3) % 12 == cp:
        c["note"] = "Relative major of the measured key: the same notes, heard from a different home note."
    elif (cm, mm) == ("minor", "major") and (cp + 3) % 12 == mp:
        c["note"] = "Relative minor of the measured key: the same notes, heard from a different home note."
    elif cm == mm and (cp - mp) % 12 in (5, 7):
        c["note"] = ("A fifth away from the measured key: neighbouring keys that share six of their seven notes, an easy "
                     "confusion. The measured key comes from the song's chords; check by ear or with an instrument.")
    else:
        c["note"] = "Different key. The measured key comes from the song's chords; check by ear or with an instrument."
    if where:
        c["source"] = where
    return c


def check_meter(claim, measured):
    if not claim or not measured:
        return None
    c = {"topic": "meter", "claim": claim, "measured": measured, "agrees": claim == measured}
    if not c["agrees"] and set([claim, measured]) == set(["4/4", "2/4"]):
        c["agrees"] = True
        c["note"] = "The transcriber writes a fast 4/4 as 2/4: the same pulse."
    elif not c["agrees"] and set([claim, measured]) in (set(["6/8", "3/4"]), set(["12/8", "4/4"]), set(["6/8", "2/4"])):
        c["note"] = "Related metres: the bar is grouped differently."
    return c


GENERIC_WORDS = ("electric", "electronic", "acoustic", "lead", "leads", "male", "female", "backing", "warm", "deep", "heavy",
                 "soft", "bright", "layered", "sampled", "processed", "sounds", "sound", "line", "lines", "main", "background")


def _tag_evidence(analysis, claim):
    """Best sound-tagger hit whose label names this instrument: (label, score, t) or None."""
    best = None
    words = [re.sub(r"s$", "", w) for w in re.findall(r"[a-z]{4,}", claim.lower()) if w not in GENERIC_WORDS]
    for win in (analysis or {}).get("tags") or []:
        for tg in win.get("tags") or []:
            lab = (tg.get("label") or "").lower()
            if lab in ("music", "musical instrument", "singing", "song"):
                continue
            if any(re.search(r"\b%s" % re.escape(w), lab) for w in words):
                if best is None or tg.get("score", 0) > best[1]:
                    best = (tg.get("label"), tg.get("score", 0), win.get("t", 0))
    return best if best and best[1] >= TAG_MIN else None


def check_instruments(instruments, analysis):
    """-> (checks, unchecked). Stems can confirm or deny vocals, drums, bass, guitar and piano; everything else lands
    in the separator's 'other' stem, so only the sound tagger can back it up (and its silence proves nothing)."""
    levels = (analysis or {}).get("stem_levels") or {}
    checks, unchecked = [], []
    for ins in instruments or []:
        stem = stem_for(ins)
        if stem and levels.get(stem) is not None:
            db = float(levels[stem])
            c = {"topic": "instrument", "claim": ins, "measured": "%s stem at %.1f dB" % (stem, db)}
            if db >= STEM_PRESENT_DB:
                c["agrees"] = True
            elif db < STEM_ABSENT_DB:
                c["agrees"] = False
                c["note"] = ("The separated %s stem is almost silent. Either the notes imagined it, or the separator put it "
                             "in another stem: listen to the stems." % stem)
            else:
                unchecked.append({"claim": ins, "why": "the %s stem is faint (%.1f dB): cannot tell" % (stem, db)})
                continue
            checks.append(c)
            continue
        ev = _tag_evidence(analysis, ins)
        other = levels.get("other")
        if ev:
            checks.append({"topic": "instrument", "claim": ins, "agrees": True,
                           "measured": "sound tagger heard %s (%.2f at %s)" % (ev[0], ev[1], fmt_time(ev[2]))})
        elif not stem and other is not None and float(other) < STEM_ABSENT_DB:
            checks.append({"topic": "instrument", "claim": ins, "agrees": False,
                           "measured": "everything besides vocals, drums, bass, guitar and piano is at %.1f dB" % float(other),
                           "note": "The separator found almost nothing that is not vocals, drums, bass, guitar or piano."})
        elif not stem and other is not None:
            unchecked.append({"claim": ins, "why": "shares the 'other' stem (%.1f dB) with everything that is not vocals, drums, "
                                                    "bass, guitar or piano: it cannot be told apart there" % float(other)})
        else:
            unchecked.append({"claim": ins, "why": "no separate stem or tag for it"})
    return checks, unchecked


def check_vocals(vocals_text, analysis, meta):
    out = []
    if not vocals_text:
        return out
    low = vocals_text.lower()
    db = ((analysis or {}).get("stem_levels") or {}).get("vocals")
    none = bool(re.search(r"\bno vocals?\b|\binstrumental\b|\bwithout vocals\b|\bno sing", low))
    if db is not None:
        c = {"topic": "vocals", "claim": "no vocals" if none else "vocals present", "measured": "vocal stem at %.1f dB" % db}
        if none:
            c["agrees"] = db < -35
        else:
            c["agrees"] = db >= STEM_ABSENT_DB
        if not c["agrees"]:
            c["note"] = "The vocal separator disagrees with the notes about whether anyone sings."
        out.append(c)
    lang = ((meta or {}).get("language") or "").lower()
    said = [l for l in LANGS if re.search(r"\b%s\b" % l, low)]
    if lang in LANGS and said and not none:
        c = {"topic": "language", "claim": ", ".join(said), "measured": "lyrics were written in %s" % lang, "agrees": lang in said}
        if not c["agrees"]:
            c["note"] = "Related languages are easy to confuse by ear; the measured value is the song's own setting."
        out.append(c)
    return out


_MIX_NOUN = r"\b(?:mix|master|production|top end|high end|highs|treble|sound|tonal balance)\b"
_STEREO_NOUN = r"\b(?:stereo|image|imaging|sound ?stage|field)\b"
PROD_CLAIMS = [   # (what is measured, the claim, the words that make it, a word that must share the sentence)
    ("top", "dull top end", r"\bdull\b|muffled|lacks? (?:\w+ )?(?:air|brightness|sparkle|top end|high end)|could be brighter", None),
    ("top", "bright top end", r"\bbright\b|\bcrisp\b|\bairy\b|sparkl", _MIX_NOUN),
    ("width", "narrow stereo image", r"\bnarrow\b|\bmono\b|lacks? (?:\w+ )?(?:width|stereo)", _STEREO_NOUN),
    ("width", "wide stereo image", r"\bwide\b|expansive|immersive|spacious", _STEREO_NOUN),
    ("dynamics", "heavily compressed", r"over-?compress|heavily compress|very compress|squash|brick-?wall|"
                                       r"(?:little|no|limited|lacks?(?: \w+){0,2}) dynamic", None),
    ("dynamics", "dynamic, not squashed", r"(?:good|wide|healthy|plenty of|strong|ample) dynamic|room to breathe|"
                                          r"(?:track|mix|music) to breathe|plenty of headroom", None),
]


def check_production(texts, analysis):
    """Mix claims the meters can speak to: brightness, stereo width, compression. Only clear contradictions disagree.
    A claim counts when its words and the thing they describe share a sentence ('a clean, bright mix', not 'bright
    synth lines'); the first claim on a subject wins over a later one that contradicts it."""
    m = (analysis or {}).get("meters") or {}
    bands = m.get("bands") or []
    sents = []
    for t in texts:
        sents += [x.lower() for x in re.split(r"(?<=[.!?])\s+|\n", tidy(t or "")) if x.strip()]
    out, seen = [], set()
    for sent in sents:
        for what, claim, pat, noun in PROD_CLAIMS:
            if claim in seen or not re.search(pat, sent) or (noun and not re.search(noun, sent)):
                continue
            seen.add(claim)
            c = None
            if what == "top" and len(bands) >= 6 and bands[3] is not None and bands[5] is not None:
                gap = bands[3] - bands[5]
                state = "dull" if gap > 11 else ("bright" if gap < 5 else "balanced")
                c = {"measured": "highs sit %.1f dB under the mids (%s)" % (gap, state),
                     "agrees": not ((claim.startswith("bright") and state == "dull") or (claim.startswith("dull") and state == "bright"))}
            elif what == "width" and m.get("corr_mean") is not None:
                cm = m["corr_mean"]
                state = "wide" if cm < 0.5 else ("narrow" if cm > 0.85 else "moderate")
                c = {"measured": "left/right correlation %.2f (%s)" % (cm, state),
                     "agrees": not ((claim.startswith("wide") and state == "narrow") or (claim.startswith("narrow") and state == "wide"))}
            elif what == "dynamics" and m.get("plr") is not None:
                plr = m["plr"]
                state = "squashed" if plr < 8 else ("dynamic" if plr > 11 else "moderate")
                c = {"measured": "peak-to-loudness ratio %.1f dB at %s LUFS (%s)" % (plr, m.get("lufs"), state),
                     "agrees": not ((claim.startswith("heavily") and state == "dynamic") or (claim.startswith("dynamic") and state == "squashed"))}
            if c:
                c.update({"topic": "production", "claim": claim})
                if not c["agrees"]:
                    c["note"] = "The meters point the other way. Listening models tend to give stock mix comments."
                out.append(c)
    return out


INSTRUMENT_TAGS = ("sitar", "tabla", "violin", "fiddle", "cello", "double bass", "flute", "piano", "organ", "guitar", "banjo",
                   "mandolin", "harp", "trumpet", "saxophone", "trombone", "clarinet", "harmonica", "accordion", "harmonium",
                   "drum kit", "cymbal", "tambourine", "synthesizer", "harpsichord", "marimba", "xylophone", "steelpan",
                   "didgeridoo", "bagpipes", "ukulele", "zither", "theremin", "singing bowl", "string section", "brass instrument",
                   "bowed string", "plucked string", "choir", "rapping", "beatboxing", "whistling", "shehnai", "dhol", "bansuri")
MISSED_TAG_MIN, MISSED_STEM_DB = 0.2, -30.0


def check_missed(instruments, vocals_text, analysis):
    """What the measurements found that the notes never mention: a loud separated stem, or a confident instrument tag."""
    out = []
    said = " ".join(instruments or []).lower() + " " + (vocals_text or "").lower()
    stems_said = set(x for x in (stem_for(i) for i in instruments or []) if x)
    if vocals_text and not re.search(r"\bno vocals?\b|\binstrumental\b", vocals_text.lower()):
        stems_said.add("vocals")
    levels = (analysis or {}).get("stem_levels") or {}
    for stem in ("vocals", "drums", "bass", "guitar", "piano"):
        db = levels.get(stem)
        if db is not None and float(db) >= MISSED_STEM_DB and stem not in stems_said and instruments:
            out.append({"topic": "missed", "claim": "nothing about %s" % stem, "agrees": False,
                        "measured": "%s stem at %.1f dB" % (stem, float(db)),
                        "note": "The separator found a clear %s part that the notes never mention." % stem})
    best = {}
    for win in (analysis or {}).get("tags") or []:
        for tg in win.get("tags") or []:
            lab = (tg.get("label") or "").lower()
            if tg.get("score", 0) >= MISSED_TAG_MIN and any(w in lab for w in INSTRUMENT_TAGS):
                if lab not in best or tg["score"] > best[lab][0]:
                    best[lab] = (tg["score"], win.get("t", 0), tg.get("label"))
    for lab in sorted(best, key=lambda k: -best[k][0]):
        words = [w for w in re.findall(r"[a-z]{4,}", lab) if w not in ("instrument", "musical", "music")]
        # "synth pads" covers Synthesizer: compare on the first five letters
        if instruments and not any(w[:5] in said for w in words) and (stem_for(lab) is None or stem_for(lab) not in stems_said):
            sc, t, name = best[lab]
            out.append({"topic": "missed", "claim": "nothing about %s" % name.lower(), "agrees": False,
                        "measured": "sound tagger heard %s (%.2f at %s)" % (name, sc, fmt_time(t)),
                        "note": "The tagger is confident about this sound and the notes never mention it."})
    return out


def cross_check(notes, raw, analysis, meta, duration=None):
    """Compare what the notes claim with analysis.json (and the song's length). Returns (checks, unchecked)."""
    checks, unchecked = [], []
    if duration:
        said = [(find_duration(raw.get(k) or ""), k) for k in raw]
        said = [(v, k) for v, k in said if v]
        if said:
            v = said[0][0]
            checks.append({"topic": "duration", "claim": "%s long" % fmt_time(v), "measured": "%s long" % fmt_time(duration),
                           "agrees": abs(v - duration) <= max(3.0, 0.05 * duration)})
            if not checks[-1]["agrees"]:
                checks[-1]["note"] = "The model does not know how long the song is: treat its timings as guesses."
        _, dropped, latest = clean_structure(raw.get("structure") or "", duration)
        if latest is not None:
            c = {"topic": "structure", "claim": "sections up to %s" % fmt_time(latest), "measured": "the song ends at %s" % fmt_time(duration),
                 "agrees": dropped == 0}
            if dropped:
                c["note"] = ("%d listed section%s start after the song has ended and were removed: the timeline is partly invented."
                             % (dropped, "" if dropped == 1 else "s"))
            checks.append(c)
    if not analysis:
        return checks, [{"claim": "tempo, key, instruments", "why": "this song has no analysis yet: run the emotion map first"}]
    groove = analysis.get("groove") or {}
    bpm = groove.get("bpm") or analysis.get("score_tempo")
    mkey = measured_key(analysis)
    seen_b, seen_k = set(), set()
    for qid in ["tempo_key"] + [k for k in raw if k != "tempo_key"]:
        text = raw.get(qid) or ""
        label = BY_ID[qid]["label"] if qid in BY_ID else qid
        for v in find_bpms(text):
            if round(v) not in seen_b:
                seen_b.add(round(v))
                c = check_tempo(v, bpm, label)
                if c:
                    checks.append(c)
        k = parse_tempo_key(text)["key"] if qid == "tempo_key" else parse_key(text)
        if k and k not in seen_k:
            seen_k.add(k)
            c = check_key(k, mkey, label)
            if c:
                checks.append(c)
    tk = parse_tempo_key(raw.get("tempo_key") or "")
    c = check_meter(tk.get("meter"), analysis.get("meter") or groove.get("meter"))
    if c:
        checks.append(c)
    ic, iu = check_instruments(notes.get("instruments"), analysis)
    checks += ic
    unchecked += iu
    checks += check_vocals(notes.get("vocals") or "", analysis, meta)
    checks += check_missed(notes.get("instruments"), notes.get("vocals") or "", analysis)
    checks += check_production([raw.get(k) for k in ("production", "strengths", "weaknesses", "summary")], analysis)
    return checks, unchecked


def build_notes(raw, analysis=None, meta=None, duration=None):
    """raw {question id: answer} -> the structured notes (pure: no model, no files)."""
    tk = parse_tempo_key(raw.get("tempo_key") or "")
    if not raw.get("tempo_key"):
        # quick notes: take tempo and key from wherever the model mentioned them
        blob = " ".join(raw.get(k) or "" for k in raw)
        b = find_bpms(blob)
        tk = {"bpm": b[0] if b else None, "meter": None, "key": parse_key(blob), "feel": ""}
    notes = {"summary": first_sentences(raw.get("summary") or ""),
             "genre": parse_genre(raw.get("genre") or ""),
             "tempo_feel": tempo_feel_line(tk),
             "instruments": parse_instruments(raw.get("instruments") or ""),
             "vocals": first_sentences(raw.get("vocals") or "", 3),
             "mood": parse_mood(raw.get("mood") or ""),
             "structure": clean_structure(raw.get("structure") or "", duration)[0],
             "production": tidy(raw.get("production") or ""),
             "strengths": split_points(raw.get("strengths") or ""),
             "weaknesses": split_points(raw.get("weaknesses") or ""),
             "suggestions": split_points(raw.get("suggestions") or "")}
    notes["claims"] = {"bpm": tk.get("bpm"), "meter": tk.get("meter"), "key": key_name(tk.get("key")) or None}
    notes["checks"], notes["unchecked"] = cross_check(notes, raw, analysis, meta, duration)
    return notes


# ---- running the model --------------------------------------------------------------------------------------------------

def parse_answers(log_text, ids):
    """Pull each request's text out of the engine log of a --request-sequence run -> {id: answer}."""
    out = {}
    blocks = re.split(r"(?m)^request_id=", log_text)
    for b in blocks[1:]:
        rid, _, rest = b.partition("\n")
        rid = rid.strip()
        m = re.search(r"(?ms)^text_output=(.*?)(?=^(?:request_index=|request_id=|metrics\[|metrics\.|\[TIMING|audio_out|"
                      r"custom_schema_output=|family=|task=|mode=|session\.|ggml_)|\Z)", rest)
        if m and rid in ids:
            out[rid] = tidy(m.group(1))
    return out


def _tracker(job, plan, labels):
    """Stage tracker that also names the question being answered (the engine prints request_index=N when N is done)."""
    class Parts(S.Tracker):
        def line(self, text):
            if text.startswith("mode=") and labels:
                job.detail = "question 1 of %d · %s" % (len(labels), labels[0])
            m = re.match(r"request_index=(\d+)", text)
            if m and int(m.group(1)) + 1 < len(labels):
                k = int(m.group(1)) + 1
                job.detail = "question %d of %d · %s" % (k + 1, len(labels), labels[k])
            S.Tracker.line(self, text)
    return Parts(job, plan)


def _prepare(job, sid):
    d, meta, _, _ = S.load_song(sid)
    src = os.path.join(d, "song.wav")
    if not os.path.exists(src):
        raise ValueError("this song has no audio")
    if not os.path.exists(model_path()):
        raise RuntimeError("the listening model is not installed (audiocpp_model_manager install music_flamingo_2601_q8_0)")
    dur = S.audiolab.duration(src)
    if dur > MAX_SECONDS:
        raise ValueError("the listening model takes songs up to 20 minutes; this one is %.0f minutes" % (dur / 60.0))
    work = os.path.join(S.SONGS, ".work-" + job.id)
    os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, "song16.wav")
    r = S.audiolab._run(["-y", "-i", src, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav])
    if r.returncode != 0 or not os.path.exists(wav):
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("could not decode the song: " + r.stderr[-300:])
    return d, meta, dur, work, wav


def ask_model(job, wav, items, work, log_path, label="Listening"):
    """items [{"id", "instruct", "max_tokens"}] -> {id: answer}; one model load for all of them.
    The engine takes the questions as a JSON array of requests (--request-sequence): each names its own audio file."""
    seq = [{"id": it["id"], "audio": wav, "options": {"instruct": it["instruct"], "max_tokens": str(int(it["max_tokens"]))}}
           for it in items]
    seq_path = os.path.join(work, "questions.json")
    S.write_json(seq_path, seq)
    if os.path.exists(log_path):
        os.remove(log_path)          # one run per log: the answers are read back from it
    S.run_cli(job, S.tool_args("audio_flamingo", model_path(), "asr") + ["--request-sequence", seq_path], label, log_path)
    with open(log_path, encoding="utf-8", errors="replace") as f:
        return parse_answers(f.read(), set(it["id"] for it in items))


def question_seconds(dur, max_tokens):
    """Expected seconds for one question: the model re-reads the whole song each time, then writes at TOKENS_PER_S."""
    return PER_QUESTION_S + dur * PER_AUDIO_S + 0.6 * max_tokens / TOKENS_PER_S


def spoken_length(dur):
    m, sec = int(dur) // 60, int(dur) % 60
    return ("%d minute%s %d seconds" % (m, "" if m == 1 else "s", sec)) if m else "%d seconds" % sec


def _notes_path(d):
    return os.path.join(d, "listen.json")


def _add_tool(d, key, listen=None):
    """Read-modify-write of meta.json touching only tools_used and listen."""
    mp = os.path.join(d, "meta.json")
    meta = S.read_json(mp)
    if meta is None:
        return
    if key not in (meta.get("tools_used") or []):
        meta["tools_used"] = (meta.get("tools_used") or []) + [key]
    if listen is not None:
        meta["listen"] = listen
    S.write_json(mp, meta)


def job_listen(job):
    p = job.params
    sid = p.get("song") or ""
    depth = (p.get("depth") or "full").lower()
    if depth not in ("quick", "full"):
        raise ValueError("depth must be quick or full")
    d, meta, dur, work, wav = _prepare(job, sid)
    try:
        items = [dict(q, instruct=q["instruct"].replace("{dur}", spoken_length(dur)))
                 for q in QUESTIONS if depth == "full" or q["id"] in QUICK]
        job.tracker = _tracker(job, [["Loading the listening model", LOAD_S, "mode=offline"],
                                     ["Listening", sum(question_seconds(dur, q["max_tokens"]) for q in items), "__run_end__ Listening"],
                                     ["Checking against the measurements", 2, None]], [q["id"].replace("_", " and ") for q in items])
        t0 = time.time()
        raw = ask_model(job, wav, items, work, os.path.join(d, "listen.log"))
        took = time.time() - t0
        if not any(raw.values()):
            raise RuntimeError("the listening model returned no text")
        analysis = S.read_json(os.path.join(d, "analysis.json"))
        notes = build_notes(raw, analysis, meta, dur)
        old = S.read_json(_notes_path(d), {}) or {}
        out = {"model": MODEL_NAME, "license": LICENSE, "created": time.time(), "depth": depth, "song": sid,
               "duration": round(dur, 1), "seconds": round(took, 1)}
        out.update(notes)
        out["raw"] = dict((BY_ID[k]["label"], raw.get(k, "")) for k in [q["id"] for q in items])
        out["raw_by_id"] = raw
        out["prompts"] = dict((q["label"], q["instruct"]) for q in items)
        out["has_analysis"] = bool(analysis)
        out["qa"] = old.get("qa") or []
        S.write_json(_notes_path(d), out)
        _add_tool(d, "music_flamingo", {"genre": out["genre"], "mood": out["mood"], "summary": out["summary"]})
        bad = [c for c in out["checks"] if c.get("agrees") is False]
        job.result = {"song": sid, "depth": depth, "genre": out["genre"], "mood": out["mood"], "summary": out["summary"],
                      "checks": len(out["checks"]), "disagreements": len(bad), "seconds": out["seconds"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def job_ask(job):
    p = job.params
    sid = p.get("song") or ""
    q = re.sub(r"\s+", " ", (p.get("question") or "")).strip()
    if not q:
        raise ValueError("type a question about the song")
    if len(q) > 300:
        raise ValueError("keep the question under 300 characters")
    d, meta, dur, work, wav = _prepare(job, sid)
    try:
        job.tracker = _tracker(job, [["Loading the listening model", LOAD_S, "mode=offline"],
                                     ["Answering", question_seconds(dur, ASK_TOKENS * 0.6), "__run_end__ Answering"]], ["your question"])
        t0 = time.time()
        raw = ask_model(job, wav, [{"id": "ask", "instruct": q + "\nAnswer in at most four sentences.",
                                    "max_tokens": ASK_TOKENS}], work, os.path.join(d, "listen.log"), label="Answering")
        answer = raw.get("ask") or ""
        if not answer:
            raise RuntimeError("the listening model returned no text")
        notes = S.read_json(_notes_path(d), None)
        if not notes:
            notes = {"model": MODEL_NAME, "license": LICENSE, "created": time.time(), "depth": "questions only", "song": sid,
                     "summary": "", "genre": {"primary": "", "sub": [], "fusion": []}, "tempo_feel": "", "instruments": [],
                     "vocals": "", "mood": [], "structure": "", "production": "", "strengths": [], "weaknesses": [],
                     "suggestions": [], "checks": [], "unchecked": [], "raw": {}, "qa": []}
        entry = {"q": q, "a": answer, "t": time.time(), "seconds": round(time.time() - t0, 1)}
        analysis = S.read_json(os.path.join(d, "analysis.json"))
        if analysis:   # the same honesty for free answers: flag tempo or key statements that the measurements contradict
            groove = analysis.get("groove") or {}
            cs = [check_tempo(v, groove.get("bpm") or analysis.get("score_tempo")) for v in find_bpms(answer)]
            cs.append(check_key(parse_key(answer), measured_key(analysis)))
            cs = [c for c in cs if c]
            if cs:
                entry["checks"] = cs
        notes.setdefault("qa", []).append(entry)
        notes["qa"] = notes["qa"][-50:]
        S.write_json(_notes_path(d), notes)
        _add_tool(d, "music_flamingo")
        job.result = {"song": sid, "answer": answer, "question": q, "seconds": entry["seconds"],
                      "checks": entry.get("checks") or []}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def get_notes(q):
    """The stored notes. When the song was analysed after the model listened, the checks are redone against the new
    measurements on the way out (cheap: text against numbers, no model)."""
    d = S.song_dir(q.get("song") or "")
    notes = S.read_json(_notes_path(d), {}) or {}
    ap = os.path.join(d, "analysis.json")
    raw = notes.get("raw_by_id")
    try:
        stale = bool(raw) and os.path.getmtime(ap) > os.path.getmtime(_notes_path(d))
    except OSError:
        stale = False
    if stale:
        fresh = build_notes(raw, S.read_json(ap), S.read_json(os.path.join(d, "meta.json"), {}), notes.get("duration"))
        notes["checks"], notes["unchecked"], notes["has_analysis"] = fresh["checks"], fresh["unchecked"], True
    return notes


JOBS = {"listen": job_listen, "ask": job_ask}
GET = {"notes": get_notes}
