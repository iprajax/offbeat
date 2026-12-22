"""Share: lyric videos, Shorts/Reels clips and a karaoke (sing-along) backend (docs/lab/share.md).

Jobs   lyric-video, short-clip, karaoke-prep
GET    clips, best-window, karaoke, lyrics-timed          POST   karaoke-score, clip-delete
FILES  share -> outputs/songs (only <song>/share/... URLs are handed out)

Server side this is stdlib + ffmpeg. Pictures (text, cover card, spectrum bars) are drawn by tools/share_render.py
(Pillow + numpy through uv) and piped as raw RGBA frames into ffmpeg, which pans the blurred cover underneath and
encodes H.264 + AAC. This ffmpeg has no drawtext/libass, which is why the text is drawn in Python.

Lyric timing, best first: the written lyrics force-aligned on the separated vocal (one alignment per sung section,
cached in share/align.json), else the take check's heard words matched to the written lines, else the lines spread
over the score's sections. The audio runs ahead of the score (songstudio.song_lead); meta.sections already carry that shift.
"""
import array, difflib, functools, json, math, os, re, shutil, subprocess, tempfile, threading, time

from audiolab import uv_python

S = None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "share_render.py")
ALIGNER = os.path.join(ROOT, "models", "Qwen3-ForcedAligner-0.6B-GGUF", "qwen3-forced-aligner-0.6b-q8_0.gguf")
ACCENT = "#ff7a59"
SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
STYLES = ("cover", "minimal")
CLIP_SECONDS = (15, 30, 60)
FPS = 30
HOP = 0.02                                   # karaoke pitch lane: 50 frames per second
FILES = {}
TIMING_VERSION = 9
SCORE_FIT_MIN = 0.5             # share of score-note time where the vocal stem is voiced


def register(S_):
    global S
    S = S_
    FILES["share"] = S.SONGS


def songs_root():
    return S.SONGS if S else os.path.join(ROOT, "outputs", "songs")


FILES["share"] = songs_root()


# ------------------------------------------------------------------------------------------- helpers

def uv_bin():
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    return uv if os.path.exists(uv) else None


def tool_env():
    env = dict(os.environ)
    if os.path.isdir("/opt/homebrew/lib"):        # lets the Pillow wheel find fribidi/harfbuzz (Indic shaping)
        env["DYLD_LIBRARY_PATH"] = "/opt/homebrew/lib" + (":" + env["DYLD_LIBRARY_PATH"] if env.get("DYLD_LIBRARY_PATH") else "")
    return env


def tool_cmd(*args):
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv): the video pictures need it")
    return uv_python(uv, "pillow", "numpy") + [TOOL] + [str(a) for a in args]


def output_of(job, proc, timeout, what):
    """Output of a helper process. It is stopped when the job is cancelled or the time is up."""
    if job is not None:
        job.proc = proc
        if job.cancel:
            S.stop_process(proc)
    try:
        return proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        S.stop_process(proc)
        proc.communicate()
        raise RuntimeError("%s did not finish in %d s" % (what, timeout))
    finally:
        if job is not None:
            job.proc = None


def run_tool(job, *args, timeout=600):
    proc = subprocess.Popen(tool_cmd(*args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", env=tool_env(), start_new_session=True)
    out = output_of(job, proc, timeout, "the picture tool")
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("picture tool failed: %s" % (out or "")[-800:])
    return out


def ff(args, what="ffmpeg", timeout=900):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-600:]))
    return r


def release():
    """The release module (cover art, LRC line sync, leak scan, clean titles)."""
    mod = getattr(S, "LAB", {}).get("release") if S else None
    if mod is None:
        from lab import release as mod  # noqa: E402
        if getattr(mod, "S", None) is None:
            mod.register(S)
    return mod


def song(sid):
    d = S.song_dir(sid or "")
    meta = S.read_json(os.path.join(d, "meta.json"), None)
    if not meta:
        raise ValueError("song not found: %s" % sid)
    if not os.path.exists(os.path.join(d, "song.wav")):
        raise ValueError("this song has no audio yet")
    return d, meta


def share_dir(sid):
    d = os.path.join(S.song_dir(sid), "share")
    os.makedirs(d, exist_ok=True)
    return d


def url(sid, rel):
    return "/files/x/share/%s/%s" % (sid, rel)


def slug(text):
    """ASCII file-name part (Devanagari is romanised; other scripts fall back to "song")."""
    t = str(text or "")
    if S:
        t = S.qc.romanise(t)
    t = re.sub(r"[^a-z0-9\s-]", "", t.lower()).strip()
    t = re.sub(r"[\s_-]+", "-", t)
    return t[:48].strip("-") or "song"


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def song_duration(d, meta):
    wav = os.path.join(d, "song.wav")
    return float(S.audiolab.duration(wav) or meta.get("duration") or 0)


