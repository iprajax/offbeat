"""Release pack: upload-ready masters per platform, clean tags, cover art, synced lyrics, credits with an AI
disclosure, and a checks report, in one zip. No model: ffmpeg + the studio's own meters.

Nothing in a pack may name a model or a studio label. Every exported file is scanned after export (file name, tags
read back with ffprobe, the first and last bytes); one hit fails the pack. Titles are cleaned for the export only:
the library song is never renamed.
"""
import html, json, math, os, random, re, shutil, struct, subprocess, tempfile, time, unicodedata, zipfile
from concurrent.futures import ThreadPoolExecutor

import emotion

S = None


def register(studio):
    global S
    S = studio


# Loudness the big platforms play at. lufs None = the platform does not normalise by default.
PLATFORMS = {
    "soundcloud": {"name": "SoundCloud", "lufs": None, "max_lufs": -9.0, "tp": -1.0,
                   "note": "no loudness normalisation by default: listeners hear the level you upload"},
    "spotify": {"name": "Spotify", "lufs": -14.0, "tp": -1.0, "note": "normalises to about -14 LUFS"},
    "apple": {"name": "Apple Music", "lufs": -16.0, "tp": -1.0, "note": "Sound Check plays at about -16 LUFS"},
    "youtube": {"name": "YouTube", "lufs": -14.0, "tp": -1.0, "note": "turns louder uploads down to about -14 LUFS"},
}
PLATFORM_ALIASES = {"apple music": "apple", "apple-music": "apple", "applemusic": "apple", "yt": "youtube",
                    "youtube music": "youtube", "sc": "soundcloud"}
DEFAULT_PLATFORMS = ["soundcloud", "spotify", "apple", "youtube"]
DEFAULT_FORMATS = ["wav24", "mp3", "flac"]
STEMS = ["vocals", "instrumental", "drums", "bass", "guitar", "piano", "other"]
FIELDS = ("title", "artist", "album", "genre", "year", "isrc", "language", "explicit", "description")
COVER_STYLES = ("bloom", "orbit", "ridges")
COVER_PX = 3000


def CAPS():
    return {"installed": True, "model": None,
            "license": "no model: ffmpeg, the studio's meters and Quick Look for the cover image",
            "platforms": [dict(v, key=k) for k, v in PLATFORMS.items()], "formats": sorted(S.audiolab.EXPORTS.keys()),
            "cover_styles": list(COVER_STYLES), "cover_px": COVER_PX, "rasteriser": rasteriser(),
            "leak_words": list(CONTRACT_WORDS),
            "limits": "Synced lyrics need a take check (it times the sung words). Stems in a pack are the separated "
                      "stems: they do not sum exactly to a master."}


# ----------------------------------------------------------------------------------------- leak scan

CONTRACT_WORDS = ("yue", "ace", "audiocpp", "stable", "flamingo", "soulx", "remake", "take")
_L = r"[^\W\d_]"                       # one letter, any script
# Short fields (file names, title/artist/album/genre tags): the contract's words as whole words, digits may follow
# ("YuE2", "take 3", "ACE-Step"); "space", "mistake" or "unstable" do not match.
STRICT_RE = re.compile(r"(?<!%s)(yue|ace|audio[\s._-]?cpp|stable|flamingo|soulx|remake|take)(?!%s)" % (_L, _L), re.I)
# Free text (lyrics, description) and raw bytes: only names that cannot be ordinary words, since a lyric may well
# say "take my hand". "Ace music" in plain words is no model name: only the product's own spelling or a version is.
ACE_MUSIC = r"(?-i:ACE Music)(?!%s)|ace[_-]?music(?!%s)|ace music(?=[\s_-]*v?\d)" % (_L, _L)
MODEL_RE = re.compile(r"(?<!%s)(yue[\s_-]?\d|ace[\s_-]?step|" % _L + ACE_MUSIC + r"|audio[\s._-]?cpp|stable[\s_-]?audio|(?:music|audio)[\s_-]?flamingo"
                      r"|soulx|ht[\s_-]?demucs|demucs|ro[\s_-]?former|sheet[\s_-]?sage|qwen|mulacover|universr|rosvot"
                      r"|sam[\s_-]audio|magenta[\s_-]?realtime|dettato)", re.I)
FREE_TAGS = ("lyrics", "comment", "description", "synopsis", "unsyncedlyrics")


def find_leaks(text, strict=True, allow=()):
    """Model names / studio labels found in text -> sorted unique lower-case hits."""
    allow = set(re.sub(r"[^a-z0-9]", "", str(a).lower()) for a in (allow or ()))
    hits = set()
    if strict:
        hits.update(w for w in (re.sub(r"[\s._-]+", "", m.group(1).lower()) for m in STRICT_RE.finditer(text or ""))
                    if w not in allow)
    # names that are never ordinary words are leaks everywhere, allowed or not
    hits.update(re.sub(r"[\s._-]+", "", m.group(1).lower()) for m in MODEL_RE.finditer(text or ""))
    return sorted(hits)


def probe_tags(path):
    """Every tag ffprobe can read back: [(where, key, value)] for the container and each stream."""
    r = subprocess.run([S.audiolab.FFPROBE, "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json", path],
                       capture_output=True, text=True, errors="replace", timeout=60)
    try:
        data = json.loads(r.stdout or "{}")
    except ValueError:
        return []
    out = [("container", k, str(v)) for k, v in ((data.get("format") or {}).get("tags") or {}).items()]
    for i, st in enumerate(data.get("streams") or []):
        out += [("stream %d" % i, k, str(v)) for k, v in (st.get("tags") or {}).items()]
    return out


def _syncsafe(b):
    return (b[0] & 0x7f) << 21 | (b[1] & 0x7f) << 14 | (b[2] & 0x7f) << 7 | (b[3] & 0x7f)


def meta_bytes(path, cap=1 << 20):
    """The parts of a WAV, MP3, FLAC or PNG file that can hold text (headers and tag blocks) without the audio or
    picture data, as bytes. None for other formats."""
    size = os.path.getsize(path)
    out = []
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                out.append(head)
                pos = 12
                while pos + 8 <= size:
                    f.seek(pos)
                    h = f.read(8)
                    n = struct.unpack("<I", h[4:])[0]
                    out.append(h[:4] + b"\n")
                    if h[:4] != b"data":
                        out.append(f.read(min(n, cap)) + b"\n")
                    pos += 8 + n + (n & 1)
            elif head[:4] == b"fLaC":
                pos = 4
                while pos + 4 <= size:
                    f.seek(pos)
                    h = f.read(4)
                    n = struct.unpack(">I", b"\x00" + h[1:])[0]
                    body = f.read(min(n, cap))
                    if h[0] & 0x7f == 6 and len(body) >= 8:      # PICTURE: keep the MIME type and description only
                        ml = struct.unpack(">I", body[4:8])[0]
                        dl = struct.unpack(">I", body[8 + ml:12 + ml])[0] if len(body) >= 12 + ml else 0
                        body = body[:12 + ml + dl]
                    out.append(body + b"\n")
                    pos += 4 + n
                    if h[0] & 0x80:
                        break
            elif head[:3] == b"ID3":
                f.seek(0)
                h = f.read(10)
                n = _syncsafe(h[6:10])
                tag = f.read(n)
                pos = 0
                while pos + 10 <= len(tag) and tag[pos:pos + 4].strip(b"\x00"):
                    fid = tag[pos:pos + 4]
                    sz = _syncsafe(tag[pos + 4:pos + 8]) if h[3] >= 4 else struct.unpack(">I", tag[pos + 4:pos + 8])[0]
                    body = tag[pos + 10:pos + 10 + sz]
                    out.append(fid + b"\n" + (body[:64] if fid == b"APIC" else body) + b"\n")
                    pos += 10 + sz
                f.seek(10 + n)
                out.append(f.read(1024) + b"\n")                 # the first frame: the encoder's info tag
                if size > 128:
                    f.seek(size - 128)
                    t = f.read(128)
                    if t[:3] == b"TAG":
                        out.append(t)
            elif head[:8] == b"\x89PNG\r\n\x1a\n":
                import zlib
                pos = 8
                while pos + 12 <= size:
                    f.seek(pos)
                    h = f.read(8)
                    n, kind = struct.unpack(">I", h[:4])[0], h[4:8]
                    if kind not in (b"IDAT", b"IEND"):
                        body = f.read(min(n, cap))
                        if kind in (b"zTXt", b"iCCP", b"iTXt"):  # compressed text: read it; a colour profile: name only
                            key, _, rest = body.partition(b"\x00")
                            text = b""
                            try:
                                if kind == b"zTXt":
                                    text = zlib.decompress(rest[1:])
                                elif kind == b"iTXt":
                                    lang, _, r2 = rest[2:].partition(b"\x00")
                                    tk, _, r3 = r2.partition(b"\x00")
                                    text = lang + b"\n" + tk + b"\n" + (zlib.decompress(r3) if rest[:1] == b"\x01" else r3)
                            except zlib.error:
                                text = b""
                            body = key + b"\n" + text
                        out.append(kind + b"\n" + body + b"\n")
                    pos += 12 + n
            else:
                return None
    except (OSError, struct.error, IndexError):
        return None
    return b"".join(out)[:cap]


def ascii_views(blob):
    """Raw bytes as text, twice: as they are, and with NUL bytes dropped (how UTF-16 tag text reads). Every byte that
    is not printable ASCII becomes a line break, so a byte-order mark or binary neighbour cannot hide a word."""
    return [re.sub(r"[^\x20-\x7e]", "\n", b.decode("latin-1")) for b in (blob, blob.replace(b"\x00", b""))]


def _norm(word):
    return re.sub(r"[\s._-]+", "", word.lower())


GENERATED_TEXT = ("credits.txt", "checks.txt")       # the studio writes these: they must pass the strict list too


