"""Mix tools: stem mixer with bounce, reference match, stereo/mono check + fix, and restoration (docs/LAB2.md, "mixpro";
how-to and measured numbers: docs/lab/mixpro.md).

Jobs   mix-prepare, mix-bounce, ref-match, stereo-fix, restore
GET    mixer, ref-curves, stereo, restore-info        POST   mixer-save        FILES  mixpro -> outputs/mixpro

Server side this is stdlib + ffmpeg. Spectra, stereo meters and null tests come from tools/mixpro_dsp.py (numpy, run
through `uv run`). Measurements are cached per song in outputs/mixpro/<song id>/ (keyed on the audio's size + mtime),
so library songs are never written to; only the new versions these jobs make get files of their own.
"""
import json, math, os, re, shutil, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

from audiolab import uv_python

S = None
MEASURE_LOCK, MIXER_LOCK = threading.Lock(), threading.Lock()     # requests that need the same cached file share one run
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "outputs", "mixpro")
FILES = {"mixpro": DATA}
APOLLO = os.path.join("Apollo-GGUF", "apollo-orig.gguf")

STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other"]
GAIN_MIN, GAIN_MAX = -60.0, 12.0     # at or below GAIN_MIN a stem is muted
HEADROOM_DB = -6.0                   # stems are pulled down this much (plus any boost) before the sum, then mastered
FIR_DELAY_S = 0.1                    # firequalizer delay: output is late by exactly this (measured: 4800 samples)
EQ_CAP_DB, EQ_CAP_MAX = 4.0, 6.0
WIDTH_CAP_DB = 3.0                   # reference match: side level moves at most this much
NORM_LO, NORM_HI = 50.0, 12500.0     # tonal-balance curves are levelled on the mean of the bands in this range
MONO_HZ_DEFAULT = 120
APOLLO_RATE = 44100
APOLLO_CHUNK_S, APOLLO_OVERLAP_S = 10.0, 1.0    # own chunking: the engine's whole-file mode needs ~160 MB per second
APOLLO_RTF = 0.55                    # seconds of compute per second of audio in 10 s parts (measured 0.47-0.55)
APOLLO_LOAD_S = 2.0


def register(S_):
    global S
    S = S_


# ---------------------------------------------------------------------------------------------------- small helpers

def _ff(args, what, timeout=1800):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-500:]))
    return r


def uv_bin():
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    return uv if os.path.exists(uv) else None