def fmt_t(t):
    return "%d:%04.1f" % (int(t // 60), t - 60 * int(t // 60))


# ---------------------------------------------------------------------------------------- the score grid

def score_tempo(abc):
    """(seconds per bar, beats per bar) from the score's M: and Q: lines, or None."""
    import fractions
    bar, quarter = None, None
    for line in (abc or "").splitlines():
        try:
            if line.startswith("M:"):
                bar = float(fractions.Fraction(line[2:].strip())) * 4
            elif line.startswith("Q:") and "=" in line:
                unit, tempo = line[2:].split("=")
                quarter = 60.0 / (float(tempo) * float(fractions.Fraction(unit.strip())) * 4)
        except (ValueError, ZeroDivisionError):
            continue
    if quarter:
        return (bar or 4.0) * quarter, (bar or 4.0)
    return None


def sections_of(d, meta, dur):
    """[(name, t0, t1)] in audio time (meta.sections already carry the lead of the audio over the score)."""
    secs = meta.get("sections")
    if not secs:
        abc_p = os.path.join(d, "score.abc")
        abc = read_text(abc_p) if os.path.exists(abc_p) else ""
        secs = S.score_sections(abc, meta) if abc else []
    secs = [(str(x.get("name") or "").strip().lower(), float(x.get("t") or 0)) for x in secs]
    return [(n, t0, secs[i + 1][1] if i + 1 < len(secs) else dur) for i, (n, t0) in enumerate(secs) if t0 < dur]


def bar_grid(d, meta, dur, secs):
    """Bar start times in audio seconds -> (list, seconds per bar, source)."""
    abc_p = os.path.join(d, "score.abc")
    abc = read_text(abc_p) if os.path.exists(abc_p) else ""
    st = score_tempo(abc) if abc else None
    if st:
        bar, src = st[0], "score"
    else:
        an = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
        bpm = ((an.get("groove") or {}).get("bpm")) or meta.get("bpm") or 0
        if not bpm:
            return [], 0.0, "none"
        bar, src = 4 * 60.0 / float(bpm), "bpm"
    anchor = next((t0 for _, t0, _ in secs if t0 > 0), None)
    if anchor is None:
        anchor = -S.song_lead(meta, abc) if st else 0.0      # bar 1 of the score sits before the audio start
    first = anchor - bar * math.floor((anchor + 1e-6) / bar)
    grid, t = [], first
    while t < dur:
        if t >= -1e-6:
            grid.append(round(t, 3))
        t += bar
    return grid, bar, src


# ------------------------------------------------------------------------------------------- envelopes

def envelope(path, step=0.25):
    """RMS in dB per step seconds (mono 8 kHz)."""
    if not path or not os.path.exists(path):
        return []
    st = os.stat(path)
    return list(_envelope(path, step, (st.st_mtime_ns, st.st_size)))


@functools.lru_cache(maxsize=16)
def _envelope(path, step, stamp):
    r = subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True, timeout=180)
    a = array.array("h")
    a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    n = int(8000 * step)
    out = []
    for i in range(0, len(a) - n + 1, n):
        seg = a[i:i + n]
        ms = sum(x * x for x in seg) / float(n)
        out.append(10 * math.log10(ms / (32768.0 ** 2) + 1e-10))
    return out


def pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


# ------------------------------------------------------------------------------------------- lyric timing

def written_lines(lyrics):
    """[{"text", "block", "k", "tag"}] of the written lyrics (section tags dropped)."""
    out = []
    for bi, b in enumerate(release().lyric_blocks(lyrics)):
        for k, text in enumerate(b["lines"]):
            out.append({"text": text, "block": bi, "k": k, "tag": b["tag"]})
    return out


def word_weight(w):
    v = len(re.findall(r"[aeiou]+", S.qc.phonetic(w))) if S else 1
    return max(1, v)


def spread_words(text, t0, t1):
    """Words over [t0, t1] by rough syllable count (no word timing known)."""
    ws = text.split()
    if not ws:
        return []
    wt = [word_weight(w) for w in ws]
    tot = float(sum(wt))
    out, t = [], t0
    for w, k in zip(ws, wt):
        dt = (t1 - t0) * k / tot
        out.append({"w": w, "t0": round(t, 2), "t1": round(t + dt * 0.92, 2), "src": "spread"})
        t += dt
    return out


def map_words(text, heard, t0, t1):
    """Written words of one line timed from heard words [{word, t0, t1}] inside the line, compared by sound."""
    ws = text.split()
    if not ws:
        return []
    key = [S.qc.phonetic(w).replace(" ", "") for w in ws]
    hk = [(S.qc.phonetic(h.get("word") or "").replace(" ", ""), h) for h in heard]
    hk = [(p, h) for p, h in hk if p]
    a = "".join(key)
    b = "".join(p for p, _ in hk)
    amap = [i for i, k in enumerate(key) for _ in k]
    bpos = []                                          # per char of b: (heard index, offset within the word)
    for j, (p, _) in enumerate(hk):
        bpos += [(j, c / float(len(p))) for c in range(len(p))]
    first = {}
    if a and b:
        for i0, j0, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            for k in range(n):
                wi = amap[i0 + k]
                if wi not in first:
                    j, off = bpos[j0 + k]
                    h = hk[j][1]
                    first[wi] = float(h["t0"]) + off * (float(h["t1"]) - float(h["t0"]))
    base = spread_words(text, t0, t1)
    times = [first.get(i) for i in range(len(ws))]
    last = -1.0                                        # keep the matched times in order
    for i, t in enumerate(times):
        if t is not None and (t < last or not (t0 - 0.5 <= t <= t1 + 0.5)):
            times[i] = None
        elif t is not None:
            last = t
    known = [(i, t) for i, t in enumerate(times) if t is not None]
    if len(known) < max(1, len(ws) // 3):
        return base
    out = []
    for i, w in enumerate(ws):
        t = times[i]
        src = "heard"
        if t is None:
            p = [x for x in known if x[0] < i]
            n = [x for x in known if x[0] > i]
            if p and n:
                t = p[-1][1] + (n[0][1] - p[-1][1]) * (i - p[-1][0]) / float(n[0][0] - p[-1][0])
            elif p:
                t = p[-1][1] + (base[i]["t0"] - base[p[-1][0]]["t0"])
            else:
                t = n[0][1] - (base[n[0][0]]["t0"] - base[i]["t0"])
            src = "between"
        out.append({"w": w, "t0": round(max(t0 - 0.5, t), 2), "src": src})
    for i, o in enumerate(out):
        nxt = out[i + 1]["t0"] if i + 1 < len(out) else max(t1, o["t0"] + 0.3)
        o["t1"] = round(max(o["t0"] + 0.08, min(nxt, o["t0"] + 1.6)), 2)
    return out


def finish_lines(lines, dur):
    """Fill line ends (t1) and drop empty times; keep everything in order and inside the song."""
    for i, ln in enumerate(lines):
        nxt = lines[i + 1]["t0"] if i + 1 < len(lines) else dur
        ws = ln.get("words") or []
        end = ws[-1]["t1"] if ws else None
        if end is None:
            end = min(nxt, ln["t0"] + 0.45 * sum(word_weight(w) for w in ln["text"].split()))
        ln["t1"] = round(max(ln["t0"] + 0.4, min(end, max(nxt, ln["t0"] + 0.4), dur)), 2)
    return lines


NOTE_TOKEN = re.compile(r'"[^"]*"|![^!]*!|\{[^}]*\}|\[[A-Za-z]:[^\]]*\]|([_^=]*)([A-Ga-g])([,\']*)(\d*)(/*)(\d*)|([zxZX])(\d*)(/*)(\d*)|\|')
PCS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
SHARP_ORDER, FLAT_ORDER = "fcgdaeb", "beadgcf"
KEY_SHARPS = {"c": 0, "g": 1, "d": 2, "a": 3, "e": 4, "b": 5, "f#": 6, "c#": 7, "f": -1, "bb": -2, "eb": -3, "ab": -4,
              "db": -5, "gb": -6, "cb": -7}
MODE_SHIFT = {"": 0, "maj": 0, "major": 0, "ion": 0, "m": -3, "min": -3, "minor": -3, "aeo": -3, "dor": -2, "phr": -4,
              "lyd": 1, "mix": -1, "loc": -5}


def key_accidentals(k):
    """'F#m' -> {"f": 1, "c": 1}: the pitch-class shifts a key signature applies to unmarked notes."""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*([A-Za-z]*)", k or "")
    if not m:
        return {}
    tonic = (m.group(1) + m.group(2)).lower()
    mode = m.group(3).lower()[:3] if m.group(3).lower() not in ("m", "") else m.group(3).lower()
    rel = {0: "c", 1: "g", 2: "d", 3: "a", 4: "e", 5: "b", 6: "f#", 7: "c#", -1: "f", -2: "bb", -3: "eb", -4: "ab",
           -5: "db", -6: "gb", -7: "cb"}
    if tonic not in KEY_SHARPS:
        return {}
    n = KEY_SHARPS[tonic] + MODE_SHIFT.get(mode, 0)
    n = max(-7, min(7, n))
    if n >= 0:
        return dict((c, 1) for c in SHARP_ORDER[:n])
    return dict((c, -1) for c in FLAT_ORDER[:-n])


def _dur(num, slashes, den):
    d = float(num) if num else 1.0
    if slashes:
        d /= float(den) if den else 2.0 ** len(slashes)
    return d


def score_vocal(abc, meta=None):
    """The vocal voice of a YuE2 score -> {"sections": [(name, t)], "notes": [(t, dur, midi)]} in AUDIO seconds
    (score time minus the seconds the audio runs ahead), or None."""
    import fractions
    unit_beats, quarter, bar_units = 0.25, 0.5, 16.0
    clock = S.score_clock(meta or {}, abc)
    voice, t, sections, notes, name, bars, keyacc = None, 0.0, [], [], None, [], {}
    for line in (abc or "").splitlines():
        st = line.strip()
        try:
            if st.startswith("L:"):
                unit_beats = float(fractions.Fraction(st[2:].strip())) * 4
            elif st.startswith("M:"):
                bar_beats = float(fractions.Fraction(st[2:].strip())) * 4
                bar_units = bar_beats / unit_beats
            elif st.startswith("Q:") and "=" in st:
                u, tempo = st[2:].split("=")
                quarter = 60.0 / (float(tempo) * float(fractions.Fraction(u.strip())) * 4)
            elif st.startswith("K:"):
                keyacc = key_accidentals(st[2:])
            elif st.startswith("% "):
                name = st[2:].strip().lower()
            elif st.startswith("V:"):
                voice = "vocal" if st.replace(" ", "").startswith("V:Vocal") else "other"
                continue
        except (ValueError, ZeroDivisionError):
            continue
        if voice != "vocal" or "|" not in st or st.startswith(("w:", "%", "V:")) or re.match(r"^[A-Za-z]:", st):
            continue
        if name:
            sections.append((name, round(clock(t * unit_beats * quarter), 3)))
            name = None
        bar_t, in_bar, local = t, 0.0, {}
        bars.append(round(clock(t * unit_beats * quarter), 3))
        for m in NOTE_TOKEN.finditer(st):
            tok = m.group(0)
            if tok == "|":
                t = bar_t + max(in_bar, 0.0)
                bar_t, in_bar, local = t, 0.0, {}
                bars.append(round(clock(t * unit_beats * quarter), 3))
                continue
            if m.group(2):
                d = _dur(m.group(4), m.group(5), m.group(6))
                acc, letter = m.group(1), m.group(2).lower()
                if acc:                                    # an accidental lasts to the end of the bar
                    local[letter] = acc.count("^") - acc.count("_")
                shift = local[letter] if letter in local else keyacc.get(letter, 0)
                pc = PCS[letter] + shift
                octv = 5 if m.group(2).islower() else 4
                octv += m.group(3).count("'") - m.group(3).count(",")
                notes.append((round(clock((bar_t + in_bar) * unit_beats * quarter), 3), round(d * unit_beats * quarter, 3),
                              12 * (octv + 1) + pc))
                in_bar += d
            elif m.group(7):
                if m.group(7) in "ZX":
                    in_bar += bar_units * (int(m.group(8)) if m.group(8) else 1)
                else:
                    in_bar += _dur(m.group(8), m.group(9), m.group(10))
    if not notes:
        return None
    return {"sections": sections, "notes": notes, "bars": sorted(set(bars)), "beat": quarter}


def syllables(word):
    return word_weight(word)


def split_notes(notes, line_syll, bars, beat):
    """Cut a section's notes into len(line_syll) consecutive lines -> cut indices [0, ..., len(notes)].
    Each line should get notes in proportion to its syllables; cuts are cheaper on a bar start and after a rest."""
    N, L = len(notes), len(line_syll)
    if L <= 1 or N < L:
        return [0] + [min(N, int(round(N * (i + 1) / float(L)))) for i in range(L)]
    Y = float(sum(line_syll)) or 1.0
    bonus = [0.0] * (N + 1)
    for j in range(1, N):
        t = notes[j][0]
        gap = t - (notes[j - 1][0] + notes[j - 1][1])
        on_bar = any(abs(t - b) < 0.02 for b in bars)
        bonus[j] = (0.3 if on_bar else 0.0) + min(1.5, 1.5 * max(0.0, gap) / max(0.1, beat))
    INF = float("inf")
    best = [[INF] * (N + 1) for _ in range(L + 1)]
    back = [[0] * (N + 1) for _ in range(L + 1)]
    best[0][0] = 0.0
    for li in range(1, L + 1):
        exp = line_syll[li - 1] * N / Y
        for j in range(li, N - (L - li) + 1):
            for i in range(li - 1, j):
                if best[li - 1][i] == INF:
                    continue
                n = j - i
                c = best[li - 1][i] + ((n - exp) / max(2.0, exp)) ** 2 - 1.0 * (bonus[i] if li > 1 else 0.0)
                if c < best[li][j]:
                    best[li][j], back[li][j] = c, i
    cuts, j = [N], N
    for li in range(L, 0, -1):
        j = back[li][j]
        cuts.append(j)
    return cuts[::-1]


def score_lines(wl, abc, secs, voc_env=None, env_step=0.05, meta=None):
    """Time the written lines from the score's vocal notes: lyric blocks pair with the sung sections in order, the
    block's syllables are spread over the section's notes in order (YuE2 sings one syllable per note, about), each
    word starts on the note of its first syllable. -> (lines or None, fit) where fit = share of note time where the
    vocal stem is actually voiced (None without a stem)."""
    sv = score_vocal(abc, meta)
    if not sv or not sv["sections"]:
        return None, None
    ssecs = sv["sections"]
    sung = [(n, t0, ssecs[i + 1][1] if i + 1 < len(ssecs) else 1e9) for i, (n, t0) in enumerate(ssecs)
            if (n.split() or [""])[0] in S.qc.SUNG]
    blocks = []
    for ln in wl:
        if not blocks or blocks[-1][0] != ln["block"]:
            blocks.append((ln["block"], []))
        blocks[-1][1].append(ln)
    if len(sung) < len(blocks):
        return None, None
    # notes per sung section; a pickup (notes after a rest in a section's last bar, right before a sung section)
    # belongs to the section it leads into
    gaps = sorted(b - a for a, b in zip(sv["bars"], sv["bars"][1:]) if b - a > 0.05)
    bar_len = gaps[len(gaps) // 2] if gaps else 2.0
    beat = sv.get("beat") or 0.5
    per = []
    for k, (_, s0, s1) in enumerate(sung):
        per.append([n for n in sv["notes"] if s0 - 0.01 <= n[0] < s1 - 0.01])
    for k in range(len(per)):
        s1 = sung[k][2]
        nxt = next((j for j, (_, t0, _) in enumerate(sung) if abs(t0 - s1) < 0.05), None)
        if nxt is None:
            continue
        tail = [n for n in sv["notes"] if s1 - bar_len - 0.01 <= n[0] < s1 - 0.01]
        if not tail:
            continue
        first = tail[0]
        prev = [n for n in sv["notes"] if n[0] < first[0]]
        rest = first[0] - (prev[-1][0] + prev[-1][1]) if prev else 9.0
        if rest >= beat - 0.01:
            per[k] = [n for n in per[k] if n not in tail]
            per[nxt] = tail + [n for n in per[nxt] if n not in tail]
    out = []
    for (bi, lines), notes in zip(blocks, per):
        if not notes:
            return None, None
        ly = [sum(syllables(w) for w in ln["text"].split()) for ln in lines]
        cuts = split_notes(notes, ly, sv["bars"], sv.get("beat") or 0.5)
        for li, ln in enumerate(lines):
            ns = notes[cuts[li]:cuts[li + 1]] or notes[min(cuts[li], len(notes) - 1):][:1]
            ws = ln["text"].split()
            sy = [syllables(w) for w in ws]
            Y, N = float(sum(sy)), len(ns)
            k, words = 0, []
            for w, n in zip(ws, sy):
                a = ns[min(N - 1, int(k * N / Y))]
                last = ns[min(N - 1, max(int(k * N / Y), int((k + n) * N / Y) - 1))]
                words.append({"w": w, "t0": round(max(0.0, a[0]), 2), "t1": round(max(0.0, last[0] + last[1]), 2),
                              "src": "score"})
                k += n
            out.append(dict(ln, t0=words[0]["t0"], words=words, source="score"))
    fit = None
    if voc_env:
        floor = pct(voc_env, 0.2) + 6.0
        tot = hit = 0
        for ln in out:
            for w in ln["words"]:
                seg = voc_env[int(w["t0"] / env_step):max(int(w["t0"] / env_step) + 1, int(w["t1"] / env_step))]
                tot += len(seg)
                hit += sum(1 for x in seg if x > floor)
        fit = round(hit / float(tot), 3) if tot else None
    return out, fit


def aligned_from(align, wl, dur):
    """Lines from share/align.json: {"blocks": {block: [{word, t0, t1}]}} -> timed lines, or None."""
    blocks = (align or {}).get("blocks") or {}
    if not blocks:
        return None
    out = []
    for bi in sorted(set(x["block"] for x in wl)):
        lines = [x for x in wl if x["block"] == bi]
        got = blocks.get(str(bi)) or []
        flat = [w for ln in lines for w in ln["text"].split()]
        if len(got) != len(flat):                       # the aligner returns one item per written word
            got = None
        k = 0
        for ln in lines:
            ws = ln["text"].split()
            if got:
                words = [{"w": w, "t0": round(float(g["t0"]), 2), "t1": round(float(g["t1"]), 2), "src": "aligned"}
                         for w, g in zip(ws, got[k:k + len(ws)])]
                k += len(ws)
                out.append(dict(ln, t0=words[0]["t0"], words=words, source="aligned"))
            else:
                out.append(dict(ln, t0=None, words=None, source=None))
    return out


def time_lines(sid, d, meta, dur, align=None):
    """-> (lines [{i, t0, t1, text, block, tag, source, words: [{w, t0, t1, src}]}], source summary)."""
    lyrics = meta.get("lyrics") or ""
    wl = written_lines(lyrics)
    if not wl:
        return [], "none", None
    secs = sections_of(d, meta, dur)
    lines, summary, score_fit = None, "aligned", None
    abc_p = os.path.join(d, "score.abc")
    if os.path.exists(abc_p):                          # a YuE2 score: the notes the words were sung on
        voc = os.path.join(d, "stems", "vocals.wav")
        env = envelope(voc, 0.05) if os.path.exists(voc) else None
        got, score_fit = score_lines(wl, read_text(abc_p), secs, env, meta=meta)
        if got and (score_fit is None or score_fit >= SCORE_FIT_MIN):
            lines, summary = got, "score"
    if lines is None and align:
        lines = aligned_from(align, wl, dur)
    words = S.read_json(os.path.join(d, "words.json"), None) or []
    words = S.qc.clean_words(words) if words else []
    if lines is None or any(ln["t0"] is None for ln in lines):
        synced = release().sync_lines(lyrics, words, secs, dur)       # same order as written_lines
        if lines is None:
            lines = [dict(w, t0=None, words=None, source=None) for w in wl]
            summary = "heard" if words else "sections"
        else:
            summary = "aligned+" + ("heard" if words else "sections")
        for ln, sy in zip(lines, synced):
            if ln["t0"] is None:
                ln["t0"], ln["source"], ln["_end"] = float(sy["t"]), sy["source"], sy.get("end")
    lines.sort(key=lambda x: (x["t0"], x["block"], x["k"]))
    for i, ln in enumerate(lines):
        if ln.get("words"):
            continue
        nxt = lines[i + 1]["t0"] if i + 1 < len(lines) else dur
        est = ln["t0"] + 0.45 * sum(word_weight(w) for w in ln["text"].split())
        end = ln.pop("_end", None) or min(nxt - 0.15, est)
        end = max(ln["t0"] + 0.5, min(end, nxt if nxt > ln["t0"] + 0.5 else end))
        near = [w for w in words if ln["t0"] - 0.4 <= float(w["t0"]) <= end + 0.4]
        ln["words"] = map_words(ln["text"], near, ln["t0"], end) if ln["source"] == "heard" else \
            spread_words(ln["text"], ln["t0"], end)
    for ln in lines:
        ln.pop("_end", None)
    finish_lines(lines, dur)
    out = []
    for i, ln in enumerate(lines):
        out.append({"i": i, "t0": round(ln["t0"], 2), "t1": ln["t1"], "text": ln["text"], "block": ln["block"],
                    "tag": ln.get("tag") or "", "source": ln.get("source") or "guess", "words": ln["words"]})
    return out, summary, score_fit


def lyrics_timed(sid):
    """Cached timed lines (share/lyrics_timed.json), rebuilt when the lyrics, words or alignment change."""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    sd = os.path.join(d, "share")
    al_p = os.path.join(sd, "align.json")
    align = S.read_json(al_p, None)
    if align and align.get("lyrics_hash") != lyric_hash(meta):
        align = None
    stamp = [TIMING_VERSION, lyric_hash(meta), mtime(os.path.join(d, "words.json")), mtime(al_p) if align else 0,
             mtime(os.path.join(d, "score.abc")), mtime(os.path.join(d, "stems", "vocals.wav")),
             json.dumps(meta.get("sections") or [])]
    cp = os.path.join(sd, "lyrics_timed.json")
    cached = S.read_json(cp, None)
    if cached and cached.get("stamp") == stamp:
        return cached
    lines, src, fit = time_lines(sid, d, meta, dur, align)
    res = {"song": sid, "duration": round(dur, 2), "source": src, "lines": lines, "stamp": stamp, "score_fit": fit,
           "counts": {k: sum(1 for ln in lines if ln["source"] == k)
                      for k in ("score", "aligned", "heard", "between", "section", "guess")}}
    if lines:
        os.makedirs(sd, exist_ok=True)
        S.write_json(cp, res)
    return res


def mtime(p):
    try:
        return round(os.path.getmtime(p), 3)
    except OSError:
        return 0


def lyric_hash(meta):
    import hashlib
    return hashlib.sha1((meta.get("lyrics") or "").encode("utf-8")).hexdigest()[:12]


# ------------------------------------------------------------------------------------- forced alignment

def align_lyrics(job, sid, d, meta, dur):
    """Force-align each written lyric block on the separated vocal inside its sung section. -> align dict."""
    rel = release()
    blocks = rel.lyric_blocks(meta.get("lyrics") or "")
    sung_blocks = [bi for bi, b in enumerate(blocks) if b["lines"]]
    secs = [s for s in sections_of(d, meta, dur) if (s[0].split() or [""])[0] in S.qc.SUNG]
    if not sung_blocks or not os.path.exists(ALIGNER):
        return None
    voc, _ = S.separate_vocals(job, sid, os.path.join(d, "share", "share.log"))
    tmp = tempfile.mkdtemp(prefix="share-align-")
    out = {"lyrics_hash": lyric_hash(meta), "blocks": {}, "spans": {}, "created": time.time(), "seconds": 0.0}
    t_start = time.time()
    try:
        if len(secs) >= len(sung_blocks):
            spans = [(bi, max(0.0, secs[k][1] - 1.5), min(dur, secs[k][2] + 1.5)) for k, bi in enumerate(sung_blocks)]
        else:                                           # sections and lyric blocks do not pair up: the whole song
            spans = [(None, 0.0, dur)]
        for n, (bi, a, b) in enumerate(spans):
            if job.cancel:
                raise S.Cancelled()
            job.detail = "timing the lyrics (%d of %d)" % (n + 1, len(spans))
            idx = sung_blocks if bi is None else [bi]
            text = " ".join(" ".join(blocks[i]["lines"]) for i in idx)
            text = re.sub(r"\s+", " ", text).strip()
            wav = os.path.join(tmp, "a%02d.wav" % n)
            ff(["-y", "-ss", "%.3f" % a, "-t", "%.3f" % (b - a), "-i", voc, "-ac", "1", "-ar", "16000",
                "-c:a", "pcm_s16le", wav], "alignment prep")
            wj = os.path.join(tmp, "a%02d.json" % n)
            S.run_cli(job, ["--task", "align", "--family", "qwen3_forced_aligner", "--model", ALIGNER, "--backend", "metal",
                            "--threads", S.THREADS, "--audio", wav, "--text", text, "--language", align_language(text), "--words-out", wj],
                      "Timing the lyrics", os.path.join(d, "share", "share.log"))
            words = [dict(w, t0=round(w["t0"] + a, 2), t1=round(w["t1"] + a, 2))
                     for w in S.qc.words_from_aligner(S.read_json(wj, []), 16000)]
            if bi is None:
                k = 0
                for i in idx:
                    nw = sum(len(x.split()) for x in blocks[i]["lines"])
                    out["blocks"][str(i)] = words[k:k + nw]
                    k += nw
            else:
                out["blocks"][str(bi)] = words
            out["spans"][str(bi)] = [round(a, 2), round(b, 2)]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out["seconds"] = round(time.time() - t_start, 1)
    out["quality"] = align_quality(out, voc)
    S.write_json(os.path.join(d, "share", "align.json"), out)
    return out


def align_language(text):
    """The aligner wants a language from its own list (no Hindi/Punjabi): romanised lyrics are aligned as English,
    which matches letters to sounds well enough for timing."""
    return "en"


def align_quality(al, voc):
    """Share of aligned words whose span holds vocal energy (a word placed in silence is a miss)."""
    env = envelope(voc, 0.05)
    if not env:
        return None
    floor = pct(env, 0.2) + 6.0
    tot = hit = 0
    for words in al["blocks"].values():
        for w in words:
            i0, i1 = int(w["t0"] / 0.05), max(int(w["t0"] / 0.05) + 1, int(w["t1"] / 0.05))
            seg = env[i0:i1]
            if seg:
                tot += 1
                hit += 1 if max(seg) > floor else 0
    return {"words": tot, "voiced_pct": round(100.0 * hit / tot, 1) if tot else None}


# ------------------------------------------------------------------------------------------ best window

HOOKY = ("chorus", "hook", "refrain", "drop")


def best_window(sid, seconds=30, start=None):
    """Pick the best `seconds` window. Candidates start on bars; each is scored on chorus/hook coverage, energy,
    vocal presence, an entry (energy rising into the start / a section starting there) and lines left whole.
    -> {start, end, seconds, score, parts, why, candidates}"""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    L = float(seconds)
    if L <= 0:
        raise ValueError("seconds must be positive")
    if L >= dur - 0.5:
        return {"song": sid, "start": 0.0, "end": round(dur, 2), "seconds": round(dur, 2), "score": None,
                "why": ["the song is shorter than %d s: the whole song" % int(L)], "parts": {}, "bar": None, "candidates": []}
    secs = sections_of(d, meta, dur)
    grid, bar, gsrc = bar_grid(d, meta, dur, secs)
    step = 0.25
    env = envelope(os.path.join(d, "song.wav"), step)
    voc_p = os.path.join(d, "stems", "vocals.wav")
    venv = envelope(voc_p, step) if os.path.exists(voc_p) else []
    lo, hi = pct(env, 0.1), pct(env, 0.97)
    vth = pct(venv, 0.5) - 6.0 if venv else None
    try:
        timed = lyrics_timed(sid).get("lines") or []
    except ValueError:
        timed = []
    texts = [ln["text"].strip().lower() for ln in timed]
    hook_lines = [ln for ln in timed if texts.count(ln["text"].strip().lower()) >= 2]

    def mean(v):
        return sum(v) / float(len(v)) if v else 0.0

    def env_at(e, a, b):
        return e[max(0, int(a / step)):max(int(a / step) + 1, int(b / step))]

    def score(s):
        e = s + L
        hook_t = sum(max(0.0, min(e, t1) - max(s, t0)) for n, t0, t1 in secs if any(h in n for h in HOOKY))
        chorus = hook_t / L
        hooks = sum(1 for ln in hook_lines if ln["t0"] >= s and ln["t1"] <= e)
        hookn = min(1.0, hooks / 4.0) if hook_lines else 0.0
        en = max(0.0, min(1.0, (mean(env_at(env, s, e)) - lo) / max(3.0, hi - lo)))
        vp = (sum(1 for x in env_at(venv, s, e) if x > vth) / max(1.0, L / step)) if venv else 0.5
        rise = mean(env_at(env, s, s + 2 * (bar or 2))) - mean(env_at(env, max(0, s - 2 * (bar or 2)), s))
        entry = max(0.0, min(1.0, rise / 6.0))
        tol = max(0.3, 0.26 * (bar or 2.0))
        on_sec = next((n for n, t0, _ in secs if abs(t0 - s) <= tol and t0 > 0), None)
        pickup = next((n for n, t0, _ in secs if any(h in n for h in HOOKY) and bar and abs(t0 - bar - s) <= tol), None)
        boundary = 1.0 if (on_sec or pickup) else 0.0
        ends = next((n for n, _, t1 in secs if abs(t1 - e) <= tol and t1 < dur - 0.5), None)
        cut = 0.0
        for ln in timed:
            if ln["t0"] + 0.1 < s < ln["t1"] - 0.1:
                cut += 0.5
            if ln["t0"] + 0.1 < e - 1.0 < ln["t1"] - 0.1:  # the last second fades: a line still running is cut
                cut += 0.5
        quiet_end = mean(env_at(env, e - 1.0, e)) < lo + 2.0
        parts = {"chorus": round(chorus, 2), "hook_lines": hooks, "energy": round(en, 2), "vocals": round(vp, 2),
                 "entry": round(entry, 2), "boundary": boundary, "ends_section": 1.0 if ends else 0.0, "cut_lines": cut}
        total = 34 * chorus + 14 * hookn + 20 * en + 14 * vp + 10 * entry + 8 * boundary + 6 * (1.0 if ends else 0.0) - 12 * min(1.0, cut) - (4 if quiet_end else 0)
        return total, parts, on_sec, pickup

    if start not in (None, ""):
        s0 = max(0.0, min(dur - L, float(start)))
        cands = [s0]
        if grid:                                         # snap a given start to the nearest bar within half a bar
            near = min(grid, key=lambda g: abs(g - s0))
            if abs(near - s0) <= (bar or 0) / 2.0 and near + L <= dur:
                cands = [near]
    else:
        cands = [g for g in grid if g + L <= dur + 1e-6] or [round(x * 0.5, 2) for x in range(int((dur - L) / 0.5) + 1)]
    scored = []
    for s in cands:
        tot, parts, on_sec, pickup = score(s)
        scored.append((tot, s, parts, on_sec, pickup))
    scored.sort(key=lambda x: -x[0])
    tot, s, parts, on_sec, pickup = scored[0]
    e = s + L
    why = []
    if pickup:
        why.append("starts one bar before the %s at %s" % (pickup, fmt_t(s + (bar or 0))))
    elif on_sec:
        why.append("starts on the %s at %s" % (on_sec, fmt_t(s)))
    elif grid:
        why.append("starts on a bar at %s" % fmt_t(s))
    if parts["chorus"] > 0:
        why.append("%d%% of it is chorus/hook" % round(100 * parts["chorus"]))
    if parts["hook_lines"]:
        why.append("%d repeated hook line%s inside" % (parts["hook_lines"], "" if parts["hook_lines"] == 1 else "s"))
    why.append("energy %d%% of the song's range" % round(100 * parts["energy"]))
    if venv:
        why.append("vocals in %d%% of it" % round(100 * parts["vocals"]))
    if parts.get("ends_section"):
        why.append("ends where a section ends")
    if parts["entry"] >= 0.3:
        why.append("the level rises into the start")
    if parts["cut_lines"]:
        why.append("cuts into a lyric line at an edge (the fades soften it)")
    else:
        why.append("no lyric line is cut at either end")
    if start not in (None, ""):
        why.insert(0, "start chosen by you (snapped to the bar)" if abs(s - float(start)) > 0.01 else "start chosen by you")
    return {"song": sid, "start": round(s, 2), "end": round(e, 2), "seconds": L, "score": round(tot, 1), "parts": parts,
            "why": why, "bar": round(bar, 3) if bar else None, "grid": gsrc,
            "candidates": [{"start": round(c[1], 2), "score": round(c[0], 1)} for c in scored[:5]]}


# ------------------------------------------------------------------------------------------- rendering

def display_meta(sid, meta):
    em = release().effective_meta(sid, meta)
    return em["title"], em["artist"], em


def cover_png(sid, d, meta, title, artist):
    """The song's cover.png if it has one, else a cover drawn by the release module into share/cover.png
    (meta is not touched)."""
    own = os.path.join(d, "cover.png")
    shows = meta.get("cover") or {}
    if os.path.exists(own) and (shows.get("title", title), shows.get("artist", artist)) == (title, artist):
        return own
    sd = share_dir(sid)
    png, label = os.path.join(sd, "cover.png"), os.path.join(sd, "cover.json")
    if os.path.exists(png) and S.read_json(label, None) == [title, artist]:
        return png
    rel = release()
    try:
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(sid)) % 100000
        dur = float(meta.get("duration") or 0) or 1.0
        marks = [float(x.get("t") or 0) / dur for x in (meta.get("sections") or []) if 0 < float(x.get("t") or 0) < dur]
        svg = rel.cover_svg(rel.song_path(sid), title, artist, "bloom", seed, marks)
        sp = os.path.join(sd, "cover.svg")
        with open(sp, "w", encoding="utf-8") as f:
            f.write(svg)
        rel.rasterise(sp, png)
        S.write_json(label, [title, artist])
        return png
    except Exception as e:                              # no cover: the picture tool draws a plain one
        S.log("share: cover failed", e)
        return None


def probe(path):
    r = subprocess.run([S.audiolab.FFPROBE, "-v", "error", "-show_entries",
                        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,"
                        "sample_rate,channels,bit_rate,profile", "-of", "json", path],
                       capture_output=True, text=True, timeout=60)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        return {}
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = j.get("format") or {}
    return {"duration": round(float(fmt.get("duration") or 0), 2), "bytes": int(fmt.get("size") or 0),
            "video": {"codec": v.get("codec_name"), "profile": v.get("profile"), "width": v.get("width"),
                      "height": v.get("height"), "pix_fmt": v.get("pix_fmt"), "fps": v.get("r_frame_rate")},
            "audio": {"codec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate") or 0),
                      "channels": a.get("channels"), "kbps": round(int(a.get("bit_rate") or 0) / 1000.0)}}