def scan_file(path, arcname, allow=()):
    """Leaks in one exported file -> [{"file", "where", "word"}].
    - file name: the strict word list;
    - tags as ffprobe reads them back: strict for title/artist/album/genre and every other short tag, model names
      only for free text (lyrics, comment, description), because a lyric may say "take my hand";
    - header and tag bytes (see meta_bytes): strict, except words the file's own free-text tags explain;
    - the first 256 KB and last 64 KB of the file: model names in any readable run of 6+ characters.
    Text files are read whole: strict for the ones the studio writes, model names for lyrics and description."""
    allowed = set(_norm(str(a)) for a in (allow or ()))
    base = os.path.basename(arcname)
    leaks = [{"file": arcname, "where": "file name", "word": w} for w in find_leaks(os.path.splitext(base)[0], True, allow)]
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".lrc", ".json", ".svg", ".md", ".csv"):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        leaks += [{"file": arcname, "where": "text", "word": w} for w in find_leaks(text, base in GENERATED_TEXT, allow)]
        return leaks
    free, seen_tags = {}, set()
    for where, k, v in probe_tags(path):
        if any(k.lower().startswith(x) for x in FREE_TAGS):
            if (k.lower(), v) not in seen_tags:              # the same text listed for container and stream counts once
                seen_tags.add((k.lower(), v))
                for m in STRICT_RE.finditer(v):
                    free[_norm(m.group(1))] = free.get(_norm(m.group(1)), 0) + 1
            leaks += [{"file": arcname, "where": "%s tag %s" % (where, k), "word": w} for w in find_leaks(v, False)]
        else:
            leaks += [{"file": arcname, "where": "%s tag %s" % (where, k), "word": w} for w in find_leaks(v, True, allow)]
    blob = meta_bytes(path)
    if blob is not None:
        for view in ascii_views(blob):
            got = {}
            for m in STRICT_RE.finditer(view):
                got[_norm(m.group(1))] = got.get(_norm(m.group(1)), 0) + 1
            leaks += [{"file": arcname, "where": "header bytes", "word": w} for w, n in sorted(got.items())
                      if w not in allowed and n > free.get(w, 0)]
            leaks += [{"file": arcname, "where": "header bytes", "word": w} for w in find_leaks(view, False)]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(262144)
        tail = b""
        if size > 262144:
            f.seek(max(262144, size - 65536))
            tail = f.read()
    for name, part in (("first bytes", head), ("last bytes", tail)):
        for view in ascii_views(part):
            runs = "\n".join(re.findall(r"[\x20-\x7e]{6,}", view))
            leaks += [{"file": arcname, "where": name, "word": w} for w in find_leaks(runs, False)]
    seen, out = set(), []
    for l in leaks:
        key = (l["where"], l["word"])
        if key not in seen:
            seen.add(key)
            out.append(l)
    return out


# ------------------------------------------------------------------------------------------ metadata

STUDIO_PREFIX = re.compile(r"^\s*(remake|restyle|cover|agent edit|score|ace test|ace)\s*·\s*", re.I)
LABEL_WORDS = {"cover", "lego", "test", "version", "fixed", "source", "take", "remake", "restyle", "repaint",
               "extend", "extended", "demo", "draft", "render", "redo"}
TAKE_RE = re.compile(r"[\s·\-–—|,]*(?<!%s)take\s*#?\d+(\s*/\s*\d+)?(?!%s)" % (_L, _L), re.I)
MODEL_TOKEN = re.compile(r"(?<!%s)(yue[\s_-]?\d\w*(-\d\w*)?|yue|ace[\s_-]?step([\s_-]?\d[\d.]*)?"
                         r"|(?:" % _L + ACE_MUSIC + r")([\s_-]?v?\d[\d.]*)?([\s_-]?flash)?|audio[\s._-]?cpp|stable[\s_-]?audio"
                         r"|(?:music|audio)[\s_-]?flamingo|soulx\w*|ht[\s_-]?demucs|sheet[\s_-]?sage\w*|qwen\w*|mulacover)(?!%s)" % _L, re.I)


def clean_title(title, parent_title=None, derived=False):
    """A release title without model names or studio labels: 'Ek Naya Raag (YuE2)' -> 'Ek Naya Raag'. Only studio
    shapes are removed (a model name, 'take 2', 'Remake · ', a derived version's ' · what' suffix); ordinary words
    stay, so 'Take Me Home' is untouched (the leak scan then asks about it)."""
    t = str(title or "").strip()
    if derived and parent_title and t.startswith(parent_title.strip() + " · "):
        t = parent_title.strip()
    for _ in range(3):
        t = STUDIO_PREFIX.sub("", t)

    def paren(m):
        inner = m.group(1)
        flagged = bool(MODEL_TOKEN.search(inner) or STRICT_RE.search(inner))
        rest = TAKE_RE.sub(" ", MODEL_TOKEN.sub(" ", inner))
        words = [w for w in re.split(r"[\s·,/+-]+", rest) if w]
        if not words or all(w.lower() in LABEL_WORDS or w.isdigit() for w in words):
            return " " if flagged or words else m.group(0)
        return "(%s)" % " ".join(words) if flagged else m.group(0)
    t = re.sub(r"\(([^()]*)\)", paren, t)
    t = TAKE_RE.sub(" ", t)
    t = MODEL_TOKEN.sub(" ", t)
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(\s*[·\-–—|,])+\s*$", "", t).strip()
    t = re.sub(r"^\s*([·\-–—|,]\s*)+", "", t)
    return t or "Untitled"


GENRE_WORDS = ("house", "techno", "trance", "garage", "dubstep", "drum and bass", "dnb", "hip hop", "hip-hop", "rap",
               "trap", "drill", "boom bap", "r&b", "rnb", "soul", "funk", "disco", "pop", "rock", "metal", "punk",
               "jazz", "blues", "country", "folk", "reggae", "reggaeton", "dancehall", "afrobeat", "afrobeats",
               "amapiano", "bhangra", "qawwali", "ghazal", "bollywood", "filmi", "classical", "bhajan", "kirtan",
               "sufi", "garba", "lavani", "lo-fi", "lofi", "ambient", "cinematic", "orchestral", "synthwave", "k-pop",
               "edm", "electronic", "indie", "acoustic", "ballad", "gospel", "latin", "salsa", "cumbia", "tappe",
               "carnatic", "hindustani", "devotional", "mantra", "chant", "fusion", "world")


def guess_genre(meta):
    """The genre for the tag: the listening notes' genre when there is one, else the shortest part of the style line
    that names a genre ('Punjabi afro house'), else the style line's first part."""
    lg = (meta.get("listen") or {}).get("genre")
    if isinstance(lg, dict) and lg.get("primary"):
        return str(lg["primary"])[:40]
    if isinstance(lg, str) and lg.strip():
        return lg.strip()[:40]
    parts = [p.strip() for p in (meta.get("style") or "").split(",") if p.strip()]
    best = None
    for p in parts:
        low = " %s " % p.lower()
        if any(re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(g), low) for g in GENRE_WORDS) and len(p.split()) <= 4:
            if "vocal" in low or "voice" in low or "bpm" in low or "mood" in low or "mix" in low:
                continue
            if best is None or len(p.split()) < len(best.split()):
                best = p
    g = best or (parts[0] if parts else "")
    g = MODEL_TOKEN.sub("", g).strip()
    return (g[:1].upper() + g[1:])[:40]


def effective_meta(sid, meta=None):
    """Release metadata: what the user saved (meta.release_meta) over defaults read from the song."""
    d = S.song_dir(sid)
    meta = meta if meta is not None else (S.read_json(os.path.join(d, "meta.json"), None))
    if not meta:
        raise ValueError("song not found: %s" % sid)
    rm = meta.get("release_meta") or {}
    parent_title = None
    if meta.get("parent"):
        try:
            pm = S.read_json(os.path.join(S.song_dir(meta["parent"]), "meta.json"), {}) or {}
            parent_title = pm.get("title")
        except ValueError:
            pass
    suggested = clean_title(meta.get("title"), parent_title, bool(meta.get("derived")))
    if parent_title and suggested == parent_title.strip():
        suggested = clean_title(parent_title)
    created = meta.get("created") or time.time()
    out = {"title": (rm.get("title") or "").strip() or suggested, "title_suggested": suggested,
           "library_title": meta.get("title") or "",
           "artist": (rm.get("artist") or meta.get("artist") or "").strip(),
           "album": (rm.get("album") or "").strip(), "genre": (rm.get("genre") or "").strip() or guess_genre(meta),
           "year": str(rm.get("year") or time.localtime(created).tm_year), "isrc": (rm.get("isrc") or "").strip(),
           "language": (rm.get("language") or meta.get("language") or "").strip().capitalize(),
           "explicit": rm.get("explicit") if isinstance(rm.get("explicit"), bool) else None,
           "allow_words": [str(w).lower() for w in (rm.get("allow_words") or [])],
           "saved": sorted(k for k in rm if k in FIELDS)}
    out["description"] = (rm.get("description") or "").strip() or default_description(meta, out)
    out["description_is_default"] = not (rm.get("description") or "").strip()
    return out


def disclosure(meta):
    """AI disclosure wording with no tool names (the provenance record in the studio has those)."""
    cls = S.rights.disclosure_text(meta)["classification"]
    declared = meta.get("authorship") or {}
    human = [k.replace("_", " ") for k, v in declared.items() if isinstance(v, str) and v.startswith("human")]
    if cls == "AI-assisted":
        line = "Music and vocals generated with AI music tools; %s by the artist." % (", ".join(human) or "direction and editing")
    else:
        line = "Music and vocals generated with AI music tools from the artist's prompt."
    return {"classification": cls, "line": line, "authorship": declared or S.rights.provenance(meta)["authorship"]}


def scrub(text):
    """Replace tool names in studio wording (rights reasons) with what the tool does."""
    roles = {"yue2": "the music model", "ace_step": "the music model", "ace_music": "the music model",
             "sheetsage2": "the melody transcription tool",
             "qwen3_asr": "the lyrics transcription tool", "mel_band_roformer": "the vocal separation tool",
             "htdemucs": "the stem separation tool", "dettato": "the audio-to-MIDI tool", "ced": "the tagging tool",
             "apollo": "the restoration tool", "audiocpp": "the inference engine"}
    for key, lic in S.rights.LICENSES.items():
        text = re.sub(re.escape(lic["name"]), roles.get(key, "an AI tool"), text, flags=re.I)
    text = MODEL_RE.sub("an AI tool", text)
    text = MODEL_TOKEN.sub("an AI tool", text)
    return text[:1].upper() + text[1:]


