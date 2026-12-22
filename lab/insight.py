"""Song insight: structure map (self-similarity, novelty, A/B/C sections vs. the written score), chords with Roman
numerals, borrowed chords and cadences, MIDI export, an instrument timeline from the audio tagger, and "sounds like"
library search with near-duplicate warnings and a library map. Contract: docs/LAB2.md "### insight"; how-to and
measured numbers: docs/lab/insight.md. Numeric work: tools/insight_features.py (numpy, run through uv)."""
import functools, json, math, operator, os, re, shutil, struct, subprocess, sys, tempfile, threading, time, wave

from audiolab import uv_python

S = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "insight_features.py")
FEATURES_VERSION = 4                        # tools/insight_features.py VERSION
VECTOR_VERSION = 2
PPQ = 480
NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
PC = {"C": 0, "B#": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "Fb": 4, "E#": 5, "F": 5, "F#": 6, "Gb": 6,
      "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11, "Cb": 11}
CED_S_PER_WINDOW = 0.05                     # measured: 10 ms a 3 s window on an idle GPU, up to 0.45 s under load
FILES = {}

# AudioSet labels (CED) -> friendly instrument groups; `stems` = which separated stems may also feed the group
GROUPS = [
    ("vocals", "Vocals", ["Singing", "Male singing", "Female singing", "Child singing", "Choir", "Chant", "Mantra",
                          "Vocal music", "A capella", "Rapping", "Humming", "Yodeling", "Synthetic singing"], ["vocals"]),
    ("drums", "Drums", ["Drum kit", "Drum machine", "Drum", "Snare drum", "Bass drum", "Drum roll", "Rimshot", "Cymbal",
                        "Hi-hat", "Percussion"], ["drums"]),
    ("tabla", "Tabla", ["Tabla"], ["drums"]),
    ("percussion", "Hand percussion", ["Tambourine", "Maraca", "Rattle (instrument)", "Wood block", "Steelpan",
                                       "Timpani"], ["drums"]),
    ("bass", "Bass", ["Bass guitar", "Double bass"], ["bass"]),
    ("guitar", "Guitar", ["Guitar", "Electric guitar", "Acoustic guitar", "Steel guitar, slide guitar", "Strum",
                          "Tapping (guitar technique)", "Plucked string instrument", "Banjo", "Mandolin", "Ukulele"],
     ["guitar", "other"]),
    ("sitar", "Sitar / zither", ["Sitar", "Zither"], ["other", "guitar"]),
    ("flute", "Flute / woodwind", ["Flute", "Wind instrument, woodwind instrument", "Clarinet", "Saxophone"], ["other"]),
    ("piano", "Piano / keys", ["Piano", "Electric piano", "Keyboard (musical)", "Harpsichord"], ["piano", "other"]),
    ("organ", "Organ / harmonium", ["Organ", "Electronic organ", "Hammond organ", "Accordion", "Harmonica"],
     ["other", "piano"]),
    ("synth", "Synth", ["Synthesizer", "Sampler", "Theremin"], ["other", "piano"]),
    ("strings", "Strings", ["Bowed string instrument", "String section", "Violin, fiddle", "Cello", "Orchestra",
                            "Pizzicato", "Harp"], ["other"]),
    ("brass", "Brass", ["Brass instrument", "Trumpet", "Trombone", "French horn"], ["other"]),
    ("bells", "Bells / mallets", ["Bell", "Chime", "Wind chime", "Glockenspiel", "Marimba, xylophone", "Vibraphone",
                                  "Mallet percussion", "Tubular bells", "Singing bowl", "Gong", "Jingle bell"], ["other"]),
]
ACTIVE_THRESHOLD = 0.1                      # group score (max label probability) counted as "playing"; see docs
# Groups whose activity comes from a separated stem's level when the song has stems. Measured on the test song: the
# tagger hears a house mix as "house music", scoring the drum kit 0.00-0.19 and the synth bass ~0 while those stems
# play at full level, so for these the stem decides and the tagger score is shown next to it.
STEM_GROUPS = {"vocals": "vocals", "drums": "drums", "bass": "bass"}

_locks = {}
_locks_guard = threading.Lock()
_index = {}                                 # song id -> (mtime, vector)
_map_cache = {}


def register(studio):
    global S
    S = studio
    FILES["insight"] = S.SONGS


def uv_bin():
    return shutil.which("uv") or "/opt/homebrew/bin/uv"


def tagger_path():
    return (getattr(S, "TOOLS", {}) or {}).get("tagger") or os.path.join(ROOT, "models", "CED-GGUF", "ced-tiny-f32.gguf")


def CAPS():
    return {"installed": os.path.exists(uv_bin()), "numpy_tools": os.path.exists(uv_bin()),
            "models": {"ced": {"installed": os.path.exists(tagger_path()), "model": "CED tiny (AudioSet tagger)",
                               "license": "Apache-2.0", "used_by": ["instruments"]}},
            "license": "analysis only: nothing here changes or publishes audio",
            "features": {"structure": True, "chords": True, "midi": True, "instruments": os.path.exists(tagger_path()),
                         "similar": True, "library-map": True},
            "groups": [{"name": g[0], "label": g[1]} for g in GROUPS],
            "seconds": {"structure_first_call": 2, "instruments_per_minute_per_source": round(30 * CED_S_PER_WINDOW + 2)},
            "notes": ["The tagger (AudioSet) has no dhol, harmonium or bansuri labels: dhol shows as drums, harmonium "
                      "as organ, bansuri as flute.",
                      "Section labels A/B/C come from the audio alone; the written score is shown next to them."]}


# ---- small helpers ------------------------------------------------------------------------------------------------

def _dir(sid):
    if not sid or not re.match(r"^[\w-]+$", str(sid)):
        raise ValueError("song id missing or invalid")
    d = S.song_dir(sid)
    if not os.path.isdir(d):
        raise ValueError("song not found: %s" % sid)
    return d


def _meta(d):
    return S.read_json(os.path.join(d, "meta.json"), {}) or {}


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0.0


def _lock(sid):
    with _locks_guard:
        if sid not in _locks:
            _locks[sid] = threading.Lock()
        return _locks[sid]


def _write_json(path, obj):
    tmp = "%s.tmp%d.%d" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _truthy(v):
    return str(v).lower() in ("1", "true", "yes", "on")


def fmt_t(t):
    return "%d:%02d" % (int(t) // 60, int(t) % 60)


# ---- the written score ----------------------------------------------------------------------------------------------

def has_own_score(d, meta=None):
    """The song's own score.abc (what the music model was told to play), not a transcription."""
    meta = meta if meta is not None else _meta(d)
    return os.path.exists(os.path.join(d, "score.abc")) and (meta.get("engine") or "yue2") in ("yue2", "ace_music")


def score_source(d, meta=None):
    """-> (abc text, kind 'score'|'transcribed'|None, lead seconds)."""
    meta = meta if meta is not None else _meta(d)
    if has_own_score(d, meta):
        abc = S.read_text(os.path.join(d, "score.abc"))
        return abc, "score", S.song_lead(meta, abc)
    t = os.path.join(d, "analysis", "score.abc")
    if os.path.exists(t):
        return S.read_text(t), "transcribed", 0.0
    return "", None, 0.0


def abc_header(abc):
    def field(k):
        m = re.search(r"^%s:\s*(.+?)\s*$" % k, abc or "", re.M)
        return m.group(1) if m else None
    q = re.search(r"^Q:\s*(\d+)/(\d+)\s*=\s*(\d+)", abc or "", re.M)
    q2 = re.search(r"^Q:\s*(\d+)\s*$", abc or "", re.M)
    qpm = float(q.group(3)) * float(q.group(1)) / float(q.group(2)) * 4 if q else (float(q2.group(1)) if q2 else None)
    m = re.match(r"(\d+)/(\d+)", field("M") or "4/4")
    meter = (int(m.group(1)), int(m.group(2))) if m else (4, 4)
    lm = re.match(r"(\d+)/(\d+)", field("L") or "1/8")
    unit = int(lm.group(1)) / float(lm.group(2)) if lm else 0.125
    k = field("K")
    return {"qpm": qpm, "meter": meter, "unit": unit, "key": k.split()[0] if k else None}


def beats_per_bar(meter):
    n, d = meter
    if d == 8 and n % 3 == 0:
        return max(1, n // 3)
    return n if n in (2, 3, 4) else 4


def score_sections(abc, lead, duration):
    """Section starts of a score in audio seconds: [{name, t0, t1}] (merged when under one bar apart)."""
    if not abc:
        return []
    import emotion
    _, secs, qpm = emotion.chords_from_abc(abc)
    h = abc_header(abc)
    bar = h["meter"][0] / float(h["meter"][1]) * 4 * 60.0 / (qpm or 100.0)
    out = []
    for name, t in secs:
        t = max(0.0, t - lead)
        if t >= duration - 1.0:
            continue
        nm = re.sub(r"[\d\s]+$", "", name.strip().lower()) or name
        if out and (t - out[-1]["t0"] < bar * 0.99):
            out[-1]["name"] = nm if t > out[-1]["t0"] else out[-1]["name"]
            continue
        out.append({"name": nm, "t0": round(t, 2)})
    for i, s in enumerate(out):
        s["t1"] = round(out[i + 1]["t0"] if i + 1 < len(out) else duration, 2)
    return out


def score_chords(abc, lead, duration):
    if not abc:
        return []
    import emotion
    ch, _, _ = emotion.chords_from_abc(abc)
    out = []
    for t0, t1, name in ch:
        a, b = max(0.0, t0 - lead), min(duration, t1 - lead)
        if b - a < 0.05:
            continue
        if out and out[-1][2] == name and abs(out[-1][1] - a) < 0.05:
            out[-1][1] = round(b, 2)
        else:
            out.append([round(a, 2), round(b, 2), name])
    return out


# ---- ABC notes (melody) ---------------------------------------------------------------------------------------------

SHARPS_ORDER, FLATS_ORDER = "FCGDAEB", "BEADGCF"
MODE_SHIFT = {"": 0, "maj": 0, "major": 0, "ion": 0, "m": 3, "min": 3, "minor": 3, "aeo": 3, "dor": -2, "phr": -4,
              "lyd": -5, "mix": -7, "loc": -11}
MAJOR_SIG = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}


def key_signature(k):
    """ABC K: value -> {letter: semitone offset} (e.g. 'Bbm' -> B, E, A, D, G flat)."""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*([A-Za-z]*)", k or "C")
    if not m or (k or "").strip().lower() in ("none", ""):
        return {}
    tonic = PC.get(m.group(1).upper() + m.group(2), 0)
    mode = m.group(3).lower()[:3] if m.group(3).lower() not in ("m", "min", "minor", "major") else m.group(3).lower()
    shift = MODE_SHIFT.get(mode, MODE_SHIFT.get(mode[:3], 0))
    major = (tonic + shift) % 12
    n = MAJOR_SIG[major]
    if major == 6 and m.group(2) == "b" or (major == 6 and m.group(2) == "" and m.group(1).upper() in "GDAE" and shift):
        n = -6
    if major == 1 and m.group(2) == "#":
        n = 7
    if major == 11 and m.group(2) == "b":
        n = -7
    sig = {}
    if n > 0:
        for c in SHARPS_ORDER[:n]:
            sig[c] = 1
    elif n < 0:
        for c in FLATS_ORDER[:-n]:
            sig[c] = -1
    return sig


_LEN = re.compile(r"(\d*)(/*)(\d*)")


def _length(s, i):
    m = _LEN.match(s, i)
    num, slashes, den = m.group(1), m.group(2), m.group(3)
    v = float(num) if num else 1.0
    if slashes:
        v /= float(den) if den else 2.0 ** len(slashes)
    return v, m.end()


def abc_notes(abc, voice="Vocal"):
    """Notes of one voice -> [(t0, t1, midi)] in score seconds (ties merged, rests skipped; chords keep the top note)."""
    h = abc_header(abc)
    qpm = h["qpm"] or 100.0
    unit = h["unit"]
    bar_units = h["meter"][0] / float(h["meter"][1])
    sig = key_signature(h["key"])
    whole = 4 * 60.0 / qpm                      # seconds per whole note
    t = 0.0                                      # whole notes since the start, for this voice
    cur, in_body = None, False
    notes = []
    tie_open = None
    for raw in (abc or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("%"):
            continue
        fm = re.match(r"^([A-Za-z]):\s*(.*)$", line)
        if fm:
            k, v = fm.group(1), fm.group(2)
            if k == "V":
                cur = v.split()[0] if v.split() else None
            elif k == "K":
                sig = key_signature(v.split()[0] if v.split() else "C")
                in_body = True
            elif k == "L":
                lm = re.match(r"(\d+)/(\d+)", v)
                if lm:
                    unit = int(lm.group(1)) / float(lm.group(2))
            elif k == "M":
                mm = re.match(r"(\d+)/(\d+)", v)
                if mm:
                    bar_units = int(mm.group(1)) / float(mm.group(2))
            continue
        if not in_body or cur != voice:
            continue
        line = line.split("%", 1)[0]
        i, n = 0, len(line)
        bar_acc = {}
        tuplet = None                           # [factor, notes left]
        broken = 1.0
        last = None                             # index into notes of the previous note (for > <)
        while i < n:
            c = line[i]
            if c in " \t`y)":
                i += 1
            elif c == '"':
                j = line.find('"', i + 1)
                i = n if j < 0 else j + 1
            elif c in "!+":
                j = line.find(c, i + 1)
                i = n if j < 0 else j + 1
            elif c == "{":
                j = line.find("}", i + 1)
                i = n if j < 0 else j + 1
            elif c in "|:":
                bar_acc = {}
                i += 1
                while i < n and line[i] in "|:]0123456789,":
                    i += 1
            elif c == "[" and i + 1 < n and line[i + 1].isdigit():
                i += 2
            elif c == "[" and re.match(r"\[[A-Za-z]:", line[i:i + 3]):
                j = line.find("]", i)
                fld = line[i + 1:j if j > 0 else n]
                if fld.startswith("K:"):
                    sig = key_signature(fld[2:].strip().split()[0] if fld[2:].strip() else "C")
                elif fld.startswith("L:"):
                    lm = re.match(r"(\d+)/(\d+)", fld[2:].strip())
                    if lm:
                        unit = int(lm.group(1)) / float(lm.group(2))
                i = n if j < 0 else j + 1
            elif c == "(" and i + 1 < n and line[i + 1].isdigit():
                p = int(line[i + 1])
                q = {2: 3, 3: 2, 4: 3, 6: 2}.get(p, 2)
                tuplet = [q / float(p), p]
                i += 2
                while i < n and line[i] in ":0123456789":
                    i += 1
            elif c == "(":
                i += 1
            elif c in "Z":
                i += 1
                m = re.match(r"\d+", line[i:])
                k = int(m.group(0)) if m else 1
                i += len(m.group(0)) if m else 0
                t += k * bar_units
            elif c in "zx":
                v, i = _length(line, i + 1)
                f = tuplet[0] if tuplet else 1.0
                if tuplet:
                    tuplet[1] -= 1
                    tuplet = tuplet if tuplet[1] > 0 else None
                t += v * unit * f * broken
                broken = 1.0
            elif c in "<>":
                k = 1
                while i + k < n and line[i + k] == c:
                    k += 1
                f = 1 - 0.5 ** k
                if last is not None:
                    a0, a1, mi = notes[last]
                    d = a1 - a0
                    nd = d * (1 + f) if c == ">" else d * (1 - f)
                    notes[last] = (a0, a0 + nd, mi)
                    t += (nd - d) / whole
                broken = (1 - f) if c == ">" else (1 + f)
                i += k
            elif c in "^_=ABCDEFGabcdefg[":
                chord = c == "["
                if chord:
                    i += 1
                pitches, dur_v = [], None
                while i < n:
                    m = re.match(r"(\^\^|\^|__|_|=)?([A-Ga-g])([,']*)", line[i:])
                    if not m:
                        break
                    i += m.end()
                    v, i = _length(line, i)
                    letter = m.group(2)
                    octv = 0 if letter.isupper() else 12
                    octv += 12 * m.group(3).count("'") - 12 * m.group(3).count(",")
                    base = PC[letter.upper()] + 60 + octv
                    key = (letter.upper(), octv)
                    acc = m.group(1)
                    if acc:
                        off = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
                        bar_acc[key] = off
                    else:
                        off = bar_acc.get(key, sig.get(letter.upper(), 0))
                    pitches.append(base + off)
                    dur_v = v if dur_v is None else dur_v
                    if not chord:
                        break
                if chord:
                    if i < n and line[i] == "]":
                        i += 1
                    v2, i = _length(line, i)
                    dur_v = (dur_v or 1.0) * v2
                if not pitches:
                    i += 1
                    continue
                f = tuplet[0] if tuplet else 1.0
                if tuplet:
                    tuplet[1] -= 1
                    tuplet = tuplet if tuplet[1] > 0 else None
                d_whole = dur_v * unit * f * broken
                broken = 1.0
                midi = max(pitches)
                t0, t1 = t * whole, (t + d_whole) * whole
                if tie_open is not None and notes[tie_open][2] == midi and abs(notes[tie_open][1] - t0) < 1e-6:
                    a0, _, mi = notes[tie_open]
                    notes[tie_open] = (a0, t1, mi)
                    last = tie_open
                else:
                    notes.append((t0, t1, midi))
                    last = len(notes) - 1
                tie_open = None
                t += d_whole
                if i < n and line[i] == "-":
                    tie_open = last
                    i += 1
            else:
                i += 1
    return [(round(a, 4), round(b, 4), m) for a, b, m in notes], qpm


# ---- chords: names, Roman numerals, borrowed chords, cadences ---------------------------------------------------------

QUALITY = [  # (suffix regex, quality, intervals)
    (r"^(maj7|M7|Δ7?|ma7)$", "maj7", (0, 4, 7, 11)), (r"^(m7b5|ø7?|min7b5|-7b5)$", "m7b5", (0, 3, 6, 10)),
    (r"^(dim7|°7|o7)$", "dim7", (0, 3, 6, 9)), (r"^(dim|°|o)$", "dim", (0, 3, 6)), (r"^(aug|\+)$", "aug", (0, 4, 8)),
    (r"^(m7|min7|-7|m9|m11)$", "m7", (0, 3, 7, 10)), (r"^(m|min|-|m6|madd9|minor)$", "min", (0, 3, 7)),
    (r"^(7|9|11|13|7sus4)$", "7", (0, 4, 7, 10)), (r"^(sus2)$", "sus2", (0, 2, 7)), (r"^(sus4?|sus)$", "sus4", (0, 5, 7)),
    (r"^(|maj|M|6|add9|maj9|5|major)$", "maj", (0, 4, 7)),
]


def parse_chord(name):
    """'Bbm7/F' -> {root, quality, tones (pcs), bass} or None."""
    m = re.match(r"^\s*([A-G])([b#]?)([^/]*?)(?:/([A-G][b#]?))?\s*$", name or "")
    if not m:
        return None
    root = PC[m.group(1) + m.group(2)]
    suf = m.group(3).replace(":", "")
    for rx, q, iv in QUALITY:
        if re.match(rx, suf):
            return {"root": root, "quality": q, "tones": [(root + x) % 12 for x in iv],
                    "bass": PC.get(m.group(4)) if m.group(4) else None, "intervals": list(iv)}
    q = "min" if suf.startswith("m") and not suf.startswith("maj") else "maj"
    iv = (0, 3, 7) if q == "min" else (0, 4, 7)
    return {"root": root, "quality": q, "tones": [(root + x) % 12 for x in iv], "bass": None, "intervals": list(iv)}


def parse_key(k):
    """'Bbm', 'C# minor', 'D#m', 'Eb', 'A major' -> (tonic pc, 'major'|'minor') or None."""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*(.*)$", k or "")
    if not m:
        return None
    tonic = PC[m.group(1).upper() + m.group(2)]
    rest = m.group(3).strip().lower()
    return tonic, "minor" if re.match("m(?!aj|ix)|aeo|dor|phr|loc", rest) else "major"      # by the mode's third


def key_name(tonic, mode):
    flats = {1, 3, 6, 8, 10}
    names = NAMES if (mode == "major" and tonic in flats | {5}) or (mode == "minor" and tonic in {0, 2, 5, 7, 10, 3}) \
        else SHARP_NAMES
    return names[tonic] + ("m" if mode == "minor" else "")


SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}
DEGREE = {"major": {0: "I", 1: "bII", 2: "II", 3: "bIII", 4: "III", 5: "IV", 6: "#IV", 7: "V", 8: "bVI", 9: "VI",
                    10: "bVII", 11: "VII"},
          "minor": {0: "I", 1: "bII", 2: "II", 3: "III", 4: "#III", 5: "IV", 6: "#IV", 7: "V", 8: "VI", 9: "#VI",
                    10: "VII", 11: "#VII"}}
MODES = [("Dorian", [0, 2, 3, 5, 7, 9, 10]), ("Mixolydian", [0, 2, 4, 5, 7, 9, 10]), ("Phrygian", [0, 1, 3, 5, 7, 8, 10]),
         ("Lydian", [0, 2, 4, 6, 7, 9, 11])]
SUFFIX = {"maj": "", "min": "", "dim": "°", "aug": "+", "7": "7", "maj7": "maj7", "m7": "7", "m7b5": "ø7", "dim7": "°7",
          "sus2": "sus2", "sus4": "sus4"}


def roman(ch, tonic, mode):
    off = (ch["root"] - tonic) % 12
    deg = DEGREE[mode][off]
    acc = re.match(r"^[b#]*", deg).group(0)
    num = deg[len(acc):]
    if ch["quality"] in ("min", "dim", "m7", "m7b5", "dim7"):
        num = num.lower()
    return acc + num + SUFFIX.get(ch["quality"], "")


def classify_chord(ch, tonic, mode):
    """-> (kind, note): diatonic | borrowed | secondary | chromatic."""
    rel = set((x - tonic) % 12 for x in ch["tones"])
    scale = set(SCALES[mode])
    if rel <= scale:
        return "diatonic", ""
    if mode == "minor" and rel <= scale | {11} and (ch["root"] - tonic) % 12 in (7, 11):
        return "diatonic", "harmonic minor (raised 7th)"
    other = "minor" if mode == "major" else "major"
    par = key_name(tonic, other).replace("m", "")
    if rel <= set(SCALES[other]):
        return "borrowed", "borrowed from %s %s (parallel %s)" % (par, other, other)
    if ch["quality"] in ("maj", "7"):
        target = (ch["root"] + 5) % 12            # a dominant resolves down a fifth
        toff = (target - tonic) % 12
        if toff in scale and toff != 0 and diatonic_quality(toff, mode) != "dim":
            tq = diatonic_quality(toff, mode)
            tr = roman({"root": target, "quality": tq}, tonic, mode)
            return "secondary", "V/%s (secondary dominant)" % tr
    for nm, sc in MODES:
        if rel <= set(sc):
            return "borrowed", "borrowed from %s %s" % (NAMES[tonic], nm)
    return "chromatic", "outside the key"


def diatonic_quality(off, mode):
    sc = SCALES[mode]
    i = sc.index(off)
    third = (sc[(i + 2) % 7] - off) % 12
    fifth = (sc[(i + 4) % 7] - off) % 12
    if third == 3 and fifth == 6:
        return "dim"
    return "min" if third == 3 else "maj"


def merged(chords):
    out = []
    for c in chords:
        if out and out[-1][2] == c[2] and abs(out[-1][1] - c[0]) < 0.3:
            out[-1] = [out[-1][0], c[1], c[2]] + list(out[-1][3:])
        else:
            out.append(list(c))
    return out


def loop_period(romans, max_k=8):
    """Smallest k (2..8) at which the chord sequence repeats itself in at least 60% of places, or None."""
    n = len(romans)
    for k in range(2, max_k + 1):
        if n < 2 * k:
            break
        same = sum(1 for i in range(n - k) if romans[i] == romans[i + k])
        if same >= 0.6 * (n - k):
            return k
    return None


def loops(romans, sizes=(4, 3, 2)):
    """Most common repeating progression, rotations counted together (Bbm-Gb-Ebm-Gb == Gb-Ebm-Gb-Bbm). The loop
    length comes from the sequence's own period when it has one (so i-VI-VII-i-VI-VII reads as a 3-chord loop)."""
    k0 = loop_period(romans)
    if k0:
        sizes = (k0,) + tuple(k for k in sizes if k != k0)
    best = []
    for k in sizes:
        counts, first = {}, {}
        for i in range(len(romans) - k + 1):
            g = tuple(romans[i:i + k])
            if len(set(g)) < min(k, 2):
                continue
            rots = [g[j:] + g[:j] for j in range(k)]
            tonic_rots = [r for r in rots if re.match(r"^[iI](?![iIvV])", r[0])]
            canon = tonic_rots[0] if tonic_rots else min(rots)
            counts[canon] = counts.get(canon, 0) + 1
            first.setdefault(canon, i)
        for g, c in sorted(counts.items(), key=lambda kv: (-kv[1], first[kv[0]])):
            if c >= 2:
                best.append({"roman": "–".join(g), "count": c, "size": k})
        if best:
            break
    return best[:3]


def cadences(seq, tonic, mode, bounds, bar):
    """seq: merged [(t0, t1, name, parsed)] -> [{t, kind, from, to, roman, at_section_end}]."""
    out = []

    def near(t):
        return any(abs(t - b) <= bar for b in bounds)
    for i in range(1, len(seq)):
        a, b = seq[i - 1], seq[i]
        pa, pb = a[3], b[3]
        if not pa or not pb:
            continue
        oa, ob = (pa["root"] - tonic) % 12, (pb["root"] - tonic) % 12
        kind = None
        if ob == 0:
            if oa == 7:
                kind = "authentic" if pa["quality"] in ("maj", "7") else "minor-v"
            elif oa == 5:
                kind = "plagal"
            elif oa == 10:
                kind = "subtonic"
            elif oa == 11 and pa["quality"] in ("dim", "dim7", "m7b5"):
                kind = "leading-tone"
        elif oa == 7 and pa["quality"] in ("maj", "7") and ob == (9 if mode == "major" else 8):
            kind = "deceptive"
        elif ob == 7 and b[1] - b[0] >= bar * 0.9 and near(b[1]):
            kind = "half"
        if kind:
            at = near(b[1]) if kind == "half" else near(b[0])
            out.append({"t": round(b[0], 2), "kind": kind, "from": a[2], "to": b[2],
                        "roman": "%s→%s" % (roman(pa, tonic, mode), roman(pb, tonic, mode)), "at_section_end": at})
    return out


def harmony(chords, tonic, mode, bounds, bar):
    """chords [[t0, t1, name, ...]] (audio seconds) -> timeline with Roman numerals, loops, cadences, summary."""
    seq = [(c[0], c[1], c[2], parse_chord(c[2])) for c in merged(chords) if c[2] and c[2] != "N"]
    items, counts = [], {}
    for t0, t1, name, p in seq:
        if not p:
            items.append({"t0": t0, "t1": t1, "name": name, "roman": "?", "degree": None, "quality": None,
                          "diatonic": False, "kind": "unknown", "note": "chord name not understood"})
            continue
        kind, note = classify_chord(p, tonic, mode)
        r = roman(p, tonic, mode)
        if kind == "secondary":
            r = note.split(" ")[0]
        items.append({"t0": round(t0, 2), "t1": round(t1, 2), "name": name, "roman": r,
                      "degree": (p["root"] - tonic) % 12, "quality": p["quality"], "diatonic": kind == "diatonic",
                      "kind": kind, "note": note})
        c = counts.setdefault(name, {"name": name, "roman": r, "count": 0, "seconds": 0.0, "kind": kind, "note": note})
        c["count"] += 1
        c["seconds"] = round(c["seconds"] + t1 - t0, 2)
    romans = [x["roman"] for x in items]
    lp = loops(romans)
    cad = cadences(seq, tonic, mode, bounds, bar)
    borrowed = [{"name": c["name"], "roman": c["roman"], "kind": c["kind"], "note": c["note"], "count": c["count"]}
                for c in counts.values() if c["kind"] in ("borrowed", "secondary", "chromatic")]
    kn = key_name(tonic, mode)
    kname = kn[:-1] + " minor" if mode == "minor" else kn + " major"
    distinct = sorted(set(romans), key=romans.index)
    if not items:
        summary = "no chords found"
    elif len(distinct) == 1:
        summary = "stays on %s (%s)" % (distinct[0], kname)
    elif lp:
        cover = lp[0]["count"] * lp[0]["size"] / float(max(1, len(romans)))
        summary = "%s loop in %s%s" % (lp[0]["roman"], kname, ", most of the song" if cover >= 0.5 else "")
    else:
        summary = "%s in %s, no repeating loop" % ("–".join(distinct[:6]), kname)
    if borrowed:
        summary += "; outside the key: " + ", ".join("%s (%s)" % (b["roman"], b["kind"]) for b in borrowed[:3])
    real = [c for c in cad if c["kind"] != "half"]
    if real:
        kinds = sorted(set(c["kind"] for c in real), key=[c["kind"] for c in real].index)
        summary += "; cadences: " + ", ".join(kinds)
    return {"chords": items, "loops": lp, "cadences": cad, "borrowed": borrowed, "summary": summary,
            "counts": sorted(counts.values(), key=lambda c: -c["seconds"])}


def agreement_chords(a, b, step=0.25):
    """Share of time two chord timelines agree (exact name class and root)."""
    if not a or not b:
        return None
    end = min(a[-1][1], b[-1][1])
    ex = rt = n = 0
    ia = ib = 0
    t = 0.0
    while t < end:
        while ia < len(a) and a[ia][1] <= t:
            ia += 1
        while ib < len(b) and b[ib][1] <= t:
            ib += 1
        if ia < len(a) and ib < len(b) and a[ia][0] <= t and b[ib][0] <= t:
            pa, pb = parse_chord(a[ia][2]), parse_chord(b[ib][2])
            if pa and pb:
                n += 1
                minor = lambda p: p["quality"] in ("min", "m7", "dim", "m7b5", "dim7")   # noqa: E731
                if pa["root"] == pb["root"]:
                    rt += 1
                    if minor(pa) == minor(pb):
                        ex += 1
        t += step
    if not n:
        return None
    return {"exact_pct": round(100.0 * ex / n, 1), "root_pct": round(100.0 * rt / n, 1), "seconds": round(n * step, 1)}


# ---- features (numpy tool) --------------------------------------------------------------------------------------------

def bpm_hint(d, meta, abc):
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    g = (a.get("groove") or {}).get("bpm")
    if g:
        return float(g)
    h = abc_header(abc) if abc else {}
    if h.get("qpm"):
        return float(h["qpm"])
    try:
        return float(meta.get("bpm")) if meta.get("bpm") else None
    except (TypeError, ValueError):
        return None


def feature_spec(sid):
    d = _dir(sid)
    meta = _meta(d)
    wav = os.path.join(d, "song.wav")
    if not os.path.exists(wav):
        raise ValueError("this song has no audio")
    abc, kind, _ = score_source(d, meta)
    h = abc_header(abc) if abc else {"meter": (4, 4)}
    spec = {"wav": wav, "out": os.path.join(d, "insight_features.json"), "bpm_hint": bpm_hint(d, meta, abc),
            "beats_per_bar": beats_per_bar(h["meter"])}
    hw = [os.path.join(d, "stems", n + ".wav") for n in ("bass", "guitar", "piano", "other")]
    if all(os.path.exists(p) for p in hw):
        spec["harmony_wavs"] = hw
    return spec


def features_fresh(sid):
    d = S.song_dir(sid)
    p = os.path.join(d, "insight_features.json")
    if not os.path.exists(p) or _mtime(p) < _mtime(os.path.join(d, "song.wav")):
        return None
    f = S.read_json(p, None)
    if not f or f.get("version") != FEATURES_VERSION:
        return None
    return f


def run_tool(args, job=None, on_line=None, timeout=1800):
    uv = uv_bin()
    if not os.path.exists(uv):
        raise RuntimeError("uv is not installed (brew install uv)")
    cmd = uv_python(uv, "numpy") + [TOOL] + args
    out, t0 = [], time.time()
    with tempfile.TemporaryFile() as log, \
            subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log, text=True, cwd=ROOT, start_new_session=True) as proc:
        late = threading.Timer(timeout, S.stop_process, [proc])
        late.start()
        try:
            if job is not None:
                job.proc = proc
                if job.cancel:
                    S.stop_process(proc)
            for line in proc.stdout:
                out.append(line)
                if on_line:
                    on_line(line)
            proc.wait()
        finally:
            late.cancel()
            if job is not None:
                job.proc = None
        log.seek(0)
        err = log.read().decode("utf-8", "replace")
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        if time.time() - t0 >= timeout:
            raise RuntimeError("the insight tool did not finish in %d s" % timeout)
        raise RuntimeError("insight tool failed: " + (err or "".join(out))[-800:])
    return "".join(out)


def ensure_features(sid, fresh=False, job=None):
    with _lock(sid):
        f = None if fresh else features_fresh(sid)
        if f:
            return f
        spec = feature_spec(sid)
        tmpd = tempfile.mkdtemp(prefix="insight-")
        try:
            sp = os.path.join(tmpd, "spec.json")
            final = spec["out"]
            spec["out"] = os.path.join(tmpd, "features.json")
            _write_json(sp, {"songs": [spec]})
            res = run_tool(["analyze", sp], job=job)
            line = json.loads(res.strip().splitlines()[-1]) if res.strip() else {}
            if not line.get("ok"):
                raise RuntimeError("feature extraction failed: %s" % line.get("error"))
            shutil.move(spec["out"], final)                  # the library may be on another disk
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)
        f = S.read_json(final, None)
    try:
        write_vector(sid, f)
    except Exception as e:  # the vector is a cache; never fail the caller on it
        S.log("insight: vector failed", sid, str(e)[:200])
    return f


