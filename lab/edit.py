"""Edit lab: key and tempo, radio edit / length cut, mashup, scale-aware harmonies (docs/lab/edit.md).

Jobs   retune-song, cut, mashup, harmony
GET    song-info, cut-plan, mashup-plan

Server side this is stdlib + ffmpeg. Pitch shifting and time stretching use the Rubber Band CLI (R3 engine, formant
preservation for vocals; `brew install rubberband`). Beat grids, keys, splicing and voice switching use numpy in
tools/edit_dsp.py (run through `uv`); pitch contours come from tools/f0_track.py (the vocal lab's tracker).
"""
import json, math, os, re, shlex, shutil, statistics, subprocess, tempfile, threading, time

from audiolab import uv_python

S = None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "outputs", "lab-edit")
HEADROOM = -4.0          # stems are pulled down before the sum; the master restores the level
SR = 48000
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLATS = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
PCS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
MAJOR = (0, 2, 4, 5, 7, 9, 11)
MODES = {"major": 0, "dorian": 2, "phrygian": 4, "lydian": 5, "mixolydian": 7, "minor": 9, "locrian": 11}
VOCAL_SECTIONS = ("verse", "chorus", "pre", "bridge", "hook", "refrain", "rap", "vocal")
GRID_LOCK = threading.Lock()


def register(S_):
    global S
    S = S_


# ----------------------------------------------------------------------------------------- music maths

def parse_key(text):
    """'B minor', 'F#m', 'Bb maj', 'E flat major', 'Ador' -> (tonic pc, mode) or None."""
    m = re.match(r"^\s*([A-Ga-g])([#b♯♭]?)\s*(.*)$", text or "")
    if not m:
        return None
    pc = PCS[m.group(1).lower()] + {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[m.group(2)]
    rest = m.group(3).strip().lower()
    if rest.startswith("flat"):
        pc, rest = pc - 1, rest[4:].strip()
    elif rest.startswith("sharp"):
        pc, rest = pc + 1, rest[5:].strip()
    mode = "major"
    if rest.startswith("min") or rest == "m" or rest.startswith("m ") or rest.startswith("aeo"):
        mode = "minor"
    else:
        for name in ("dorian", "phrygian", "lydian", "mixolydian", "locrian"):
            if rest.startswith(name[:3]):
                mode = name
    return pc % 12, mode


def key_name(key):
    return "%s %s" % (NAMES[key[0] % 12], key[1]) if key else None


def scale_of(key):
    """Ascending pitch classes of the key's own scale, starting on its tonic (modes rotate the major scale)."""
    root = (key[0] - MODES.get(key[1], 0)) % 12
    pcs = sorted((root + s) % 12 for s in MAJOR)
    i = pcs.index(key[0] % 12) if key[0] % 12 in pcs else 0
    return pcs[i:] + pcs[:i]


def wrap_shift(n):
    """Semitones -> the equivalent shift in -6..+5 (the smallest move)."""
    return ((int(n) + 6) % 12) - 6


def shift_key(key, semis):
    return ((key[0] + semis) % 12, key[1]) if key else None


def mode_base(mode):
    return "minor" if mode in ("minor", "dorian", "phrygian", "locrian") else "major"


def key_shift_options(a, b):
    """Ways to move key a (the vocal) into key b (the backing), smallest move first.
    Same mode: to b's tonic. Different mode: to b's relative key (same notes) or to b's tonic (parallel)."""
    if not a or not b:
        return []
    ma, mb = mode_base(a[1]), mode_base(b[1])
    out = []
    if ma == mb:
        out.append({"semitones": wrap_shift(b[0] - a[0]), "target": key_name((b[0], a[1])), "relation": "same key"})
    else:
        rel = (b[0] + (-3 if mb == "major" else 3)) % 12        # relative minor of a major key, and vice versa
        out.append({"semitones": wrap_shift(rel - a[0]), "target": key_name((rel, a[1])),
                    "relation": "relative %s (same notes as %s)" % (ma, key_name(b))})
        out.append({"semitones": wrap_shift(b[0] - a[0]), "target": key_name((b[0], a[1])),
                    "relation": "parallel %s (same tonic as %s)" % (ma, key_name(b))})
    seen, res = set(), []
    for o in out:
        for s in (o["semitones"], o["semitones"] + 12 if o["semitones"] < 0 else o["semitones"] - 12):
            if -7 <= s <= 7 and (s, o["target"]) not in seen:
                seen.add((s, o["target"]))
                res.append(dict(o, semitones=s))
    res.sort(key=lambda o: (0 if o["relation"].startswith(("same", "relative")) else 1, abs(o["semitones"])))
    return res


def tempo_ratio(src_bpm, dst_bpm):
    """Pick half/normal/double time for the source so the stretch is the smallest. Returns (felt_src_bpm, time
    ratio = output duration / input duration)."""
    best = min((src_bpm * f for f in (0.5, 1.0, 2.0)), key=lambda b: abs(math.log(b / dst_bpm)))
    return best, best / dst_bpm


def hz_to_midi(f):
    return 69.0 + 12.0 * math.log(f / 440.0, 2)


# harmony intervals: name -> (scale steps, octave semitones); octave intervals are exact (no scale lookup)
INTERVALS = {"3rd up": (2, 0), "3rd down": (-2, 0), "4th up": (3, 0), "4th down": (-3, 0), "5th up": (4, 0),
             "5th down": (-4, 0), "6th up": (5, 0), "6th down": (-5, 0), "octave up": (0, 12), "octave down": (0, -12)}


def parse_interval(text):
    t = re.sub(r"\s+", " ", str(text or "").strip().lower()).replace("third", "3rd").replace("fifth", "5th") \
        .replace("sixth", "6th").replace("fourth", "4th").replace("oct ", "octave ").replace("above", "up") \
        .replace("below", "down")
    if t in INTERVALS:
        return t
    if t in ("3rd", "5th", "6th", "4th", "octave"):
        return t + " up"
    raise ValueError("unknown interval %r (use one of: %s)" % (text, ", ".join(INTERVALS)))


def diatonic_target(midi_note, key, steps):
    """The scale note `steps` scale degrees from midi_note (which should be in the scale; otherwise the nearest
    scale note below is used as the degree). Returns the target MIDI note."""
    sc = scale_of(key)
    base = int(midi_note)
    pc = base % 12
    if pc not in sc:
        cand = [n for n in range(base - 2, base + 1) if n % 12 in sc]
        base = cand[-1] if cand else base
        pc = base % 12
    # walk the scale
    n = base
    i = sc.index(pc)
    for _ in range(abs(steps)):
        if steps > 0:
            j = (i + 1) % 7
            n += (sc[j] - sc[i]) % 12 or 12
        else:
            j = (i - 1) % 7
            n -= (sc[i] - sc[j]) % 12 or 12
        i = j
    return n + (midi_note - int(midi_note))


def nearest_scale_note(pitch, key):
    sc = set(scale_of(key))
    base = int(math.floor(pitch))
    cands = [n for n in range(base - 2, base + 3) if n % 12 in sc]
    return min(cands, key=lambda n: (abs(pitch - n), n))


def segment_notes(hz, key, ref_cents=0.0, hop=0.02, min_frames=6, hold_gap=7):
    """Pitch contour (Hz per 20 ms, 0 = unvoiced) -> notes [{f0, f1, scale_note, pitch}] where every frame of a note
    is nearest the same scale note. Runs shorter than `min_frames` merge into the previous note (glides, vibrato
    excursions), and unvoiced gaps up to `hold_gap` frames keep the note going (consonants stay in the harmony)."""
    q = []
    for f in hz:
        if f and f > 0:
            p = hz_to_midi(f) - ref_cents / 100.0
            q.append((nearest_scale_note(p, key), p))
        else:
            q.append(None)
    runs = []          # [start, end (excl), scale_note]
    for i, v in enumerate(q):
        if v is None:
            continue
        if runs and runs[-1][2] == v[0] and runs[-1][1] == i:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1, v[0]])
    merged = []
    for r in runs:
        if merged and (r[1] - r[0] < min_frames) and r[0] - merged[-1][1] <= hold_gap:
            merged[-1][1] = r[1]
        elif merged and merged[-1][2] == r[2] and r[0] - merged[-1][1] <= hold_gap:
            merged[-1][1] = r[1]
        else:
            merged.append(list(r))
    notes = []
    for a, b, n in merged:
        if b - a < min_frames:
            continue
        ps = [q[i][1] for i in range(a, b) if q[i] is not None]
        notes.append({"f0": a, "f1": b, "scale_note": n, "pitch": round(statistics.median(ps), 2)})
    return notes


def harmony_index(notes, n_frames, interval, key, sections=None, hop=0.02, hold_gap=7, strict=False):
    """Per-frame semitone shift for one harmony voice (None = silent) and the per-note plan. A diatonic 5th that is
    a tritone (the leading-tone/2nd-degree case) becomes the in-scale perfect 4th unless strict=True: a tritone
    against the lead is the one interval a backing singer would avoid. Plan entries carry `sub: true` then."""
    steps, octave = INTERVALS[interval]
    idx = [None] * n_frames
    plan = []
    for k, nt in enumerate(notes):
        t0, t1 = nt["f0"] * hop, nt["f1"] * hop
        if sections and not any(a <= t0 < b or a < t1 <= b for a, b in sections):
            continue
        if octave:
            shift = octave
        else:
            shift = int(round(diatonic_target(nt["scale_note"], key, steps) - nt["scale_note"]))
        sub = False
        if not strict and abs(steps) == 4 and abs(shift) == 6:
            shift = int(round(diatonic_target(nt["scale_note"], key, 3 if steps > 0 else -3) - nt["scale_note"]))
            sub = True
        end = nt["f1"]
        if k + 1 < len(notes) and notes[k + 1]["f0"] - nt["f1"] <= hold_gap:
            end = notes[k + 1]["f0"]           # hold through the consonant gap to the next note
        for i in range(nt["f0"], min(n_frames, end)):
            idx[i] = shift
        plan.append({"t0": round(t0, 2), "t1": round(t1, 2), "note": nt["scale_note"], "shift": shift,
                     "target": nt["scale_note"] + shift})
        if sub:
            plan[-1]["sub"] = True
    return idx, plan


# ----------------------------------------------------------------------------------------- cut planning

def bar_index(downbeats, t):
    """Index of the downbeat nearest t."""
    return min(range(len(downbeats)), key=lambda i: abs(downbeats[i] - t)) if downbeats else 0