def default_description(meta, em):
    bits = [x for x in (em.get("genre"), "%s BPM" % int(round(float(meta["bpm"]))) if meta.get("bpm") else None,
                        meta.get("key")) if x]
    lines = ["%s%s" % (em["title"], " — " + ", ".join(bits) if bits else "")]
    an = S.read_json(os.path.join(S.song_dir(meta["id"]), "analysis.json"), None) if meta.get("id") else None
    secs = (an or {}).get("sections") or []
    if len(secs) >= 2:
        words = []
        for s in secs:
            w = str(s.get("word") or "").replace("mildly ", "")
            if w and (not words or words[-1] != w):
                words.append(w)
        if len(words) >= 2:
            mid = max(secs, key=lambda s: s.get("a", 0))
            peak = str(mid.get("word") or "").replace("mildly ", "")
            lines += ["", "Starts %s, peaks %s, ends %s." % (words[0], peak or words[len(words) // 2], words[-1])]
    disc = disclosure(meta)
    lines += ["", "%s. %s" % (disc["classification"], disc["line"])]
    return scrub_free("\n".join(lines))


def scrub_free(text):
    return MODEL_RE.sub("AI tools", text)


def post_metadata(body):
    sid = body.get("song") or ""
    new = {}
    for k in FIELDS + ("allow_words",):
        if k not in body:
            continue
        v = body[k]
        if k == "explicit":
            if v in (None, ""):
                new[k] = None
                continue
            v = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on", "explicit")
        elif k == "allow_words":
            v = sorted(set(re.sub(r"[^a-z0-9]", "", str(w).lower()) for w in (re.split(r"[\s,]+", v) if isinstance(v, str) else v or []) if str(w).strip()))
        elif k == "year":
            v = str(v or "").strip()
            if v and not re.fullmatch(r"(19|20)\d\d", v):
                raise ValueError("year must be four digits, e.g. 2026")
        elif k == "isrc":
            v = re.sub(r"[\s-]", "", str(v or "")).upper()
            if v and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", v):
                raise ValueError("ISRC looks like CC-XXX-YY-NNNNN (12 characters), e.g. QZ-ABC-26-00001")
        else:
            v = str(v or "").strip()
            if k != "description":
                v = " ".join(v.split())
            if len(v) > (5000 if k == "description" else 200):
                raise ValueError("%s is too long" % k)
        new[k] = v
    meta = S.update_meta(sid, lambda m: m.update(release_meta={
        k: v for k, v in dict(m.get("release_meta") or {}, **new).items() if v not in ("", [], None)}))
    return {"ok": True, "song": sid, "release_meta": meta["release_meta"], "meta": effective_meta(sid, meta)}


def safe_name(text):
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", str(text or ""))
    return re.sub(r"\s+", " ", t).strip(" .")[:80]


def zip_slug(title):
    """ASCII name for the zip: it travels in a download header, which cannot carry other scripts."""
    t = unicodedata.normalize("NFKD", S.qc.romanise(title)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[\s-]+", "-", re.sub(r"[^\w\s-]", "", t))[:40].strip("-") or "song"


def base_name(em):
    title = safe_name(em["title"]) or "Untitled"
    artist = safe_name(em["artist"])
    return "%s - %s" % (artist, title) if artist else title


def audio_tags(em, lyrics_plain, fmt):
    t = [("title", em["title"]), ("artist", em["artist"]), ("album_artist", em["artist"]), ("album", em["album"]),
         ("genre", em["genre"]), ("date", em["year"]), ("language", em["language"])]
    if em.get("isrc") and fmt in ("mp3", "flac"):
        t.append(("TSRC" if fmt == "mp3" else "ISRC", em["isrc"]))
    if lyrics_plain and fmt in ("mp3", "flac", "aac"):
        t.append(("lyrics", lyrics_plain))
    return [(k, str(v)) for k, v in t if v not in (None, "")]


# -------------------------------------------------------------------------------------------- lyrics

def lyric_blocks(lyrics):
    """[{"tag": "Verse", "lines": [...]}] in written order (text before any tag goes in an untagged block)."""
    blocks, cur = [], None
    for raw in (lyrics or "").splitlines():
        t = raw.strip()
        m = re.match(r"^\[([^\]]+)\]$", t)
        if m:
            cur = {"tag": m.group(1).strip(), "lines": []}
            blocks.append(cur)
        elif t:
            if cur is None:
                cur = {"tag": "", "lines": []}
                blocks.append(cur)
            cur["lines"].append(t)
    return blocks


def plain_lyrics(lyrics):
    """Lyrics for lyrics.txt and tags: the written lines, one blank line between sections, no [Section] tags."""
    return "\n\n".join("\n".join(b["lines"]) for b in lyric_blocks(lyrics) if b["lines"]).strip()


def _align(lines, idxs, heard):
    """Match the written lines lines[i] for i in idxs, in order, against timed heard words [(sounds, word)].
    A line is 'heard' when at least half of its sounds are found in order and one run is 3+ sounds long; it starts at
    its first matched word (moved back a little when the line's first sounds were not heard).
    -> {i: (start, end, match share)} for every i, start None when not heard."""
    import difflib
    out = dict((i, (None, None, 0.0)) for i in idxs)
    A, amap, starts = [], [], {}
    for i in idxs:
        starts[i] = len(amap)
        A.append(lines[i]["sounds"])
        amap += [i] * len(lines[i]["sounds"])
    bmap = []
    for j, (p, _) in enumerate(heard):
        bmap += [j] * len(p)
    a, b = "".join(A), "".join(p for p, _ in heard)
    if not a or not b:
        return out
    got = {}
    for i0, j0, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(n):
            got.setdefault(amap[i0 + k], []).append((i0 + k, bmap[j0 + k], n))
    for i in idxs:
        hits = got.get(i) or []
        size = max(1, len(lines[i]["sounds"]))
        share = round(len(hits) / float(size), 2)
        solid = [h for h in hits if h[2] >= (3 if size >= 6 else 2)]
        if share < 0.5 or not solid:
            out[i] = (None, None, share)
            continue
        first, last = solid[0], solid[-1]
        w0, w1 = heard[first[1]][1], heard[last[1]][1]
        t = float(w0["t0"])
        off = first[0] - starts[i]                           # sounds of the line before the first matched one
        if off > 0 and last[0] > first[0]:
            t -= min(2.0, off * (float(w1["t1"]) - float(w0["t0"])) / float(last[0] - first[0] + 1))
        out[i] = (max(0.0, t), float(w1["t1"]), share)
    return out


def sync_lines(lyrics, words, sections, duration):
    """Time every written line -> [{"t", "text", "source", "match", "end", "block"}].
    source "heard": the line starts where its first matched sung word starts (words = the take check's timed words,
    compared by sound so Devanagari and Latin spellings meet). "between": placed between timed neighbours of the same
    section. "section": spread over the score's section because nothing in it was heard. "guess": no section either.
    The score's sections keep repeated lines apart: each lyric block is first matched only against the words heard
    inside its own section; if matching the whole song at once times more lines, that result is used instead."""
    blocks = lyric_blocks(lyrics)
    lines = []
    for bi, b in enumerate(blocks):
        for li, text in enumerate(b["lines"]):
            lines.append({"text": text, "block": bi, "k": li, "n": len(b["lines"]),
                          "sounds": S.qc.phonetic(text).replace(" ", "")})
    if not lines:
        return []
    heard = [(S.qc.phonetic(w.get("word") or "").replace(" ", ""), w) for w in (words or [])]
    heard = [(p, w) for p, w in heard if p]
    # lyric blocks with lines <-> the score's sung sections, in order
    sung = [s for s in (sections or []) if (str(s[0]).lower().split() or [""])[0] in S.qc.SUNG]
    sung_blocks = [bi for bi, bl in enumerate(blocks) if bl["lines"]]
    span = {}
    if sung and len(sung) >= len(sung_blocks):
        for k, bi in enumerate(sung_blocks):
            span[bi] = (float(sung[k][1]), float(sung[k][2]))
    whole = _align(lines, list(range(len(lines))), heard)
    best = whole
    if span:
        local = {}
        for bi in sung_blocks:
            s0, s1 = span[bi]
            near = [(p, w) for p, w in heard if s0 - 3.0 <= float(w["t0"]) <= s1 + 3.0]
            local.update(_align(lines, [i for i, ln in enumerate(lines) if ln["block"] == bi], near))
        count = lambda res: sum(1 for v in res.values() if v[0] is not None)   # noqa: E731
        if count(local) >= count(whole):
            best = local
    last_t = -1.0
    for i, ln in enumerate(lines):
        t, end, share = best[i]
        ln["match"] = share
        if t is not None and t >= last_t:                     # a time that runs backwards is not kept
            ln["t"], ln["end"], ln["source"], last_t = t, end, "heard", t
        else:
            ln["t"], ln["end"], ln["source"] = None, None, None
    for bi in sung_blocks:
        mine = [ln for ln in lines if ln["block"] == bi]
        known = [(ln["k"], ln["t"]) for ln in mine if ln["t"] is not None]
        sp = span.get(bi)
        for ln in mine:
            if ln["t"] is not None:
                continue
            prev = [x for x in known if x[0] < ln["k"]]
            nxt = [x for x in known if x[0] > ln["k"]]
            if prev and nxt:
                (k0, t0), (k1, t1) = prev[-1], nxt[0]
                ln["t"], ln["source"] = t0 + (t1 - t0) * (ln["k"] - k0) / float(k1 - k0), "between"
            elif known and sp:
                step = (sp[1] - sp[0]) / float(ln["n"])        # one line's share of the section
                k0, t0 = (prev[-1] if prev else nxt[0])
                ln["t"], ln["source"] = t0 + step * (ln["k"] - k0), "between"
            elif sp:
                ln["t"], ln["source"] = sp[0] + 0.3 + (sp[1] - sp[0] - 0.3) * ln["k"] / float(ln["n"]), "section"
    idx = [i for i, ln in enumerate(lines) if ln["t"] is not None]
    for i, ln in enumerate(lines):                             # still untimed: a straight line between neighbours
        if ln["t"] is None:
            p = [j for j in idx if j < i]
            n = [j for j in idx if j > i]
            t0, i0 = (lines[p[-1]]["t"], p[-1]) if p else (0.0, -1)
            t1, i1 = (lines[n[0]]["t"], n[0]) if n else (duration, len(lines))
            ln["t"], ln["source"] = t0 + (t1 - t0) * (i - i0) / float(i1 - i0), "guess"
    last_t, out = 0.0, []
    for ln in lines:
        ln["t"] = max(last_t, min(max(0.0, duration - 0.5), ln["t"]))
        last_t = ln["t"]
        out.append({"t": round(ln["t"], 2), "text": ln["text"], "source": ln["source"], "match": ln["match"],
                    "end": round(ln["end"], 2) if ln.get("end") else None, "block": ln["block"]})
    return out


def lrc_stamp(t):
    t = max(0.0, t)
    return "[%02d:%05.2f]" % (int(t // 60), t - 60 * int(t // 60))


def build_lrc(sid, meta=None, em=None):
    """-> {"lrc", "synced", "lines", "matched", "total", "note"}. Without a take check there are no word times, so
    the result is the plain lyrics and says so."""
    d = S.song_dir(sid)
    meta = meta or S.read_json(os.path.join(d, "meta.json"), None)
    if not meta:
        raise ValueError("song not found: %s" % sid)
    em = em or effective_meta(sid, meta)
    plain = plain_lyrics(meta.get("lyrics"))
    if not plain:
        return {"lrc": "", "synced": False, "lines": [], "matched": 0, "total": 0, "note": "This song has no written lyrics."}
    words = S.read_json(os.path.join(d, "words.json"), None)
    if not words:
        note = ("Plain lyrics only: synced lyrics need a take check (it times the sung words). Run Check on this "
                "song, then open this again.")
        if os.path.exists(os.path.join(d, "words.json")):
            note = "Plain lyrics only: the take check heard no timed words in this song, so the lines cannot be synced."
        return {"lrc": plain + "\n", "synced": False, "lines": [], "matched": 0,
                "total": len([x for x in plain.split("\n") if x.strip()]), "note": note}
    wav = os.path.join(d, "song.wav")
    dur = S.audiolab.duration(wav) if os.path.exists(wav) else float(meta.get("duration") or 0)
    secs = [(str(x.get("name") or ""), float(x.get("t") or 0)) for x in (meta.get("sections") or [])]
    secs = [(n, t0, secs[i + 1][1] if i + 1 < len(secs) else dur) for i, (n, t0) in enumerate(secs)]
    lines = sync_lines(meta.get("lyrics"), S.qc.clean_words(words), secs, dur)
    head = ["[ti:%s]" % em["title"]]
    if em["artist"]:
        head.append("[ar:%s]" % em["artist"])
    if em["album"]:
        head.append("[al:%s]" % em["album"])
    head.append("[length:%02d:%02d]" % (int(dur) // 60, int(dur) % 60))
    body = []
    for i, ln in enumerate(lines):
        body.append(lrc_stamp(ln["t"]) + ln["text"])
        nxt = lines[i + 1]["t"] if i + 1 < len(lines) else dur
        end = ln["end"] or ln["t"] + 4.0
        if nxt - end > 8.0:                                  # long instrumental gap: clear the line
            body.append(lrc_stamp(min(end + 1.0, nxt - 0.5)))
    matched = sum(1 for ln in lines if ln["source"] == "heard")
    note = "%d of %d lines timed from the sung words; the rest placed between them or by section." % (matched, len(lines))
    if matched < 0.3 * len(lines):
        note += " Few lines were heard clearly: check the timings by ear before publishing."
    return {"lrc": "\n".join(head + [""] + body) + "\n", "synced": True, "lines": lines, "matched": matched,
            "total": len(lines), "note": note}


def get_lrc(params):
    return dict(build_lrc(params.get("song") or ""), song=params.get("song"))


# --------------------------------------------------------------------------------------------- cover

INK, PAPER, CORAL, ORANGE, AMBER, TEAL = "#121212", "#f2efe9", "#f47230", "#e76624", "#ffb454", "#00a888"
FONT = "'Avenir Next', 'Helvetica Neue', Helvetica, Arial, sans-serif"


def ramp(t, a=(0x8a, 0x33, 0x12), b=(0xff, 0xb4, 0x54)):
    t = max(0.0, min(1.0, t))
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def song_path(sid):
    """[(time 0..1, valence, arousal)] for the cover: the saved analysis, else a quick measurement of the audio."""
    d = S.song_dir(sid)
    an = S.read_json(os.path.join(d, "analysis.json"), None)
    pts = (an or {}).get("trajectory") or (S.read_json(os.path.join(d, "arc_traj.json"), {}) or {}).get("points")
    if not pts:
        wav = os.path.join(d, "song.wav")
        if os.path.exists(wav):
            drums = os.path.join(d, "stems", "drums.wav")
            abc = os.path.join(d, "score.abc")
            chords = emotion.chords_from_abc(S.read_text(abc))[0] if os.path.exists(abc) else None
            env = emotion.envelopes(wav, {"drums": drums} if os.path.exists(drums) else None)
            pts = emotion.trajectory(env, chords, 100.0)
    if not pts or len(pts) < 4:
        return [(i / 23.0, 0.2 * math.sin(i / 3.7), 0.1 + 0.5 * math.sin(i / 23.0 * math.pi)) for i in range(24)]
    t0, t1 = pts[0]["t"], pts[-1]["t"]
    return [((p["t"] - t0) / max(1e-6, t1 - t0), p["v"], p["a"]) for p in pts]


def smooth(vals, k=2):
    out = []
    for i in range(len(vals)):
        seg = vals[max(0, i - k):i + k + 1]
        out.append(sum(seg) / len(seg))
    return out


def spline(points, closed=False):
    """Catmull-Rom through points -> SVG path data (cubic Beziers)."""
    n = len(points)
    if n < 3:
        return "M" + " L".join("%.1f,%.1f" % p for p in points)

    def P(i):
        return points[i % n] if closed else points[max(0, min(n - 1, i))]
    d = ["M%.1f,%.1f" % points[0]]
    for i in range(n if closed else n - 1):
        p0, p1, p2, p3 = P(i - 1), P(i), P(i + 1), P(i + 2)
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        d.append("C%.1f,%.1f %.1f,%.1f %.1f,%.1f" % (c1[0], c1[1], c2[0], c2[1], p2[0], p2[1]))
    return " ".join(d) + (" Z" if closed else "")


def wrap_title(title, width=2560.0):
    """Largest type size at which the title fits in at most three lines -> (font size, [lines])."""
    words = title.split() or ["Untitled"]
    wide = any(ord(c) > 0x2e7f for c in title) or any(0x0900 <= ord(c) <= 0x0dff for c in title)
    per = 0.74 if wide else 0.6                           # average glyph advance per em (bold sans; Indic/CJK wider)
    for fs, max_lines in ((250, 1), (220, 2), (190, 2), (160, 2), (140, 3), (120, 3), (100, 3), (84, 3)):
        limit = int(width / (per * fs))
        lines, cur = [], ""
        for w in words:
            if cur and len(cur) + 1 + len(w) > limit:
                lines.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        if len(lines) <= max_lines and all(len(x) <= limit for x in lines):
            return fs, lines
    return 84, lines[:3]


def cover_svg(path, title, artist, style="bloom", seed=0, marks=()):
    """A 3000x3000 cover drawn from the song's own emotion path. Graphite ground, coral-to-amber for energy, teal
    for valence, title and artist set bottom left. marks = section starts as 0..1 times."""
    rnd = random.Random(int(seed))
    W = COVER_PX
    t = [p[0] for p in path]
    v = smooth([p[1] for p in path], 2)
    a = smooth([p[2] for p in path], 2)
    a01 = [max(0.0, min(1.0, (x + 1) / 2.0)) for x in a]
    lo, hi = min(a01), max(a01)
    rel = [(x - lo) / (hi - lo) if hi - lo > 1e-6 else 0.5 for x in a01]
    s = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d">' % (W, W, W, W),
         "<defs>",
         '<radialGradient id="bg" cx="50%" cy="41%" r="78%"><stop offset="0" stop-color="#2a1f19"/>'
         '<stop offset="0.55" stop-color="#171514"/><stop offset="1" stop-color="#0d0d0d"/></radialGradient>',
         '<radialGradient id="heat" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="#ffb454" stop-opacity="0.0"/>'
         '<stop offset="0.6" stop-color="#f47230" stop-opacity="0.16"/><stop offset="1" stop-color="#e76624" stop-opacity="0.34"/></radialGradient>',
         '<filter id="glow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="38"/></filter>',
         '<filter id="soft" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="90"/></filter>',
         "</defs>", '<rect width="%d" height="%d" fill="url(#bg)"/>' % (W, W)]
    cx, cy = W / 2.0, 1240.0
    if style == "orbit":
        R = 880.0
        rot = math.radians(rnd.uniform(-12, 12))

        def XY(vv, aa, k=1.0):
            x, y = vv * R * k, -aa * R * k
            return cx + x * math.cos(rot) - y * math.sin(rot), cy + x * math.sin(rot) + y * math.cos(rot)
        for r_, o in ((R, 0.55), (R * 0.5, 0.35)):
            s.append('<circle cx="%.0f" cy="%.0f" r="%.0f" fill="none" stroke="#3a322c" stroke-width="3" opacity="%.2f"/>' % (cx, cy, r_, o))
        s.append('<line x1="%.0f" y1="%.0f" x2="%.0f" y2="%.0f" stroke="#3a322c" stroke-width="3" opacity="0.5"/>' % (cx - R, cy, cx + R, cy))
        s.append('<line x1="%.0f" y1="%.0f" x2="%.0f" y2="%.0f" stroke="#3a322c" stroke-width="3" opacity="0.5"/>' % (cx, cy - R, cx, cy + R))
        # stretch the path to fill the disc (covers are pictures, not charts: scale is relative here)
        mv, ma = sum(v) / len(v), sum(a) / len(a)
        ext = max(max(abs(x - mv) for x in v), max(abs(y - ma) for y in a), 0.05)
        k = 0.82 / ext
        pts = [XY((x - mv) * k, (y - ma) * k) for x, y in zip(v, a)]
        d = spline(pts)
        s.append('<path d="%s" fill="none" stroke="%s" stroke-width="150" stroke-linecap="round" stroke-linejoin="round" opacity="0.30" filter="url(#soft)"/>' % (d, CORAL))
        for e in range(3, 0, -1):                            # echoes of the path, fading outward
            pe = [XY((x - mv) * k * (1 + 0.07 * e), (y - ma) * k * (1 + 0.07 * e)) for x, y in zip(v, a)]
            s.append('<path d="%s" fill="none" stroke="%s" stroke-width="5" stroke-linejoin="round" opacity="%.2f"/>' % (spline(pe), AMBER, 0.34 - 0.08 * e))
        n = len(pts)
        for i in range(1, n):
            s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%.0f" stroke-linecap="round"/>'
                     % (pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1], ramp(i / float(n - 1)), 18 + 22 * rel[i]))
        s.append('<circle cx="%.1f" cy="%.1f" r="30" fill="%s" stroke="%s" stroke-width="10"/>' % (pts[0][0], pts[0][1], INK, TEAL))
        s.append('<circle cx="%.1f" cy="%.1f" r="44" fill="%s"/>' % (pts[-1][0], pts[-1][1], AMBER))
    elif style == "ridges":
        rows, x0, x1, top, bottom = 34, 300.0, W - 300.0, 520.0, 2020.0
        n = len(t)
        shift = rnd.uniform(-0.08, 0.08)
        for r_ in range(rows):
            f = r_ / float(rows - 1)
            base = top + (bottom - top) * f
            c = min(1.0, max(0.0, f + shift))                 # where along the song this row looks
            pts = []
            for i in range(n):
                wgt = math.exp(-((t[i] - c) / 0.22) ** 2)
                edge = math.sin(math.pi * t[i]) ** 0.6
                h = (0.12 + 0.88 * wgt) * (0.25 + 0.75 * rel[i]) * edge * 330.0
                pts.append((x0 + (x1 - x0) * t[i], base - h))
            d = spline(pts)
            s.append('<path d="%s L%.1f,%.1f L%.1f,%.1f Z" fill="#141312" stroke="none"/>' % (d, x1, base + 60, x0, base + 60))
            s.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.1f" stroke-linejoin="round" stroke-linecap="round" opacity="%.2f"/>'
                     % (d, ramp(f), 7.0, 0.55 + 0.45 * f))
        vy = [(x0 + (x1 - x0) * t[i], bottom + 150 - 110 * v[i]) for i in range(n)]
        s.append('<path d="%s" fill="none" stroke="%s" stroke-width="9" stroke-linecap="round" opacity="0.95"/>' % (spline(vy), TEAL))
    else:                                                     # bloom: time runs clockwise from the top, energy is the radius
        R0, R1 = 320.0, 1030.0
        rot = math.radians(rnd.uniform(-25, 25))
        n = len(t)

        def loop(vals, share=0.14):                           # ease the end into the start: the ring has no seam
            k = max(2, int(len(vals) * share))
            out = list(vals)
            for j in range(k):
                w = (j + 1) / float(k + 1)
                w = w * w * (3 - 2 * w)
                out[len(vals) - k + j] = vals[len(vals) - k + j] * (1 - w) + vals[0] * w
            return out
        rel, v = loop(rel), loop(v)

        def ring(k, wob=0.0):
            pts = []
            for i in range(n):
                ang = -math.pi / 2 + rot + 2 * math.pi * t[i] * (n - 1) / float(n)
                r_ = (R0 + (R1 - R0) * (0.18 + 0.82 * rel[i])) * k + wob * math.sin(5 * ang + k * 9)
                pts.append((cx + r_ * math.cos(ang), cy + r_ * math.sin(ang)))
            return pts
        outer = ring(1.0)
        s.append('<path d="%s" fill="%s" opacity="0.20" filter="url(#soft)"/>' % (spline(outer, True), CORAL))
        s.append('<path d="%s" fill="url(#heat)"/>' % spline(outer, True))
        layers = 9
        for j in range(layers):
            k = 0.36 + 0.64 * j / float(layers - 1)
            s.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.1f" stroke-linejoin="round" opacity="%.2f"/>'
                     % (spline(ring(k, 10.0 * (1 - k)), True), ramp(j / float(layers - 1)), 4 + 5 * j / float(layers - 1),
                        0.30 + 0.70 * j / float(layers - 1)))
        s.append('<path d="%s" fill="none" stroke="%s" stroke-width="26" stroke-linejoin="round" opacity="0.45" filter="url(#glow)"/>' % (spline(outer, True), AMBER))
        vr = [(cx + (R0 * 0.62 + 120 * v[i]) * math.cos(-math.pi / 2 + rot + 2 * math.pi * t[i] * (n - 1) / float(n)),
               cy + (R0 * 0.62 + 120 * v[i]) * math.sin(-math.pi / 2 + rot + 2 * math.pi * t[i] * (n - 1) / float(n))) for i in range(n)]
        s.append('<path d="%s" fill="none" stroke="%s" stroke-width="9" stroke-linejoin="round" opacity="0.95"/>' % (spline(vr, True), TEAL))
        for m in marks:                                       # section starts: short ticks outside the bloom
            ang = -math.pi / 2 + rot + 2 * math.pi * m * (n - 1) / float(n)
            i = min(range(n), key=lambda j: abs(t[j] - m))
            r0 = R0 + (R1 - R0) * (0.18 + 0.82 * rel[i]) + 70          # just outside the bloom at that moment
            s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="6" stroke-linecap="round" opacity="0.55"/>'
                     % (cx + r0 * math.cos(ang), cy + r0 * math.sin(ang), cx + (r0 + 60) * math.cos(ang), cy + (r0 + 60) * math.sin(ang), PAPER))
        s.append('<circle cx="%.1f" cy="%.1f" r="20" fill="%s"/>' % (outer[0][0], outer[0][1], PAPER))
    fs, lines = wrap_title(title)
    has_artist = bool((artist or "").strip())
    y = 2790.0 - (150.0 if has_artist else 0.0) - (len(lines) - 1) * fs * 1.08
    s.append('<rect x="220" y="%.0f" width="150" height="12" rx="6" fill="%s"/>' % (y - fs * 1.0 - 60, CORAL))
    for i, ln in enumerate(lines):
        s.append('<text x="214" y="%.0f" font-family="%s" font-weight="700" font-size="%d" fill="%s">%s</text>'
                 % (y + i * fs * 1.08, FONT, fs, PAPER, html.escape(ln)))
    if has_artist:
        s.append('<text x="222" y="2790" font-family="%s" font-weight="500" font-size="92" letter-spacing="10" fill="%s">%s</text>'
                 % (FONT, CORAL, html.escape(artist.strip().upper() if artist.isascii() else artist.strip())))
    s.append("</svg>")
    return "\n".join(s)


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def rasteriser():
    for name, path in (("qlmanage", "/usr/bin/qlmanage"), ("sips", "/usr/bin/sips"), ("chrome", CHROME)):
        if os.path.exists(path):
            return name
    return None


def png_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return struct.unpack(">II", head[16:24])
    except (OSError, struct.error):
        return None


def image_stats(path):
    """(std dev, share of pixels away from the median) of a 64x64 grey thumbnail: a blank render has ~0 for both."""
    r = subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-i", path, "-vf", "scale=64:64", "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "gray", "-"], capture_output=True, timeout=60)
    px = list(r.stdout)
    if len(px) < 64 * 64:
        return 0.0, 0.0
    m = sum(px) / float(len(px))
    sd = math.sqrt(sum((p - m) ** 2 for p in px) / len(px))
    med = sorted(px)[len(px) // 2]
    return sd, sum(1 for p in px if abs(p - med) > 12) / float(len(px))


def rasterise(svg, png):
    """SVG -> exactly 3000x3000 PNG with Quick Look, then sips, then headless Chrome; each result is checked for size
    and for not being blank. Returns the tool that worked."""
    tried = []
    for tool in ("qlmanage", "sips", "chrome"):
        tmp = tempfile.mkdtemp(prefix="songstudio-cover-")
        try:
            out = os.path.join(tmp, "out.png")
            if tool == "qlmanage" and os.path.exists("/usr/bin/qlmanage"):
                src = os.path.join(tmp, "cover.svg")
                shutil.copy(svg, src)
                subprocess.run(["/usr/bin/qlmanage", "-t", "-s", str(COVER_PX), "-o", tmp, src], capture_output=True, timeout=90)
                if os.path.exists(src + ".png"):
                    os.rename(src + ".png", out)
            elif tool == "sips" and os.path.exists("/usr/bin/sips"):
                subprocess.run(["/usr/bin/sips", "-s", "format", "png", svg, "--out", out], capture_output=True, timeout=90)
            elif tool == "chrome" and os.path.exists(CHROME):
                subprocess.run([CHROME, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=1",
                                "--user-data-dir=" + os.path.join(tmp, "profile"), "--window-size=%d,%d" % (COVER_PX, COVER_PX),
                                "--screenshot=" + out, "file://" + svg], capture_output=True, timeout=120)
            else:
                continue
            size = png_size(out) if os.path.exists(out) else None
            if size != (COVER_PX, COVER_PX):
                tried.append("%s: %s" % (tool, "no image" if not size else "%dx%d" % size))
                continue
            sd, away = image_stats(out)
            if sd < 3.0 or away < 0.01:
                tried.append("%s: blank image" % tool)
                continue
            shutil.move(out, png)
            return tool
        except (OSError, subprocess.SubprocessError) as e:
            tried.append("%s: %s" % (tool, e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    raise RuntimeError("could not turn the cover into a PNG (%s)" % ("; ".join(tried) or "no rasteriser on this Mac"))


def make_cover(sid, style=None, seed=None, allow=()):
    d = S.song_dir(sid)
    meta = S.read_json(os.path.join(d, "meta.json"), None)
    if not meta:
        raise ValueError("song not found: %s" % sid)
    given = seed not in (None, "")
    if not given:
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(sid)) % 100000
    try:
        seed = int(seed)
    except (TypeError, ValueError):
        raise ValueError("seed must be a whole number")
    style = str(style or "").strip().lower()
    if style in ("", "auto", "automatic"):                    # automatic: a new seed may bring a new look
        style = COVER_STYLES[seed % len(COVER_STYLES)] if given else COVER_STYLES[0]
    if style not in COVER_STYLES:
        raise ValueError("cover style must be one of: %s" % ", ".join(COVER_STYLES))
    em = effective_meta(sid, meta)
    dur = float(meta.get("duration") or 0) or 1.0
    marks = [float(x.get("t") or 0) / dur for x in (meta.get("sections") or []) if 0 < float(x.get("t") or 0) < dur]
    svg = cover_svg(song_path(sid), em["title"], em["artist"], style, seed, marks)
    bad = find_leaks(em["title"] + " " + em["artist"], True, list(em["allow_words"]) + list(allow or ()))
    if bad:
        raise ValueError("the cover would show “%s”: set a clean release title first" % ", ".join(bad))
    sp, pp = os.path.join(d, "cover.svg"), os.path.join(d, "cover.png")
    with open(sp, "w", encoding="utf-8") as f:
        f.write(svg)
    tool = rasterise(sp, pp)
    S.update_meta(sid, {"cover": {"style": style, "seed": seed, "file": "cover.png", "svg": "cover.svg", "created": time.time(),
                                  "title": em["title"], "artist": em["artist"]}})
    v = int(time.time())
    return {"song": sid, "svg_url": "/files/songs/%s/cover.svg?v=%d" % (sid, v), "png_url": "/files/songs/%s/cover.png?v=%d" % (sid, v),
            "style": style, "seed": seed, "width": COVER_PX, "height": COVER_PX, "renderer": tool,
            "title": em["title"], "artist": em["artist"]}


def post_cover(body):
    return make_cover(body.get("song") or "", body.get("style"), body.get("seed"))


# -------------------------------------------------------------------------------------------- checks

_METER_CACHE = {}


def _astats(text):
    def g(name):
        x = re.search(r"%s:\s+(-?[\d.]+|-?inf)" % re.escape(name), text)
        return None if (not x or "inf" in x.group(1)) else float(x.group(1))
    peak, count, flat = g("Peak level dB"), g("Peak count"), g("Flat factor")
    # samples sitting at full scale are digital clipping (a clean peak touches the top once or twice)
    return peak, (int(count or 0) if (peak is not None and peak >= -0.01 and (count or 0) > 4) else 0), flat or 0.0


def clipped_samples(path):
    """How many samples sit at full scale. (audiolab.stats()["clips"] reads an astats line this ffmpeg does not
    print, so it is always 0; this reads the peak level and the peak count instead.)"""
    return _astats(S.audiolab._run(["-i", path, "-af", "astats=measure_perchannel=none", "-f", "null", "-"]).stderr)[1]


def song_meters(wav):
    """Loudness, true peak, samples at full scale, and silence at both ends (cached per file state)."""
    st = os.stat(wav)
    key = (wav, st.st_mtime_ns, st.st_size)
    if key in _METER_CACHE:
        return _METER_CACHE[key]
    al = S.audiolab
    m = al.loudness(wav)
    sil = al._run(["-i", wav, "-af", "astats=measure_perchannel=none,silencedetect=noise=-60dB:d=0.15", "-f", "null", "-"]).stderr
    peak, clipped, flat = _astats(sil)
    dur = al.duration(wav)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", sil)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", sil)]
    head = ends[0] if starts and starts[0] <= 0.02 and ends else 0.0
    tail = dur - starts[-1] if starts and len(ends) < len(starts) else (dur - starts[-1] if starts and ends and ends[-1] >= dur - 0.05 else 0.0)
    if m["i"] is not None and m["i"] <= -70.0:               # ebur128's floor: nothing passed its gate
        m["i"] = None
    res = {"lufs": m["i"], "lra": m["lra"], "true_peak": m["tp"], "sample_peak": peak, "duration": round(dur, 2),
           "clipped": clipped, "flat": flat, "head_silence": round(max(0.0, head), 2), "tail_silence": round(max(0.0, tail), 2),
           "tail_db": al.tail_level(wav)}
    _METER_CACHE.clear() if len(_METER_CACHE) > 64 else None
    _METER_CACHE[key] = res
    return res