# ---- structure --------------------------------------------------------------------------------------------------------

def boundary_agreement(score_secs, detected, tol, duration):
    sb = [(s["t0"], s["name"]) for s in score_secs if 1.0 < s["t0"] < duration - 1.0]
    det = [t for t in detected if 0 < t < duration]
    matched, missed = [], []
    for t, name in sb:
        near = [x for x in det if abs(x - t) <= tol]
        if near:
            x = min(near, key=lambda x: abs(x - t))
            matched.append({"score_t": t, "name": name, "detected_t": x, "delta": round(x - t, 2)})
        else:
            missed.append({"t": t, "name": name})
    extra = [x for x in det if not any(abs(x - t) <= tol for t, _ in sb)]
    hits = len(matched)
    rec = hits / float(len(sb)) if sb else None
    prec = (len(det) - len(extra)) / float(len(det)) if det else None
    f1 = 2 * rec * prec / (rec + prec) if rec and prec else 0.0
    p_cover = min(1.0, 2 * tol / max(1.0, duration))
    chance = 1 - (1 - p_cover) ** len(det) if det else 0.0
    return {"tolerance_s": round(tol, 2), "score_boundaries": len(sb), "detected": len(det), "hits": hits,
            "recall": round(rec, 3) if rec is not None else None, "precision": round(prec, 3) if prec is not None else None,
            "f1": round(f1, 3), "chance_recall": round(chance, 3), "matched": matched, "missed": missed,
            "extra": [round(x, 2) for x in extra]}