def snap_sections(sections, downbeats, duration):
    """[{name, t}] -> [{index, name, t, bar0, bar1, t0, t1, bars, snap_ms}] on bar lines. The first section starts at
    0 (including any pickup before the first bar line); the last ends at the end of the file."""
    out = []
    if not downbeats:
        return [{"index": 0, "name": "song", "t": 0.0, "bar0": 0, "bar1": 0, "t0": 0.0, "t1": duration, "bars": 0,
                 "snap_ms": 0.0}]
    db = list(downbeats)
    secs = sorted(sections or [{"t": 0.0, "name": "song"}], key=lambda s: s["t"])
    bars = []
    for s in secs:
        b = bar_index(db, s["t"]) if s["t"] > 0.5 else 0
        if bars and b <= bars[-1][0]:
            continue                         # two section marks inside one bar: keep the first
        bars.append((b, s))
    for i, (b, s) in enumerate(bars):
        b1 = bars[i + 1][0] if i + 1 < len(bars) else len(db)
        t0 = 0.0 if i == 0 else db[b]
        t1 = db[b1] if b1 < len(db) else duration
        out.append({"index": i, "name": str(s.get("name") or "section"), "t": round(float(s["t"]), 2),
                    "bar0": b, "bar1": b1, "t0": round(t0, 3), "t1": round(t1, 3), "bars": b1 - b,
                    "snap_ms": round(1000 * (db[b] - s["t"]), 1) if i else 0.0})
    return out


def kind_of(name):
    n = (name or "").lower()
    for k in ("intro", "outro", "chorus", "verse", "bridge", "pre", "interlude", "inst", "break", "hook", "solo"):
        if n.startswith(k) or k in n:
            return k
    return n or "section"


def render_plan(secs, keep, downbeats, duration, intro_bars=None, last_bars=None, xfade=None):
    """Kept sections (indices) -> output segments. intro_bars: keep the first section's first 2 + last (n-2) bars
    when shortening it. last_bars: keep only that many bars of the last kept section and fade them out."""
    segs = []
    for i in keep:
        s = secs[i]
        a, b = s["t0"], s["t1"]
        if i == keep[0] and intro_bars and s["bars"] > intro_bars and kind_of(s["name"]) == "intro":
            head = 2 if intro_bars >= 4 else 1
            tail = intro_bars - head
            segs.append({"index": i, "name": s["name"], "src_t0": a, "src_t1": downbeats[s["bar0"] + head],
                         "part": "start"})
            segs.append({"index": i, "name": s["name"], "src_t0": downbeats[s["bar1"] - tail], "src_t1": b,
                         "part": "end"})
            continue
        if i == keep[-1] and last_bars and s["bars"] > last_bars:
            b = downbeats[s["bar0"] + last_bars]
            segs.append({"index": i, "name": s["name"], "src_t0": a, "src_t1": b, "part": "start"})
            continue
        segs.append({"index": i, "name": s["name"], "src_t0": a, "src_t1": b, "part": "whole"})
    # merge contiguous spans (no seam where nothing was cut)
    merged = []
    for g in segs:
        if merged and abs(merged[-1]["src_t1"] - g["src_t0"]) < 1e-6:
            merged[-1]["src_t1"] = g["src_t1"]
            if merged[-1]["index"] != g["index"]:
                merged[-1].setdefault("joined", [merged[-1]["index"]]).append(g["index"])
        else:
            merged.append(dict(g))
    t = 0.0
    for g in merged:
        g["src_t0"], g["src_t1"] = round(g["src_t0"], 3), round(g["src_t1"], 3)
        g["out_t0"] = round(t, 3)
        t += g["src_t1"] - g["src_t0"]
        g["out_t1"] = round(t, 3)
    return merged, round(t, 3)


def plan_cut(secs, downbeats, duration, bpm, target=None, keep=None):
    """Choose which sections to keep for a target length (or use `keep`). Bar-aligned; drops repeats first, then
    shortens a long intro, then fades the ending; keeps at least one chorus and the song's real ending when it can.
    Returns {segments, kept, dropped, length, target, ending, fade_out, xfade, seams, cost}."""
    beat = 60.0 / bpm if bpm else 0.5
    bar = beat * 4
    n = len(secs)
    if keep is not None:
        keep = [int(k) for k in keep]
        if not keep or any(k < 0 or k >= n for k in keep):
            raise ValueError("keep must list section indices 0..%d" % (n - 1))
        keep = sorted(set(keep))
        segs, length = render_plan(secs, keep, downbeats, duration)
        ending = "natural" if keep[-1] == n - 1 else "fade"
        return finish_plan(secs, segs, length, keep, target, ending, beat, bar, 0.0)
    if not target:
        raise ValueError("give target_seconds or keep")
    target = float(target)
    if target >= duration - 1:
        raise ValueError("the song is already %.0f s long" % duration)
    kinds = [kind_of(s["name"]) for s in secs]
    seen = {}
    repeat = []
    for i, k in enumerate(kinds):
        repeat.append(seen.get(k, 0) > 0)
        seen[k] = seen.get(k, 0) + 1
    choruses = [i for i, k in enumerate(kinds) if k in ("chorus", "hook")]
    verses = [i for i, k in enumerate(kinds) if k == "verse"]
    last = n - 1
    # what the middle sections can add up to: (ms, has a chorus, has a verse) -> (cheapest penalty, dropped bits)
    ends = {kinds[0], kinds[last]}
    ways = {(0, bool(ends & {"chorus", "hook"}), "verse" in ends): (0.0, 0)}
    for j, i in enumerate(range(1, last)):
        k, ms = kinds[i], int(round(1000 * (secs[i]["t1"] - secs[i]["t0"])))
        if repeat[i]:
            drop_pen = {"verse": 1.0, "chorus": 2.5, "hook": 2.5}.get(k, 1.5)
        else:
            drop_pen = {"verse": 9.0, "chorus": 14.0}.get(k, 3.0)
        longer = {}
        for (total, has_c, has_v), (pen, mask) in ways.items():
            for state, way in (((total + ms, has_c or k in ("chorus", "hook"), has_v or k == "verse"), (pen, mask)),
                               ((total, has_c, has_v), (pen + drop_pen, mask | 1 << j))):
                if state not in longer or way < longer[state]:
                    longer[state] = way
        ways = longer
    intro_opts = [None]
    if kinds[0] == "intro" and secs[0]["bars"] > 4:
        intro_opts += [b for b in (8, 4, 2) if b < secs[0]["bars"]]
    last_opts = [None]
    if secs[last]["bars"] > 4:
        last_opts += [b for b in range(secs[last]["bars"] - 2, 3, -2)]
    best = None
    for oi, ib in enumerate(intro_opts):
        for oj, lb in enumerate(last_opts):
            outer = int(round(1000 * sum(render_plan(secs, [i], downbeats, duration, ib if i == 0 else None,
                                                     lb if i == last else None)[1] for i in sorted({0, last}))))
            for (total, has_c, has_v), (pen, mask) in ways.items():
                p = pen + (40.0 if choruses and not has_c else 0.0) + (20.0 if verses and not has_v else 0.0)
                p += 0.0 if ib is None else {8: 0.5, 4: 1.0}.get(ib, 1.5)
                if lb is not None:
                    p += 2.0 + 3.0 * (secs[last]["bars"] - lb) / float(secs[last]["bars"])
                err = (outer + total) / 1000.0 - target
                cost = (err * 1.6 if err > 0 else -err) + p * bar / 2.4
                if best is None or (cost, mask, oi, oj) < best[0]:
                    best = ((cost, mask, oi, oj), ib, lb)
    (cost, mask, _, _), ib, lb = best
    keep_i = [i for i in range(n) if i in (0, last) or not mask >> (i - 1) & 1]
    segs, length = render_plan(secs, keep_i, downbeats, duration, ib, lb)
    ending = "fade" if lb else "natural"
    return finish_plan(secs, segs, length, keep_i, target, ending, beat, bar, cost)


def finish_plan(secs, segs, length, keep, target, ending, beat, bar, cost):
    fade = round(2 * bar, 3) if ending == "fade" else 0.0
    xfade = round(min(beat, 0.6), 3)
    seams = [g["out_t0"] for g in segs[1:]]
    return {"segments": segs, "kept": keep, "dropped": [i for i in range(len(secs)) if i not in keep],
            "length": length, "target": target, "ending": ending, "fade_out": fade, "xfade": xfade,
            "seams": seams, "cost": round(cost, 2), "sections": secs}


def out_sections(plan):
    """Section marks for the cut version: one per kept section, at its first output time."""
    out, seen = [], set()
    for g in plan["segments"]:
        for i in g.get("joined") or [g["index"]]:
            if i in seen:
                continue
            seen.add(i)
            s = plan["sections"][i]
            t = g["out_t0"] + max(0.0, s["t0"] - g["src_t0"])
            out.append({"t": round(t, 2), "name": s["name"]})
    return out


# ----------------------------------------------------------------------------------------- plumbing

def ff(args, what="ffmpeg", timeout=900):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-500:]))
    return r


def uv_bin():
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    return uv if os.path.exists(uv) else None


def rb_bin():
    rb = shutil.which("rubberband") or "/opt/homebrew/bin/rubberband"
    return rb if os.path.exists(rb) else None


def run_proc(job, cmd, what, timeout=1800):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            start_new_session=True)
    if job is not None:
        job.proc = proc
        if job.cancel:
            S.stop_process(proc)
    try:
        out = proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        S.stop_process(proc)
        raise RuntimeError("%s timed out" % what)
    finally:
        if job is not None:
            job.proc = None
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, (out or "")[-600:]))
    return out or ""


def np_tool(job, script, args, timeout=900):
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv): the edit tools need it")
    return run_proc(job, uv_python(uv, "numpy") + [os.path.join(ROOT, "tools", script)] + list(args), script, timeout)