def platform_list(raw):
    if raw in (None, "", []):
        return list(DEFAULT_PLATFORMS)
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(",") if x.strip()] if not raw.strip().startswith("[") else json.loads(raw)
    out = []
    for p in raw:
        k = str(p).strip().lower()
        k = PLATFORM_ALIASES.get(k, k)
        if k not in PLATFORMS:
            raise ValueError("unknown platform: %s (use %s)" % (p, ", ".join(PLATFORMS)))
        if k not in out:
            out.append(k)
    return out


def master_plan(m, platforms):
    """Which masters a pack needs: [{"key", "platforms": [...], "target": LUFS or None (= keep the file as it is),
    "label"}]. Platforms that want the same loudness share one file; a file that already meets a platform is used
    as it is."""
    lufs, tp = m.get("lufs"), m.get("true_peak")
    plan = []
    for k in platforms:
        p = PLATFORMS[k]
        if lufs is None:
            target = None
        elif p["lufs"] is None:                               # no normalisation: keep the level, fix only what breaks
            too_loud = lufs > p["max_lufs"]
            target = None if (not too_loud and tp is not None and tp <= p["tp"]) else min(lufs, p["max_lufs"])
        else:
            target = None if (abs(lufs - p["lufs"]) <= 0.5 and tp is not None and tp <= p["tp"]) else p["lufs"]
        key = "as-is" if target is None else "%.1f" % target
        hit = next((x for x in plan if x["key"] == key), None)
        if hit:
            hit["platforms"].append(k)
        else:
            plan.append({"key": key, "platforms": [k], "target": target})
    for x in plan:
        names = ", ".join(PLATFORMS[k]["name"] for k in x["platforms"])
        x["label"] = "%s (%s)" % (names, "%.0f LUFS" % round(x["target"]) if x["target"] is not None else "unchanged")
    return plan