def label_agreement(score_secs, segments):
    """Pairs of score sections: same name <-> same detected label (by largest overlap)."""
    lab = []
    for s in score_secs:
        best, bl = 0.0, None
        for g in segments:
            ov = min(s["t1"], g["t1"]) - max(s["t0"], g["t0"])
            if ov > best:
                best, bl = ov, g["label"]
        lab.append(bl)
    pairs = agree = 0
    for i in range(len(score_secs)):
        for j in range(i + 1, len(score_secs)):
            if lab[i] is None or lab[j] is None:
                continue
            pairs += 1
            if (score_secs[i]["name"] == score_secs[j]["name"]) == (lab[i] == lab[j]):
                agree += 1
    return pairs, (round(100.0 * agree / pairs, 1) if pairs else None), lab


def structure(sid, fresh=False, job=None):
    d = _dir(sid)
    meta = _meta(d)
    f = ensure_features(sid, fresh, job)
    dur = f["duration"]
    bpm = f["tempo"]["bpm"]
    bpb = f["beats_per_bar"]
    bar = bpb * 60.0 / bpm
    abc, kind, lead = score_source(d, meta)
    secs = score_sections(abc, lead, dur) if kind == "score" else []
    segs = []
    for i, g in enumerate(f["segments"]):
        g = dict(g, index=i)
        g.pop("b0", None)
        g.pop("b1", None)
        mid = (g["t0"] + g["t1"]) / 2.0
        g["score_name"] = next((s["name"] for s in secs if s["t0"] <= mid < s["t1"]), None)
        segs.append(g)
    labels = {}
    for g in segs:
        labels.setdefault(g["label"], []).append(g["index"])
    M = f.get("segment_similarity") or []
    repeats = []
    for lab, idx in labels.items():
        if len(idx) > 1:
            sims = [M[a][b] for k, a in enumerate(idx) for b in idx[k + 1:]] if M else []
            repeats.append({"label": lab, "segments": idx, "count": len(idx),
                            "similarity": round(sum(sims) / len(sims), 3) if sims else None})
    res = {"song": sid, "duration": dur, "bpm": bpm, "beats_per_bar": bpb, "bar_seconds": round(bar, 3),
           "form": " ".join(g["label"] for g in segs), "segments": segs,
           "boundaries": [g["t0"] for g in segs[1:]],
           "novelty": {"t": f["beats"], "v": f["novelty"]}, "ssm": f["ssm"], "repeats": repeats,
           "params": f.get("params"), "score": None, "agreement": None, "computed": f.get("created")}
    if secs:
        res["score"] = {"source": "score", "lead_s": lead, "sections": secs}
        ag = boundary_agreement(secs, res["boundaries"], bar, dur)
        pairs, pct, _ = label_agreement(secs, segs)
        ag["label_pairs"], ag["label_agree_pct"] = pairs, pct
        res["agreement"] = ag
    return res