def faststart(path):
    """True when the moov atom comes before mdat (the file can start playing before it has downloaded)."""
    with open(path, "rb") as f:
        pos = 0
        size = os.path.getsize(path)
        while pos + 8 <= size:
            f.seek(pos)
            h = f.read(16)
            n = int.from_bytes(h[:4], "big")
            kind = h[4:8]
            if n == 1:
                n = int.from_bytes(h[8:16], "big")
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if n < 8:
                return False
            pos += n
    return False


def aac_encoder():
    r = subprocess.run([S.audiolab.FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30)
    return ["-c:a", "aac_at", "-aac_at_mode", "cbr"] if " aac_at " in r.stdout else ["-c:a", "aac"]


def render(job, sid, size_key, a, b, style, kind, name, title_card=True, fades=(0.6, 1.0, 0.0, 0.0), extra=None):
    """Render song seconds a..b into share/<name>.mp4 -> sidecar dict (also saved as share/<name>.json)."""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    W, H = SIZES[size_key]
    title, artist, em = display_meta(sid, meta)
    rel = release()
    timed = lyrics_timed(sid)
    lines = [ln for ln in timed["lines"] if ln["t1"] > a - 1 and ln["t0"] < b + 1]
    shown = " ".join([title, artist] + [ln["text"] for ln in lines])
    bad = rel.find_leaks(title + " " + artist, True, em.get("allow_words") or ()) + rel.find_leaks(shown, False)
    if bad:
        raise ValueError("the video would show “%s”: set a clean release title first" % ", ".join(sorted(set(bad))))
    sd = share_dir(sid)
    job.detail = "cover"
    cover = cover_png(sid, d, meta, title, artist) if style == "cover" else None
    tmp = tempfile.mkdtemp(prefix="share-render-")
    t_start = time.time()
    try:
        seg = os.path.join(tmp, "seg.wav")
        ff(["-y", "-ss", "%.3f" % a, "-t", "%.3f" % (b - a), "-i", os.path.join(d, "song.wav"), "-ac", "1", "-ar", "22050",
            "-c:a", "pcm_s16le", seg], "bars audio")
        tc = None
        if title_card and lines:
            first = min(ln["t0"] for ln in lines)
            if first - a >= 2.5:
                tc = [a, min(first - 0.8, a + 8.0)]
        elif title_card and not lines:
            tc = [a, min(b, a + 6.0)]
        spec = {"size": [W, H], "fps": FPS, "start": a, "end": b, "layout": size_key, "style": style, "title": title,
                "artist": artist, "cover": cover, "audio": seg, "duration": dur, "lines": lines, "title_card": tc,
                "accent": ACCENT, "progress": size_key != "9:16" and kind == "lyric-video"}
        sp = os.path.join(tmp, "spec.json")
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(spec, f)
        job.detail = "background"
        bg = os.path.join(tmp, "bg.png")
        run_tool(job, "background", sp, bg)
        out = os.path.join(sd, name + ".mp4")
        part = os.path.join(tmp, "out.mp4")
        L = b - a
        vf_in, vf_out, af_in, af_out = fades
        filt = ("[1:v]crop=%d:%d:x='(iw-ow)/2*(1+0.9*sin(2*PI*t/47))':y='(ih-oh)/2*(1+0.9*sin(2*PI*t/61+1.3))',setsar=1[bg];"
                "[bg][2:v]overlay=0:0:format=auto:shortest=1[ov];[ov]" % (W, H))
        vf = []
        if vf_in:
            vf.append("fade=t=in:st=0:d=%.2f" % vf_in)
        if vf_out:
            vf.append("fade=t=out:st=%.3f:d=%.2f" % (L - vf_out, vf_out))
        vf.append("format=yuv420p")
        filt += ",".join(vf) + "[v];[0:a]"
        af = ["aresample=48000"]
        if af_in:
            af.append("afade=t=in:st=0:d=%.2f" % af_in)
        if af_out:
            af.append("afade=t=out:st=%.3f:d=%.2f" % (L - af_out, af_out))
        filt += ",".join(af) + "[a]"
        cmd = [S.audiolab.FFMPEG, "-v", "error", "-y", "-ss", "%.3f" % a, "-t", "%.3f" % L, "-i", os.path.join(d, "song.wav"),
               "-loop", "1", "-framerate", str(FPS), "-i", bg,
               "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "%dx%d" % (W, H), "-framerate", str(FPS), "-i", "pipe:0",
               "-filter_complex", filt, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-r", str(FPS), "-g", str(2 * FPS)] + aac_encoder() + [
               "-b:a", "320k", "-ar", "48000", "-ac", "2", "-t", "%.3f" % L, "-movflags", "+faststart",
               "-map_metadata", "-1", "-metadata", "title=" + title] + (["-metadata", "artist=" + artist] if artist else []) + [part]
        job.detail = "rendering %s video (%s)" % (size_key, fmt_t(L))
        pic = subprocess.Popen(tool_cmd("frames", sp), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tool_env(),
                               start_new_session=True)
        enc = subprocess.Popen(cmd, stdin=pic.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        job.proc = enc
        err_pic = b""
        nframes = int(round(L * FPS))
        with pic, enc:
            pic.stdout.close()
            for line in pic.stderr:
                if job.cancel:
                    break
                err_pic += line
                m = re.match(rb"frame (\d+)/(\d+)", line)
                if m and job.tracker is None:
                    job.progress = min(0.97, 0.1 + 0.85 * int(m.group(1)) / float(max(1, nframes)))
            if job.cancel:
                enc.kill()                                       # the picture tool ends when nobody reads its frames
                raise S.Cancelled()
            enc_err = enc.communicate()[1]
        job.proc = None
        if pic.returncode != 0:
            raise RuntimeError("picture tool failed: %s" % err_pic.decode("utf-8", "replace")[-800:])
        if enc.returncode != 0 or not os.path.exists(part):
            raise RuntimeError("video encode failed: %s" % enc_err.decode("utf-8", "replace")[-800:])
        render_s = time.time() - t_start
        shutil.move(part, out)
        poster_t = next((ln["words"][len(ln["words"]) // 2]["t1"] for ln in lines
                         if ln["t0"] >= a + 1 and ln["t1"] <= b - 1 and ln["words"]), a + L / 2)
        poster = os.path.join(sd, name + ".png")
        ff(["-y", "-ss", "%.3f" % (poster_t - a), "-i", out, "-frames:v", "1", "-update", "1", poster], "poster")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    info = probe(out)
    leaks = rel.scan_file(out, os.path.basename(out), em.get("allow_words") or ())
    checks = video_checks(info, W, H, L, out)
    side = {"name": name, "kind": kind, "file": name + ".mp4", "url": url(sid, "share/%s.mp4" % name),
            "poster": url(sid, "share/%s.png" % name), "size": size_key, "width": W, "height": H, "style": style,
            "start": round(a, 2), "end": round(b, 2), "seconds": round(L, 2), "title": title, "artist": artist,
            "lines_shown": len(lines), "timing": timed.get("source"), "created": time.time(),
            "render_seconds": round(render_s, 1), "bytes": info.get("bytes"), "probe": info, "checks": checks,
            "leaks": leaks, "ok": all(c["ok"] for c in checks) and not leaks}
    side.update(extra or {})
    S.write_json(os.path.join(sd, name + ".json"), side)
    if leaks:
        os.remove(out)
        raise RuntimeError("the video names a tool (%s): removed" % ", ".join(sorted(set(l["word"] for l in leaks))))
    return side


def video_checks(info, W, H, L, path):
    v, a = info.get("video") or {}, info.get("audio") or {}
    return [
        {"id": "resolution", "ok": v.get("width") == W and v.get("height") == H, "text": "%sx%s" % (v.get("width"), v.get("height"))},
        {"id": "video", "ok": v.get("codec") == "h264" and v.get("pix_fmt") == "yuv420p",
         "text": "%s %s %s" % (v.get("codec"), v.get("profile"), v.get("pix_fmt"))},
        {"id": "audio", "ok": a.get("codec") == "aac" and a.get("sample_rate") == 48000 and a.get("kbps", 0) >= 256,
         "text": "%s %s Hz %s kbps" % (a.get("codec"), a.get("sample_rate"), a.get("kbps"))},
        {"id": "duration", "ok": abs((info.get("duration") or 0) - L) <= 0.15, "text": "%.2f s (asked %.2f)" % (info.get("duration") or 0, L)},
        {"id": "faststart", "ok": faststart(path), "text": "moov before mdat"},
    ]


def parse_size(v):
    v = str(v or "16:9").strip().lower().replace("x", ":")
    alias = {"16:9": "16:9", "landscape": "16:9", "9:16": "9:16", "vertical": "9:16", "portrait": "9:16", "short": "9:16",
             "shorts": "9:16", "reel": "9:16", "1:1": "1:1", "square": "1:1"}
    if v not in alias:
        raise ValueError("size must be 16:9, 9:16 or 1:1")
    return alias[v]


def parse_style(v):
    v = str(v or "cover").strip().lower()
    if v not in STYLES:
        raise ValueError("style must be one of: %s" % ", ".join(STYLES))
    return v


def opt_float(v, what):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number of seconds" % what)


def needs_timing(d, meta):
    """Lyrics exist but nothing has timed them yet (no alignment, no take check words)."""
    if not (meta.get("lyrics") or "").strip():
        return False
    al = S.read_json(os.path.join(d, "share", "align.json"), None)
    return not (al and al.get("lyrics_hash") == lyric_hash(meta) and al.get("blocks"))


def prepare_timing(job, sid, d, meta, dur, align="auto"):
    """Run the forced alignment only when asked (align: "always"); the score or take check times the lyrics otherwise."""
    if align != "always" or not (meta.get("lyrics") or "").strip():
        return None
    if True:
        try:
            return align_lyrics(job, sid, d, meta, dur)
        except S.Cancelled:
            raise
        except Exception as e:                          # alignment is an improvement, not a requirement
            S.log("share: alignment failed", e)
            job.detail = "lyric alignment failed; using the take check / sections"
    return None


def job_lyric_video(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    size_key, style = parse_size(p.get("size")), parse_style(p.get("style"))
    a = opt_float(p.get("start"), "start") or 0.0
    b = opt_float(p.get("end"), "end") or dur
    a, b = max(0.0, a), min(dur, b)
    if b - a < 3:
        raise ValueError("the video must be at least 3 s long")
    timing = p.get("align") == "always" and bool((meta.get("lyrics") or "").strip())
    plan = ([["Timing the lyrics", 40, "__run_end__ Timing the lyrics"]] if timing else []) + \
           [["Rendering", 6 + 0.75 * (b - a) * (1.0 if size_key == "16:9" else 0.6), None]]
    job.tracker = S.Tracker(job, plan)
    prepare_timing(job, sid, d, meta, dur, p.get("align", "auto"))
    if job.tracker:
        job.tracker.i = len(plan) - 1
        job.tracker.t0 = time.time()
    full = a <= 0.01 and b >= dur - 0.01
    name = "%s_lyric_%s%s" % (slug(display_meta(sid, meta)[0]), size_key.replace(":", "x"),
                              "" if full else "_%d-%d" % (int(a), int(math.ceil(b))))
    side = render(job, sid, size_key, a, b, style, "lyric-video", name,
                  fades=(0.6, 1.0, 0.0 if a <= 0.01 else 0.3, 0.0 if b >= dur - 0.01 else 1.5))
    job.result = {"song": sid, "clip": side}


def job_short_clip(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    try:
        secs = int(float(p.get("seconds") or 30))
    except (TypeError, ValueError):
        raise ValueError("seconds must be 15, 30 or 60")
    if secs not in CLIP_SECONDS:
        raise ValueError("seconds must be 15, 30 or 60")
    size_key, style = parse_size(p.get("size") or "9:16"), parse_style(p.get("style"))
    start = None if str(p.get("start", "auto")).strip().lower() in ("", "auto", "none") else opt_float(p.get("start"), "start")
    timing = p.get("align") == "always" and bool((meta.get("lyrics") or "").strip())
    plan = ([["Timing the lyrics", 40, "__run_end__ Timing the lyrics"]] if timing else []) + \
           [["Rendering", 6 + 0.6 * secs, None]]
    job.tracker = S.Tracker(job, plan)
    prepare_timing(job, sid, d, meta, dur, p.get("align", "auto"))
    if job.tracker:
        job.tracker.i = len(plan) - 1
        job.tracker.t0 = time.time()
    win = best_window(sid, secs, start)
    a, b = win["start"], win["end"]
    name = "%s_short_%ds_%s" % (slug(display_meta(sid, meta)[0]), secs, size_key.replace(":", "x"))
    if start is not None:
        name += "_at%d" % int(a)
    side = render(job, sid, size_key, a, b, style, "short-clip", name, title_card=False,
                  fades=(0.25, 0.8, 0.12 if a > 0.01 else 0.0, 1.5), extra={"window": win})
    job.result = {"song": sid, "clip": side, "window": win}


# ---------------------------------------------------------------------------------------------- GET/POST

def get_clips(params):
    sid = params.get("song") or ""
    d, _ = song(sid)
    sd = os.path.join(d, "share")
    out = []
    if os.path.isdir(sd):
        for f in sorted(os.listdir(sd)):
            if f.endswith(".mp4"):
                side = S.read_json(os.path.join(sd, f[:-4] + ".json"), {}) or {}
                row = {k: side.get(k) for k in ("name", "kind", "size", "width", "height", "style", "start", "end", "seconds",
                                                "created", "render_seconds", "ok", "window", "timing", "title")}
                row.update({"name": f[:-4], "file": f, "url": url(sid, "share/" + f),
                            "poster": url(sid, "share/%s.png" % f[:-4]) if os.path.exists(os.path.join(sd, f[:-4] + ".png")) else None,
                            "bytes": os.path.getsize(os.path.join(sd, f)),
                            "download": url(sid, "share/%s?download=1" % f)})
                out.append(row)
    out.sort(key=lambda r: -(r.get("created") or 0))
    return {"song": sid, "clips": out}


def post_clip_delete(body):
    sid, name = body.get("song") or "", str(body.get("name") or "")
    if not re.fullmatch(r"[\w.-]+", name):
        raise ValueError("bad clip name")
    d, _ = song(sid)
    sd = os.path.join(d, "share")
    gone = 0
    for ext in (".mp4", ".json", ".png"):
        p = os.path.join(sd, name[:-4] if name.endswith(".mp4") else name) + ext
        if os.path.exists(p):
            os.remove(p)
            gone += 1
    if not gone:
        raise ValueError("no such clip: %s" % name)
    return {"ok": True}


def get_best_window(params):
    try:
        secs = float(params.get("seconds") or 30)
    except ValueError:
        raise ValueError("seconds must be a number")
    return best_window(params.get("song") or "", secs, params.get("start"))


def get_lyrics_timed(params):
    r = dict(lyrics_timed(params.get("song") or ""))
    r.pop("stamp", None)
    return r


# ------------------------------------------------------------------------------------------------ karaoke

def hz_to_midi(f):
    return 69.0 + 12.0 * math.log(f / 440.0, 2)


def median(v):
    s = sorted(v)
    n = len(s)
    return (s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])) if n else 0.0


def notes_from_f0(midi, hop=HOP, min_len=0.1, split=0.8):
    """Sung notes from a MIDI contour (0 = unvoiced): voiced runs, split where the pitch leaves the note's running
    median by more than `split` semitones for 3+ frames. -> [{t0, t1, midi, cents}]"""
    sm = []
    for i in range(len(midi)):                         # 5-frame median over voiced frames
        w = [x for x in midi[max(0, i - 2):i + 3] if x > 0]
        sm.append(median(w) if midi[i] > 0 and w else 0.0)
    notes, i, n = [], 0, len(sm)
    while i < n:
        if sm[i] <= 0:
            i += 1
            continue
        j, cur = i, [sm[i]]
        while j + 1 < n and sm[j + 1] > 0:
            ref = median(cur[-12:])
            if abs(sm[j + 1] - ref) > split and all(k < n and sm[k] > 0 and abs(sm[k] - ref) > split for k in range(j + 1, j + 4)):
                break
            j += 1
            cur.append(sm[j])
        if (j - i + 1) * hop >= min_len:
            m = median(cur)
            notes.append({"t0": round(i * hop, 2), "t1": round((j + 1) * hop, 2), "midi": int(round(m)),
                          "cents": int(round((m - round(m)) * 100))})
        i = j + 1
    merged = []
    for nt in notes:                                   # glue repeats of the same note across tiny gaps
        if merged and merged[-1]["midi"] == nt["midi"] and nt["t0"] - merged[-1]["t1"] <= 0.06:
            merged[-1]["t1"] = nt["t1"]
        else:
            merged.append(nt)
    return merged


def pitch_track(job, voc, tmp):
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv)")
    mono = os.path.join(tmp, "f0.wav")
    ff(["-y", "-i", voc, "-ac", "1", "-ar", "32000", "-c:a", "pcm_s16le", mono], "pitch prep")
    out = os.path.join(tmp, "f0.json")
    cmd = uv_python(uv, "numpy") + [os.path.join(ROOT, "tools", "f0_track.py"), "track", mono, out]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            start_new_session=True)
    log = output_of(job, proc, 900, "pitch tracking")
    if job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("pitch tracking failed: %s" % (log or "")[-500:])
    return (S.read_json(out, {}) or {}).get("hz") or []


def build_karaoke(sid, d, meta, hz, notes_src="pitch track"):
    """karaoke.json content from a 50 fps f0 contour (Hz, 0 = unvoiced) and the timed lyrics."""
    timed = lyrics_timed(sid)
    lines = timed["lines"]
    dur = timed["duration"]
    # the stem carries some band bleed: keep pitch only inside sung lines (+-0.3 s)
    keep = [False] * len(hz)
    for ln in lines:
        for k in range(max(0, int((ln["t0"] - 0.3) / HOP)), min(len(hz), int((ln["t1"] + 0.3) / HOP) + 1)):
            keep[k] = True
    if not lines:
        keep = [True] * len(hz)
    midi = [round(hz_to_midi(f), 2) if f > 0 and keep[i] else 0 for i, f in enumerate(hz)]
    # band bleed (flute, lead synth) shows up far from the singer's own register: drop frames more than 11
    # semitones from the median of the sung frames
    v = [m for m in midi if m > 0]
    med = median(v) if v else 0
    dropped = sum(1 for m in midi if m > 0 and abs(m - med) > 11)
    midi = [m if m > 0 and abs(m - med) <= 11 else 0 for m in midi]
    notes = notes_from_f0(midi)
    for nt in notes:
        nt["line"] = next((ln["i"] for ln in lines if ln["t0"] - 0.3 <= nt["t0"] < ln["t1"] + 0.3), None)
    voiced = [m for m in midi if m > 0]
    an = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    line_rows = []
    for ln in lines:
        ns = [n for n in notes if n.get("line") == ln["i"]]
        line_rows.append(dict(ln, notes=len(ns), target_seconds=round(sum(n["t1"] - n["t0"] for n in ns), 2)))
    return {
        "version": 1, "song": sid, "duration": dur, "created": time.time(),
        "timing": timed["source"], "timing_counts": timed.get("counts"),
        "lines": line_rows,
        "pitch": {"hop": HOP, "t0": 0.0, "unit": "midi", "midi": [round(m, 1) if m else 0 for m in midi],
                  "source": notes_src, "dropped_frames": dropped},
        "lyrics_hash": lyric_hash(meta),
        "notes": notes,
        "range": {"low": round(pct(voiced, 0.05), 1) if voiced else None, "high": round(pct(voiced, 0.95), 1) if voiced else None,
                  "median": round(median(voiced), 1) if voiced else None},
        "key": an.get("key") or meta.get("key"),
        "scoring": SCORING,
    }


SCORING = {"tolerance_cents": 50, "octave_free": True, "latency_window_s": 0.15, "min_target_frames": 5,
           "grades": [[90, "S"], [80, "A"], [65, "B"], [50, "C"], [0, "D"]]}


def job_karaoke_prep(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta = song(sid)
    dur = song_duration(d, meta)
    have_stems = os.path.exists(os.path.join(d, "stems", "vocals.wav")) and os.path.exists(os.path.join(d, "stems", "instrumental.wav"))
    timing = p.get("align") == "always" and bool((meta.get("lyrics") or "").strip())
    plan = ([] if have_stems else [["Isolating vocals", 10 + 0.65 * dur, "__run_end__ Isolating vocals"]]) + \
           ([["Timing the lyrics", 40, "__run_end__ Timing the lyrics"]] if timing else []) + [["Pitch track", 8 + 0.12 * dur, None]]
    job.tracker = S.Tracker(job, plan)
    os.makedirs(os.path.join(d, "share"), exist_ok=True)
    voc, inst = S.separate_vocals(job, sid, os.path.join(d, "share", "share.log"))
    prepare_timing(job, sid, d, meta, dur, p.get("align", "auto"))
    job.detail = "tracking the singer's pitch"
    vn = S.read_json(os.path.join(d, "vocal_notes.json"), None) or {}
    hz = ((vn.get("f0") or {}).get("hz")) if abs(float(((vn.get("f0") or {}).get("hop")) or 0) - HOP) < 1e-6 else None
    src = "vocal notes"
    if not hz:
        tmp = tempfile.mkdtemp(prefix="share-f0-")
        try:
            hz = pitch_track(job, voc, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        src = "pitch track"
    k = build_karaoke(sid, d, meta, hz, src)
    old = S.read_json(os.path.join(d, "karaoke.json"), {}) or {}
    S.write_json(os.path.join(d, "karaoke.json"), k)
    job.result = {"song": sid, "lines": len(k["lines"]), "notes": len(k["notes"]), "timing": k["timing"],
                  "range": k["range"], "replaced": bool(old)}


def get_karaoke(params):
    sid = params.get("song") or ""
    d, meta = song(sid)
    k = S.read_json(os.path.join(d, "karaoke.json"), None)
    title, artist, _ = display_meta(sid, meta)
    stems = os.path.join(d, "stems")
    audio = {"mix": "/files/songs/%s/song.m4a" % sid if os.path.exists(os.path.join(d, "song.m4a")) else "/files/songs/%s/song.wav" % sid}
    if os.path.exists(os.path.join(stems, "instrumental.wav")):
        audio["instrumental"] = "/files/songs/%s/stems/instrumental.wav" % sid
    if os.path.exists(os.path.join(stems, "vocals.wav")):
        audio["guide"] = "/files/songs/%s/stems/vocals.wav" % sid
    missing = [x for x in ("instrumental", "guide") if x not in audio]
    if not k:
        missing.append("pitch")
    elif k.get("lines") is not None and lyric_hash(meta) != (k.get("lyrics_hash") or lyric_hash(meta)):
        missing.append("lyrics changed")
    out = {"song": sid, "title": title, "artist": artist, "ready": not missing, "missing": missing,
           "prep_job": "karaoke-prep" if missing else None, "audio": audio, "history": history(sid, d)}
    if k:
        out.update({key: k.get(key) for key in ("duration", "timing", "timing_counts", "lines", "pitch", "notes", "range",
                                                "key", "scoring", "created")})
    else:                                               # lyrics alone are still useful (sing along, no score)
        try:
            t = lyrics_timed(sid)
            out.update({"duration": t["duration"], "timing": t["source"], "lines": t["lines"], "pitch": None,
                        "notes": [], "scoring": SCORING})
        except ValueError:
            pass
    return out


def history(sid, d):
    h = S.read_json(os.path.join(d, "share", "karaoke_scores.json"), []) or []
    best = max((x.get("score") or 0 for x in h), default=None)
    return {"sessions": len(h), "best": best, "recent": h[-10:][::-1]}


def grade(score):
    for lim, g in SCORING["grades"]:
        if score >= lim:
            return g
    return "D"


SCORES_LOCK = threading.Lock()


def post_karaoke_score(body):
    sid = body.get("song") or ""
    d, meta = song(sid)
    lines = body.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ValueError("lines must be a non-empty list of {i, accuracy}")
    k = S.read_json(os.path.join(d, "karaoke.json"), {}) or {}
    weights = {ln["i"]: max(0.5, float(ln.get("target_seconds") or 0) or (ln["t1"] - ln["t0"])) for ln in k.get("lines") or []}
    rows, tw, ts = [], 0.0, 0.0
    for x in lines[:500]:
        if not isinstance(x, dict):
            raise ValueError("each line must be an object")
        try:
            i = int(x.get("i"))
            acc = float(x.get("accuracy"))
        except (TypeError, ValueError):
            raise ValueError("each line needs i (line index) and accuracy (0-100)")
        if not 0 <= acc <= 100:
            raise ValueError("accuracy must be 0-100")
        row = {"i": i, "accuracy": round(acc, 1)}
        for key in ("voiced_pct", "cents_mean", "frames"):
            if isinstance(x.get(key), (int, float)):
                row[key] = round(float(x[key]), 1)
        rows.append(row)
        w = weights.get(i, 1.0)
        tw += w
        ts += w * acc
    score = round(ts / tw, 1) if tw else 0.0
    sess = {"t": time.time(), "score": score, "grade": grade(score), "lines": rows, "sung_lines": len(rows),
            "total_lines": len(k.get("lines") or []) or None}
    for key in ("name", "mode", "difficulty", "offset_ms", "octave", "device", "duration"):
        v = body.get(key)
        if isinstance(v, (int, float)) or (isinstance(v, str) and len(v) <= 80):
            sess[key] = v
    hp = os.path.join(share_dir(sid), "karaoke_scores.json")
    with SCORES_LOCK:
        h = S.read_json(hp, []) or []
        h.append(sess)
        h = h[-200:]
        S.write_json(hp, h)
    better = sum(1 for x in h if (x.get("score") or 0) > score)
    return {"ok": True, "song": sid, "session": sess, "rank": better + 1, "sessions": len(h),
            "best": max(x.get("score") or 0 for x in h)}


# ---------------------------------------------------------------------------------------------------- caps

def CAPS():
    fribidi = any(os.path.exists(p) for p in ("/opt/homebrew/lib/libfribidi.dylib", "/opt/homebrew/lib/libfribidi.0.dylib"))
    return {"installed": bool(uv_bin()) and os.path.exists(TOOL), "aligner_installed": os.path.exists(ALIGNER),
            "indic_shaping": fribidi, "sizes": list(SIZES), "styles": list(STYLES), "clip_seconds": list(CLIP_SECONDS),
            "fps": FPS, "accent": ACCENT,
            "license": "no new model: ffmpeg + Pillow pictures; lyric timing uses the forced aligner already used by "
                       "the take check (Apache-2.0)",
            "limits": "Text is drawn in Python (this ffmpeg has no drawtext). Devanagari/Gurmukhi need brew fribidi "
                      "for correct vowel-sign placement. Lyric timing is only as good as the alignment: check the "
                      "poster frame and sidecar before uploading."}


JOBS = {"lyric-video": job_lyric_video, "short-clip": job_short_clip, "karaoke-prep": job_karaoke_prep}
GET = {"clips": get_clips, "best-window": get_best_window, "karaoke": get_karaoke, "lyrics-timed": get_lyrics_timed}
POST = {"karaoke-score": post_karaoke_score, "clip-delete": post_clip_delete}