def rights_of(meta):
    flags = set(meta.get("rights_flags") or [])
    pid, hops = meta.get("parent"), 0
    while pid and hops < 8:                                    # flags of the whole lineage
        try:
            pm = S.read_json(os.path.join(S.song_dir(pid), "meta.json"), {}) or {}
        except ValueError:
            break
        flags.update(pm.get("rights_flags") or [])
        pid, hops = pm.get("parent"), hops + 1
    return S.rights.commercial(meta, sorted(flags))


def base_checks(sid, meta, em, m, platforms):
    """Checks that do not need the exported files (the preview shows these; the pack repeats them, then adds its own)."""
    checks = []

    def add(cid, ok, level, text):
        checks.append({"id": cid, "ok": bool(ok), "level": level, "text": text})
    lufs, tp = m.get("lufs"), m.get("true_peak")
    for k in platforms:
        p = PLATFORMS[k]
        if lufs is None:
            add("loudness-" + k, False, "bad", "%s: the song is silent." % p["name"])
        elif p["lufs"] is None:
            ok = lufs <= p["max_lufs"] and tp <= p["tp"]
            why = []
            if lufs > p["max_lufs"]:
                why.append("louder than about %.0f LUFS, which usually means audible limiting" % p["max_lufs"])
            if tp > p["tp"]:
                why.append("true peak above %.0f dBTP can distort after the platform's encoder" % p["tp"])
            add("loudness-" + k, ok, "ok" if ok else "warn",
                "%s (%s): %.1f LUFS, true peak %.1f dBTP%s." % (p["name"], p["note"], lufs, tp,
                                                                " — fine as it is" if ok else ": " + "; ".join(why) + ". The pack makes a corrected master"))
        else:
            diff = lufs - p["lufs"]
            ok = abs(diff) <= 0.5 and tp <= p["tp"]
            if ok:
                msg = "on target"
            elif diff > 0.5:
                msg = "%.1f LU louder than the platform plays: it will be turned down. The pack includes a %.0f LUFS master" % (diff, p["lufs"])
            else:
                msg = "%.1f LU quieter than the platform's level. The pack includes a %.0f LUFS master" % (-diff, p["lufs"])
            if tp > p["tp"]:
                msg += "; true peak %.1f dBTP is above %.0f" % (tp, p["tp"])
            add("loudness-" + k, ok, "ok" if ok else "info",
                "%s (%s): this song is %.1f LUFS, true peak %.1f dBTP: %s." % (p["name"], p["note"], lufs, tp, msg))
    add("clipping", not m.get("clipped"), "ok" if not m.get("clipped") else "bad",
        "No clipped samples." if not m.get("clipped") else
        "%d samples sit at full scale: the source is clipped. Re-master from an unclipped mix." % m["clipped"])
    head, tail, tail_db = m.get("head_silence") or 0.0, m.get("tail_silence") or 0.0, m.get("tail_db")
    add("silence-head", head <= 1.0, "ok" if head <= 1.0 else "warn",
        "Starts %s." % ("right away" if head < 0.15 else "after %.1f s of silence" % head) if head <= 1.0 else
        "%.1f s of silence before the music: trim the start." % head)
    if tail > 4.0:
        add("silence-tail", False, "warn", "%.1f s of silence at the end: trim the tail." % tail)
    elif tail < 0.05 and tail_db is not None and tail_db > -30:
        add("silence-tail", False, "warn", "Ends abruptly (the last second is at %.0f dB): add a fade or let the tail ring out." % tail_db)
    else:
        add("silence-tail", True, "ok", "Ends cleanly%s." % (" (%.1f s of silence after the last note)" % tail if tail >= 0.3 else ""))
    need = [k for k in ("title", "artist", "genre", "year") if not em.get(k)]
    nice = [k for k in ("language", "explicit") if em.get(k) in (None, "")]
    text = "Title, artist, genre and year are set." if not need else "Missing: %s." % ", ".join(need)
    if nice:
        text += " Not set yet: %s%s." % (", ".join(nice), " (platforms ask for these)" if not need else "")
    if em.get("description_is_default"):
        text += " The description is the studio's draft: edit it before uploading."
    add("metadata", not need, "ok" if not need and not nice else ("warn" if need else "info"), text)
    if em["library_title"].strip() != em["title"]:
        # the library name is not quoted: it may hold the very words the pack must not contain
        add("title", True, "info", "The pack uses the title “%s”. The song keeps its own name in the library." % em["title"])
    leaks = [("title", w) for w in find_leaks(em["title"], True, em["allow_words"])]
    for f in ("artist", "album", "genre"):
        leaks += [(f, w) for w in find_leaks(em.get(f) or "", True, em["allow_words"])]
    leaks += [("description", w) for w in find_leaks(em.get("description") or "", False)]
    leaks += [("lyrics", w) for w in find_leaks(meta.get("lyrics") or "", False)]
    if leaks:
        add("leak", False, "bad", "Model or studio words in the release text: %s. Change them (or, when a word is really part of "
            "the name, add it to the allowed words) or the pack will fail." % ", ".join("“%s” in the %s" % (w, f) for f, w in leaks))
        checks[-1]["words"] = [{"field": f, "word": w} for f, w in leaks]     # for a "this word is part of the name" button
    else:
        add("leak", True, "ok", "No model or studio names in the title, tags, description or lyrics. Every exported file is scanned again.")
    r = rights_of(meta)
    add("rights", r["light"] != "red", {"green": "ok", "amber": "info", "red": "bad"}[r["light"]],
        "Rights: %s. %s" % (r["light"], " ".join(scrub(x) for x in r["reasons"])))
    disc = disclosure(meta)
    rules = {p["name"]: p for p in S.rights.PLATFORMS}
    for k in platforms:
        rule = rules.get(PLATFORMS[k]["name"])
        if rule:
            add("disclosure-" + k, rule["status"] != "no", "info" if rule["status"] != "no" else "bad",
                "%s: %s" % (rule["name"], rule["rule"]))
        else:
            add("disclosure-" + k, True, "info", "%s: no AI rule on file in this studio: read the platform's current terms before uploading."
                % PLATFORMS[k]["name"])
    add("disclosure", True, "info", "%s. %s" % (disc["classification"], disc["line"]))
    return checks