# ---- chords --------------------------------------------------------------------------------------------------------------

def chords(sid, source="auto", fresh=False):
    d = _dir(sid)
    meta = _meta(d)
    f = ensure_features(sid, fresh)
    dur = f["duration"]
    abc, kind, lead = score_source(d, meta)
    audio = [[c[0], c[1], c[2], c[3]] for c in f["chords"]]
    avail = {"audio": audio}
    if kind == "score":
        sc = score_chords(abc, lead, dur)
        if sc:
            avail["score"] = sc
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    if kind != "score" and a.get("chords"):
        avail["transcribed"] = [[c[0], c[1], c[2]] for c in a["chords"] if c[1] > c[0]]
    order = ["score", "transcribed", "audio"]
    if source in (None, "", "auto"):
        source = next(s for s in order if s in avail)
    if source not in avail:
        raise ValueError("no %s chords for this song (available: %s)" % (source, ", ".join(s for s in order if s in avail)))
    k_audio = f["key"]
    score_key = abc_header(abc).get("key") if abc else None
    if source == "score" and score_key and parse_key(score_key):
        key, ksrc = parse_key(score_key), "score"
    elif source == "transcribed" and a.get("key") and parse_key(a["key"]):
        key, ksrc = parse_key(a["key"]), "transcribed"
    else:
        key, ksrc = (k_audio["tonic"], k_audio["mode"]), "audio"
    bpm = f["tempo"]["bpm"]
    bar = f["beats_per_bar"] * 60.0 / bpm
    secs = score_sections(abc, lead, dur) if kind == "score" else []
    bounds = [s["t0"] for s in secs[1:]] or [g["t0"] for g in f["segments"][1:]]
    h = harmony(avail[source], key[0], key[1], bounds, bar)
    res = {"song": sid, "source": source, "sources": [s for s in order if s in avail],
           "key": {"name": key_name(*key), "tonic": key[0], "mode": key[1], "source": ksrc,
                   "audio": {"name": k_audio["name"], "score": k_audio["score"]},
                   "score": score_key, "candidates": k_audio.get("candidates")}}
    res.update(h)
    res["agreement"] = None
    if source != "audio":
        ag = agreement_chords(avail[source], audio)
        if ag:
            ag["against"] = "audio"
            res["agreement"] = ag
        res["audio_chords"] = audio
    return res


# ---- MIDI ----------------------------------------------------------------------------------------------------------------

def vlq(n):
    n = int(max(0, n))
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _meta_ev(kind, data):
    return b"\xff" + bytes([kind]) + vlq(len(data)) + data