def last_json(out):
    for line in reversed((out or "").strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return {}


def rubberband(job, *runs):
    """Rubber Band R3 (finer engine) on every (src, dst, semitones, ratio, formant, stereo) at the same time: time ratio =
    output/input duration, pitch in semitones. Stereo files use --centre-focus: on the test instrumental it kept the L/R
    correlation (0.864 vs 0.866 original; 0.824 without). It turns a file down by up to 2.5 dB when its peaks would pass
    full scale, so it works on a copy with headroom."""
    rb = rb_bin()
    if not rb:
        raise RuntimeError("Rubber Band is not installed (brew install rubberband)")
    script, shifted = "", []
    for src, dst, semitones, ratio, formant, stereo in runs:
        if abs(ratio - 1.0) <= 1e-6 and abs(semitones) <= 1e-6:
            shutil.copy(src, dst)
            continue
        cmd = [rb, "-q", "-3"] + (["--centre-focus"] if stereo else []) + (["-F"] if formant else [])
        if abs(ratio - 1.0) > 1e-6:
            cmd += ["-t", "%.6f" % ratio]
        if abs(semitones) > 1e-6:
            cmd += ["-p", "%.4f" % semitones]
        low, out = dst + ".low.wav", dst + ".out.wav"
        ff(["-y", "-i", src, "-af", "volume=-12dB", "-c:a", "pcm_f32le", low], "making headroom")
        script += "%s & p%d=$!\n" % (shlex.join(cmd + [low, out]), len(shifted))
        shifted.append((low, out, dst))
    if not shifted:
        return
    script += "s=0\n" + "".join("wait $p%d || s=1\n" % i for i in range(len(shifted))) + "exit $s"
    run_proc(job, ["/bin/sh", "-c", script], "rubberband")
    for low, out, dst in shifted:
        ff(["-y", "-i", out, "-af", "volume=12dB", "-c:a", "pcm_f32le", dst], "restoring the level")
        os.remove(low)
        os.remove(out)


def to_float_wav(src, dst, sr=SR, ch=2):
    ff(["-y", "-i", src, "-ar", str(sr), "-ac", str(ch), "-c:a", "pcm_f32le", dst], "decode")
    return dst


def to_raw(src, dst, sr=SR, ch=2):
    ff(["-y", "-i", src, "-ar", str(sr), "-ac", str(ch), "-f", "f32le", dst], "decode")
    return dst


def from_raw(src, dst, sr=SR, ch=2):
    ff(["-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch), "-i", src, "-c:a", "pcm_f32le", dst], "encode")
    return dst


def workdir(name):
    os.makedirs(os.path.join(CACHE, "work"), exist_ok=True)
    return tempfile.mkdtemp(prefix=name + "-", dir=os.path.join(CACHE, "work"))


def song_meta(sid):
    meta = S.read_json(os.path.join(S.song_dir(sid), "meta.json"))
    if not meta:
        raise ValueError("song not found: %s" % sid)
    return meta


def need_song(sid, what="song"):
    if not sid:
        raise ValueError("%s is required" % what)
    d = S.song_dir(str(sid))
    if not os.path.exists(os.path.join(d, "song.wav")):
        raise ValueError("%s has no audio: %s" % (what, sid))
    return str(sid), d


def mark(job, name=None):
    if job.cancel:
        raise S.Cancelled()
    if name and job.tracker:
        job.tracker.line("__edit__ " + name)


def tracker(job, plan):
    class Strict(S.Tracker):
        def line(self, text):
            if self.i < len(self.plan) and self.plan[self.i][2] and self.plan[self.i][2] in text:
                S.Tracker.line(self, text)
    return Strict(job, plan)


def have_stems(sid):
    sd = os.path.join(S.song_dir(sid), "stems")
    return os.path.exists(os.path.join(sd, "vocals.wav")) and os.path.exists(os.path.join(sd, "instrumental.wav"))


def sep_seconds(sid):
    return 0 if have_stems(sid) else 10 + 0.65 * S.audiolab.duration(os.path.join(S.song_dir(sid), "song.wav"))


def stems_of(job, sid):
    d = S.song_dir(sid)
    return S.separate_vocals(job, sid, os.path.join(d, "edit.log"))


def song_sections(sid, meta=None):
    meta = meta or song_meta(sid)
    secs = [{"t": float(s["t"]), "name": s.get("name") or "section"} for s in (meta.get("sections") or [])
            if isinstance(s, dict) and "t" in s]
    if not secs:
        a = S.read_json(os.path.join(S.song_dir(sid), "analysis.json"), {}) or {}
        secs = [{"t": float(s.get("t0", 0)), "name": s.get("section") or "section"} for s in a.get("sections") or []]
    return secs


def bpm_hint(sid, meta=None):
    meta = meta or song_meta(sid)
    a = S.read_json(os.path.join(S.song_dir(sid), "analysis.json"), {}) or {}
    for v in (a.get("score_tempo"), (a.get("groove") or {}).get("bpm"), meta.get("bpm")):
        try:
            if v and 40 <= float(v) <= 240:
                return float(v)
        except (TypeError, ValueError):
            pass
    try:
        with open(os.path.join(S.song_dir(sid), "score.abc"), encoding="utf-8") as f:
            m = re.search(r"^Q:\s*1/4\s*=\s*(\d+)", f.read(), re.M)
        if m:
            return float(m.group(1))
    except OSError:
        pass
    return None


def declared_key(sid, meta=None):
    """(key, source): score K: > analysis > meta.key."""
    meta = meta or song_meta(sid)
    d = S.song_dir(sid)
    try:
        with open(os.path.join(d, "score.abc"), encoding="utf-8") as f:
            m = re.search(r"^K:\s*([^\n%]+)", f.read(), re.M)
        if m and parse_key(m.group(1).strip()):
            return parse_key(m.group(1).strip()), "score"
    except OSError:
        pass
    a = S.read_json(os.path.join(d, "analysis.json"), {}) or {}
    if isinstance(a.get("key"), str) and parse_key(a["key"]):
        return parse_key(a["key"]), "analysis"
    if isinstance(meta.get("key"), str) and parse_key(meta["key"]):
        return parse_key(meta["key"]), "song"
    return None, None


def analyze_wav(job, wav, hint=None, sections=(), low=None, tmp=None):
    """tools/edit_dsp.py analyze on any audio file. Returns its JSON (bpm, beats, downbeats, chroma, key, onset100)."""
    own = tmp is None
    tmp = tmp or workdir("an")
    try:
        mono = to_raw(wav, os.path.join(tmp, "an.f32"), 22050, 1)
        args = ["analyze", mono, os.path.join(tmp, "an.json"), "--sr", "22050"]
        if hint:
            args += ["--bpm-hint", "%.2f" % hint]
        if sections:
            args += ["--sections", ",".join("%.3f" % t for t in sections)]
        if low:
            args += ["--low", low]
        np_tool(job, "edit_dsp.py", args)
        return S.read_json(os.path.join(tmp, "an.json"), {}) or {}
    finally:
        if own:
            shutil.rmtree(tmp, ignore_errors=True)


def song_grid(job, sid):
    """Beat grid + key of a library song, cached in outputs/lab-edit/cache/<id>.json (keyed on song.wav's mtime, the
    section marks and the tempo hint)."""
    with GRID_LOCK:
        g = _song_grid(job, sid)
    dk, src = declared_key(sid)
    return dict(g, declared_key=key_name(dk), declared_key_source=src)


def _song_grid(job, sid):
    d = S.song_dir(sid)
    wav = os.path.join(d, "song.wav")
    cpath = os.path.join(CACHE, "cache", sid + ".json")
    mt = os.path.getmtime(wav)
    meta = song_meta(sid)
    secs, hint = song_sections(sid, meta), bpm_hint(sid, meta)
    c = S.read_json(cpath, None)
    if c and c.get("mtime") == mt and c.get("v") == 3 and c.get("sections_in") == secs and c.get("hint") == hint:
        return c
    tmp = workdir("grid")
    try:
        low = None
        sd = os.path.join(d, "stems")
        if os.path.exists(os.path.join(sd, "drums.wav")):
            ins = ["-i", os.path.join(sd, "drums.wav")]
            if os.path.exists(os.path.join(sd, "bass.wav")):
                ins += ["-i", os.path.join(sd, "bass.wav")]
            fc = ("amix=inputs=%d:normalize=0," % (len(ins) // 2)) + "pan=mono|c0=0.5*c0+0.5*c1"
            low = os.path.join(tmp, "low.f32")
            ff(["-y"] + ins + ["-filter_complex", fc, "-ar", "22050", "-f", "f32le", low], "drum mix")
        g = analyze_wav(job, wav, hint, [s["t"] for s in secs], low, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    g.pop("onset100", None)
    g.update({"v": 3, "mtime": mt, "song": sid, "duration": round(S.audiolab.duration(wav), 3), "hint": hint,
              "sections_in": secs})
    os.makedirs(os.path.dirname(cpath), exist_ok=True)
    S.write_json(cpath, g)
    return g


def song_key(grid):
    """The key to work in: the declared key when the audio's chroma fits it nearly as well as the best key."""
    dk = parse_key(grid.get("declared_key") or "")
    cands = grid.get("key_candidates") or []
    best = cands[0]["r"] if cands else 0
    if dk:
        r = corr_key(grid.get("chroma"), dk)
        if r is not None and r >= best - 0.12:
            return dk, grid.get("declared_key_source") or "declared", round(r, 3)
    k = parse_key(grid.get("key") or "")
    return k, "measured", best


KK_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
KK_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def pearson(a, b):
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def corr_key(chroma, key):
    if not chroma or not key:
        return None
    prof = KK_MINOR if mode_base(key[1]) == "minor" else KK_MAJOR
    tonic = key[0] if key[1] in ("major", "minor") else scale_of(key)[0]
    rot = [chroma[(tonic + i) % 12] for i in range(12)]
    return pearson(rot, prof)


def chroma_shift(before, after):
    """Semitone rotation that best maps one chroma profile onto another (-6..+5) and its correlation."""
    best = None
    for s in range(-6, 6):
        r = pearson([before[(i - s) % 12] for i in range(12)], after)
        if best is None or r > best[1]:
            best = (s, r)
    return best[0], round(best[1], 3)


def info(sid, job=None):
    meta = song_meta(sid)
    g = song_grid(job, sid)
    secs = snap_sections(g.get("sections_in") or [], g.get("downbeats") or [], g["duration"])
    key, src, r = song_key(g)
    return {"song": sid, "title": meta.get("title"), "duration": g["duration"], "bpm": g["bpm"],
            "bpm_declared": meta.get("bpm"), "bpm_hint": bpm_hint(sid, meta), "tempo_candidates": g.get("tempo_candidates"),
            "key": key_name(key), "key_source": src, "key_fit": r, "key_measured": g.get("key"),
            "key_candidates": g.get("key_candidates"), "declared_key": g.get("declared_key"),
            "beats": g.get("beats"), "downbeats": g.get("downbeats"), "beats_per_bar": g.get("beats_per_bar", 4),
            "grid_steadiness": g.get("ibi_cv"), "tracker_agree": g.get("tracker_agree"), "sections": secs,
            "has_stems": have_stems(sid)}


def parent_lufs(sid):
    m = S.audiolab.loudness(os.path.join(S.song_dir(sid), "song.wav"))
    return m["i"] if m["i"] is not None else -14.0


def master_and_derive(job, parent, mix, title, note, extra, target_lufs=None, keep=()):
    tmp = workdir("master")
    try:
        out = os.path.join(tmp, "master.wav")
        res = S.audiolab.master(mix, out, "transparent", target=target_lufs if target_lufs is not None
                                else parent_lufs(parent), log=S.log)
        ex = {"has_stems": False, "stems": [], "has_analysis": False,
              "edits": [{"t": time.time(), "what": note}],
              "meters": {k: res["meters"].get(k) for k in ("lufs", "true_peak", "lra", "plr")}}
        ex.update(extra or {})
        if job.params.get("project"):
            ex["project"] = str(job.params["project"])[:80]
        new = S.derive_song(job, parent, out, title, kind=job.kind, note=note, extra=ex, keep=keep)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return new, res


def tools_used(*metas, extra=()):
    used = set(extra)
    for m in metas:
        used.update(m.get("tools_used") or [])
    return sorted(used)


def onset_crest(an):
    """Transient sharpness proxy: 99th percentile of the onset envelope over its mean (time stretching smears
    attacks, which lowers this)."""
    v = sorted(an.get("onset100") or [])
    if len(v) < 100:
        return None
    mean = sum(v) / len(v)
    return round(v[int(0.99 * (len(v) - 1))] / mean, 2) if mean > 0 else None


def pitch_track(job, wav, tmp, name):
    mono = os.path.join(tmp, name + ".wav")
    ff(["-y", "-i", wav, "-ac", "1", "-ar", "32000", "-c:a", "pcm_s16le", mono], "pitch prep")
    out = os.path.join(tmp, name + ".json")
    np_tool(job, "f0_track.py", ["track", mono, out])
    return (S.read_json(out, {}) or {}).get("hz") or []


def backing_tuning(job, inst, tmp):
    mono = os.path.join(tmp, "backing.wav")
    ff(["-y", "-i", inst, "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", mono], "tuning prep")
    out = os.path.join(tmp, "tuning.json")
    np_tool(job, "f0_track.py", ["tuning", mono, out])
    r = S.read_json(out, {}) or {}
    return float(r.get("cents") or 0.0) if (r.get("strength") or 0) >= 0.35 else 0.0


def pitch_stats(hz):
    """Voiced share and frame-to-frame pitch jitter (median |delta| in cents over voiced pairs)."""
    v = [f for f in hz if f > 0]
    if not hz:
        return {"voiced_pct": 0.0, "jitter_cents": None}
    d = [abs(1200 * math.log(b / a, 2)) for a, b in zip(hz, hz[1:]) if a > 0 and b > 0]
    d = [x for x in d if x < 150]
    return {"voiced_pct": round(100.0 * len(v) / len(hz), 1),
            "jitter_cents": round(statistics.median(d), 2) if d else None}


def rms_db_of(path, start=None, dur=None):
    args = ["-i", path]
    if start is not None:
        args = ["-ss", "%.3f" % start] + (["-t", "%.3f" % dur] if dur else []) + args
    r = S.audiolab._run(args + ["-af", "astats=measure_perchannel=none", "-f", "null", "-"])
    m = re.findall(r"RMS level dB:\s*(-?[\d.]+|-inf)", r.stderr)
    try:
        return float(m[-1]) if m else None
    except ValueError:
        return None


def sung_rms(job, voc, inst, tmp):
    """RMS (dB) of the vocal and the instrumental over the vocal's sung stretches (vocal above its own -30 dB peak
    gate), so silent bars do not drag the balance down. Returns (vocal_db, inst_db, balance_db)."""
    peak = S.audiolab.stats(voc).get("peak")
    thr = int(round(max(-45.0, min(-28.0, (peak if peak is not None else -6.0) - 30.0))))
    dur = S.audiolab.duration(voc)
    quiet = S.audiolab.silences(voc, noise_db=thr, min_len=0.4)
    spans, t = [], 0.0
    for a, b in sorted((float(q[0]), float(q[1])) for q in quiet):
        if a > t + 0.3:
            spans.append((t, a))
        t = max(t, b)
    if dur > t + 0.3:
        spans.append((t, dur))
    spans = [s for s in spans if s[1] - s[0] >= 0.5][:200]
    if not spans:
        return None, None, None
    sel = "+".join("between(t,%.3f,%.3f)" % s for s in spans)
    vals = []
    for f in (voc, inst):
        r = S.audiolab._run(["-i", f, "-af", "aselect='%s',asetpts=N/SR/TB,astats=measure_perchannel=none" % sel,
                             "-f", "null", "-"])
        m = re.findall(r"RMS level dB:\s*(-?[\d.]+)", r.stderr)
        vals.append(float(m[-1]) if m else None)
    if None in vals:
        return vals[0], vals[1], None
    return round(vals[0], 2), round(vals[1], 2), round(vals[0] - vals[1], 2)


# ----------------------------------------------------------------------------------------- GET endpoints

def get_info(params):
    sid, _ = need_song(params.get("song"))
    return info(sid)


def parse_keep(v):
    if v in (None, ""):
        return None
    if isinstance(v, str):
        v = v.strip()
        if v.startswith("["):
            v = json.loads(v)
        else:
            v = [x for x in re.split(r"[,\s]+", v) if x]
    try:
        return [int(x) for x in v]
    except (TypeError, ValueError):
        raise ValueError("keep must be a list of section indices")


def cut_plan_for(sid, target=None, keep=None, job=None):
    inf = info(sid, job)
    if not inf["downbeats"]:
        raise ValueError("no beat grid found in this song")
    plan = plan_cut(inf["sections"], inf["downbeats"], inf["duration"], inf["bpm"], target, keep)
    plan.update({"song": sid, "duration": inf["duration"], "bpm": inf["bpm"]})
    plan["out_sections"] = out_sections(plan)
    return plan


def get_cut_plan(params):
    sid, _ = need_song(params.get("song"))
    target = params.get("target_seconds") or params.get("target")
    keep = parse_keep(params.get("keep"))
    try:
        target = float(target) if target not in (None, "") else None
    except ValueError:
        raise ValueError("target_seconds must be a number")
    if target is not None and not target >= 15:
        raise ValueError("target_seconds must be at least 15")
    plan = cut_plan_for(sid, target, keep)
    plan.pop("cost", None)
    return plan


def mashup_plan_for(a, b, shift=None, fit="extend", job=None):
    ia, ib = info(a, job), info(b, job)
    ka, kb = parse_key(ia["key"] or ""), parse_key(ib["key"] or "")
    opts = key_shift_options(ka, kb)
    if shift in (None, "", "auto"):
        semis = opts[0]["semitones"] if opts else 0
    else:
        try:
            semis = int(round(float(shift)))
        except (TypeError, ValueError):
            raise ValueError("shift must be a number of semitones or 'auto'")
        if not -7 <= semis <= 7:
            raise ValueError("shift must be within -7..+7 semitones")
    felt, ratio = tempo_ratio(ia["bpm"], ib["bpm"])
    if not 0.7 <= ratio <= 1.45:
        raise ValueError("tempos too far apart (%.1f vs %.1f BPM): a %.0f%% stretch would smear the vocal"
                         % (ia["bpm"], ib["bpm"], abs(ratio - 1) * 100))
    # A's first vocal section on A's bar grid -> B's first vocal section on B's bar grid
    def first_vocal(inf):
        for s in inf["sections"]:
            if kind_of(s["name"]) in VOCAL_SECTIONS:
                return s
        return inf["sections"][1] if len(inf["sections"]) > 1 else inf["sections"][0]
    sa, sb = first_vocal(ia), first_vocal(ib)
    a_at = ia["downbeats"][sa["bar0"]] if ia["downbeats"] else sa["t0"]
    b_at = ib["downbeats"][sb["bar0"]] if ib["downbeats"] else sb["t0"]
    offset = b_at - a_at * ratio            # where A's time 0 lands in B's time (after the stretch)
    vocal_len = ia["duration"] * ratio
    a_end = offset + vocal_len
    bar_b = 240.0 / ib["bpm"]
    plan = {"a": a, "b": b, "a_title": ia["title"], "b_title": ib["title"],
            "a_key": ia["key"], "b_key": ib["key"], "a_bpm": ia["bpm"], "b_bpm": ib["bpm"], "a_bpm_felt": felt,
            "time_ratio": round(ratio, 5), "stretch_pct": round((ratio - 1) * 100, 1),
            "shift": semis, "shift_options": opts, "vocal_key_after": key_name(shift_key(ka, semis)),
            "anchor": {"a_section": sa["name"], "a_time": round(a_at, 3), "b_section": sb["name"],
                       "b_time": round(b_at, 3)},
            "offset": round(offset, 3), "fit": fit, "b_duration": ib["duration"],
            "vocal_span": [round(max(0.0, offset), 2), round(a_end, 2)]}
    # B too short for the stretched vocal: extend B by whole bars copied from its last vocal section, before its final
    # section (fit=extend), or end where B ends with a fade on a bar line (fit=trim)
    need = a_end - ib["duration"] + bar_b          # one bar of instrumental after the last word
    segs = [[0.0, ib["duration"]]]
    insert = None
    if fit == "extend" and need > 0.5 and len(ib["sections"]) > 1:
        bars = int(math.ceil(need / bar_b))
        bars = int(math.ceil(bars / 2.0) * 2)
        donor = [s for s in ib["sections"][:-1] if kind_of(s["name"]) in VOCAL_SECTIONS] or ib["sections"][1:-1] \
            or ib["sections"][:1]
        donor = max(donor, key=lambda s: s["bars"])
        last = ib["sections"][-1]
        cut_at = last["t0"]
        db = ib["downbeats"]
        chunks = []
        left = bars
        while left > 0:
            take = min(left, max(1, donor["bars"]))
            t0 = db[donor["bar0"]]
            t1 = db[donor["bar0"] + take] if donor["bar0"] + take < len(db) else donor["t1"]
            chunks.append([round(t0, 3), round(t1, 3)])
            left -= take
        segs = [[0.0, cut_at]] + chunks + [[cut_at, ib["duration"]]]
        insert = {"bars": bars, "from_section": donor["name"], "at": round(cut_at, 3),
                  "seconds": round(sum(c[1] - c[0] for c in chunks), 3)}
    plan["b_segments"] = segs
    plan["b_extend"] = insert
    out_len = sum(s[1] - s[0] for s in segs)
    plan["length"] = round(out_len if fit == "extend" else ib["duration"], 2)
    plan["vocal_cut"] = round(ib["duration"] - bar_b, 3) if (fit == "trim" and a_end > ib["duration"]) else None
    return plan


def get_mashup_plan(params):
    a, _ = need_song(params.get("a"), "a")
    b, _ = need_song(params.get("b"), "b")
    if a == b:
        raise ValueError("pick two different songs")
    fit = params.get("fit") or "extend"
    if fit not in ("extend", "trim"):
        raise ValueError("fit must be extend or trim")
    return mashup_plan_for(a, b, params.get("shift"), fit)


# ----------------------------------------------------------------------------------------- retune-song

def label_semis(s):
    return ("+%d" % s if s > 0 else "%d" % s) + " st"


def job_retune(job):
    """retune-song: shift key by semitones and/or change the tempo. Vocal stem with formant preservation, the
    instrumental without; summed, mastered to the parent's loudness, then re-measured."""
    p = job.params
    sid, d = need_song(p.get("song"))
    try:
        semis = int(round(float(p.get("semitones") or 0)))
    except (TypeError, ValueError):
        raise ValueError("semitones must be a whole number")
    if not -6 <= semis <= 6:
        raise ValueError("semitones must be within -6..+6")
    formant = p.get("formant", True) not in (False, "false", "0", 0)
    mode = p.get("mode") or "stems"
    if mode not in ("stems", "mix"):
        raise ValueError("mode must be stems or mix")
    meta = song_meta(sid)
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    plan = [["Reading the beat", 6, "__edit__ grid"]]
    if mode == "stems" and not have_stems(sid):
        plan.append(["Isolating vocals", sep_seconds(sid), "__run_end__ Isolating vocals"])
    plan += [["Shifting and stretching", 4 + dur * 0.12, "__edit__ shift"],
             ["Mastering", 8 + dur * 0.06, "__edit__ master"], ["Measuring", 10 + dur * 0.05, "__edit__ verify"]]
    job.tracker = tracker(job, plan)
    g = song_grid(job, sid)
    src_bpm = g["bpm"]
    target = p.get("bpm")
    try:
        target = float(target) if target not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        raise ValueError("bpm must be a number")
    if target is not None and not (0.5 * src_bpm <= target <= 1.6 * src_bpm and 40 <= target <= 240):
        raise ValueError("bpm %.1f is too far from the song's %.1f BPM" % (target, src_bpm))
    ratio = src_bpm / target if target else 1.0
    if semis == 0 and abs(ratio - 1) < 0.002:
        raise ValueError("nothing to change: give semitones or a new bpm")
    mark(job, "grid")
    tmp = workdir("retune-" + sid)
    try:
        t_start = time.time()
        if mode == "stems":
            voc, inst = stems_of(job, sid)
            job.detail = "shifting the vocals and the instrumental"
            runs = [(to_float_wav(src, os.path.join(tmp, name + "-in.wav")), os.path.join(tmp, name + "-out.wav"),
                     semis, ratio, fm, True) for name, src, fm in (("vocals", voc, formant), ("instrumental", inst, False))]
            rubberband(job, *runs)
            mark(job)
            mix = os.path.join(tmp, "mix.wav")
            ff(["-y", "-i", runs[0][1], "-i", runs[1][1], "-filter_complex",
                "[0:a]volume=%.1fdB[v];[1:a]volume=%.1fdB[i];[v][i]amix=inputs=2:normalize=0:duration=longest[out]"
                % (HEADROOM, HEADROOM), "-map", "[out]", "-c:a", "pcm_f32le", mix], "mixing")
        else:
            fin = to_float_wav(os.path.join(d, "song.wav"), os.path.join(tmp, "mix-in.wav"))
            mix = os.path.join(tmp, "mix.wav")
            rubberband(job, (fin, mix, semis, ratio, formant, True))
        shift_s = round(time.time() - t_start, 1)
        mark(job, "shift")
        what = []
        if semis:
            what.append(label_semis(semis))
        if target:
            what.append("%s BPM" % (("%.1f" % target).rstrip("0").rstrip(".")))
        title = "%s · %s" % (meta.get("title") or "song", " · ".join(what))
        key0, ksrc, _ = song_key(g)
        new_key = shift_key(key0, semis)
        note = ("Key and tempo: %s%s. Rubber Band R3%s on the %s." % (
            label_semis(semis) if semis else "same key", (", %.1f -> %.1f BPM" % (src_bpm, target)) if target else "",
            " with formant preservation on the vocal" if formant else "",
            "vocal and instrumental stems separately" if mode == "stems" else "full mix"))
        secs = [{"t": round(s["t"] * ratio, 2), "name": s["name"]} for s in (meta.get("sections") or [])
                if isinstance(s, dict) and "t" in s]
        extra = {"tools_used": tools_used(meta, extra=["rubberband"] + (["mel_band_roformer"] if mode == "stems" else [])),
                 "sections": secs, "bpm": round(target or src_bpm * 1.0, 1) if target else meta.get("bpm"),
                 "key": key_name(new_key) if new_key else meta.get("key"), "frames": None,
                 "edit": {"tool": "retune-song", "semitones": semis, "bpm_from": src_bpm, "bpm_to": target,
                          "time_ratio": round(ratio, 5), "formant": formant, "mode": mode}}
        if target:
            extra["bpm"] = round(target, 1)
        new, res = master_and_derive(job, sid, mix, title, note, extra)
        mark(job, "master")
        # ---- verify: re-detect tempo and key on the new version, artefact proxies before/after
        job.detail = "measuring the new version"
        nd = S.song_dir(new)
        new_wav = os.path.join(nd, "song.wav")
        before = analyze_wav(job, os.path.join(d, "song.wav"), None)
        after = analyze_wav(job, new_wav, None)
        want = target or src_bpm
        got = after.get("bpm")
        folded = min((got * f for f in (0.5, 2.0 / 3, 1.0, 1.5, 2.0)), key=lambda b: abs(b - want)) if got else None
        rot, rr = chroma_shift(before.get("chroma") or [0] * 12, after.get("chroma") or [0] * 12)
        b_bands, a_bands = S.audiolab.bands(os.path.join(d, "song.wav")), S.audiolab.bands(new_wav)
        voc_stats = {}
        if mode == "stems":
            vb = pitch_track(job, os.path.join(tmp, "vocals-in.wav"), tmp, "pb")
            va = pitch_track(job, runs[0][1], tmp, "pa")
            voc_stats = {"before": pitch_stats(vb), "after": pitch_stats(va)}
        verify = {
            "tempo": {"target": round(want, 2), "measured": got, "measured_folded": round(folded, 2) if folded else None,
                      "error_pct": round(100 * (folded - want) / want, 2) if folded else None,
                      "candidates": after.get("tempo_candidates"), "grid_steadiness": after.get("ibi_cv")},
            "key": {"from": key_name(key0), "to": key_name(new_key), "key_source": ksrc,
                    "measured_before": before.get("key"), "measured_after": after.get("key"),
                    "chroma_shift": rot, "chroma_shift_r": rr, "shift_ok": wrap_shift(semis) == rot or abs(semis) == 6
                    and abs(rot) == 6},
            "duration": {"before": round(dur, 2), "after": round(S.audiolab.duration(new_wav), 2),
                         "expected": round(dur * ratio, 2)},
            "artefacts": {
                "onset_crest_before": onset_crest(before), "onset_crest_after": onset_crest(after),
                "bands_db_before": b_bands, "bands_db_after": a_bands,
                "band_change_db": [round(y - x, 1) if x is not None and y is not None else None
                                   for x, y in zip(b_bands, a_bands)],
                "correlation_before": S.audiolab.correlation(os.path.join(d, "song.wav")),
                "correlation_after": S.audiolab.correlation(new_wav), "vocal_pitch": voc_stats},
            "lufs": res["meters"].get("lufs"), "true_peak": res["meters"].get("true_peak"),
            "seconds": {"shift": shift_s}}
        mark(job, "verify")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cleanup_work()
    S.update_meta(new, lambda m: m.update(edit=dict(m.get("edit") or {}, verify=verify)))
    job.result = {"song": new, "semitones": semis, "bpm_from": src_bpm, "bpm_to": target, "time_ratio": round(ratio, 5),
                  "key_from": key_name(key0), "key_to": key_name(new_key), "verify": verify}


def cleanup_work():
    w = os.path.join(CACHE, "work")
    if not os.path.isdir(w):
        return
    for n in os.listdir(w):
        pth = os.path.join(w, n)
        try:
            if time.time() - os.path.getmtime(pth) > 6 * 3600:      # left by a killed process, not in use
                shutil.rmtree(pth, ignore_errors=True)
        except OSError:
            pass


# ----------------------------------------------------------------------------------------- cut

def job_cut(job):
    """cut: radio edit / length cut on bar lines with equal-power crossfades; the plan is GET cut-plan's."""
    p = job.params
    sid, d = need_song(p.get("song"))
    target = p.get("target_seconds") or p.get("target")
    try:
        target = float(target) if target not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("target_seconds must be a number")
    keep = parse_keep(p.get("keep"))
    if target is None and keep is None:
        raise ValueError("give target_seconds or keep")
    if target is not None and not target >= 15:
        raise ValueError("target_seconds must be at least 15")
    meta = song_meta(sid)
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    job.tracker = tracker(job, [["Reading the beat", 6, "__edit__ grid"], ["Cutting", 4 + dur * 0.03, "__edit__ cut"],
                                ["Mastering", 8 + dur * 0.05, "__edit__ master"],
                                ["Checking the seams", 6 + dur * 0.03, "__edit__ verify"]])
    plan = cut_plan_for(sid, target, keep, job)
    if len(plan["segments"]) == 1 and plan["ending"] == "natural" and abs(plan["length"] - dur) < 0.5:
        raise ValueError("the plan keeps the whole song: nothing to cut")
    mark(job, "grid")
    tmp = workdir("cut-" + sid)
    try:
        raw = to_raw(os.path.join(d, "song.wav"), os.path.join(tmp, "in.f32"))
        pj = os.path.join(tmp, "plan.json")
        S.write_json(pj, {"segments": [[g["src_t0"], g["src_t1"]] for g in plan["segments"]],
                          "xfade": plan["xfade"], "fade_out": plan["fade_out"]})
        out = last_json(np_tool(job, "edit_dsp.py", ["splice", raw, os.path.join(tmp, "out.f32"), "--sr", str(SR),
                                                      "--ch", "2", "--plan", pj]))
        wav = from_raw(os.path.join(tmp, "out.f32"), os.path.join(tmp, "cut.wav"))
        mark(job, "cut")
        kept = [plan["sections"][i]["name"] for i in plan["kept"]]
        note = ("Cut to %.0f s (from %.0f s) on bar lines: kept %s; %d seam(s) with %.2f s equal-power crossfades; %s "
                "ending." % (plan["length"], dur, ", ".join(kept), len(plan["seams"]), plan["xfade"], plan["ending"]))
        what = "radio edit" if target and target >= 90 else ("%d s edit" % int(round(plan["length"])))
        extra = {"tools_used": tools_used(meta), "sections": plan["out_sections"], "frames": None,
                 "edit": {"tool": "cut", "target_seconds": target, "keep": keep, "kept": plan["kept"],
                          "dropped": plan["dropped"], "segments": plan["segments"], "ending": plan["ending"],
                          "xfade": plan["xfade"], "fade_out": plan["fade_out"]}}
        new, res = master_and_derive(job, sid, wav, "%s · %s" % (meta.get("title") or "song", what), note, extra)
        mark(job, "master")
        # ---- verify. (1) each cut is on the source's beat grid (by construction; reported). (2) groove continuity
        # measured on the audio: the kick-band beat phase of every kept span in the new file, compared with the same
        # span in the source; a slipped cut shows as a non-zero difference (a deliberate 0.17-beat slip read 99 ms).
        # (3) loudness step across each seam vs. the song's typical step between neighbouring 0.4 s windows.
        job.detail = "checking the seams"
        nwav = os.path.join(S.song_dir(new), "song.wav")
        bpm = plan["bpm"]
        src_grid = song_grid(job, sid)
        nraw22 = to_raw(nwav, os.path.join(tmp, "new22.f32"), 22050, 1)
        sraw22 = to_raw(os.path.join(d, "song.wav"), os.path.join(tmp, "src22.f32"), 22050, 1)
        spans = [(g["src_t0"], g["src_t1"]) for g in plan["segments"]]
        ph_new = last_json(np_tool(job, "edit_dsp.py", ["seamcheck", nraw22, os.path.join(tmp, "sn.json"), "--sr", "22050",
                                                         "--bpm", "%.3f" % bpm] + (["--times", ",".join(
                                                             "%.3f" % t for t in plan["seams"])] if plan["seams"] else [])))
        ph_src = last_json(np_tool(job, "edit_dsp.py", ["seamcheck", sraw22, os.path.join(tmp, "ss.json"), "--sr", "22050",
                                                         "--bpm", "%.3f" % bpm, "--spans",
                                                         ",".join("%.3f:%.3f" % sp for sp in spans)]))
        beat_ms = 60000.0 / bpm
        slips = []
        for rn, rs in zip(ph_new.get("spans") or [], ph_src.get("spans") or []):
            if rn["offset_ms"] is None or rs["offset_ms"] is None:
                slips.append(None)
            else:
                v = rn["offset_ms"] - rs["offset_ms"]
                slips.append(round(((v + beat_ms / 2) % beat_ms) - beat_ms / 2, 1))
        lv = {}
        if plan["seams"]:
            nraw = to_raw(nwav, os.path.join(tmp, "new.f32"))
            lv = last_json(np_tool(job, "edit_dsp.py", ["levels", nraw, os.path.join(tmp, "lv.json"), "--sr", str(SR),
                                                         "--ch", "2", "--times", ",".join("%.3f" % s for s in plan["seams"])]))
        seam_rows = []
        for k, t in enumerate(plan["seams"]):
            g = plan["segments"][k + 1]
            prev = plan["segments"][k]
            sb = src_grid.get("beats") or []
            off_in = min((x - g["src_t0"] for x in sb), key=abs) if sb else None
            off_out = min((x - prev["src_t1"] for x in sb), key=abs) if sb else None
            row = {"t": t, "from": plan["sections"][(prev.get("joined") or [prev["index"]])[-1]]["name"], "to": g["name"],
                   "src_out_beat_offset_ms": round(1000 * off_out, 1) if off_out is not None else None,
                   "src_in_beat_offset_ms": round(1000 * off_in, 1) if off_in is not None else None,
                   "phase_slip_ms": slips[k + 1] if k + 1 < len(slips) else None}
            if lv.get("seams"):
                row.update({k2: lv["seams"][k][k2] for k2 in ("before_db", "after_db", "step_db")})
            seam_rows.append(row)
        an = analyze_wav(job, nwav, bpm, [s["t"] for s in plan["out_sections"]])
        verify = {"length": round(S.audiolab.duration(nwav), 2), "target": target, "seams": seam_rows,
                  "span_phase_slip_ms": slips, "typical_step_db": lv.get("typical_step_db"),
                  "p90_step_db": lv.get("p90_step_db"), "bpm_after": an.get("bpm"),
                  "grid_steadiness_after": an.get("ibi_cv"), "lufs": res["meters"].get("lufs"),
                  "true_peak": res["meters"].get("true_peak")}
        mark(job, "verify")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cleanup_work()
    S.update_meta(new, lambda m: m.update(edit=dict(m.get("edit") or {}, verify=verify)))
    plan.pop("sections", None)
    plan.pop("cost", None)
    job.result = {"song": new, "plan": plan, "verify": verify}


# ----------------------------------------------------------------------------------------- mashup

def job_mashup(job):
    """mashup: A's vocal, key-shifted (formant-safe) and stretched to B's tempo, on B's instrumental with downbeats
    aligned (bar grids, checked by a beat analysis of the rendered audio); balanced like B's own vocal; mastered."""
    p = job.params
    a, ad = need_song(p.get("a"), "a")
    b, bd = need_song(p.get("b"), "b")
    if a == b:
        raise ValueError("pick two different songs")
    fit = p.get("fit") or "extend"
    if fit not in ("extend", "trim"):
        raise ValueError("fit must be extend or trim")
    try:
        user_db = float(p.get("vocal_db") or 0.0)
    except (TypeError, ValueError):
        user_db = float("nan")
    if not math.isfinite(user_db):
        raise ValueError("vocal_db must be a number")
    ma, mb = song_meta(a), song_meta(b)
    da = S.audiolab.duration(os.path.join(ad, "song.wav"))
    db_ = S.audiolab.duration(os.path.join(bd, "song.wav"))
    plan_t = [["Reading both beats", 10, "__edit__ grid"]]
    sep = sep_seconds(a) + sep_seconds(b)
    if sep:
        plan_t.append(["Isolating vocals", sep, "__edit__ stems"])
    plan_t += [["Shifting and stretching the vocal", 4 + da * 0.1, "__edit__ shift"],
               ["Aligning", 4, "__edit__ align"], ["Mixing and mastering", 10 + db_ * 0.1, "__edit__ master"],
               ["Measuring", 10, "__edit__ verify"]]
    job.tracker = tracker(job, plan_t)
    plan = mashup_plan_for(a, b, p.get("shift"), fit, job)
    mark(job, "grid")
    voc_a, inst_a = stems_of(job, a)
    voc_b, inst_b = stems_of(job, b)
    mark(job, "stems")
    tmp = workdir("mashup")
    try:
        # 1. vocal: key + tempo, formant-preserving
        job.detail = "shifting the vocal %+d st, stretching x%.3f" % (plan["shift"], plan["time_ratio"])
        vin = to_float_wav(voc_a, os.path.join(tmp, "va-in.wav"))
        vout = os.path.join(tmp, "va-out.wav")
        rubberband(job, (vin, vout, plan["shift"], plan["time_ratio"], True, True))
        mark(job, "shift")
        # 2. B instrumental, extended by whole bars when the vocal runs longer
        iraw = to_raw(inst_b, os.path.join(tmp, "ib.f32"))
        pj = os.path.join(tmp, "bplan.json")
        bpm_b = plan["b_bpm"]
        S.write_json(pj, {"segments": plan["b_segments"], "xfade": round(min(0.6, 60.0 / bpm_b), 3),
                          "fade_out": round(480.0 / bpm_b, 3) if fit == "trim" else 0.0})
        bs = last_json(np_tool(job, "edit_dsp.py", ["splice", iraw, os.path.join(tmp, "ib2.f32"), "--sr", str(SR),
                                                     "--ch", "2", "--plan", pj]))
        inst_wav = from_raw(os.path.join(tmp, "ib2.f32"), os.path.join(tmp, "inst.wav"))
        # 3. align: the bar grids give the offset (A's first vocal downbeat on B's first vocal downbeat). Check on the
        # rendered audio: A's instrumental, stretched and placed at that offset, gets the same beat-grid analysis as
        # B's (extended) instrumental; the median signed beat difference is corrected when under 1/4 beat (catches
        # stretch latency or a grid error). A's vocal keeps the timing it had against A's own beat.
        # Tried and dropped: full-band onset cross-correlation (pulled 140 ms off on afro-house hats) and a kick-band
        # beat comb (an off-beat bassline dominates < 150 Hz in these songs: B's bass sits half a beat from its drums).
        ga, gb = song_grid(job, a), song_grid(job, b)
        r = plan["time_ratio"]
        off = plan["offset"]
        beat_b = 60.0 / bpm_b
        length = bs.get("seconds") or plan["length"]
        job.detail = "checking the beat alignment"
        ia48 = to_float_wav(inst_a, os.path.join(tmp, "ia-in.wav"))
        ia_st = os.path.join(tmp, "ia-st.wav")
        rubberband(job, (ia48, ia_st, 0.0, r, False, True))
        ia_raw = to_raw(ia_st, os.path.join(tmp, "ia-st.f32"))
        an_ib = analyze_wav(job, inst_wav, bpm_b)
        cut_t = plan["b_extend"]["at"] if plan["b_extend"] else length

        def beat_diff(o):
            pl = os.path.join(tmp, "ph.json")
            S.write_json(pl, {"length": length, "items": [{"file": ia_raw, "ch": 2, "at": o}]})
            np_tool(job, "edit_dsp.py", ["place", os.path.join(tmp, "ia-pl.f32"), "--sr", str(SR), "--plan", pl])
            wav = from_raw(os.path.join(tmp, "ia-pl.f32"), os.path.join(tmp, "ia-pl.wav"))
            an = analyze_wav(job, wav, bpm_b)
            bb = [t for t in an_ib.get("beats") or [] if t <= cut_t]
            d = []
            for t in an.get("beats") or []:
                if max(0.0, o) + 1 < t < min(cut_t, o + da * r) - 1 and bb:
                    d.append(min((x - t for x in bb), key=abs))
            return (round(1000 * statistics.median(d), 1) if d else None), d
        resid0, d0 = beat_diff(off)
        refine = resid0 / 1000.0 if resid0 is not None and 15 < abs(resid0) < beat_b * 250 else 0.0
        offset = off + refine
        resid1, d1 = beat_diff(offset) if refine else (resid0, d0)
        mark(job, "align")
        # 4. balance: the vocal sits against B's instrumental as B's own vocal sat against it
        v_b, i_b, bal_b = sung_rms(job, voc_b, inst_b, tmp)
        v_a, i_a, bal_a = sung_rms(job, voc_a, inst_a, tmp)
        bal_target = bal_b if bal_b is not None else (bal_a if bal_a is not None else -6.0)
        v_now = rms_db_of(vout)
        v_full_a = rms_db_of(voc_a)
        # sung-RMS of the stretched vocal ~ A's sung RMS (+ the level change of the shift); instrument level from B
        v_sung = (v_a + (v_now - v_full_a)) if (v_a is not None and v_now is not None and v_full_a is not None) else v_now
        gain = (i_b + bal_target - v_sung) + user_db if (i_b is not None and v_sung is not None) else user_db
        gain = max(-18.0, min(18.0, gain))
        vocal_cut = plan.get("vocal_cut")
        vraw = to_raw(vout, os.path.join(tmp, "va.f32"))
        if vocal_cut is not None:
            # fit=trim: the vocal stops one bar before B ends; a short fade on the bar line
            pjv = os.path.join(tmp, "vcut.json")
            S.write_json(pjv, {"segments": [[0.0, max(0.5, vocal_cut - offset)]], "xfade": 0.0, "fade_out": beat_b})
            np_tool(job, "edit_dsp.py", ["splice", vraw, os.path.join(tmp, "va2.f32"), "--sr", str(SR), "--ch", "2",
                                         "--plan", pjv])
            vraw = os.path.join(tmp, "va2.f32")
        ifinal = os.path.join(tmp, "ifinal.wav")
        ff(["-y", "-i", inst_wav, "-af", "volume=%.1fdB" % HEADROOM, "-c:a", "pcm_f32le", ifinal], "level")
        pp = os.path.join(tmp, "place.json")
        v_bal = (None, None, None)
        for _ in range(2):        # place the vocal, measure the sung balance, correct once
            S.write_json(pp, {"length": length, "items": [{"file": vraw, "ch": 2, "at": offset,
                                                           "gain_db": gain + HEADROOM}]})
            np_tool(job, "edit_dsp.py", ["place", os.path.join(tmp, "vfinal.f32"), "--sr", str(SR), "--plan", pp])
            vfinal = from_raw(os.path.join(tmp, "vfinal.f32"), os.path.join(tmp, "vfinal.wav"))
            v_bal = sung_rms(job, vfinal, ifinal, tmp)
            if v_bal[2] is None or abs(v_bal[2] - (bal_target + user_db)) < 0.5:
                break
            gain = max(-18.0, min(18.0, gain + (bal_target + user_db - v_bal[2])))
        place = {"length": length, "items": [
            {"file": vraw, "ch": 2, "at": offset, "gain_db": gain + HEADROOM},
            {"file": os.path.join(tmp, "ib2.f32"), "ch": 2, "at": 0.0, "gain_db": HEADROOM}]}
        S.write_json(pp, place)
        pk = last_json(np_tool(job, "edit_dsp.py", ["place", os.path.join(tmp, "mix.f32"), "--sr", str(SR),
                                                     "--plan", pp]))
        mix = from_raw(os.path.join(tmp, "mix.f32"), os.path.join(tmp, "mix.wav"))
        flags = sorted(set((ma.get("rights_flags") or []) + (mb.get("rights_flags") or [])))
        eng_a = ma.get("engine") or "yue2"
        note = ("Mashup: vocal from %s (%s, %+d st, %.1f -> %.1f BPM, formant-preserving Rubber Band R3) over the "
                "instrumental of %s (%s)%s; downbeats aligned on the bar grids%s; vocal %+.1f dB to match B's own vocal "
                "balance." % (ma.get("title") or a, plan["a_key"], plan["shift"], plan["a_bpm"], plan["b_bpm"],
                              mb.get("title") or b, plan["b_key"],
                              (", extended by %d bars of its %s" % (plan["b_extend"]["bars"], plan["b_extend"]["from_section"]))
                              if plan["b_extend"] else "",
                              (" (audio beat check moved it %+d ms)" % round(1000 * refine)) if refine else "",
                              gain))
        secs = []
        for s in ma.get("sections") or []:
            t = s["t"] * r + offset
            if 0 <= t < length - 2:
                secs.append({"t": round(t, 2), "name": s.get("name") or "section"})
        if not secs or secs[0]["t"] > 0.5:
            secs.insert(0, {"t": 0.0, "name": "intro"})
        extra = {"rights_flags": flags, "lyrics": ma.get("lyrics") or "", "language": ma.get("language"),
                 "sections": secs, "bpm": round(plan["b_bpm"], 1), "key": plan["b_key"], "frames": None,
                 "tools_used": tools_used(ma, mb, extra=["rubberband", "mel_band_roformer"] +
                                          ([eng_a] if eng_a != (mb.get("engine") or "yue2") else [])),
                 "mashup": {"a": a, "b": b, "a_title": ma.get("title"), "b_title": mb.get("title")},
                 "edit": {"tool": "mashup", "a": a, "b": b, "shift": plan["shift"], "time_ratio": r,
                          "offset": round(offset, 3), "fit": fit, "vocal_gain_db": round(gain, 2),
                          "b_extend": plan["b_extend"]}}
        title = "%s · mashup" % (mb.get("title") or "song")
        new, res = master_and_derive(job, b, mix, title, note, extra, keep=())
        mark(job, "master")
        # ---- verify
        job.detail = "measuring the mashup"
        # beat alignment: (1) A's measured beat grid, stretched and offset, against B's grid (up to the inserted bars,
        # where B's own grid still holds); (2) measured on rendered audio (see step 3)
        b_beats = [t for t in gb.get("beats") or [] if t <= cut_t]
        errs = []
        for t in ga.get("beats") or []:
            u = t * r + offset
            if b_beats and b_beats[0] <= u <= b_beats[-1]:
                errs.append(abs(min((x - u for x in b_beats), key=abs)))
        b_db = [t for t in gb.get("downbeats") or [] if t <= cut_t]
        db_err = [abs(min((x - u for x in b_db), key=abs)) for u in (t * r + offset for t in ga.get("downbeats") or [])
                  if b_db and b_db[0] <= u <= b_db[-1]]
        ad1 = sorted(abs(x) for x in d1)
        # key agreement: chroma of the shifted vocal vs. B's instrumental chroma
        vk = analyze_wav(job, vout, None)
        ch_v, ch_i = vk.get("chroma") or [0] * 12, an_ib.get("chroma") or [0] * 12
        rot, rr = chroma_shift(ch_v, ch_i)
        kb = parse_key(plan["b_key"] or "")
        verify = {
            "beat_error_ms": {"median": round(1000 * statistics.median(errs), 1) if errs else None,
                              "p90": round(1000 * sorted(errs)[int(0.9 * (len(errs) - 1))], 1) if errs else None,
                              "beats": len(errs)},
            "downbeat_error_ms": {"median": round(1000 * statistics.median(db_err), 1) if db_err else None,
                                  "bars": len(db_err)},
            "audio_beat_error_ms": {"before_refine": resid0, "after_refine": resid1,
                                    "abs_median": round(1000 * statistics.median(ad1), 1) if ad1 else None,
                                    "abs_p90": round(1000 * ad1[int(0.9 * (len(ad1) - 1))], 1) if ad1 else None,
                                    "beats": len(ad1)},
            "align": {"grid_offset": plan["offset"], "refine_ms": round(1000 * refine, 1), "offset": round(offset, 3)},
            "key": {"vocal_key_after": plan["vocal_key_after"], "b_key": plan["b_key"],
                    "vocal_chroma_key": vk.get("key"), "vocal_fit_to_b_key": round(corr_key(ch_v, kb), 3) if kb else None,
                    "vocal_vs_backing_chroma_r": round(pearson(ch_v, ch_i), 3), "best_rotation": rot,
                    "best_rotation_r": rr, "agrees": rot == 0},
            "balance_db": {"b_original": bal_b, "a_original": bal_a, "target": round(bal_target + user_db, 2),
                           "mashup": v_bal[2], "vocal_gain_db": round(gain, 2)},
            "length": round(S.audiolab.duration(os.path.join(S.song_dir(new), "song.wav")), 2),
            "lufs": res["meters"].get("lufs"), "true_peak": res["meters"].get("true_peak"),
            "pre_master_peak_db": pk.get("peak_db")}
        mark(job, "verify")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cleanup_work()
    S.update_meta(new, lambda m: m.update(edit=dict(m.get("edit") or {}, verify=verify)))
    plan.pop("b_segments", None)
    job.result = {"song": new, "plan": plan, "verify": verify}


# ----------------------------------------------------------------------------------------- harmony

PANS = (-0.55, 0.55, -0.3, 0.3)
DELAYS = (18.0, 27.0, 12.0, 33.0)
DETUNE = (7.0, -7.0, 4.0, -4.0)


def harmony_sections(sid, wanted, duration):
    """`sections` param (indices or names) -> [(t0, t1)] in seconds; None = everywhere."""
    if wanted in (None, "", []):
        return None
    if isinstance(wanted, str):
        wanted = [w for w in re.split(r"[,\s]+", wanted.strip("[] ")) if w]
    secs = song_sections(sid)
    if not secs:
        raise ValueError("this song has no sections")
    secs = sorted(secs, key=lambda s: s["t"])
    spans = []
    for i, s in enumerate(secs):
        t1 = secs[i + 1]["t"] if i + 1 < len(secs) else duration
        for w in wanted:
            ws = str(w).strip().strip('"').lower()
            if ws.isdigit() and int(ws) == i or (not ws.isdigit() and kind_of(s["name"]) == kind_of(ws)):
                spans.append((s["t"], t1))
                break
    if not spans:
        raise ValueError("none of those sections exist (this song has: %s)" %
                         ", ".join("%d %s" % (i, s["name"]) for i, s in enumerate(secs)))
    return spans


def job_harmony(job):
    """harmony: scale-aware harmony voices from the lead vocal (diatonic 3rds/5ths/6ths, exact octaves), each note
    shifted with formant preservation, delayed/detuned/panned for width, mixed under the lead, mastered."""
    p = job.params
    sid, d = need_song(p.get("song"))
    raw_iv = p.get("intervals") or ["3rd up"]
    if isinstance(raw_iv, str):
        raw_iv = [x for x in re.split(r"\s*,\s*", raw_iv.strip("[] ")) if x]
    intervals = []
    for x in raw_iv:
        iv = parse_interval(x)
        if iv not in intervals:
            intervals.append(iv)
    if not 1 <= len(intervals) <= 4:
        raise ValueError("give 1 to 4 intervals")
    try:
        level = float(p.get("level_db") if p.get("level_db") not in (None, "") else -6.0)
        width = float(p.get("width") if p.get("width") not in (None, "") else 1.0)
    except (TypeError, ValueError):
        raise ValueError("level_db and width must be numbers")
    if not -24 <= level <= 0 or math.isnan(width):
        raise ValueError("level_db must be within -24..0 (relative to the lead)")
    width = max(0.0, min(1.0, width))
    strict = p.get("strict") in (True, "true", "1", 1)
    given_key = parse_key(str(p["key"])) if p.get("key") else None
    if p.get("key") and not given_key:
        raise ValueError("could not read key %r" % p["key"])
    meta = song_meta(sid)
    dur = S.audiolab.duration(os.path.join(d, "song.wav"))
    spans = harmony_sections(sid, p.get("sections"), dur)
    plan_t = []
    if not have_stems(sid):
        plan_t.append(["Isolating vocals", sep_seconds(sid), "__run_end__ Isolating vocals"])
    plan_t += [["Tracking the lead", 8 + dur * 0.05, "__edit__ track"],
               ["Shifting voices", 4 + dur * 0.04 * len(intervals) * 2, "__edit__ shift"],
               ["Mixing and mastering", 10 + dur * 0.08, "__edit__ master"],
               ["Checking the harmony", 8 + dur * 0.05 * len(intervals), "__edit__ verify"]]
    job.tracker = tracker(job, plan_t)
    voc, inst = stems_of(job, sid)
    tmp = workdir("harmony-" + sid)
    try:
        job.detail = "tracking the lead's pitch"
        hz = pitch_track(job, voc, tmp, "lead")
        ref = backing_tuning(job, inst, tmp)
        # key: declared key unless the sung notes clearly fit another one better
        g = song_grid(job, sid)
        key, ksrc, _ = song_key(g)
        hist = [0.0] * 12
        for f in hz:
            if f > 0:
                hist[int(round(hz_to_midi(f) - ref / 100.0)) % 12] += 1
        if given_key:
            key, ksrc = given_key, "given"
        else:
            share = lambda k: sum(hist[c] for c in scale_of(k)) / (sum(hist) or 1)     # noqa: E731
            best = max(((t, m) for t in range(12) for m in ("major", "minor")), key=share)
            if not key or share(key) < share(best) - 0.10:
                key, ksrc = best, "sung notes"
        notes = segment_notes(hz, key, ref)
        if not notes:
            raise ValueError("no sung notes found in the vocal")
        mark(job, "track")
        vin = to_float_wav(voc, os.path.join(tmp, "lead48.wav"), SR, 1)
        voices = []
        copies = {}
        for vi, iv in enumerate(intervals):
            idx, nplan = harmony_index(notes, len(hz), iv, key, spans, strict=strict)
            shifts = sorted(set(x for x in idx if x is not None))
            if not shifts:
                continue
            det = DETUNE[vi % len(DETUNE)] if width > 0 else 0.0
            new = [s for s in shifts if (s, det) not in copies]
            job.detail = "%s: shifting %s st" % (iv, ", ".join("%+d" % s for s in shifts))
            outs = [os.path.join(tmp, "c%d_%d.wav" % (vi, s + 24)) for s in new]
            rubberband(job, *[(vin, out, s + det / 100.0, 1.0, True, False) for s, out in zip(new, outs)])
            for s, out in zip(new, outs):
                copies[(s, det)] = to_raw(out, out[:-4] + ".f32", SR, 1)
            files = [copies[(s, det)] for s in shifts]
            sel = [shifts.index(x) if x is not None else -1 for x in idx]
            pj = os.path.join(tmp, "sel%d.json" % vi)
            S.write_json(pj, {"hop": 0.02, "copies": files, "index": sel, "ramp": 0.03})
            vo = os.path.join(tmp, "voice%d.f32" % vi)
            np_tool(job, "edit_dsp.py", ["select", vo, "--sr", str(SR), "--plan", pj])
            voices.append({"interval": iv, "file": vo, "plan": nplan, "shifts": shifts,
                           "frames": sum(1 for x in idx if x is not None)})
            mark(job)
        if not voices:
            raise ValueError("no notes to harmonise in the chosen sections")
        mark(job, "shift")
        # harmony bus: each voice delayed, detuned, panned; quieter per extra voice
        each = level - 10 * math.log10(len(voices))
        items = []
        for vi, v in enumerate(voices):
            items.append({"file": v["file"], "ch": 1, "at": 0.0, "gain_db": each,
                          "pan": PANS[vi % len(PANS)] * width if len(voices) > 1 or width > 0 else 0.0,
                          "delay_ms": DELAYS[vi % len(DELAYS)] * (0.4 + 0.6 * width)})
        lead_raw = to_raw(voc, os.path.join(tmp, "lead.f32"), SR, 2)
        length = S.audiolab.duration(voc) + 0.1
        bus_plan = os.path.join(tmp, "bus.json")
        S.write_json(bus_plan, {"length": length, "items": items})
        bus = last_json(np_tool(job, "edit_dsp.py", ["place", os.path.join(tmp, "bus.f32"), "--sr", str(SR),
                                                      "--plan", bus_plan]))
        bus_wav = from_raw(os.path.join(tmp, "bus.f32"), os.path.join(tmp, "bus.wav"))
        inst48 = to_float_wav(inst, os.path.join(tmp, "inst48.wav"))
        lead48 = from_raw(lead_raw, os.path.join(tmp, "lead48s.wav"))
        mix = os.path.join(tmp, "mix.wav")
        ff(["-y", "-i", lead48, "-i", bus_wav, "-i", inst48, "-filter_complex",
            "[0:a]volume=%.1fdB[l];[1:a]volume=%.1fdB[h];[2:a]volume=%.1fdB[i];[l][h][i]amix=inputs=3:normalize=0:"
            "duration=first[out]" % (HEADROOM, HEADROOM, HEADROOM), "-map", "[out]", "-c:a", "pcm_f32le", mix], "mixing")
        mix_peak = S.audiolab.stats(mix).get("peak")
        names = ", ".join(v["interval"] for v in voices)
        note = ("Harmonies: %s in %s (%s), %.0f dB under the lead, delayed/detuned/panned for width %.1f%s. Lead pitch "
                "tracked (tools/f0_track.py), each note shifted to the diatonic interval with formant-preserving "
                "Rubber Band R3." % (names, key_name(key), ksrc, -level, width,
                                     (" (sections: %s)" % p.get("sections")) if spans else ""))
        extra = {"tools_used": tools_used(meta, extra=["rubberband", "mel_band_roformer"]),
                 "edit": {"tool": "harmony", "intervals": [v["interval"] for v in voices], "level_db": level,
                          "width": width, "strict": strict, "key": key_name(key), "key_source": ksrc,
                          "sections": p.get("sections"),
                          "ref_cents": round(ref, 1)}}
        new, res = master_and_derive(job, sid, mix, "%s · harmonies" % (meta.get("title") or "song"), note, extra,
                                     keep=("score.abc", "semantic.json"))
        mark(job, "master")
        # ---- verify each voice: its pitch sits on the intended scale degree
        job.detail = "checking the harmony pitch"
        sc = set(scale_of(key))
        vrep = []
        for vi, v in enumerate(voices):
            vw = from_raw(v["file"], os.path.join(tmp, "v%d.wav" % vi), SR, 1)
            vh = pitch_track(job, vw, tmp, "hv%d" % vi)
            n_in, n_on, n_tot = 0, 0, 0
            for nt in v["plan"]:
                for i in range(int(nt["t0"] / 0.02), min(len(vh), int(nt["t1"] / 0.02))):
                    if vh[i] > 0:
                        m = hz_to_midi(vh[i]) - ref / 100.0
                        n_tot += 1
                        if int(round(m)) % 12 in sc:
                            n_in += 1
                        lead = hz[i] if i < len(hz) and hz[i] > 0 else None
                        if lead:
                            want = hz_to_midi(lead) + nt["shift"] + DETUNE[vi % len(DETUNE)] / 100.0 * (width > 0)
                            if abs(hz_to_midi(vh[i]) - want) < 0.5:
                                n_on += 1
            moves = {}
            for nt in v["plan"]:
                moves[nt["shift"]] = moves.get(nt["shift"], 0) + 1
            vrep.append({"interval": v["interval"], "notes": len(v["plan"]), "shifts": moves,
                         "tritones_replaced": sum(1 for nt in v["plan"] if nt.get("sub")),
                         "voiced_frames": n_tot, "in_key_pct": round(100.0 * n_in / n_tot, 1) if n_tot else None,
                         "on_target_pct": round(100.0 * n_on / n_tot, 1) if n_tot else None})
        lead_in = sum(1 for f in hz if f > 0 and int(round(hz_to_midi(f) - ref / 100.0)) % 12 in sc)
        lead_v = sum(1 for f in hz if f > 0)
        verify = {"voices": vrep, "key": key_name(key), "key_source": ksrc, "ref_cents": round(ref, 1),
                  "lead_in_key_pct": round(100.0 * lead_in / lead_v, 1) if lead_v else None,
                  "harmony_bus_peak_db": bus.get("peak_db"), "mix_peak_db_before_master": mix_peak,
                  "true_peak": res["meters"].get("true_peak"), "lufs": res["meters"].get("lufs"),
                  "clipped": (res["meters"].get("clipped") or 0)}
        mark(job, "verify")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cleanup_work()
    S.update_meta(new, lambda m: m.update(edit=dict(m.get("edit") or {}, verify=verify)))
    job.result = {"song": new, "intervals": [v["interval"] for v in voices], "key": key_name(key),
                  "key_source": ksrc, "level_db": level, "verify": verify}


# ----------------------------------------------------------------------------------------- registry

def CAPS():
    uv, rb = bool(uv_bin()), bool(rb_bin())
    sep = bool(getattr(S, "TOOLS", {}).get("separator")) and os.path.exists(S.TOOLS.get("separator", "")) if S else False
    return {
        "rubberband": {"installed": rb, "model": "Rubber Band 4 (R3 engine, formant preservation)",
                       "license": "GPL-2.0-or-later (CLI run as a separate program)", "install": "brew install rubberband"},
        "numpy_tools": {"installed": uv, "model": "uv + numpy (tools/edit_dsp.py, tools/f0_track.py)",
                        "license": "BSD (numpy), MIT/Apache-2.0 (uv)", "install": "brew install uv"},
        "separator": {"installed": sep, "model": "vocal separation (cached stems)", "license": "MIT"},
        "intervals": list(INTERVALS),
        "limits": {"semitones": [-6, 6], "bpm_ratio": [0.5, 1.6], "mashup_stretch": [0.7, 1.45], "harmony_voices": 4,
                   "harmony_level_db": [-24, 0], "cut_min_seconds": 15},
        "features": {"retune-song": rb and uv, "cut": uv, "mashup": rb and uv and sep, "harmony": rb and uv and sep},
    }


JOBS = {"retune-song": job_retune, "cut": job_cut, "mashup": job_mashup, "harmony": job_harmony}
GET = {"song-info": get_info, "cut-plan": get_cut_plan, "mashup-plan": get_mashup_plan}