def planned_files(sid, meta, em, m, platforms, formats, stems):
    base = base_name(em)
    plan = master_plan(m, platforms)
    files = []
    for i, x in enumerate(plan):
        if i == 0:
            for fmt in formats:
                e = S.audiolab.EXPORTS[fmt]
                files.append({"name": "%s.%s" % (base, e["ext"]), "kind": "audio", "note": "%s · %s" % (e["label"], x["label"])})
        else:
            files.append({"name": "masters/%s [%s].wav" % (base, master_tag(x)), "kind": "master", "note": "WAV 24-bit · " + x["label"]})
    d = S.song_dir(sid)
    if stems:
        for n in STEMS:
            if os.path.exists(os.path.join(d, "stems", n + ".wav")):
                files.append({"name": "stems/%s - %s.wav" % (safe_name(em["title"]), n), "kind": "stem", "note": "WAV 24-bit, separated stem"})
    files.append({"name": "cover.png", "kind": "cover", "note": "%d×%d%s" % (COVER_PX, COVER_PX, "" if os.path.exists(os.path.join(d, "cover.png")) else " (will be drawn)")})
    if plain_lyrics(meta.get("lyrics")):
        files.append({"name": "lyrics.txt", "kind": "lyrics", "note": "plain lyrics"})
        if S.read_json(os.path.join(d, "words.json"), None):
            files.append({"name": "lyrics.lrc", "kind": "lyrics", "note": "synced lyrics"})
    files += [{"name": "description.txt", "kind": "text", "note": "upload description"},
              {"name": "credits.txt", "kind": "text", "note": "credits and AI disclosure"},
              {"name": "checks.txt", "kind": "report", "note": "what was measured"}]
    return files


def master_tag(x):
    names = " ".join(PLATFORMS[k]["name"] for k in x["platforms"])
    return "%s %s" % (names, "%.0f LUFS" % round(x["target"]) if x["target"] is not None else "unchanged")


def get_preview(params):
    sid = params.get("song") or ""
    d, meta, _, _ = S.load_song(sid)
    wav = os.path.join(d, "song.wav")
    if not os.path.exists(wav):
        raise ValueError("this song has no audio")
    platforms = platform_list(params.get("platforms"))
    stems = str(params.get("stems") or "").lower() in ("1", "true", "yes", "on")
    em = effective_meta(sid, meta)
    m = song_meters(wav)
    checks = base_checks(sid, meta, em, m, platforms)
    has_words = bool(S.read_json(os.path.join(d, "words.json"), None))
    if not plain_lyrics(meta.get("lyrics")):
        checks.append({"id": "lyrics", "ok": True, "level": "info", "text": "No written lyrics: the pack has no lyrics files."})
    elif has_words:
        checks.append({"id": "lyrics", "ok": True, "level": "ok", "text": "Synced lyrics are available (timed words from the take check)."})
    else:
        checks.append({"id": "lyrics", "ok": True, "level": "info", "text": "Plain lyrics only: synced lyrics need a take check on this song."})
    has_cover = os.path.exists(os.path.join(d, "cover.png"))
    pack = meta.get("release")                                # a derived version inherits its parent's: only this song's counts
    if pack and not os.path.exists(os.path.join(d, pack.get("zip") or "?")):
        pack = None
    checks.append({"id": "cover", "ok": True, "level": "ok" if has_cover else "info",
                   "text": "Cover art is ready (%d×%d)." % (COVER_PX, COVER_PX) if has_cover else "No cover yet: the pack draws one from the song's emotion path."})
    formats = [f for f in re.split(r"[,\s]+", str(params.get("formats") or "")) if f in S.audiolab.EXPORTS] or list(DEFAULT_FORMATS)
    if "wav24" not in formats:
        formats.insert(0, "wav24")
    out = {"song": sid, "files": planned_files(sid, meta, em, m, platforms, formats, stems), "checks": checks,
           "meta": em, "meters": m, "platforms": platforms, "masters": master_plan(m, platforms),
           "ok": not any(c["level"] == "bad" for c in checks), "last_pack": pack}
    if has_cover:
        v = int(os.path.getmtime(os.path.join(d, "cover.png")))
        out["cover"] = {"png_url": "/files/songs/%s/cover.png?v=%d" % (sid, v), "svg_url": "/files/songs/%s/cover.svg?v=%d" % (sid, v)}
    return out