def write_smf(path, tracks, qpm, ts=(4, 4)):
    """tracks: [{name, channel, program, notes: [(t0 s, t1 s, pitch, velocity)]}] -> type-1 SMF at a fixed tempo."""
    tempo_us = int(round(60000000.0 / qpm))

    def tick(t):
        return int(round(t * qpm / 60.0 * PPQ))

    def chunk(events):
        events.sort(key=lambda e: (e[0], e[1]))
        body, last = b"", 0
        for tk, _, data in events:
            body += vlq(tk - last) + data
            last = tk
        body += vlq(0) + _meta_ev(0x2F, b"")
        return b"MTrk" + struct.pack(">I", len(body)) + body
    den = int(round(math.log2(ts[1])))
    t0 = [(0, 0, _meta_ev(0x03, b"tempo")), (0, 0, _meta_ev(0x51, struct.pack(">I", tempo_us)[1:])),
          (0, 0, _meta_ev(0x58, bytes([ts[0], den, 24, 8])))]
    out = [chunk(t0)]
    for tr in tracks:
        ch = tr["channel"] & 0x0F
        ev = [(0, 0, _meta_ev(0x03, tr["name"].encode("ascii", "replace")))]
        if ch != 9 and tr.get("program") is not None:
            ev.append((0, 1, bytes([0xC0 | ch, tr["program"] & 0x7F])))
        for a, b, p, v in tr["notes"]:
            ta, tb = tick(a), max(tick(a) + 1, tick(b))
            ev.append((ta, 3, bytes([0x90 | ch, int(p) & 0x7F, max(1, min(127, int(v)))])))
            ev.append((tb, 2, bytes([0x80 | ch, int(p) & 0x7F, 0])))
        out.append(chunk(ev))
    data = b"MThd" + struct.pack(">IHHH", 6, 1, len(out), PPQ) + b"".join(out)
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