def np_tool(job, args, timeout=900):
    """Run tools/mixpro_dsp.py in a uv environment (the server itself stays stdlib-only)."""
    uv = uv_bin()
    if not uv:
        raise RuntimeError("uv is not installed (brew install uv): the mix meters need it")
    cmd = uv_python(uv, "numpy") + [os.path.join(ROOT, "tools", "mixpro_dsp.py")]
    proc = subprocess.Popen(cmd + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", start_new_session=True)
    if job is not None:
        job.proc = proc
        if job.cancel:
            S.stop_process(proc)
    try:
        out = proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        S.stop_process(proc)
        raise RuntimeError("the mix meter timed out")
    finally:
        if job is not None:
            job.proc = None
    if job is not None and job.cancel:
        raise S.Cancelled()
    if proc.returncode != 0:
        raise RuntimeError("the mix meter failed: %s" % (out or "")[-600:])
    return out


def _sdir(sid):
    """Our cache folder for a song (never the song's own folder)."""
    if not re.fullmatch(r"[\w-]+", sid or ""):
        raise ValueError("bad song id")
    d = os.path.join(DATA, sid)
    os.makedirs(d, exist_ok=True)
    return d


def _song(sid):
    if not sid:
        raise ValueError("song is required")
    d, meta, _, _ = S.load_song(sid)
    wav = os.path.join(d, "song.wav")
    if not os.path.exists(wav):
        raise ValueError("this song has no audio")
    return d, meta, wav


def _key(path):
    st = os.stat(path)
    return {"size": st.st_size, "mtime": int(st.st_mtime)}


def _unique(path):
    """Per-call temp name: concurrent GETs (stereo + ref-curves on one song) must not share a temp file."""
    return "%s.%d.%d" % (path, os.getpid(), threading.get_ident())


def _write_atomic(path, obj):
    """S.write_json with a per-call temp name (its fixed .tmp collides when two requests cache the same song)."""
    tmp = _unique(path + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def measure(path, cache=None, job=None):
    """tools/mixpro_dsp.py measure, cached in `cache` (a JSON path) against the file's size + mtime."""
    if not cache:
        return _measure(path, os.path.join(DATA, "tmp.json"), job)
    with MEASURE_LOCK:
        key = _key(path)
        c = S.read_json(cache, None)
        if c and c.get("key") == key and c.get("v") == 1:
            return c["m"]
        m = _measure(path, cache, job)
        _write_atomic(cache, {"v": 1, "key": key, "m": m, "created": time.time()})
        return m


def _measure(path, out, job):
    tmp = _unique(out + ".part")
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    np_tool(job, ["measure", path, tmp])
    with open(tmp) as f:
        m = json.load(f)
    os.remove(tmp)
    return m


def song_measure(sid, job=None):
    _, _, wav = _song(sid)
    return measure(wav, os.path.join(_sdir(sid), "measure.json"), job)


def null_test(a, b, job=None, work=None):
    out = _unique(os.path.join(work or DATA, "null.json"))
    np_tool(job, ["null", a, b, out])
    with open(out) as f:
        r = json.load(f)
    os.remove(out)
    return r


def _lufs(path):
    return S.audiolab.loudness(path)["i"]


def _num(p, key, default, lo=None, hi=None, what=None):
    v = p.get(key, default)
    if v in (None, ""):
        v = default
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % (what or key))
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError("%s must be between %g and %g" % (what or key, lo, hi))
    return v


def _bool(v, default):
    if v in (None, ""):
        return default
    if isinstance(v, bool):
        return v
    return str(v).lower() in ("1", "true", "yes", "on")


def _preset(p):
    preset = p.get("preset") or "transparent"
    if preset not in S.audiolab.PRESETS:
        raise ValueError("unknown mastering preset: %s" % preset)
    return preset


def _target(p, fallback):
    t = p.get("target")
    if t in (None, ""):
        return fallback if fallback is not None else -14.0
    try:
        return max(-20.0, min(-8.0, float(t)))
    except (TypeError, ValueError):
        raise ValueError("target must be a LUFS number")


def _derive(job, sid, pm, wav, what, kind, note, extra_meta, tools=()):
    title = "%s · %s" % (pm.get("title") or "song", what)
    extra = {"tools_used": sorted(set((pm.get("tools_used") or []) + list(tools))),
             "edits": [{"t": time.time(), "what": note}], "has_stems": False, "stems": []}
    extra.update(extra_meta)
    if job.params.get("project"):
        extra["project"] = job.params["project"]
    return S.derive_song(job, sid, wav, title, kind=kind, note=note, extra=extra)


def _master(src, out, preset, target):
    m = S.audiolab.master(src, out, preset, target, log=S.log)
    return m, {"preset": preset, "target": m["target"], "lufs": m["meters"].get("lufs"),
               "true_peak": m["meters"].get("true_peak"), "lra": m["meters"].get("lra"),
               "gain": m["passes"][-1]["gain"]}


def _tracker(job, plan):
    """A stage ends only on its own marker (we emit them ourselves)."""
    class Strict(S.Tracker):
        def line(self, text):
            if self.i < len(self.plan) and self.plan[self.i][2] and self.plan[self.i][2] in text:
                S.Tracker.line(self, text)
    job.tracker = Strict(job, plan)
    return job.tracker


def _step(job, marker):
    if job.tracker:
        job.tracker.line(marker)
    if job.cancel:
        raise S.Cancelled()


def _work(job):
    # not SONGS/.work-*: a studio restart sweeps those (it deleted a restore run's parts mid-job)
    root = os.path.join(DATA, ".work")
    w = os.path.join(root, job.id)
    os.makedirs(w, exist_ok=True)
    for n in os.listdir(root):          # float WAVs left by a studio that was killed mid-job
        if time.time() - os.path.getmtime(os.path.join(root, n)) > 6 * 3600:
            shutil.rmtree(os.path.join(root, n), ignore_errors=True)
    return w


# ---------------------------------------------------------------------------------------------------- 1. stem mixer

def balance_pan(p):
    """Web Audio StereoPannerNode law for a stereo input, as an ffmpeg pan matrix [[LL, LR], [RL, RR]]
    (out = matrix x in). pan 0 is the identity, so the browser preview and the bounce agree."""
    p = max(-1.0, min(1.0, float(p)))
    if p <= 0:
        x = p + 1.0
        gl, gr = math.cos(x * math.pi / 2), math.sin(x * math.pi / 2)
        return [[1.0, round(gl, 9)], [0.0, round(gr, 9)]]
    gl, gr = math.cos(p * math.pi / 2), math.sin(p * math.pi / 2)
    return [[round(gl, 9), 0.0], [round(gr, 9), 1.0]]


def pan_filter(p):
    m = balance_pan(p)
    if abs(p) < 1e-6:
        return "anull"
    return "pan=stereo|c0=%.6f*c0+%.6f*c1|c1=%.6f*c0+%.6f*c1" % (m[0][0], m[0][1], m[1][0], m[1][1])


def parse_mix(raw):
    """{"vocals": {"gain_db", "pan", "mute", "solo"}, ...} (or JSON text) -> normalised dict for every stem."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("stems must be JSON like {\"vocals\": {\"gain_db\": 2}}")
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ValueError("stems must be an object keyed by stem name")
    bad = [k for k in raw if k not in STEMS]
    if bad:
        raise ValueError("unknown stem: %s (stems are %s)" % (bad[0], ", ".join(STEMS)))
    out = {}
    for n in STEMS:
        s = raw.get(n) or {}
        if not isinstance(s, dict):
            raise ValueError("settings for %s must be an object" % n)
        out[n] = {"gain_db": round(_num(s, "gain_db", 0.0, -120.0, GAIN_MAX, n + " gain_db"), 2),
                  "pan": round(_num(s, "pan", 0.0, -1.0, 1.0, n + " pan"), 3),
                  "mute": _bool(s.get("mute"), False), "solo": _bool(s.get("solo"), False)}
    return out


def audible(mix):
    """Stems that sound: the soloed ones if any are soloed, else every unmuted one; never below GAIN_MIN."""
    solo = [n for n in STEMS if mix[n]["solo"]]
    on = solo if solo else [n for n in STEMS if not mix[n]["mute"]]
    return [n for n in on if mix[n]["gain_db"] > GAIN_MIN]


def is_neutral(mix):
    return audible(mix) == STEMS and all(abs(mix[n]["gain_db"]) < 1e-6 and abs(mix[n]["pan"]) < 1e-6 for n in STEMS)


def headroom(mix):
    on = audible(mix)
    boost = max([mix[n]["gain_db"] for n in on] + [0.0])
    return HEADROOM_DB - boost


def mix_graph(mix, n_inputs_order):
    """filter_complex that sums the audible stems (inputs in n_inputs_order) with gain + pan, then headroom."""
    on = audible(mix)
    if not on:
        raise ValueError("every stem is muted")
    parts, labels = [], []
    for n in on:
        i = n_inputs_order.index(n)
        parts.append("[%d:a]aformat=sample_fmts=fltp:channel_layouts=stereo,volume=%.3fdB,%s[s%d]"
                     % (i, mix[n]["gain_db"], pan_filter(mix[n]["pan"]), i))
        labels.append("[s%d]" % i)
    parts.append("%samix=inputs=%d:normalize=0:duration=longest,volume=%.2fdB[out]" % ("".join(labels), len(on),
                                                                                         headroom(mix)))
    return ";".join(parts)


def _stems_info(d):
    return S.read_json(os.path.join(d, "stems", "stems.json"), []) or []


def _mixer_dir(sid):
    md = os.path.join(_sdir(sid), "mixer")
    os.makedirs(md, exist_ok=True)
    return md


def mixer_stems(sid, build=True):
    """{stem: wav path} for the six mixer stems, or None when the song has no stems. "vocals" also carries the tiny
    vocal bleed the instrument splitter finds, and "other" the residual, so the six at unity null back to the mix.
    The two merged files live in outputs/mixpro/<id>/mixer/ (rebuilt when stems.json changes)."""
    d = S.song_dir(sid)
    info = _stems_info(d)
    have = dict((i["name"], os.path.join(d, i["file"])) for i in info if os.path.exists(os.path.join(d, i["file"])))
    if not all(n in have for n in STEMS):
        return None
    md = _mixer_dir(sid)
    key = _key(os.path.join(d, "stems", "stems.json"))
    out = {n: have[n] for n in STEMS}
    with MIXER_LOCK:
        state = S.read_json(os.path.join(md, "state.json"), {}) or {}
        for name, extra in (("vocals", "bleed"), ("other", "residual")):
            if extra not in have:
                continue
            merged = os.path.join(md, name + ".wav")
            if build and (state.get("key") != key or not os.path.exists(merged)):
                _ff(["-y", "-i", have[name], "-i", have[extra], "-filter_complex",
                     "[0:a][1:a]amix=inputs=2:normalize=0:duration=longest[o]", "-map", "[o]", "-c:a", "pcm_f32le", merged],
                    "merging the %s stem" % name)
            if os.path.exists(merged):
                out[name] = merged
        if build and state.get("key") != key:
            S.write_json(os.path.join(md, "state.json"), {"key": key, "previews": False})
    return out


def build_previews(sid, files):
    """Small AAC copies for the browser mixer (one per stem; all share the same encoder delay, so they stay aligned)."""
    md = _mixer_dir(sid)
    sp = os.path.join(md, "state.json")

    def encode(n):
        out = os.path.join(md, n + ".m4a")
        r = subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "256000", files[n], out],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
        if r.returncode != 0 or not os.path.exists(out):
            _ff(["-y", "-i", files[n], "-c:a", "aac", "-b:a", "256k", out], "making the %s preview" % n)
    with MIXER_LOCK:
        state = S.read_json(sp, {}) or {}
        todo = [n for n in files if not (state.get("previews") and os.path.exists(os.path.join(md, n + ".m4a")))]
        if not todo:
            return
        with ThreadPoolExecutor(len(todo)) as pool:
            list(pool.map(encode, todo))
        state["previews"] = True
        S.write_json(sp, state)


def _default_mix():
    return parse_mix({})


def get_mixer(q):
    sid = q.get("song") or ""
    d, meta, wav = _song(sid)
    files = mixer_stems(sid)
    res = {"song": sid, "stems_ready": files is not None, "stem_names": STEMS, "pan_law": "web-audio-stereo-panner",
           "gain_range_db": [GAIN_MIN, GAIN_MAX], "headroom_db": HEADROOM_DB, "duration": meta.get("duration"),
           "settings": S.read_json(os.path.join(_sdir(sid), "mixer", "settings.json"), None) or {
               "stems": _default_mix(), "preset": "transparent", "target": None},
           "song_url": "/files/songs/%s/song.wav" % sid}
    if files is None:
        res.update({"stems": [], "needs": "mix-prepare"})
        return res
    build_previews(sid, files)
    rms = dict((i["name"], i.get("rms")) for i in _stems_info(d))
    peaks = dict((i["name"], i.get("peaks")) for i in _stems_info(d))
    out = []
    for n in STEMS:
        f = files[n]
        rel_wav = ("/files/x/mixpro/%s/mixer/%s.wav" % (sid, n)) if f.startswith(DATA) else \
            "/files/songs/%s/stems/%s" % (sid, os.path.basename(f))
        out.append({"name": n, "url": rel_wav, "preview_url": "/files/x/mixpro/%s/mixer/%s.m4a" % (sid, n),
                    "rms_db": None if rms.get(n) is None else round(rms[n], 1), "peaks": peaks.get(n) or []})
    res["stems"] = out
    return res


def post_mixer_save(body):
    sid = body.get("song") or ""
    _song(sid)
    settings = {"stems": parse_mix(body.get("stems") or (body.get("settings") or {}).get("stems")),
                "preset": body.get("preset") or "transparent", "target": body.get("target"), "saved": time.time()}
    if settings["preset"] not in S.audiolab.PRESETS:
        raise ValueError("unknown mastering preset: %s" % settings["preset"])
    S.write_json(os.path.join(_mixer_dir(sid), "settings.json"), settings)
    return {"ok": True, "settings": settings}


def job_mix_prepare(job):
    sid = job.params.get("song") or ""
    d, meta, wav = _song(sid)
    if mixer_stems(sid, build=False) is None:
        S.job_stems(job)          # sets its own tracker; RoFormer + 6-stem split, cached in stems/
    job.tracker = None
    job.detail = "making the mixer previews"
    files = mixer_stems(sid)
    if files is None:
        raise RuntimeError("the stem split did not produce all six stems")
    build_previews(sid, files)
    job.result = {"song": sid, "stems": STEMS, "mixer": get_mixer({"song": sid})["stems"]}


def job_mix_bounce(job):
    p = job.params
    sid = p.get("song") or ""
    d, pm, wav = _song(sid)
    mix = parse_mix(p.get("stems") or {})
    preset = _preset(p)
    files = mixer_stems(sid)
    if files is None:
        raise ValueError("split the stems first (job mix-prepare)")
    on = audible(mix)
    if not on:
        raise ValueError("every stem is muted")
    dur = S.audiolab.duration(wav)
    _tracker(job, [["Mixing stems", 3 + dur * 0.03, "__mixed__"], ["Mastering", 8 + dur * 0.2, "__mastered__"],
                   ["Measuring", 4 + dur * 0.05, None]])
    t0 = time.time()
    work = _work(job)
    try:
        before = S.audiolab.loudness(wav)
        target = _target(p, before["i"])
        summed = os.path.join(work, "sum.wav")
        ins = []
        for n in STEMS:
            ins += ["-i", files[n]]
        _ff(["-y"] + ins + ["-filter_complex", mix_graph(mix, STEMS), "-map", "[out]", "-ar", "48000",
                            "-c:a", "pcm_f32le", summed], "mixing the stems")
        pre = S.audiolab.stats(summed)
        neutral_null = None
        if is_neutral(mix):
            # sanity: six stems at unity (minus the fixed headroom) must rebuild the original mix
            ref = os.path.join(work, "ref.wav")
            _ff(["-y", "-i", wav, "-af", "volume=%.2fdB" % HEADROOM_DB, "-ar", "48000", "-c:a", "pcm_f32le", ref],
                "decoding the song")
            neutral_null = null_test(ref, summed, job, work)["null_db"]
        _step(job, "__mixed__")
        job.detail = "mastering"
        out = os.path.join(work, "remix.wav")
        mres, msum = _master(summed, out, preset, target)
        _step(job, "__mastered__")
        changes = []
        for n in STEMS:
            s = mix[n]
            if n not in on:
                changes.append("%s off" % n)
            elif abs(s["gain_db"]) > 1e-6 or abs(s["pan"]) > 1e-6:
                changes.append("%s %+.1f dB%s" % (n, s["gain_db"], (" pan %+.2f" % s["pan"]) if s["pan"] else ""))
        note = "stem remix: %s; %s master at %.1f LUFS" % (", ".join(changes) or "unity", preset, msum["target"])
        report = {"stems": mix, "audible": on, "headroom_db": headroom(mix), "pre_master_peak_db": pre["peak"],
                  "pre_master_clipped": int(pre["clips"] or 0), "master": msum, "lufs_before": before["i"],
                  "neutral_null_db": neutral_null}
        new = _derive(job, sid, pm, out, "remix", "mix-bounce", note,
                      {"mix": {"stems": mix, "preset": preset, "target": msum["target"]}},
                      tools=("mel_band_roformer", "htdemucs"))
        nd = S.song_dir(new)
        S.write_json(os.path.join(nd, "meters.json"), mres["meters"])
        report["seconds"] = round(time.time() - t0, 1)
        S.write_json(os.path.join(nd, "mix.json"), report)
        job.result = dict(report, song=new, parent=sid)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------- 2. reference

def _norm_idx(centers):
    return [i for i, c in enumerate(centers) if NORM_LO <= c <= NORM_HI]


def balance(levels, centers):
    """Tonal-balance curve: band levels minus their mean over NORM_LO..NORM_HI (so loudness drops out)."""
    idx = [i for i in _norm_idx(centers) if levels[i] is not None]
    off = sum(levels[i] for i in idx) / float(len(idx)) if idx else 0.0
    return [None if v is None else round(v - off, 2) for v in levels]


def band_distance(a, b):
    """RMS difference in dB between two balance curves (bands where both are measured)."""
    d = [(x - y) ** 2 for x, y in zip(a, b) if x is not None and y is not None]
    return round(math.sqrt(sum(d) / len(d)), 2) if d else None


def smooth(v, passes=2):
    out = list(v)
    for _ in range(passes):
        n = len(out)
        out = [0.25 * out[max(0, i - 1)] + 0.5 * out[i] + 0.25 * out[min(n - 1, i + 1)] for i in range(n)]
    return out


def design_eq(song_levels, ref_levels, centers, cap=EQ_CAP_DB, strength=1.0, cutoff_hz=None):
    """Corrective EQ (dB per band) that moves song's tonal balance toward the reference: difference of the two
    balance curves, smoothed across neighbouring bands, re-centred (it corrects shape, not level), capped at +-cap and
    scaled by strength. No boost above the song's own high-frequency cut-off (there is nothing there to lift)."""
    s, r = balance(song_levels, centers), balance(ref_levels, centers)
    diff = [0.0 if (a is None or b is None) else b - a for a, b in zip(s, r)]
    g = smooth(diff)
    idx = _norm_idx(centers)
    mean = sum(g[i] for i in idx) / float(len(idx))
    g = [x - mean for x in g]
    out = []
    for c, x in zip(centers, g):
        x = max(-cap, min(cap, x)) * strength
        if cutoff_hz and c > cutoff_hz and x > 0:
            x = 0.0
        out.append(round(x, 2))
    return out


def eq_filter(centers, gains):
    entries = ["entry(10,%.2f)" % gains[0]] + ["entry(%.1f,%.2f)" % (c, g) for c, g in zip(centers, gains)] + \
              ["entry(24000,%.2f)" % gains[-1]]
    return "firequalizer=gain_entry='%s':delay=%.2f" % (";".join(entries), FIR_DELAY_S)


def side_hp(f):
    """Linear-phase high-pass for the side channel: -120 dB below 0.8 f, ramping to 0 dB at f (IIR high-passes leave
    too much side in the octave under the corner: a 4th-order one kept 7 dB of anti-phase bass at 100 Hz)."""
    return "firequalizer=gain_entry='entry(0,-120);entry(%.1f,-120);entry(%.1f,0);entry(24000,0)':delay=%.2f" % (
        0.8 * f, f, FIR_DELAY_S)


def ms_graph(mono_below=0, width=1.0, split_hz=MONO_HZ_DEFAULT, inp="0:a", out="out", sr=48000):
    """Mid/side rebuild: side' = k*S + (g - k)*HP(S), with k = 0 when the low end is made mono (below mono_below),
    else 1, and g = width (side gain above the split). The mid is untouched (only delayed to line up with the
    linear-phase high-pass, and the delay is trimmed again); k = g = 1 is the identity. Input must be at `sr`."""
    k = 0.0 if mono_below else 1.0
    f = mono_below or split_hz
    d = int(round(FIR_DELAY_S * sr))
    return ("[%s]asplit=2[msa][msb];[msa]pan=mono|c0=0.5*c0+0.5*c1,adelay=%dS[msm];"
            "[msb]pan=mono|c0=0.5*c0-0.5*c1,asplit=2[mss1][mss2];[mss1]adelay=%dS,volume=%.6f[msk];"
            "[mss2]%s,volume=%.6f[msh];[msk][msh]amix=inputs=2:normalize=0:duration=first[mss];"
            "[msm][mss]join=inputs=2:channel_layout=stereo,pan=stereo|c0=c0+c1|c1=c0-c1,"
            "atrim=start_sample=%d,asetpts=PTS-STARTPTS[%s]" % (inp, d, d, k, side_hp(f), width - k, d, out))


def _reference(p):
    """-> (path, label, sid or None). `reference` is a library song id; `upload` a file in outputs/uploads."""
    ref = (p.get("reference") or "").strip()
    up = (p.get("upload") or "").strip()
    if ref and re.fullmatch(r"[0-9A-Za-z_-]+", ref) and os.path.exists(os.path.join(S.song_dir(ref), "meta.json")):
        d, meta, wav = _song(ref)
        return wav, meta.get("title") or ref, ref
    name = os.path.basename(up or ref)
    path = os.path.join(S.UPLOADS, name)
    if name and os.path.isfile(path):
        return path, name, None
    raise ValueError("reference must be a library song id or an uploaded file name")


def ref_measure(p, job=None):
    path, label, rsid = _reference(p)
    if rsid:
        return song_measure(rsid, job), label, rsid, path
    cache = os.path.join(_sdir("upload-" + re.sub(r"[^\w-]", "_", os.path.basename(path))[:80]), "measure.json")
    return measure(path, cache, job), label, None, path


def ref_plan(sm, rm, cap=EQ_CAP_DB, strength=1.0, width=True):
    c = sm["third"]["centers"]
    eq = design_eq(sm["third"]["level_db"], rm["third"]["level_db"], c, cap, strength, (sm.get("hf") or {}).get("cutoff_hz"))
    wd = 0.0
    if width and sm.get("side_mid_db") is not None and rm.get("side_mid_db") is not None:
        wd = max(-WIDTH_CAP_DB, min(WIDTH_CAP_DB, rm["side_mid_db"] - sm["side_mid_db"])) * strength
    sb, rb = balance(sm["third"]["level_db"], c), balance(rm["third"]["level_db"], c)
    predicted = [None if v is None else round(v + g, 2) for v, g in zip(sb, eq)]
    return {"centers": c, "eq_db": eq, "width_db": round(wd, 2), "before": sb, "reference": rb,
            "predicted": balance(predicted, c), "distance_before": band_distance(sb, rb),
            "distance_predicted": band_distance(balance(predicted, c), rb)}


def get_ref_curves(q):
    """Curves for the chart. With `song` = a version made by ref-match: the stored before/after/reference curves.
    Otherwise `song` + `reference` (or `upload`): the measured curves and the planned EQ (no audio is made)."""
    sid = q.get("song") or ""
    d, meta, wav = _song(sid)
    saved = S.read_json(os.path.join(d, "refmatch.json"), None)
    if saved and not (q.get("reference") or q.get("upload")):
        return saved
    if not (q.get("reference") or q.get("upload")):
        raise ValueError("reference (song id) or upload is required")
    sm = song_measure(sid)
    rm, label, rsid, _ = ref_measure(q)
    strength = _num(q, "strength", 1.0, 0.0, 1.0)
    cap = _num(q, "max_db", EQ_CAP_DB, 0.5, EQ_CAP_MAX)
    plan = ref_plan(sm, rm, cap, strength, _bool(q.get("width"), True))
    plan.update({"song_id": sid, "reference_label": label, "reference_song": rsid, "planned": True,
                 "levels": _summary(sm), "reference_levels": _summary(rm)})
    return plan


def _summary(m):
    return {"crest_db": m.get("crest_db"), "side_mid_db": m.get("side_mid_db"), "corr_mean": m["corr"]["mean"],
            "peak_db": m.get("peak_db"), "rms_db": m.get("rms_db")}


def job_ref_match(job):
    p = job.params
    sid = p.get("song") or ""
    d, pm, wav = _song(sid)
    strength = _num(p, "strength", 1.0, 0.0, 1.0)
    cap = _num(p, "max_db", EQ_CAP_DB, 0.5, EQ_CAP_MAX)
    use_width = _bool(p.get("width"), True)
    use_loud = _bool(p.get("loudness"), True)
    rpath = _reference(p)[0]
    dur = S.audiolab.duration(wav)
    _tracker(job, [["Measuring", 6 + dur * 0.04, "__measured__"], ["Equalising", 4 + dur * 0.06, "__eq__"],
                   ["Mastering", 8 + dur * 0.2, "__mastered__"], ["Checking", 4 + dur * 0.04, None]])
    t0 = time.time()
    work = _work(job)
    try:
        job.detail = "measuring the song and the reference"
        sm = song_measure(sid, job)
        rm, label, rsid, _ = ref_measure(p, job)
        lufs_song, lufs_ref = _lufs(wav), _lufs(rpath)
        plan = ref_plan(sm, rm, cap, strength, use_width)
        _step(job, "__measured__")
        job.detail = "applying the EQ%s" % (" and width" if plan["width_db"] else "")
        eqd = os.path.join(work, "eq.wav")
        g = 10 ** (plan["width_db"] / 20.0)
        fc = "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,aresample=48000,%s,atrim=start_sample=%d," \
             "asetpts=PTS-STARTPTS,volume=%.2fdB[eq];" % (eq_filter(plan["centers"], plan["eq_db"]),
                                                          int(FIR_DELAY_S * 48000), HEADROOM_DB)
        fc += ms_graph(0, g, MONO_HZ_DEFAULT, inp="eq", out="out")
        _ff(["-y", "-i", wav, "-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_f32le", eqd], "equalising")
        _step(job, "__eq__")
        job.detail = "mastering"
        target = _target(p, lufs_ref if use_loud else lufs_song)
        out = os.path.join(work, "matched.wav")
        mres, msum = _master(eqd, out, "transparent", target)
        _step(job, "__mastered__")
        job.detail = "measuring the result"
        am = measure(out, None, job)
        c = plan["centers"]
        after = balance(am["third"]["level_db"], c)
        report = {"centers": c, "before": plan["before"], "reference": plan["reference"], "after": after,
                  "eq_db": plan["eq_db"], "width_db": plan["width_db"], "strength": strength, "max_db": cap,
                  "distance_before": plan["distance_before"], "distance_after": band_distance(after, plan["reference"]),
                  "distance_predicted": plan["distance_predicted"],
                  "reference_label": label, "reference_song": rsid, "parent": sid,
                  "loudness": {"before": lufs_song, "reference": lufs_ref, "target": msum["target"],
                               "after": msum["lufs"]},
                  "crest_db": {"before": sm.get("crest_db"), "reference": rm.get("crest_db"), "after": am.get("crest_db")},
                  "side_mid_db": {"before": sm.get("side_mid_db"), "reference": rm.get("side_mid_db"),
                                  "after": am.get("side_mid_db")},
                  "corr_mean": {"before": sm["corr"]["mean"], "reference": rm["corr"]["mean"], "after": am["corr"]["mean"]},
                  "master": msum}
        report["improved"] = (report["distance_after"] is not None and report["distance_before"] is not None and
                              report["distance_after"] < report["distance_before"])
        note = ("matched to %s: EQ within +-%.1f dB (strength %.2f), side %+.1f dB, %.1f LUFS; band distance %.2f -> "
                "%.2f dB" % (label, cap, strength, plan["width_db"], msum["target"], report["distance_before"],
                             report["distance_after"]))
        new = _derive(job, sid, pm, out, "matched", "ref-match", note,
                      {"ref_match": {k: report[k] for k in ("reference_label", "reference_song", "distance_before",
                                                            "distance_after", "width_db", "strength")}})
        nd = S.song_dir(new)
        report["seconds"] = round(time.time() - t0, 1)
        report["song_id"] = new
        S.write_json(os.path.join(nd, "refmatch.json"), report)
        S.write_json(os.path.join(nd, "meters.json"), mres["meters"])
        job.result = dict(report, song=new, curves="/api/x/mixpro/ref-curves?song=" + new)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------- 3. stereo

def stereo_report(m):
    o = m["octave"]
    bands = []
    for i, n in enumerate(o["names"]):
        bands.append({"name": n, "hz": o["centers"][i], "level_db": o["level_db"][i], "width_db": o["width_db"][i],
                      "mono_loss_db": o["mono_loss_db"][i], "corr": o["corr"][i]})
    lv = [b["level_db"] for b in bands if b["level_db"] is not None]
    top = max(lv) if lv else 0.0
    warn = []
    low = [b for b in bands if b["hz"] <= 125 and b["level_db"] is not None and b["level_db"] > top - 30]
    lowc = m["corr"]["low_mean"]
    if lowc is not None and lowc < 0.5:
        warn.append({"id": "bass-phase", "level": "bad", "text": "Low end (below 120 Hz) correlation is %.2f: the bass "
                     "partly cancels in mono. Make the low end mono." % lowc})
    elif [b for b in low if b["width_db"] is not None and b["width_db"] > -12]:
        warn.append({"id": "bass-wide", "level": "warn", "text": "The low end is wide (side within 12 dB of mid below "
                     "125 Hz): it wastes headroom and shifts on mono systems. Mono below 120 Hz is the usual fix."})
    for b in bands:
        if b["level_db"] is not None and b["level_db"] > top - 40 and b["mono_loss_db"] is not None \
                and b["mono_loss_db"] < -3.0:
            warn.append({"id": "mono-loss-%s" % b["name"], "level": "bad" if b["mono_loss_db"] < -6 else "warn",
                         "text": "%s Hz loses %.1f dB in mono (more than an uncorrelated signal would): parts of it are "
                                 "out of phase." % (b["name"], -b["mono_loss_db"])})
    if m["corr"].get("min") is not None and m["corr"]["min"] < -0.2:
        warn.append({"id": "corr-dips", "level": "warn", "text": "Correlation dips to %.2f at times: check those "
                     "moments in mono." % m["corr"]["min"]})
    sm = m.get("side_mid_db")
    if sm is not None and sm < -18:
        warn.append({"id": "narrow", "level": "info", "text": "Very narrow image (side %.1f dB under mid): nearly mono. "
                     "A little width (110-130 %%) would open it up." % -sm})
    elif sm is not None and sm > -4:
        warn.append({"id": "wide", "level": "warn", "text": "Very wide image (side only %.1f dB under mid): it will "
                     "lose body in mono." % -sm})
    # suggestion for stereo-fix
    sug = {"mono_below": MONO_HZ_DEFAULT if any(w["id"].startswith("bass") for w in warn) else 0,
           "width": 115 if (sm is not None and sm < -12) else (90 if (sm is not None and sm > -4) else 100)}
    po = [10 ** (b["level_db"] / 10.0) for b in bands if b["level_db"] is not None]
    pm = [10 ** ((b["level_db"] + b["mono_loss_db"]) / 10.0) for b in bands
          if b["level_db"] is not None and b["mono_loss_db"] is not None]
    total = round(10 * math.log10(sum(pm) / sum(po)), 2) if po and pm else None
    return {"corr": m["corr"], "bands": bands, "side_mid_db": sm, "mono_loss_db": total, "warnings": warn,
            "suggest": sug, "ok": not [w for w in warn if w["level"] in ("bad", "warn")]}


def get_stereo(q):
    sid = q.get("song") or ""
    m = song_measure(sid)
    r = stereo_report(m)
    r["song"] = sid
    return r


def _brief(r):
    return {"side_mid_db": r["side_mid_db"], "corr_mean": r["corr"]["mean"], "low_corr": r["corr"]["low_mean"],
            "low_corr_min": r["corr"]["low_min"], "mono_loss_db": r["mono_loss_db"],
            "width_db": [b["width_db"] for b in r["bands"]], "band_mono_loss_db": [b["mono_loss_db"] for b in r["bands"]],
            "band_names": [b["name"] for b in r["bands"]], "warnings": [w["id"] for w in r["warnings"]]}


def job_stereo_fix(job):
    p = job.params
    sid = p.get("song") or ""
    d, pm, wav = _song(sid)
    mono_below = int(_num(p, "mono_below", MONO_HZ_DEFAULT, 0, 300))
    if 0 < mono_below < 40:
        raise ValueError("mono_below must be 0 (off) or 40-300 Hz")
    width = _num(p, "width", 100, 0, 200) / 100.0
    if mono_below == 0 and abs(width - 1.0) < 1e-6:
        raise ValueError("nothing to do: set mono_below and/or a width other than 100")
    preset = _preset(p)
    dur = S.audiolab.duration(wav)
    _tracker(job, [["Measuring", 3 + dur * 0.02, "__measured__"], ["Rebuilding the image", 3 + dur * 0.03, "__ms__"],
                   ["Mastering", 8 + dur * 0.2, "__mastered__"], ["Checking", 3 + dur * 0.03, None]])
    t0 = time.time()
    work = _work(job)
    try:
        before = stereo_report(song_measure(sid, job))
        lufs = _lufs(wav)
        _step(job, "__measured__")
        fixed = os.path.join(work, "ms.wav")
        fc = "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,aresample=48000,volume=%.2fdB[in];" % HEADROOM_DB
        fc += ms_graph(mono_below, width, MONO_HZ_DEFAULT, inp="in", out="out")
        _ff(["-y", "-i", wav, "-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_f32le", fixed], "rebuilding the image")
        _step(job, "__ms__")
        job.detail = "mastering"
        out = os.path.join(work, "stereo.wav")
        mres, msum = _master(fixed, out, preset, _target(p, lufs))
        _step(job, "__mastered__")
        after = stereo_report(measure(out, None, job))
        # the mid channel is untouched: mono fold-downs of parent and fix should null (up to the master gain)
        what = []
        if mono_below:
            what.append("mono below %d Hz" % mono_below)
        if abs(width - 1) > 1e-6:
            what.append("width %d%%" % round(width * 100))
        note = "stereo fix: %s; %s master at %.1f LUFS" % (", ".join(what), preset, msum["target"])
        report = {"mono_below": mono_below, "width": round(width * 100), "before": _brief(before),
                  "after": _brief(after), "master": msum, "lufs_before": lufs}
        new = _derive(job, sid, pm, out, "stereo fixed", "stereo-fix", note,
                      {"stereo_fix": {"mono_below": mono_below, "width": round(width * 100)}})
        nd = S.song_dir(new)
        S.write_json(os.path.join(nd, "meters.json"), mres["meters"])
        report["seconds"] = round(time.time() - t0, 1)
        S.write_json(os.path.join(nd, "stereo-fix.json"), report)
        job.result = dict(report, song=new, parent=sid)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------- 4. restore

def _apollo():
    return os.path.join(S.MODELS, APOLLO)


def chunk_plan(n, rate, chunk_s=APOLLO_CHUNK_S, overlap_s=APOLLO_OVERLAP_S, min_tail_s=3.0):
    """[(start, length)] in samples: neighbours overlap by overlap_s; a short tail is folded into the last part."""
    c, o, tail = int(round(chunk_s * rate)), int(round(overlap_s * rate)), int(round(min_tail_s * rate))
    out, s = [], 0
    while n - s > c + tail:
        out.append((s, c))
        s += c - o
    out.append((s, n - s))
    return out


def _nsamples(path):
    r = subprocess.run([S.audiolab.FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=duration_ts", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        raise RuntimeError("could not read the length of %s" % os.path.basename(path))


def run_apollo(job, src, out, work, log_path):
    """Restore src (44.1 kHz stereo) -> out. The song is cut into overlapping parts that run as one request sequence
    (one model load) and are crossfaded back together: whole-file inference reserved a 15 GB workspace for 94 s."""
    n = _nsamples(src)
    plan = chunk_plan(n, APOLLO_RATE)
    seq = []
    for i, (st, ln) in enumerate(plan):
        f = os.path.join(work, "part%03d.wav" % i)
        _ff(["-y", "-i", src, "-af", "atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS" % (st, st + ln),
             "-c:a", "pcm_f32le", f], "cutting parts")
        seq.append({"id": "p%03d" % i, "audio": f})
    sp = os.path.join(work, "sequence.json")
    S.write_json(sp, seq)
    gen = os.path.join(work, "gen")
    os.makedirs(gen, exist_ok=True)
    S.run_cli(job, S.tool_args("apollo", _apollo(), "s2s") + ["--request-sequence", sp, "--out-dir", gen,
                                                               "--out-format", "float32"], "Restoring", log_path)
    files = []
    for i in range(len(plan)):
        f = os.path.join(gen, "p%03d.wav" % i)
        if not os.path.exists(f):
            raise RuntimeError("the restoration model wrote no audio for part %d" % (i + 1))
        files.append(f)
    args, parts = [], []
    for i, (f, (_, ln)) in enumerate(zip(files, plan)):
        args += ["-i", f]
        parts.append("[%d:a]apad=whole_len=%d,atrim=end_sample=%d[c%d]" % (i, ln, ln, i))
    last = "c0"
    ov = int(round(APOLLO_OVERLAP_S * APOLLO_RATE))
    for i in range(1, len(files)):
        parts.append("[%s][c%d]acrossfade=ns=%d:c1=tri:c2=tri[x%d]" % (last, i, ov, i))
        last = "x%d" % i
    parts.append("[%s]apad=whole_len=%d,atrim=end_sample=%d[out]" % (last, n, n))
    _ff(["-y"] + args + ["-filter_complex", ";".join(parts), "-map", "[out]", "-c:a", "pcm_f32le", out],
        "joining the parts")
    return len(plan)


def hf_summary(m):
    h = m.get("hf") or {}
    return {"above_10k_db": h.get("above_10k_db"), "above_16k_db": h.get("above_16k_db"),
            "flatness_6_16k": h.get("flatness_6_16k"), "cutoff_hz": h.get("cutoff_hz"), "crest_db": m.get("crest_db"),
            "side_mid_db": m.get("side_mid_db")}


def job_restore(job):
    p = job.params
    sid = p.get("song") or ""
    d, pm, wav = _song(sid)
    amount = _num(p, "amount", 1.0, 0.05, 1.0)
    preset = _preset(p)
    if not os.path.exists(_apollo()):
        raise RuntimeError("the restoration model is not installed (audiocpp_model_manager install apollo_orig)")
    dur = S.audiolab.duration(wav)
    _tracker(job, [["Preparing", 3 + dur * 0.02, "__prepared__"],
                   ["Restoring", APOLLO_LOAD_S + dur * APOLLO_RTF, "__run_end__ Restoring"],
                   ["Mastering", 8 + dur * 0.2, "__mastered__"], ["Measuring", 5 + dur * 0.06, None]])
    t0 = time.time()
    work = _work(job)
    log_path = os.path.join(_sdir(sid), "restore.log")
    if os.path.exists(log_path):
        os.remove(log_path)
    try:
        before = song_measure(sid, job)
        lufs = _lufs(wav)
        src = os.path.join(work, "in44.wav")
        _ff(["-y", "-i", wav, "-ar", str(APOLLO_RATE), "-ac", "2", "-c:a", "pcm_f32le", src], "decoding the song")
        _step(job, "__prepared__")
        rest = os.path.join(work, "restored44.wav")
        t1 = time.time()
        run_apollo(job, src, rest, work, log_path)
        model_s = time.time() - t1
        if not os.path.exists(rest):
            raise RuntimeError("the restoration model wrote no audio")
        job.detail = "checking alignment"
        nl = null_test(src, rest, job, work)
        lag = nl["lag_samples"]
        blend = os.path.join(work, "blend.wav")
        shift = ("atrim=start_sample=%d,asetpts=PTS-STARTPTS," % lag) if lag > 0 else \
            ("adelay=%dS:all=1," % -lag if lag < 0 else "")
        fc = ("[1:a]%sapad[r];[0:a]volume=%.4f[dry];[r]volume=%.4f[wet];[dry][wet]amix=inputs=2:normalize=0:"
              "duration=first,volume=%.2fdB[out]" % (shift, 1.0 - amount, amount, HEADROOM_DB))
        _ff(["-y", "-i", src, "-i", rest, "-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_f32le", blend],
            "blending")
        job.detail = "mastering"
        out = os.path.join(work, "restored.wav")
        mres, msum = _master(blend, out, preset, _target(p, lufs))
        _step(job, "__mastered__")
        job.detail = "measuring"
        after = measure(out, None, job)
        report = {"amount": amount, "before": hf_summary(before), "after": hf_summary(after),
                  "null": {"db": nl["null_db"], "fit_db": nl["null_fit_db"], "fit_gain_db": nl["fit_gain_db"],
                           "lag_ms": nl["lag_ms"], "band_names": nl["band_names"], "band_db": nl["band_null_db"]},
                  "model_seconds": round(model_s, 1), "rtf": round(model_s / dur, 3) if dur else None,
                  "master": msum, "lufs_before": lufs,
                  "chunk": {"seconds": APOLLO_CHUNK_S, "overlap": APOLLO_OVERLAP_S}}
        note = "restored with Apollo (amount %.2f); %s master at %.1f LUFS" % (amount, preset, msum["target"])
        new = _derive(job, sid, pm, out, "restored", "restore", note, {"restore": {"amount": amount}},
                      tools=("apollo",))
        nd = S.song_dir(new)
        S.write_json(os.path.join(nd, "meters.json"), mres["meters"])
        report["seconds"] = round(time.time() - t0, 1)
        S.write_json(os.path.join(nd, "restore.json"), report)
        job.result = dict(report, song=new, parent=sid)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def get_restore_info(q):
    """The stored restore report of a version made by `restore` ({} when there is none)."""
    d, meta, wav = _song(q.get("song") or "")
    return S.read_json(os.path.join(d, "restore.json"), {}) or {}


# ---------------------------------------------------------------------------------------------------- caps

def CAPS():
    ap = os.path.exists(_apollo())
    uv = bool(uv_bin())
    return {"installed": uv,
            "models": {"apollo": {"installed": ap, "job": "restore", "file": APOLLO, "name": "Restore (codec clean-up)",
                                  "used_for": "repairs codec artefacts and smeared highs (44.1 kHz in and out)",
                                  "license": "see the Apollo model card (not independently verified): check it before "
                                             "selling a restored track",
                                  "install": "audiocpp_model_manager install apollo_orig"},
                       "meters": {"installed": uv, "model": "uv + numpy meters (tools/mixpro_dsp.py)",
                                  "license": "BSD (numpy), MIT/Apache-2.0 (uv)", "install": "brew install uv"}},
            "license": "Mixer, reference match and stereo fix use ffmpeg only. Restore uses Apollo: recorded in the "
                       "song's tools_used.",
            "features": {"mixer": uv, "ref-match": uv, "stereo": uv, "stereo-fix": uv, "restore": ap and uv},
            "mixer": {"stems": STEMS, "gain_db": [GAIN_MIN, GAIN_MAX], "pan": [-1, 1],
                      "pan_law": "Web Audio StereoPannerNode (balance law for stereo stems)", "headroom_db": HEADROOM_DB},
            "ref-match": {"max_db": {"default": EQ_CAP_DB, "max": EQ_CAP_MAX}, "strength": {"default": 1.0},
                          "bands": "28 third-octave bands, 31.5 Hz - 16 kHz", "width_cap_db": WIDTH_CAP_DB},
            "stereo-fix": {"mono_below": {"default": MONO_HZ_DEFAULT, "min": 40, "max": 300, "off": 0},
                           "width": {"default": 100, "min": 0, "max": 200, "unit": "percent of side level"}},
            "restore": {"installed": ap, "seconds_per_audio_second": APOLLO_RTF, "amount": {"default": 1.0},
                        "limits": "works at 44.1 kHz in %g s parts (about 1.5 GB of GPU memory each). Made for "
                                  "codec-damaged audio (MP3/YouTube rips): it refills the top octave there. On a clean "
                                  "render it acts as a de-noiser and takes a little air off" % APOLLO_CHUNK_S}}


JOBS = {"mix-prepare": job_mix_prepare, "mix-bounce": job_mix_bounce, "ref-match": job_ref_match,
        "stereo-fix": job_stereo_fix, "restore": job_restore}
GET = {"mixer": get_mixer, "ref-curves": get_ref_curves, "stereo": get_stereo, "restore-info": get_restore_info}
POST = {"mixer-save": post_mixer_save}