# ---------------------------------------------------------------------------------------------- pack

def export_audio(src, out, fmt, tags, cover=None, gain_db=0.0, rate=None):
    """One tagged file. Unlike a plain copy this drops every tag the source carried (-map_metadata -1) and writes no
    encoder strings, so only the tags given here can be in the file."""
    e = S.audiolab.EXPORTS[fmt]
    args = ["-y", "-i", src]
    if cover and fmt in ("mp3", "flac", "aac"):
        args += ["-i", cover, "-map", "0:a", "-map", "1:v", "-c:v", "mjpeg", "-q:v", "3", "-vf", "scale=1600:1600",
                 "-flags:v", "+bitexact", "-disposition:v", "attached_pic",
                 "-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"]
    else:
        args += ["-map", "0:a"]
    args += ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact"]
    eargs = list(e["args"])
    af = []
    if abs(gain_db) > 1e-3:
        af.append("volume=%.2fdB" % gain_db)
    if "-af" in eargs:
        i = eargs.index("-af")
        af.append(eargs[i + 1])
        del eargs[i:i + 2]
    if af:
        args += ["-af", ",".join(af)]
    if rate:
        args += ["-ar", str(rate)]
    args += eargs
    lyrics = None
    for k, v in tags or []:
        if k == "lyrics" and fmt == "mp3":                    # ffmpeg cannot write the lyrics frame: added below
            lyrics = str(v)[:8000]
            continue
        args += ["-metadata", "%s=%s" % (k, str(v)[:8000] if k == "lyrics" else str(v).replace("\n", " ")[:500])]
    r = S.audiolab._run(args + [out], timeout=900)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("export failed: " + r.stderr[-400:])
    if lyrics:
        id3_add_lyrics(out, lyrics)
    return out