def read_smf(path):
    """Minimal SMF reader (for checking our own files): {format, ppq, tempo_bpm, tracks: [{name, notes, channels}]}."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"MThd":
        raise ValueError("not a MIDI file")
    _, fmt, ntrk, ppq = struct.unpack(">IHHH", data[4:14])
    pos, tracks, tempo = 14, [], None
    for _ in range(ntrk):
        if data[pos:pos + 4] != b"MTrk":
            raise ValueError("bad track chunk")
        ln = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        tr = data[pos + 8:pos + 8 + ln]
        pos += 8 + ln
        i, status, name, notes, chans, tk = 0, 0, "", 0, set(), 0
        while i < len(tr):
            d = 0
            while True:
                b = tr[i]
                i += 1
                d = (d << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            tk += d
            b = tr[i]
            if b == 0xFF:
                kind = tr[i + 1]
                i += 2
                ln2 = 0
                while True:
                    c = tr[i]
                    i += 1
                    ln2 = (ln2 << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                payload = tr[i:i + ln2]
                i += ln2
                if kind == 0x03:
                    name = payload.decode("ascii", "replace")
                elif kind == 0x51:
                    tempo = 60000000.0 / int.from_bytes(payload, "big")
                elif kind == 0x2F:
                    break
                continue
            if b in (0xF0, 0xF7):
                i += 1
                ln2 = tr[i]
                i += 1 + ln2
                continue
            if b & 0x80:
                status = b
                i += 1
            hi = status & 0xF0
            nbytes = 1 if hi in (0xC0, 0xD0) else 2
            args = tr[i:i + nbytes]
            i += nbytes
            if hi == 0x90 and args[1] > 0:
                notes += 1
                chans.add(status & 0x0F)
        tracks.append({"name": name, "notes": notes, "channels": sorted(chans), "end_tick": tk})
    return {"format": fmt, "ppq": ppq, "tempo_bpm": round(tempo, 3) if tempo else None, "tracks": tracks}


DRUM_NOTES = [("kick", 36), ("snare/clap", 39), ("hats/shaker", 42)]


def bar_steps(f, steps, duration):
    """Audio-time grid from the detected beats: [(bar, step, t)] with `steps` steps a bar."""
    bt = f["beats"]
    bpb = f["beats_per_bar"]
    ph = f.get("downbeat_phase", 0) % bpb
    per_beat = steps / float(bpb)
    period = (bt[-1] - bt[0]) / max(1, len(bt) - 1)
    ext = list(bt) + [bt[-1] + period * k for k in range(1, bpb + 2)]
    first = ph if ph < len(bt) else 0
    # the bar before the first detected downbeat, when the song starts mid-bar
    pre = [bt[0] - period * k for k in range(bpb - ph, 0, -1)] if ph else []
    beats = pre + ext
    out = []
    b0 = 0
    bar = 0
    while b0 + bpb <= len(beats) and beats[b0] < duration:
        for s in range(steps):
            k = s / per_beat
            j = int(k)
            fr = k - j
            if b0 + j + 1 >= len(beats):
                break
            t = beats[b0 + j] + fr * (beats[b0 + j + 1] - beats[b0 + j])
            if 0 <= t < duration:
                out.append((bar, s, t))
        b0 += bpb
        bar += 1
    del first
    return out


def midi_export(sid, align="audio", want=None):
    d = _dir(sid)
    meta = _meta(d)
    f = ensure_features(sid)
    dur = f["duration"]
    abc, kind, lead = score_source(d, meta)
    if align not in ("audio", "score"):
        raise ValueError("align must be audio or score")
    shift = lead if align == "score" else 0.0      # midi time = audio time + shift
    h = abc_header(abc) if abc else {"qpm": None, "meter": (4, 4)}
    qpm = h["qpm"] or f["tempo"]["bpm"]
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    tracks = []
    want = set(want or ["melody", "lead", "chords", "bass", "drums"])

    def place(notes, vel):
        out = []
        for t0, t1, p in notes:
            a0, a1 = t0 - lead + shift, t1 - lead + shift       # score seconds -> midi seconds
            if a1 <= 0:
                continue
            out.append((round(max(0.0, a0), 4), round(a1, 4), p, vel))
        return out
    if abc and "melody" in want:
        mel, _ = abc_notes(abc, "Vocal")
        if mel:
            tracks.append({"name": "melody", "channel": 0, "program": 73, "notes": place(mel, 96)})
    if abc and "lead" in want:
        ins, _ = abc_notes(abc, "Ins")
        if ins:
            tracks.append({"name": "lead", "channel": 1, "program": 80, "notes": place(ins, 84)})
    ch = chords(sid)
    cl = [(c["t0"], c["t1"], parse_chord(c["name"])) for c in ch["chords"]]
    cl = [(a0 + shift, a1 + shift, p) for a0, a1, p in cl if p]
    if "chords" in want and cl:
        notes = []
        for a0, a1, p in cl:
            root = 48 + p["root"]
            root = root - 12 if root > 54 else root
            for iv in p["intervals"]:
                notes.append((round(a0, 4), round(a1, 4), root + 12 + iv if iv < 3 else root + iv, 70))
        tracks.append({"name": "chords", "channel": 2, "program": 89, "notes": notes})
    g = a.get("groove") or {}
    steps = int(g.get("grid_steps") or 16)
    grid_t = bar_steps(f, steps, dur)

    def gate(t):
        traj = a.get("trajectory") or []
        if not traj:
            return True
        p = min(traj, key=lambda x: abs(x["t"] - t))
        lv = (p.get("layers") or {}).get("drums")
        return lv is None or lv > -45
    if "bass" in want and cl:
        notes = []
        bg = (g.get("bass") or {}).get("grid")
        if bg and len(bg) == steps:
            hits = [(t + shift) for bar_i, s, t in grid_t if bg[s] >= 0.5]
            for i, t in enumerate(hits):
                c = next((p for a0, a1, p in cl if a0 <= t < a1), None)
                if not c:
                    continue
                end = hits[i + 1] if i + 1 < len(hits) else t + 60.0 / qpm
                cend = next((a1 for a0, a1, p in cl if a0 <= t < a1), end)
                notes.append((round(t, 4), round(min(end, cend, t + 2.0), 4), 36 + c["root"], 90))
        else:
            notes = [(round(a0, 4), round(a1, 4), 36 + p["root"], 90) for a0, a1, p in cl]
        tracks.append({"name": "bass", "channel": 3, "program": 33, "notes": notes})
    if "drums" in want and any((g.get(k) or {}).get("grid") for k, _ in DRUM_NOTES):
        notes = []
        for name, pitch in DRUM_NOTES:
            gr = (g.get(name) or {}).get("grid")
            if not gr or len(gr) != steps:
                continue
            for bar_i, s, t in grid_t:
                v = gr[s]
                if v >= 0.5 and gate(t):
                    notes.append((round(t + shift, 4), round(t + shift + 0.05, 4), pitch, int(50 + 70 * min(1.0, v))))
        if notes:
            tracks.append({"name": "drums", "channel": 9, "program": None, "notes": notes})
    if not tracks:
        raise ValueError("nothing to export: no score, chords or drum grid")
    path = os.path.join(d, "insight.mid")
    tmp = "%s.tmp%d" % (path, threading.get_ident())
    write_smf(tmp, tracks, qpm, (h["meter"][0], h["meter"][1]))
    chk = read_smf(tmp)
    os.replace(tmp, path)
    counts = dict((t["name"], t["notes"]) for t in chk["tracks"][1:])
    ok = all(counts.get(t["name"]) == len(t["notes"]) for t in tracks) and \
        abs((chk["tempo_bpm"] or 0) - qpm) < 0.01 * qpm
    return {"song": sid, "file": "insight.mid", "url": "/files/x/insight/%s/insight.mid" % sid, "align": align,
            "tempo_bpm": round(qpm, 3), "ppq": PPQ, "duration": dur, "lead_s": lead, "chord_source": ch["source"],
            "tracks": [{"name": t["name"], "channel": t["channel"] + 1, "program": t["program"], "notes": len(t["notes"])}
                       for t in tracks],
            "check": {"ok": ok, "format": chk["format"], "tracks": len(chk["tracks"]), "tempo_bpm": chk["tempo_bpm"],
                      "notes": counts}}


# ---- instrument timeline (CED tagger) -----------------------------------------------------------------------------------

def _slice_windows(src, outdir, window, hop, duration):
    """16 kHz mono windows of src -> outdir/w00000.wav ...; returns the window start times."""
    os.makedirs(outdir, exist_ok=True)
    full = os.path.join(outdir, "_full.wav")
    S.audiolab._run(["-y", "-i", src, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", full])
    w = wave.open(full, "rb")
    sr = w.getframerate()
    data = w.readframes(w.getnframes())
    w.close()
    os.remove(full)
    starts = []
    t = 0.0
    while t + window <= duration + 0.01 or not starts:
        a, b = int(t * sr) * 2, int(min(duration, t + window) * sr) * 2
        o = wave.open(os.path.join(outdir, "w%05d.wav" % len(starts)), "wb")
        o.setnchannels(1)
        o.setsampwidth(2)
        o.setframerate(sr)
        o.writeframes(data[a:b])
        o.close()
        starts.append(round(t, 2))
        t += hop
    return starts


def group_scores(label_scores):
    """{label: prob} -> {group: max prob over its labels}."""
    out = {}
    for name, _, labels, _ in GROUPS:
        out[name] = max([label_scores.get(l, 0.0) for l in labels] or [0.0])
    return out


def spans(times, active, hop, window):
    out, cur = [], None
    for t, a in zip(times, active):
        if a and cur is None:
            cur = [t - hop / 2.0, t + hop / 2.0]
        elif a:
            cur[1] = t + hop / 2.0
        elif cur is not None:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return [[round(max(0.0, a), 2), round(b, 2)] for a, b in out]


def stem_agreement(series, stem_db, mix_db, thr=ACTIVE_THRESHOLD):
    """CED group activity vs. stem energy per window: agree_pct and correlation of score with stem dB."""
    n = min(len(series), len(stem_db), len(mix_db))
    if n < 3:
        return None
    on_stem = [stem_on(stem_db[i], mix_db[i]) for i in range(n)]
    on_ced = [series[i] >= thr for i in range(n)]
    agree = sum(1 for i in range(n) if on_stem[i] == on_ced[i])
    xs, ys = series[:n], stem_db[:n]
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return {"windows": n, "agree_pct": round(100.0 * agree / n, 1),
            "corr": round(sxy / (sx * sy), 3) if sx > 0 and sy > 0 else None,
            "stem_active_pct": round(100.0 * sum(on_stem) / n, 1), "tagger_active_pct": round(100.0 * sum(on_ced) / n, 1)}


def job_instruments(job):
    p = job.params
    sid = p.get("song")
    d = _dir(sid)
    if not os.path.exists(tagger_path()):
        raise RuntimeError("the audio tagger is not installed (models/CED-GGUF)")
    window = max(1.0, min(10.0, float(p.get("window") or 3.0)))
    hop = max(0.5, min(10.0, float(p.get("hop") or 2.0)))
    wav = os.path.join(d, "song.wav")
    if not os.path.exists(wav):
        raise ValueError("this song has no audio")
    dur = S.audiolab.duration(wav)
    stems_dir = os.path.join(d, "stems")
    want = p.get("sources") or ("mix+stems" if os.path.exists(os.path.join(stems_dir, "vocals.wav")) else "mix")
    sources = {"mix": wav}
    if want == "mix+stems":
        sl = (S.read_json(os.path.join(d, "analysis.json"), {}) or {}).get("stem_levels") or {}
        for nm in ("vocals", "drums", "bass", "other", "guitar", "piano"):
            sp = os.path.join(stems_dir, nm + ".wav")
            if os.path.exists(sp) and (sl.get(nm) is None or sl.get(nm) > -45):
                sources[nm] = sp
    nwin = int(max(0, dur - window) // hop) + 1
    stages = [["Tagging " + ("the mix" if s == "mix" else "the %s stem" % s), 2 + nwin * CED_S_PER_WINDOW,
               "__run_end__ tag " + s] for s in sources] + [["Comparing with stems", 3, None]]
    job.tracker = S.Tracker(job, stages)
    tmpd = tempfile.mkdtemp(prefix="insight-ced-")
    t_start = time.time()
    per_source = {}
    try:
        labels_seen = None
        for s, path in sources.items():
            if job.cancel:
                raise S.Cancelled()
            job.detail = "tagging %s (%d windows)" % (s, nwin)
            wd = os.path.join(tmpd, s)
            starts = _slice_windows(path, wd, window, hop, dur)
            man = os.path.join(tmpd, s + ".json")
            S.run_cli(job, S.tool_args("ced", tagger_path(), "cls") + [
                "--batch-audio-dir", wd, "--out-dir", os.path.join(tmpd, s + "-out"), "--batch-manifest-out", man,
                "--request-option", "top_k=120"], "tag " + s, os.path.join(tmpd, "ced.log"))
            with open(man, encoding="utf-8") as fh:
                m = json.load(fh)
            rows = {}
            for r in m.get("requests", []):
                sc = (((r.get("custom_schema_output") or {}).get("data") or {}).get("scores")) or []
                rows[r.get("id")] = dict((x["label"], float(x["score"])) for x in sc)
            per_source[s] = [rows.get("w%05d" % i, {}) for i in range(len(starts))]
            labels_seen = starts
        times = [round(t + window / 2.0, 2) for t in labels_seen]
        job.detail = "comparing with stem levels"
        lv = {}
        if os.path.exists(uv_bin()):
            lw = {"mix": wav}
            for nm in ("vocals", "drums", "bass", "guitar", "piano", "other"):
                if os.path.exists(os.path.join(stems_dir, nm + ".wav")):
                    lw[nm] = os.path.join(stems_dir, nm + ".wav")
            spec = os.path.join(tmpd, "levels.json")
            _write_json(spec, {"wavs": lw, "window": window, "hop": hop, "out": os.path.join(tmpd, "lv.json")})
            try:
                run_tool(["levels", spec], job=job)
                lv = S.read_json(os.path.join(tmpd, "lv.json"), {})
            except RuntimeError as e:
                S.log("insight: levels failed", str(e)[:200])
        doc = build_timeline(sid, times, per_source, lv, window, hop)
        doc["seconds"] = round(time.time() - t_start, 1)
        _write_json(os.path.join(d, "insight_instruments.json"), doc)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
    try:
        f = features_fresh(sid)
        if f:
            write_vector(sid, f)
    except Exception:
        pass
    job.result = {"song": sid, "groups": [g["name"] for g in doc["groups"] if g["active_pct"] > 0],
                  "seconds": doc["seconds"], "agreement": doc["agreement"]}


def stem_on(stem_db, mix_db):
    return stem_db > max(-50.0, mix_db - 18.0)


def apply_stems(doc, levels):
    """Set each group's `active` from its stem level where STEM_GROUPS has one (source 'stem'), else from the tagger
    (source 'tagger'); recompute active_pct and spans. Works on a stored timeline too (no model run)."""
    hop, window = doc["hop"], doc["window"]
    n = len(doc["times"])
    for g in doc["groups"]:
        stem = STEM_GROUPS.get(g["name"])
        if stem and stem in levels and "mix" in levels and len(levels[stem]) >= n:
            g["stem_db"] = [round(levels[stem][i] - levels["mix"][i], 1) for i in range(n)]
            g["active"] = [stem_on(levels[stem][i], levels["mix"][i]) for i in range(n)]
            g["source"] = "stem"
        else:
            g["active"] = [v >= doc.get("threshold", ACTIVE_THRESHOLD) for v in g["series"]]
            g["source"] = "tagger"
        g["active_pct"] = round(100.0 * sum(g["active"]) / max(1, n), 1)
    doc["groups"].sort(key=lambda g: -g["active_pct"])
    doc["spans"] = [{"group": g["name"], "t0": a, "t1": b}
                    for g in doc["groups"] for a, b in spans(doc["times"], g["active"], hop, window)]
    return doc


def build_timeline(sid, times, per_source, levels, window, hop):
    n = len(times)
    allowed = dict((g[0], ["mix"] + g[3]) for g in GROUPS)
    groups, agreement, agreement_mix = [], {}, {}
    for name, label, labs, _ in GROUPS:
        series, mix_only = [], []
        mrow = per_source.get("mix", [])
        for i in range(n):
            vals = []
            for s, rows in per_source.items():
                if s in allowed[name] and i < len(rows):
                    vals.append(max([rows[i].get(l, 0.0) for l in labs] or [0.0]))
            series.append(round(max(vals or [0.0]), 3))
            mix_only.append(round(max([mrow[i].get(l, 0.0) for l in labs] or [0.0]) if i < len(mrow) else 0.0, 3))
        tl = {}
        for s, rows in per_source.items():
            if s not in allowed[name]:
                continue
            for r in rows:
                for l in labs:
                    tl[l] = tl.get(l, 0.0) + r.get(l, 0.0) / max(1, len(rows))
        top = sorted(({"label": k, "mean": round(v, 3)} for k, v in tl.items() if v >= 0.01), key=lambda x: -x["mean"])
        groups.append({"name": name, "label": label, "peak": max(series or [0.0]), "series": series,
                       "top_labels": top[:4]})
        if name in levels and "mix" in levels:
            ag = stem_agreement(series, levels[name], levels["mix"])
            agm = stem_agreement(mix_only, levels[name], levels["mix"])
            if ag:
                agreement[name] = dict(ag, stem=name)
            if agm:
                agreement_mix[name] = dict(agm, stem=name)
    tags = {}
    for rows in per_source.get("mix", []):
        for k, v in rows.items():
            tags[k] = tags.get(k, 0.0) + v / max(1, len(per_source["mix"]))
    tags = dict((k, round(v, 4)) for k, v in sorted(tags.items(), key=lambda kv: -kv[1]) if v >= 0.005)
    doc = {"song": sid, "created": time.time(), "window": window, "hop": hop, "sources": sorted(per_source),
           "threshold": ACTIVE_THRESHOLD, "times": times, "groups": groups, "spans": [],
           "agreement": agreement, "agreement_mix_only": agreement_mix, "tags_mean": tags,
           "model": "CED tiny (AudioSet tagger)"}
    return apply_stems(doc, levels)


# ---- sounds like -----------------------------------------------------------------------------------------------------------

def lineage_root(sid, cache=None):
    seen = set()
    cur = sid
    while cur and cur not in seen and len(seen) < 30:
        seen.add(cur)
        m = S.read_json(os.path.join(S.SONGS, cur, "meta.json"), {}) or {}
        if not m.get("parent"):
            return cur
        cur = m["parent"]
    return cur


def _tags_from(d):
    ins = S.read_json(os.path.join(d, "insight_instruments.json"), None)
    if ins and ins.get("tags_mean"):
        return dict((k, v) for k, v in ins["tags_mean"].items() if k != "Music"), "instruments"
    tags = S.read_json(os.path.join(d, "analysis", "tags.json"), None) or \
        (S.read_json(os.path.join(d, "analysis.json"), {}) or {}).get("tags")
    if tags:
        acc = {}
        for row in tags:
            for x in row.get("tags", []):
                if x["label"] != "Music":
                    acc[x["label"]] = acc.get(x["label"], 0.0) + x["score"] / len(tags)
        return dict((k, round(v, 4)) for k, v in acc.items()), "analysis"
    return None, None


def build_vector(sid, f):
    d = S.song_dir(sid)
    meta = _meta(d)
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    v = dict(f["vector"])
    mt = meta.get("meters") or S.read_json(os.path.join(d, "meters.json"), {}) or a.get("meters") or {}
    em = meta.get("emotion") or (a.get("stats") and {"v_mean": a["stats"].get("v_mean"), "a_mean": a["stats"].get("a_mean")}) or {}
    g = a.get("groove") or {}
    grid = []
    for k in ("kick", "snare/clap", "hats/shaker"):
        gg = (g.get(k) or {}).get("grid")
        if gg and len(gg) == 16:
            grid += gg
    tags, tsrc = _tags_from(d)
    v.update({"version": VECTOR_VERSION, "song": sid, "created": time.time(), "title": meta.get("title") or sid,
              "duration": f["duration"], "lufs": mt.get("lufs"), "lra": mt.get("lra"),
              "valence": em.get("v_mean"), "arousal": em.get("a_mean"),
              "groove": {"offbeat": g.get("offbeat_position"), "hits_per_bar": g.get("drum_hits_per_bar"),
                         "grid": grid if len(grid) == 48 else None} if g else None,
              "tags": tags, "tags_source": tsrc, "fingerprint": f.get("fingerprint") or [],
              "parent": meta.get("parent"), "root": lineage_root(sid), "project": meta.get("project"),
              "engine": meta.get("engine") or ("yue2" if os.path.exists(os.path.join(d, "score.abc")) else None)})
    return v


def write_vector(sid, f):
    v = build_vector(sid, f)
    p = os.path.join(S.song_dir(sid), "insight_vector.json")
    _write_json(p, v)
    _index[sid] = (_mtime(p), v)
    return v


def vector_stale(sid):
    d = S.song_dir(sid)
    p = os.path.join(d, "insight_vector.json")
    m = _mtime(p)
    if not m:
        return True
    for dep in ("insight_features.json", "meta.json", "analysis.json", "insight_instruments.json"):
        if _mtime(os.path.join(d, dep)) > m:
            return True
    return False


def library(refresh_stale=True):
    """{sid: vector} for every indexed song; refreshes stale vectors from cached features (cheap, no audio work)."""
    out = {}
    missing = []
    for sid in sorted(os.listdir(S.SONGS)):
        d = os.path.join(S.SONGS, sid)
        if sid.startswith(".") or not os.path.exists(os.path.join(d, "song.wav")):
            continue
        p = os.path.join(d, "insight_vector.json")
        if refresh_stale and os.path.exists(os.path.join(d, "insight_features.json")) and vector_stale(sid):
            f = features_fresh(sid)
            if f:
                try:
                    write_vector(sid, f)
                except Exception:
                    pass
        m = _mtime(p)
        if not m or not features_fresh_cheap(d):
            missing.append(sid)
            continue
        if sid in _index and _index[sid][0] == m:
            out[sid] = _index[sid][1]
            continue
        v = S.read_json(p, None)
        if v and v.get("version") == VECTOR_VERSION:
            _index[sid] = (m, v)
            out[sid] = v
        else:
            missing.append(sid)
    return out, missing


def features_fresh_cheap(d):
    p = os.path.join(d, "insight_features.json")
    return os.path.exists(p) and _mtime(p) >= _mtime(os.path.join(d, "song.wav"))


def _fifths(tonic, mode):
    major = (tonic + 3) % 12 if mode == "minor" else tonic
    return (major * 7) % 12


def key_sim(a, b):
    if a.get("tonic") is None or b.get("tonic") is None:
        return None
    if a["tonic"] == b["tonic"] and a["mode"] == b["mode"]:
        return 1.0
    fa, fb = _fifths(a["tonic"], a["mode"]), _fifths(b["tonic"], b["mode"])
    dist = min((fa - fb) % 12, (fb - fa) % 12)
    if dist == 0:
        return 0.85                                       # relative major/minor
    if a["tonic"] == b["tonic"]:
        return 0.7                                        # parallel
    return max(0.0, 0.75 - 0.15 * dist)


def tempo_sim(a, b):
    if not a.get("bpm") or not b.get("bpm"):
        return None
    r = abs(math.log2(a["bpm"] / b["bpm"]))
    d = min(r, abs(r - 1) + 0.08)                          # half/double time counts as close, with a small penalty
    return max(0.0, 1.0 - d / 0.15)


def _z(vals, stats):
    return [(x - m) / s for x, (m, s) in zip(vals, stats)]


def lib_stats(vecs, key):
    rows = [v[key] for v in vecs if v.get(key)]
    if not rows:
        return None
    n = len(rows[0])
    out = []
    for i in range(n):
        col = [r[i] for r in rows if len(r) == n]
        m = sum(col) / len(col)
        s = math.sqrt(sum((x - m) ** 2 for x in col) / max(1, len(col) - 1)) or 1.0
        out.append((m, s))
    return out


def cos(a, b):
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na > 0 and nb > 0 else 0.0


def similarity(a, b, stats):
    """Part scores 0-1 (None = not measurable on both songs) and the weighted overall."""
    parts = {"tempo": tempo_sim(a, b), "key": key_sim(a, b)}
    if stats.get("mfcc_mean") and a.get("mfcc_mean") and b.get("mfcc_mean"):
        za = _z(a["mfcc_mean"], stats["mfcc_mean"]) + _z(a["mfcc_std"], stats["mfcc_std"])
        zb = _z(b["mfcc_mean"], stats["mfcc_mean"]) + _z(b["mfcc_std"], stats["mfcc_std"])
        dist = math.sqrt(sum((x - y) ** 2 for x, y in zip(za, zb)) / len(za))
        parts["timbre"] = max(0.0, 1.0 - dist / 1.6)
    else:
        parts["timbre"] = None
    ba, bb = a.get("band_balance_db"), b.get("band_balance_db")
    parts["tone"] = max(0.0, 1.0 - sum(abs(x - y) for x, y in zip(ba, bb)) / len(ba) / 6.0) if ba and bb else None
    la = a.get("lufs") if a.get("lufs") is not None else a.get("rms_db")
    lb = b.get("lufs") if b.get("lufs") is not None else b.get("rms_db")
    if la is not None and lb is not None:
        dl = abs(la - lb)
        dr = abs((a.get("lra") or a.get("dynamics_db", 0) / 2.0) - (b.get("lra") or b.get("dynamics_db", 0) / 2.0))
        parts["loudness"] = max(0.0, 1.0 - dl / 8.0 - dr / 12.0)
    else:
        parts["loudness"] = None
    if a.get("valence") is not None and b.get("valence") is not None:
        dist = math.hypot(a["valence"] - b["valence"], (a.get("arousal") or 0) - (b.get("arousal") or 0))
        parts["mood"] = max(0.0, 1.0 - dist / 0.8)
    else:
        parts["mood"] = None
    ga, gb = a.get("groove") or {}, b.get("groove") or {}
    gparts = [max(0.0, 1.0 - abs(a["onsets_per_s"] - b["onsets_per_s"]) / 2.0)] \
        if a.get("onsets_per_s") is not None and b.get("onsets_per_s") is not None else []
    if ga.get("grid") and gb.get("grid"):
        gparts.append(max(0.0, cos(ga["grid"], gb["grid"])))
    if ga.get("offbeat") is not None and gb.get("offbeat") is not None:
        gparts.append(max(0.0, 1.0 - abs(ga["offbeat"] - gb["offbeat"]) / 0.15))
    parts["groove"] = sum(gparts) / len(gparts) if gparts else None
    ta, tb = a.get("tags"), b.get("tags")
    if ta and tb:
        keys = sorted(set(ta) | set(tb))
        parts["tags"] = max(0.0, cos([ta.get(k, 0.0) for k in keys], [tb.get(k, 0.0) for k in keys]))
    else:
        parts["tags"] = None
    w = {"timbre": 0.24, "tempo": 0.15, "key": 0.12, "groove": 0.13, "tone": 0.12, "mood": 0.1, "loudness": 0.06,
         "tags": 0.08}
    num = sum(w[k] * v for k, v in parts.items() if v is not None)
    den = sum(w[k] for k, v in parts.items() if v is not None)
    return (num / den if den else 0.0), parts


PART_WORDS = {"tempo": "tempo", "key": "key", "timbre": "timbre", "tone": "tonal balance", "loudness": "loudness",
              "mood": "mood", "groove": "groove", "tags": "style tags"}


def reason(a, b, parts):
    """'same key and tempo, brighter' — b relative to a."""
    same = []
    if parts.get("key") == 1.0:
        same.append("key")
    if parts.get("tempo") is not None and parts["tempo"] >= 0.8 and abs(math.log2(a["bpm"] / b["bpm"])) < 0.05:
        same.append("tempo")
    head = "same " + " and ".join(same) if same else ""
    alike = [k for k, v in sorted(parts.items(), key=lambda kv: -(kv[1] or 0))
             if v is not None and v >= 0.8 and k not in ("key", "tempo")][:2]
    if alike:
        head = (head + ", " if head else "") + "similar " + " and ".join(PART_WORDS[k] for k in alike)
    diffs = []
    if a.get("centroid_hz") and b.get("centroid_hz"):
        r = b["centroid_hz"] / a["centroid_hz"]
        if r > 1.15:
            diffs.append((math.log(r), "brighter"))
        elif r < 1 / 1.15:
            diffs.append((-math.log(r), "darker"))
    if a.get("bpm") and b.get("bpm") and parts.get("tempo") is not None:
        r = b["bpm"] / a["bpm"]
        if 1.05 < r < 1.9:
            diffs.append((math.log(r) * 2, "faster"))
        elif 0.53 < r < 0.95:
            diffs.append((-math.log(r) * 2, "slower"))
    la, lb = a.get("lufs"), b.get("lufs")
    if la is not None and lb is not None and abs(lb - la) >= 2:
        diffs.append((abs(lb - la) / 6.0, "louder" if lb > la else "quieter"))
    if a.get("arousal") is not None and b.get("arousal") is not None and abs(b["arousal"] - a["arousal"]) >= 0.2:
        diffs.append((abs(b["arousal"] - a["arousal"]), "more intense" if b["arousal"] > a["arousal"] else "calmer"))
    if a.get("valence") is not None and b.get("valence") is not None and abs(b["valence"] - a["valence"]) >= 0.2:
        diffs.append((abs(b["valence"] - a["valence"]), "brighter mood" if b["valence"] > a["valence"] else "darker mood"))
    if parts.get("key") is not None and parts["key"] < 1.0 and b.get("key"):
        diffs.append((0.05, "in %s" % b["key"]))
    diffs.sort(key=lambda x: -x[0])
    tail = ", ".join(w for _, w in diffs[:2])
    if head and tail:
        return head + ", " + tail
    return head or tail or "close overall"


DUP_FINGERPRINT = 0.95          # measured: same performance (master, remix, tune, partial redo) >= 0.953; unrelated <= 0.905


@functools.lru_cache(maxsize=1000)
def _fp_rows(fp):
    """Rows of a fingerprint (joined with spaces) as unit vectors."""
    rows = []
    for s in fp.split():
        r = [int(c) for c in s]
        n = math.sqrt(sum(x * x for x in r)) or 1.0
        rows.append([x / n for x in r])
    return rows


def fingerprint_match(fa, fb, max_lag=10):
    """Best mean cosine of two 2-frames-a-second chroma fingerprints over lags of up to 5 s (0-1)."""
    if not fa or not fb:
        return 0.0
    A, B = _fp_rows(" ".join(fa)), _fp_rows(" ".join(fb))
    best = 0.0
    short = min(len(A), len(B))
    for lag in range(-max_lag, max_lag + 1):
        tot = n = 0
        for i in range(0, len(A), 2):
            j = i + lag
            if 0 <= j < len(B):
                tot += sum(map(operator.mul, A[i], B[j]))
                n += 1
        if n * 2 >= 0.6 * short:
            best = max(best, tot / n)
    return best


def similar(sid, n=6):
    _dir(sid)
    ensure_features(sid)
    vecs, missing = library()
    if sid not in vecs:
        raise ValueError("could not index this song")
    me = vecs[sid]
    allv = list(vecs.values())
    stats = {"mfcc_mean": lib_stats(allv, "mfcc_mean"), "mfcc_std": lib_stats(allv, "mfcc_std")}
    rows = []
    for oid, v in vecs.items():
        if oid == sid:
            continue
        score, parts = similarity(me, v, stats)
        rows.append((score, oid, v, parts))
    rows.sort(key=lambda r: -r[0])
    out, dups = [], []
    for score, oid, v, parts in rows:
        rel = "version" if v.get("root") and v.get("root") == me.get("root") else None
        fm = fingerprint_match(me.get("fingerprint"), v.get("fingerprint"))
        dup = fm >= DUP_FINGERPRINT
        if dup:
            dups.append(oid)
        if len(out) < n or dup:
            out.append({"song": oid, "title": v.get("title"), "score": round(100 * score, 1),
                        "parts": dict((k, round(100 * x, 1) if x is not None else None) for k, x in parts.items()),
                        "reason": reason(me, v, parts), "duplicate": dup, "relation": rel,
                        "fingerprint": round(100 * fm, 1),
                        "key": v.get("key"), "bpm": v.get("bpm")})
    return {"song": sid, "title": me.get("title"), "indexed": len(vecs), "missing": len(missing), "results": out,
            "duplicates": dups, "me": {"key": me.get("key"), "bpm": me.get("bpm"), "lufs": me.get("lufs"),
                                       "centroid_hz": me.get("centroid_hz")}}


def map_row(v, fill):
    f = _fifths(v["tonic"], v["mode"]) if v.get("tonic") is not None else 0
    row = [math.log2(v.get("bpm") or 100.0), math.cos(2 * math.pi * f / 12.0), math.sin(2 * math.pi * f / 12.0),
           1.0 if v.get("mode") == "minor" else 0.0, math.log2(v.get("centroid_hz") or 500.0),
           v.get("onsets_per_s") or 0.0, v.get("pulse_clarity") or 0.0,
           v.get("valence") if v.get("valence") is not None else fill["valence"],
           v.get("arousal") if v.get("arousal") is not None else fill["arousal"],
           v.get("lufs") if v.get("lufs") is not None else (v.get("rms_db") or -14.0)]
    return row + list(v.get("band_balance_db") or [0.0] * 6) + list(v.get("mfcc_mean") or [0.0] * 13) + \
        list(v.get("mfcc_std") or [0.0] * 13)


def library_map():
    vecs, missing = library()
    ids = sorted(vecs)
    key = tuple((i, _index.get(i, (0,))[0]) for i in ids)
    if _map_cache.get("key") == key:
        res = dict(_map_cache["res"])
        res["missing"] = len(missing)
        return res
    vals = [v for v in vecs.values()]
    fill = {k: (sum(v[k] for v in vals if v.get(k) is not None) / max(1, sum(1 for v in vals if v.get(k) is not None)))
            for k in ("valence", "arousal")}
    X = [map_row(vecs[i], fill) for i in ids]
    xy, ev = [[0.0, 0.0] for _ in ids], [0.0, 0.0]
    if len(ids) >= 3:
        tmpd = tempfile.mkdtemp(prefix="insight-map-")
        try:
            src, dst = os.path.join(tmpd, "in.json"), os.path.join(tmpd, "out.json")
            _write_json(src, {"ids": ids, "X": X})
            run_tool(["map", src, dst])
            r = S.read_json(dst, {})
            xy, ev = r["xy"], r["explained"]
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)
    pts = [{"song": i, "title": vecs[i].get("title"), "x": xy[k][0], "y": xy[k][1], "bpm": vecs[i].get("bpm"),
            "key": vecs[i].get("key"), "project": vecs[i].get("project"), "engine": vecs[i].get("engine"),
            "parent": vecs[i].get("parent")} for k, i in enumerate(ids)]
    res = {"points": pts, "explained": ev, "indexed": len(ids), "missing": len(missing),
           "axes": "PCA of the sounds-like vectors (tempo, key, tone, timbre, mood, loudness)"}
    _map_cache.update({"key": key, "res": res})
    return res


def job_index(job):
    p = job.params
    want = p.get("songs")
    if isinstance(want, str):
        want = [x.strip() for x in want.split(",") if x.strip()]
    ids = want or sorted(x for x in os.listdir(S.SONGS)
                         if not x.startswith(".") and os.path.exists(os.path.join(S.SONGS, x, "song.wav")))
    fresh = _truthy(p.get("fresh"))
    todo = [sid for sid in ids if fresh or not features_fresh(sid)]
    job.tracker = S.Tracker(job, [["Indexing %d songs" % len(todo), 2 + 1.5 * len(todo), "__run_end__ index"],
                                  ["Vectors", 2, None]])
    t0 = time.time()
    failed = []
    if todo:
        tmpd = tempfile.mkdtemp(prefix="insight-idx-")
        try:
            specs, finals = [], {}
            for sid in todo:
                try:
                    sp = feature_spec(sid)
                except ValueError as e:
                    failed.append({"song": sid, "error": str(e)})
                    continue
                finals[os.path.join(tmpd, sid + ".json")] = (sid, sp["out"])
                sp["out"] = os.path.join(tmpd, sid + ".json")
                specs.append(sp)
            spec = os.path.join(tmpd, "spec.json")
            _write_json(spec, {"songs": specs})
            done = [0]

            def on_line(line):
                try:
                    r = json.loads(line)
                except ValueError:
                    return
                done[0] += 1
                sid, final = finals.get(r.get("out"), (None, None))
                job.detail = "indexed %d/%d" % (done[0], len(specs))
                job.progress = min(0.95, done[0] / float(max(1, len(specs))))
                if r.get("ok") and sid:
                    shutil.move(r["out"], final)
                elif sid:
                    failed.append({"song": sid, "error": r.get("error")})
            run_tool(["analyze", spec], job=job, on_line=on_line, timeout=7200)
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)
    if job.tracker:
        job.tracker.line("__run_end__ index")
    n = 0
    for sid in ids:
        f = features_fresh(sid)
        if f:
            try:
                write_vector(sid, f)
                n += 1
            except Exception as e:
                failed.append({"song": sid, "error": "vector: %s" % e})
    job.result = {"indexed": n, "computed": len(todo) - len(failed), "skipped": len(ids) - len(todo),
                  "failed": failed, "seconds": round(time.time() - t0, 1)}


def job_insight(job):
    sid = job.params.get("song")
    fresh = _truthy(job.params.get("fresh"))
    job.tracker = S.Tracker(job, [["Reading the audio", 4, None]])
    job.detail = "beats, chroma, self-similarity"
    st = structure(sid, fresh, job)
    ch = chords(sid)
    job.result = {"song": sid, "form": st["form"], "bpm": st["bpm"], "key": ch["key"]["name"],
                  "chords_summary": ch["summary"], "agreement": st["agreement"] and {
                      k: st["agreement"][k] for k in ("recall", "precision", "f1", "label_agree_pct")}}


# ---- endpoints -------------------------------------------------------------------------------------------------------------

def get_structure(q):
    return structure(q.get("song"), _truthy(q.get("fresh")))


def get_chords(q):
    return chords(q.get("song"), q.get("source") or "auto", _truthy(q.get("fresh")))


def get_midi(q):
    tr = q.get("tracks")
    want = [x.strip() for x in tr.split(",") if x.strip()] if tr else None
    return midi_export(q.get("song"), q.get("align") or "audio", want)


def get_instruments(q):
    d = _dir(q.get("song"))
    return S.read_json(os.path.join(d, "insight_instruments.json"), {}) or {}


def get_similar(q):
    try:
        n = max(1, min(50, int(q.get("n") or 6)))
    except ValueError:
        raise ValueError("n must be a number")
    return similar(q.get("song"), n)


def get_library_map(q):
    return library_map()


JOBS = {"instruments": job_instruments, "insight-index": job_index, "insight": job_insight}
GET = {"structure": get_structure, "chords": get_chords, "midi": get_midi, "instruments": get_instruments,
       "similar": get_similar, "library-map": get_library_map}