def id3_add_lyrics(path, text, lang="XXX"):
    """Add an unsynchronised-lyrics (USLT) frame to an ID3v2.3 tag that ffmpeg wrote. Returns False, leaving the
    file alone, when the tag is not that plain shape."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:3] != b"ID3" or data[3] != 3 or data[5] != 0:
        return False
    n = _syncsafe(data[6:10])
    tag = data[10:10 + n]
    pos = 0
    while pos + 10 <= len(tag) and tag[pos:pos + 4].strip(b"\x00"):
        pos += 10 + struct.unpack(">I", tag[pos + 4:pos + 8])[0]
    if pos > len(tag):
        return False
    body = b"\x01" + lang.encode("ascii")[:3].ljust(3, b"X") + b"\xff\xfe\x00\x00" + b"\xff\xfe" + text.encode("utf-16-le")
    new = tag[:pos] + b"USLT" + struct.pack(">I", len(body)) + b"\x00\x00" + body + tag[pos:]
    size = len(new)
    head = data[:6] + bytes([(size >> 21) & 0x7f, (size >> 14) & 0x7f, (size >> 7) & 0x7f, size & 0x7f])
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(head + new + data[10 + n:])
    os.replace(tmp, path)
    return True


def credits_text(meta, em, platforms, lrc):
    disc = disclosure(meta)
    a = disc["authorship"]
    r = rights_of(meta)
    rules = {p["name"]: p for p in S.rights.PLATFORMS}
    L = [em["title"], "=" * max(8, len(em["title"])), ""]
    for label, key in (("Artist", "artist"), ("Album", "album"), ("Genre", "genre"), ("Year", "year"), ("ISRC", "isrc"), ("Language", "language")):
        if em.get(key):
            L.append("%-10s %s" % (label + ":", em[key]))
    L.append("%-10s %s" % ("Explicit:", "not set" if em["explicit"] is None else ("yes" if em["explicit"] else "no")))
    L += ["", "Credits", "-------"]
    for label, key in (("Lyrics", "lyrics"), ("Composition", "composition"), ("Vocals", "vocals"), ("Instruments", "instrumentation"),
                       ("Mix and master", "post_production")):
        val = str(a.get(key) or "unknown").strip()
        low = val.lower()
        if low == "see edits":
            val = "the artist, with studio tools"
        elif low.startswith("human"):
            val = "the artist" + (" (%s)" % val[5:].strip(" -") if val[5:].strip(" -") else "")
        elif low == "ai" or low.startswith("ai "):
            val = "AI-generated"
        elif low in ("unknown", "none"):
            val = "not stated"
        L.append("%-15s %s" % (label + ":", scrub_free(val)))
    L.append("%-15s %s" % ("Artwork:", "drawn from the song's own emotion path (no image model)"))
    L += ["", "AI disclosure", "-------------", "Classification: " + disc["classification"], disc["line"], "", "Where to declare it:"]
    for k in platforms:
        rule = rules.get(PLATFORMS[k]["name"])
        L.append("  %s: %s" % (PLATFORMS[k]["name"], rule["rule"] if rule else "no AI rule on file in this studio: read the platform's current terms."))
    L += ["", "Rights status: %s" % r["light"]] + ["  " + scrub(x) for x in r["reasons"]]
    L += ["", "This is information, not legal advice. The full provenance record (tools, settings, seed, licences)",
          "stays in the studio: open the song's Release tab if a distributor asks for it.", ""]
    if lrc.get("synced"):
        L += ["Synced lyrics: " + lrc["note"], ""]
    return "\n".join(L)


def job_release_pack(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta, _, _ = S.load_song(sid)
    al = S.audiolab
    src_name = str(p.get("source") or "song.wav")
    src = S.song_file(sid, src_name)
    if not os.path.exists(src):
        raise ValueError("source audio not found: %s" % src_name)
    platforms = platform_list(p.get("platforms"))
    formats = p.get("formats") or list(DEFAULT_FORMATS)
    if isinstance(formats, str):
        formats = [x for x in re.split(r"[,\s]+", formats) if x]
    bad = [f for f in formats if f not in al.EXPORTS]
    if bad:
        raise ValueError("unknown format: %s (use %s)" % (", ".join(bad), ", ".join(al.EXPORTS)))
    if "wav24" not in formats:
        formats = ["wav24"] + list(formats)                   # the 24-bit WAV is the upload master: always there
    stems = p.get("stems") in (True, 1, "1", "true", "yes", "on")
    preset = p.get("preset") if p.get("preset") in al.PRESETS else "transparent"
    em = effective_meta(sid, meta)
    if p.get("allow"):
        em["allow_words"] = sorted(set(em["allow_words"]) | set(str(w).lower() for w in ([p["allow"]] if isinstance(p["allow"], str) else p["allow"])))
    allow = em["allow_words"]
    pre = find_leaks(base_name(em), True, allow)
    if pre:
        raise ValueError("The release title or artist contains “%s”. Set a clean title in the release details "
                         "(suggested: “%s”), or allow the word if it is really part of the name."
                         % (", ".join(pre), clean_title(em["title"])))
    m = song_meters(src)
    if m["lufs"] is None:
        raise RuntimeError("the song is silent")
    dur = m["duration"]
    plan = master_plan(m, platforms)
    n_master = sum(1 for x in plan if x["target"] is not None)
    stem_files = [(n, os.path.join(d, "stems", n + ".wav")) for n in STEMS if os.path.exists(os.path.join(d, "stems", n + ".wav"))] if stems else []
    job.tracker = S.Tracker(job, [["Checking the song", 3, "__rp_checked__"], ["Cover art", 3, "__rp_cover__"],
                                  ["Mastering for platforms", max(1, (n_master > 0) * (4 + 0.03 * dur)), "__rp_mastered__"],
                                  ["Encoding", 3 + 0.03 * dur * len(formats) + 0.02 * dur * len(stem_files), "__rp_encoded__"],
                                  ["Leak scan and zip", 4 + 0.03 * dur * (len(plan) + len(stem_files)), None]])
    # the song's own loudness rows are replaced below by what each platform's exported file measures
    checks = [c for c in base_checks(sid, meta, em, m, platforms) if not c["id"].startswith("loudness-")]
    base = base_name(em)
    work = tempfile.mkdtemp(prefix="songstudio-release-")
    root = os.path.join(work, "pack")
    os.makedirs(os.path.join(root, "masters"))
    files, report = [], []

    def cancel():
        if job.cancel:
            raise S.Cancelled()

    def add_check(cid, ok, level, text):
        checks.append({"id": cid, "ok": bool(ok), "level": level, "text": text})
    try:
        job.tracker.line("__rp_checked__")
        # cover: the one the user made, redrawn when the release title or artist changed since
        cov = meta.get("cover") or {}
        cover_png = os.path.join(d, "cover.png")
        if (p.get("cover") in (True, "new") or not os.path.exists(cover_png) or cov.get("title") != em["title"]
                or cov.get("artist") != em["artist"]):
            make_cover(sid, p.get("cover_style") or cov.get("style"),
                       p.get("cover_seed") if p.get("cover_seed") not in (None, "") else cov.get("seed"), allow)
            meta = S.read_json(os.path.join(d, "meta.json"), meta)
        size = png_size(cover_png)
        sd, away = image_stats(cover_png)
        cover_ok = size == (COVER_PX, COVER_PX) and sd >= 3.0 and away >= 0.01
        add_check("cover", cover_ok, "ok" if cover_ok else "bad", "Cover art %s×%s, %s." % (
            size[0] if size else "?", size[1] if size else "?", "drawn and not blank" if cover_ok else "wrong size or blank"))
        if not cover_ok:
            raise RuntimeError("the cover image is not a valid %d×%d picture" % (COVER_PX, COVER_PX))
        shutil.copy(cover_png, os.path.join(root, "cover.png"))
        files.append({"name": "cover.png", "kind": "cover", "note": "%d×%d" % size})
        job.tracker.line("__rp_cover__")
        cancel()
        # masters
        lrc = build_lrc(sid, meta, em)
        lyr = plain_lyrics(meta.get("lyrics"))
        job.detail = "; ".join(x["label"] for x in plan)

        def make(ix):
            i, x = ix
            cancel()
            mw = os.path.join(work, "master-%d.wav" % i)
            if x["target"] is None:
                r = al._run(["-y", "-i", src, "-map", "0:a", "-map_metadata", "-1", "-c:a", "pcm_s24le", mw])
                if r.returncode != 0:
                    raise RuntimeError("could not read the source: " + r.stderr[-300:])
            else:
                al.master(src, mw, preset, x["target"], log=S.log)
            return x, mw
        with ThreadPoolExecutor(3) as pool:                    # a master is a chain of ffmpeg passes on about one core
            made = list(pool.map(make, enumerate(plan)))
        job.tracker.line("__rp_mastered__")
        # exports
        audio = []                                              # (arcname, path, master plan entry, format)
        for i, (x, mw) in enumerate(made):
            cancel()
            if i == 0:
                for fmt in formats:
                    job.detail = al.EXPORTS[fmt]["label"]
                    name = "%s.%s" % (base, al.EXPORTS[fmt]["ext"])
                    out = os.path.join(root, name)
                    export_audio(mw, out, fmt, audio_tags(em, lyr, fmt), cover_png)
                    if fmt in ("mp3", "aac"):                    # lossy encoding overshoots: trim until the peak is safe
                        trim = 0.0
                        for _ in range(3):
                            tp = al.loudness(out)["tp"]
                            if tp is None or tp <= -1.0:
                                break
                            trim -= tp + 1.0 + 0.1
                            export_audio(mw, out, fmt, audio_tags(em, lyr, fmt), cover_png, gain_db=trim)
                        if trim:
                            S.log("release-pack: %s turned down %.1f dB to keep its true peak under -1 dBTP" % (fmt, -trim))
                    audio.append((name, out, x, fmt))
            else:
                name = "masters/%s [%s].wav" % (base, master_tag(x))
                out = os.path.join(root, name)
                export_audio(mw, out, "wav24", audio_tags(em, lyr, "wav24"))
                audio.append((name, out, x, "wav24"))
        if stem_files:
            os.makedirs(os.path.join(root, "stems"))
            for n, f in stem_files:
                cancel()
                job.detail = "stem: " + n
                name = "stems/%s - %s.wav" % (safe_name(em["title"]), n)
                export_audio(f, os.path.join(root, name), "wav24",
                             [("title", "%s (%s)" % (em["title"], n)), ("artist", em["artist"]), ("date", em["year"])])
                files.append({"name": name, "kind": "stem", "note": "WAV 24-bit, separated stem"})
        job.tracker.line("__rp_encoded__")
        # measure what was exported
        with ThreadPoolExecutor(3) as pool:                    # every file is measured as exported, not assumed
            meters = list(pool.map(lambda a: (al.loudness(a[1]), clipped_samples(a[1])), audio))
        cancel()
        for (name, out, x, fmt), (mm, clips) in zip(audio, meters):
            ok, why = True, []
            if mm["tp"] is None or mm["tp"] > -1.0:
                ok = False
                why.append("true peak %.1f dBTP is above -1" % (mm["tp"] or 0.0))
            for k in x["platforms"]:
                pl = PLATFORMS[k]
                if pl["lufs"] is not None and abs(mm["i"] - pl["lufs"]) > (1.0 if fmt in ("mp3", "aac") else 0.6):
                    ok = False
                    why.append("%.1f LUFS is off %s's %.0f" % (mm["i"], pl["name"], pl["lufs"]))
                if pl["lufs"] is None and mm["i"] > pl["max_lufs"] + 0.3:
                    ok = False
                    why.append("%.1f LUFS is louder than %.0f" % (mm["i"], pl["max_lufs"]))
            if clips:
                ok = False
                why.append("%d samples at full scale" % clips)
            kind = "audio" if not name.startswith("masters/") else "master"
            files.append({"name": name, "kind": kind, "note": "%s · %s" % (al.EXPORTS[fmt]["label"], x["label"]),
                          "lufs": mm["i"], "true_peak": mm["tp"], "lra": mm["lra"], "platforms": x["platforms"]})
            if fmt == "wav24":                                   # one row per platform: the file to upload there
                for k in x["platforms"]:
                    pl = PLATFORMS[k]
                    want = "plays at about %.0f LUFS" % pl["lufs"] if pl["lufs"] is not None else "no loudness normalisation"
                    add_check("loudness-" + k, ok, "ok" if ok else "bad", "%s (%s): upload “%s” — %.1f LUFS, true peak %.1f dBTP%s." % (
                        pl["name"], want, name, mm["i"], mm["tp"], "" if ok else ": " + "; ".join(why)))
            add_check("file-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), ok, "ok" if ok else "bad",
                      "%s: %.1f LUFS, true peak %.1f dBTP%s." % (name, mm["i"], mm["tp"], "" if ok else " — " + "; ".join(why)))
            report.append("%-58s %6.1f LUFS  %5.1f dBTP  LRA %4.1f" % (name[-58:], mm["i"], mm["tp"], mm["lra"] or 0.0))
        # text files
        if lyr:
            with open(os.path.join(root, "lyrics.txt"), "w", encoding="utf-8") as f:
                f.write(lyr + "\n")
            files.append({"name": "lyrics.txt", "kind": "lyrics", "note": "plain lyrics"})
            if lrc["synced"]:
                with open(os.path.join(root, "lyrics.lrc"), "w", encoding="utf-8") as f:
                    f.write(lrc["lrc"])
                files.append({"name": "lyrics.lrc", "kind": "lyrics", "note": lrc["note"]})
                add_check("lyrics", True, "ok" if lrc["matched"] >= 0.5 * lrc["total"] else "info", "Synced lyrics: " + lrc["note"])
            else:
                add_check("lyrics", True, "info", "Plain lyrics only: this song has no word timings yet. Run Check on the "
                          "song in the studio, then build the pack again to get synced lyrics.")
        else:
            add_check("lyrics", True, "info", "No written lyrics: the pack has no lyrics files.")
        with open(os.path.join(root, "description.txt"), "w", encoding="utf-8") as f:
            f.write(em["description"].strip() + "\n")
        files.append({"name": "description.txt", "kind": "text", "note": "upload description"})
        with open(os.path.join(root, "credits.txt"), "w", encoding="utf-8") as f:
            f.write(credits_text(meta, em, platforms, lrc))
        files.append({"name": "credits.txt", "kind": "text", "note": "credits and AI disclosure"})
        cancel()
        # leak scan: every file that goes in the zip
        job.detail = "scanning every file"
        todo = []
        for dp, _, fns in os.walk(root):
            for fn in sorted(fns):
                full = os.path.join(dp, fn)
                todo.append((os.path.relpath(full, root), full))
        todo.sort()
        leaks = []
        for arc, full in todo:
            leaks += scan_file(full, arc, allow)
        zip_base = zip_slug(em["title"])
        leaks += [{"file": "(zip)", "where": "file name", "word": w} for w in find_leaks(zip_base + " " + base, True, allow)]
        if leaks:
            add_check("leak-scan", False, "bad", "Leak scan failed: " + "; ".join(
                "“%s” in %s (%s)" % (l["word"], l["file"], l["where"]) for l in leaks[:8]))
        else:
            add_check("leak-scan", True, "ok", "Leak scan passed: %d files, names, tags and file headers are free of model and studio names." % (len(todo) + 1))
        # checks report (written last, scanned too)
        failed = [c for c in checks if not c["ok"] and c["level"] in ("warn", "bad")]
        R = ["Release checks: %s" % em["title"], "Built %s" % time.strftime("%Y-%m-%d %H:%M"), "",
             "Source: %.1f LUFS, true peak %.1f dBTP, loudness range %.1f LU, %d:%02d." % (
                 m["lufs"], m["true_peak"], m["lra"] or 0.0, int(dur) // 60, int(dur) % 60), "", "Audio files", "-----------"] + report
        R += ["", "Checks", "------"] + ["[%s] %s" % ({"ok": " ok ", "info": "note", "warn": "WARN", "bad": "FAIL"}[c["level"]], c["text"]) for c in checks]
        R += ["", "%d of %d checks need attention." % (len(failed), len(checks)) if failed else "All %d checks passed or are notes." % len(checks), ""]
        with open(os.path.join(root, "checks.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(R))
        own = scan_file(os.path.join(root, "checks.txt"), "checks.txt", allow)
        if own and not leaks:                                    # the report repeats tag text; it must be clean as well
            leaks += own
            add_check("leak-scan-report", False, "bad", "Leak scan failed in checks.txt: " + ", ".join(l["word"] for l in own))
        files.append({"name": "checks.txt", "kind": "report", "note": "what was measured"})
        if leaks:
            raise RuntimeError("Leak scan failed, no pack written: " + "; ".join(
                "“%s” in %s (%s)" % (l["word"], l["file"], l["where"]) for l in leaks[:8]))
        bad_files = [c for c in checks if c["id"].startswith("file-") and not c["ok"]]
        if bad_files:
            raise RuntimeError("An exported file failed its check, no pack written: " + bad_files[0]["text"])
        # zip
        job.detail = "zipping"
        ex = os.path.join(d, "exports")
        os.makedirs(ex, exist_ok=True)
        zname = zip_base + "-release-pack.zip"
        zp = os.path.join(ex, zname)
        tmpzip = zp + ".tmp"
        todo.append(("checks.txt", os.path.join(root, "checks.txt")))
        with zipfile.ZipFile(tmpzip, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for arc, full in sorted(set(todo)):
                cancel()
                packed = full.lower().endswith((".mp3", ".flac", ".m4a", ".png", ".jpg"))
                if packed:
                    z.write(full, "%s/%s" % (base, arc), compress_type=zipfile.ZIP_STORED)
                else:
                    z.write(full, "%s/%s" % (base, arc), compress_type=zipfile.ZIP_DEFLATED, compresslevel=1 if full.endswith(".wav") else 6)
        os.replace(tmpzip, zp)
        for f in files:
            fp = os.path.join(root, f["name"])
            f["bytes"] = os.path.getsize(fp) if os.path.exists(fp) else None
        order = {"audio": 0, "master": 1, "stem": 2, "cover": 3, "lyrics": 4, "text": 5, "report": 6}
        files.sort(key=lambda f: (order.get(f["kind"], 9), f["name"]))
        url = "/files/songs/%s/exports/%s" % (sid, zname)

        def built(mt):
            mt["release"] = {"zip": "exports/" + zname, "url": url, "created": time.time(), "platforms": platforms,
                             "files": len(files), "bytes": os.path.getsize(zp), "title": em["title"], "artist": em["artist"],
                             "attention": len(failed)}
            S.log_edit(mt, "release pack built (%d files, %s)" % (len(files), ", ".join(PLATFORMS[k]["name"] for k in platforms)))
        S.update_meta(sid, built)
        job.result = {"song": sid, "url": url, "zip": "exports/" + zname, "bytes": os.path.getsize(zp), "files": files,
                      "checks": checks, "ok": not failed, "folder": base, "meta": em,
                      "lyrics": {"synced": lrc["synced"], "matched": lrc["matched"], "total": lrc["total"]}}
    finally:
        shutil.rmtree(work, ignore_errors=True)


GET = {"preview": get_preview, "lrc": get_lrc}
POST = {"metadata": post_metadata, "cover": post_cover}
JOBS = {"release-pack": job_release_pack}
