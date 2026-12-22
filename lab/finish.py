"""Finishing tools: "air" adds generated highs above a crossover (the mix below it stays untouched), and "extract"
pulls one described sound ("just the sitar") out of a song as an extra stem. Contract: docs/LAB.md section 8;
how-to and measurements: docs/lab/finish.md."""
import json, math, os, re, shutil, subprocess, time

S = None

SR_FILE = os.path.join("UniverSR-GGUF", "universr-audio-orig.gguf")
SAM_FILE = os.path.join("SAM-Audio-GGUF", "sam-audio-base-q8_0.gguf")

# ---- air ----------------------------------------------------------------------------------------------------------
# The model regenerates everything above half of `input_sample_rate`, so the rate is picked to sit at or below the
# crossover: a 9 kHz crossover feeds it an 8 kHz-wide copy (rate 16000); 12 kHz and up uses rate 24000.
SR_RATES = (8000, 12000, 16000, 24000)
# Measured on this Mac against a real full-band clip (docs/lab/finish.md): rk4 x 2 steps without guidance matched the
# true highs best (log-spectral distance 1.36) at half the cost of the default sampler; every Euler setting was dull.
SR_OPTS = {"sampler_mode": "rk4", "num_inference_steps": "2", "guidance_scale": "0"}
SR_RTF = 2.9            # seconds of compute per second of mono audio (measured, M5 Air)
SR_LOAD_S = 5.0
CHUNK_S, OVERLAP_S, MIN_TAIL_S = 15.0, 0.5, 2.0
XO_MIN, XO_MAX, XO_DEFAULT = 6000, 16000, 9000
FIR = "wfunc=bharris:delay=0.01"   # 961-tap linear-phase FIR at 48 kHz: 480 samples of delay, about 400 Hz transition
FIR_DELAY = 480
GUARD_HZ = 250          # the high-pass corner sits this far above the crossover, so its transition ends at the crossover
NULL_LIMIT_DB = -40.0
SIDE_MONO_DB = -15.0    # side this far under mid above 2 kHz: the top end is centred, so one mid pass is enough
AIR_NOTE = "Highs above %.1f kHz generated with UniverSR (amount %.2f); the mix below the crossover is the original."

# ---- extract ------------------------------------------------------------------------------------------------------
SAM_RTF = 1.3           # seconds of compute per second of audio (measured, M5 Air; docs/lab/finish.md)
SAM_LOAD_S = 8.0
SAM_CHUNK_S, SAM_OVERLAP_S, SAM_MIN_TAIL_S = 30.0, 1.0, 5.0
INDEX = "extracts.json"


def register(studio):
    global S
    S = studio


def _model(rel):
    return os.path.join(S.MODELS, rel)


def CAPS():
    sr, sam = os.path.exists(_model(SR_FILE)), os.path.exists(_model(SAM_FILE))
    return {"installed": sr and sam,
            "models": {
                "universr": {"installed": sr, "job": "air", "name": "Air (high-frequency restoration)", "file": SR_FILE,
                             "used_for": "adds the missing top octave", "license": "see the UniverSR model card "
                             "(not independently verified): check it before selling a track that uses it",
                             "install": "audiocpp_model_manager install universr_audio_orig"},
                "sam_audio": {"installed": sam, "job": "extract", "name": "Pull out a sound (described separation)",
                              "file": SAM_FILE, "used_for": "extracts a described sound as a stem",
                              "license": "Meta SAM License "
                              "(the bundled T5 text encoder keeps its own licence): check it before selling an "
                              "extracted stem", "install": "audiocpp_model_manager install sam_audio_base_q8_0"}},
            "license": "UniverSR: see model card. SAM Audio: Meta SAM License. Both are recorded in the song's "
                       "tools_used so the rights panel shows them.",
            "air": {"installed": sr, "crossover_hz": {"min": XO_MIN, "max": XO_MAX, "default": XO_DEFAULT},
                    "amount": {"min": 0.05, "max": 1.0, "default": 0.5, "meaning": "0.5 adds the highs at the level the "
                               "model predicts; 1.0 is 6 dB hotter"},
                    "stereo": ["auto", "lr", "mid"], "seconds_per_audio_second": SR_RTF,
                    "limits": "about %.0f s of compute per second of song for a centred top end, twice that for a wide "
                              "one; generated highs are cached per song, so a second amount is quick" % SR_RTF},
            "extract": {"installed": sam, "seconds_per_audio_second": SAM_RTF, "output": "mono 48 kHz stem + residual",
                        "limits": "one described sound per run; the stem is mono. Broad descriptions work (vocals, drums, "
                                  "bass, piano); fine ones (hi-hat, sitar, a pad) often return a neighbour or silence"}}


# ---- small ffmpeg helpers -------------------------------------------------------------------------------------------

def _ff(args, what, timeout=1800):
    r = S.audiolab._run(args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (what, r.stderr[-500:]))
    return r


def _rms(path, af=None, inputs=None, fc=None):
    """RMS level in dB of a file after a filter chain (None when silent)."""
    if fc:
        args = list(inputs) + ["-filter_complex", fc + ",astats=measure_perchannel=none", "-f", "null", "-"]
    else:
        args = ["-i", path, "-af", (af + "," if af else "") + "astats=measure_perchannel=none", "-f", "null", "-"]
    err = S.audiolab._run(args).stderr
    m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
    return None if (not m or m.group(1) == "-inf") else float(m.group(1))


def _nsamples(path):
    r = subprocess.run([S.audiolab.FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=duration_ts", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        raise RuntimeError("could not read the length of %s" % os.path.basename(path))


def hp_filter(xo):
    """Brick-wall high-pass whose transition band ends at the crossover (nothing below it gets through)."""
    return "firequalizer=gain='if(lt(f,%d),-200,0)':%s" % (int(xo) + GUARD_HZ, FIR)


def lp_filter(xo):
    """Measurement low-pass for the null test: everything up to the crossover."""
    return "firequalizer=gain='if(gt(f,%d),-200,0)':%s" % (int(xo), FIR)


def pick_rate(xo):
    """Largest model input rate whose bandwidth (rate / 2) does not reach above the crossover."""
    ok = [r for r in SR_RATES if r / 2.0 <= xo]
    return max(ok) if ok else SR_RATES[0]


def chunk_plan(n, rate, chunk_s=CHUNK_S, overlap_s=OVERLAP_S, min_tail_s=MIN_TAIL_S):
    """[(start, length)] in samples: neighbours overlap by overlap_s; a short tail is folded into the last chunk."""
    c, o, tail = int(round(chunk_s * rate)), int(round(overlap_s * rate)), int(round(min_tail_s * rate))
    out, s = [], 0
    while n - s > c + tail:
        out.append((s, c))
        s += c - o
    out.append((s, n - s))
    return out


def amount_gain_db(amount):
    """0.5 = the level the model predicts, 1.0 = +6 dB, 0.25 = -6 dB."""
    return 20.0 * math.log10(2.0 * amount)


def slugify(text, limit=40):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:limit].strip("-")
    return s


def parse_anchors(raw):
    """[["+", 0.5, 2.0], ["-", 3, 4]] (or the same as a JSON string) -> validated list, or None."""
    if raw in (None, "", []):
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ValueError('anchors must look like [["+", 0.5, 2.0], ["-", 3.0, 4.0]]')
    out = []
    for a in raw:
        if not (isinstance(a, (list, tuple)) and len(a) == 3 and a[0] in ("+", "-")):
            raise ValueError('each anchor is ["+" or "-", start seconds, end seconds]')
        try:
            t0, t1 = float(a[1]), float(a[2])
        except (TypeError, ValueError):
            raise ValueError("anchor times must be numbers")
        if not (0 <= t0 < t1):
            raise ValueError("anchor needs 0 <= start < end")
        out.append([a[0], round(t0, 3), round(t1, 3)])
    return out or None


def _stitch(files, lengths, overlap, curve, out, post=None, what="joining the parts"):
    """Join chunk renders whose neighbours overlap by `overlap` samples into one float WAV. Each part is first padded or
    cut to its planned length (the engines round to their own frame size), then crossfaded across the overlap."""
    args, parts = [], []
    for i, (f, n) in enumerate(zip(files, lengths)):
        args += ["-i", f]
        parts.append("[%d:a]apad=whole_len=%d,atrim=end_sample=%d[c%d]" % (i, n, n, i))
    last = "c0"
    for i in range(1, len(files)):
        parts.append("[%s][c%d]acrossfade=ns=%d:c1=%s:c2=%s[x%d]" % (last, i, overlap, curve, curve, i))
        last = "x%d" % i
    parts.append("[%s]%s[out]" % (last, post or "anull"))
    _ff(["-y"] + args + ["-filter_complex", ";".join(parts), "-map", "[out]", "-c:a", "pcm_f32le", out], what)
    return out


def _tracker(job, plan, label, total):
    """Stage tracker that also shows which part of a multi-request engine run is being worked on."""
    class Parts(S.Tracker):
        def line(self, text):
            m = re.match(r"request_index=(\d+)", text)      # printed when part N is done
            if m and self.total and int(m.group(1)) + 1 < self.total:
                job.detail = "%s · part %d of %d" % (label, int(m.group(1)) + 2, self.total)
            elif text.startswith("mode=") and self.total:
                job.detail = "%s · part 1 of %d" % (label, self.total)
            S.Tracker.line(self, text)
    t = Parts(job, plan)
    t.total = total
    return t


def _bands(path, pre=None):
    """Same band meter as audiolab.bands, optionally after a pre-filter (used for the mono fold-down)."""
    out = []
    for lo, hi in S.audiolab.BANDS:
        af = "highpass=f=%d:p=2,highpass=f=%d:p=2,lowpass=f=%d:p=2,lowpass=f=%d:p=2" % (lo, lo, hi, hi)
        v = _rms(path, (pre + "," if pre else "") + af)
        out.append(None if v is None else round(v, 1))
    return out


def _phase(path, af):
    """Mean stereo correlation (-1..1) after a filter chain."""
    err = S.audiolab._run(["-i", path, "-af", af + ",aphasemeter=video=0,ametadata=mode=print:key=lavfi.aphasemeter.phase",
                           "-f", "null", "-"]).stderr
    vals = [float(x) for x in re.findall(r"lavfi\.aphasemeter\.phase=(-?[\d.]+)", err)]
    return round(sum(vals) / len(vals), 3) if vals else None


PROFILE_S, ACTIVE_DB = 5.0, -50.0


def _profile(path, step_s=PROFILE_S, rate=48000):
    """RMS level in dB per step_s window (None where silent): shows where in the song a stem actually has sound."""
    err = S.audiolab._run(["-i", path, "-af", "aresample=%d,asetnsamples=n=%d,astats=metadata=1:reset=1:measure_perchannel=none,"
                           "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level" % (rate, int(step_s * rate)),
                           "-f", "null", "-"]).stderr
    out = []
    for v in re.findall(r"RMS_level=(-?[\d.]+|-inf)", err):
        out.append(None if v == "-inf" or float(v) < -90 else round(float(v), 1))
    return out


def activity(profile, step_s=PROFILE_S, floor=ACTIVE_DB):
    """-> {"active_share": fraction of windows above floor, "active_from": first such time in s, or None}"""
    on = [i for i, v in enumerate(profile or []) if v is not None and v > floor]
    return {"active_share": round(len(on) / float(len(profile)), 2) if profile else 0.0,
            "active_from": on[0] * step_s if on else None}


def _delta(a, b):
    return None if (a is None or b is None) else round(b - a, 1)


def _add_tool(d, key):
    """Record a tool on the song (read-modify-write of meta.json touching only tools_used)."""
    mp = os.path.join(d, "meta.json")
    meta = S.read_json(mp)
    if meta is not None and key not in (meta.get("tools_used") or []):
        meta["tools_used"] = (meta.get("tools_used") or []) + [key]
        S.write_json(mp, meta)


# ---- air ----------------------------------------------------------------------------------------------------------

def null_test(mix, orig, xo, gain_db=0.0):
    """How much of (mix - orig) lies below the crossover, relative to the original below the crossover (dB).
    gain_db compares against a level-shifted original (used after mastering)."""
    lp = lp_filter(xo)
    diff = _rms(None, inputs=["-i", mix, "-i", orig],
                fc="[1:a]volume=%.4fdB,volume=-1[n];[0:a][n]amix=inputs=2:normalize=0:duration=shortest,%s" % (gain_db, lp))
    ref = _rms(orig, lp)
    if ref is None:
        return None
    return round((diff if diff is not None else -200.0) - (ref + gain_db), 1)


def _stereo_mode(orig, want):
    if want in ("lr", "mid"):
        return want, None
    mid = _rms(orig, "highpass=f=2000:p=2,pan=mono|c0=0.5*c0+0.5*c1")
    side = _rms(orig, "highpass=f=2000:p=2,pan=mono|c0=0.5*c0-0.5*c1")
    rel = None if mid is None else round((side if side is not None else -200.0) - mid, 1)
    return ("mid" if (rel is None or rel < SIDE_MONO_DB) else "lr"), rel


def _generate_highs(job, src48, work, rate, mode, seed, log_path, n48):
    """Run the model over overlapping chunks of each channel in one session; returns {channel: stitched 48 kHz WAV}."""
    chans = {"mid": [("M", "pan=mono|c0=0.5*c0+0.5*c1")],
             "lr": [("L", "pan=mono|c0=c0"), ("R", "pan=mono|c0=c1")]}[mode]
    up = 48000 // rate
    seq, plans = [], {}
    gen = os.path.join(work, "gen")
    os.makedirs(gen, exist_ok=True)
    for ch, pan in chans:
        low = os.path.join(work, "low%s.wav" % ch)
        _ff(["-y", "-i", src48, "-af", pan, "-ar", str(rate), "-c:a", "pcm_s24le", low], "band-limiting")
        plan = chunk_plan(_nsamples(low), rate)
        plans[ch] = plan
        for i, (s, n) in enumerate(plan):
            f = os.path.join(work, "in%s%03d.wav" % (ch, i))
            _ff(["-y", "-i", low, "-af", "atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS" % (s, s + n),
                 "-c:a", "pcm_s24le", f], "cutting parts")
            seq.append({"id": "%s%03d" % (ch, i), "audio": f,
                        "options": dict(SR_OPTS, input_sample_rate=str(rate), seed=str(seed))})
    seq_path = os.path.join(work, "sequence.json")
    S.write_json(seq_path, seq)
    job.tracker.total = len(seq)
    S.run_cli(job, S.tool_args("universr", _model(SR_FILE), "s2s") + ["--request-sequence", seq_path, "--out-dir", gen,
                                                                      "--out-format", "pcm24"], "Generating highs", log_path)
    out = {}
    for ch, _ in chans:
        files = [os.path.join(gen, "%s%03d.wav" % (ch, i)) for i in range(len(plans[ch]))]
        missing = [f for f in files if not os.path.exists(f)]
        if missing:
            raise RuntimeError("the engine wrote no audio for %s" % os.path.basename(missing[0]))
        # equal-power crossfade: the generated highs of two neighbouring parts are not phase-coherent
        out[ch] = _stitch(files, [n * up for _, n in plans[ch]], int(OVERLAP_S * 48000), "qsin",
                          os.path.join(work, "gen%s.wav" % ch),
                          post="apad=whole_len=%d,atrim=end_sample=%d" % (n48, n48), what="joining the generated parts")
    return out


def blend(orig, full, mode, xo, rate, amount, mix, work):
    """orig (48 kHz stereo float) + the part of the generated channels above the crossover -> mix (float WAV).
    Each generated channel is first level-matched to the original in the band both share. Returns
    (match dB per channel, levels above the crossover per channel, added gain dB)."""
    chans = ["M"] if mode == "mid" else ["L", "R"]
    shared = "highpass=f=2000:p=2,lowpass=f=%d:p=2" % int(rate / 2 * 0.85)
    pans = {"M": "pan=mono|c0=0.5*c0+0.5*c1", "L": "pan=mono|c0=c0", "R": "pan=mono|c0=c1"}
    hp = hp_filter(xo)
    highs, match, natural = {}, {}, {}
    for ch in chans:
        o_db, g_db = _rms(orig, pans[ch] + "," + shared), _rms(full[ch], shared)
        match[ch] = round(o_db - g_db, 2) if (o_db is not None and g_db is not None) else 0.0
        if abs(match[ch]) > 6:
            raise RuntimeError("the generated audio does not line up with the song (level differs by %.1f dB)" % match[ch])
        highs[ch] = os.path.join(work, "hp%s.wav" % ch)
        _ff(["-y", "-i", full[ch], "-af", "%s,atrim=start_sample=%d,asetpts=PTS-STARTPTS" % (hp, FIR_DELAY),
             "-c:a", "pcm_f32le", highs[ch]], "filtering the highs")
        o_hf, g_hf = _rms(orig, pans[ch] + "," + hp), _rms(highs[ch])
        natural[ch] = {"song_db": None if o_hf is None else round(o_hf, 1),
                       "generated_db": None if g_hf is None else round(g_hf + match[ch], 1)}
    gain = amount_gain_db(amount)
    if mode == "mid":
        fc = "[1:a]volume=%.3fdB,pan=stereo|c0=c0|c1=c0[h]" % (gain + match["M"])
        ins = ["-i", orig, "-i", highs["M"]]
    else:
        fc = ("[1:a]volume=%.3fdB[l];[2:a]volume=%.3fdB[r];[l][r]join=inputs=2:channel_layout=stereo[h]"
              % (gain + match["L"], gain + match["R"]))
        ins = ["-i", orig, "-i", highs["L"], "-i", highs["R"]]
    _ff(["-y"] + ins + ["-filter_complex", fc + ";[0:a][h]amix=inputs=2:normalize=0:duration=first[out]",
                        "-map", "[out]", "-c:a", "pcm_f32le", mix], "adding the highs")
    return match, natural, gain


def _cache_paths(d, rate, mode, seed):
    cd = os.path.join(d, "air-cache")
    base = os.path.join(cd, "highs-%d-%s-s%d" % (rate, mode, seed))
    return cd, base + ".flac", base + ".json"


def job_air(job):
    p = job.params
    sid = p.get("song") or ""
    d, pm, _, _ = S.load_song(sid)
    src = os.path.join(d, "song.wav")
    if not os.path.exists(src):
        raise ValueError("this song has no audio")
    try:
        amount = float(p.get("amount", 0.5))
        xo = int(float(p.get("crossover_hz") or XO_DEFAULT))
        seed = int(p.get("seed", 42))
    except (TypeError, ValueError):
        raise ValueError("amount, crossover_hz and seed must be numbers")
    if not (0 < amount <= 1):
        raise ValueError("amount must be above 0 and at most 1")
    if not (XO_MIN <= xo <= XO_MAX):
        raise ValueError("crossover_hz must be between %d and %d" % (XO_MIN, XO_MAX))
    want = (p.get("stereo") or "auto").lower()
    if want not in ("auto", "lr", "mid"):
        raise ValueError("stereo must be auto, lr or mid")
    preset = p.get("preset") or "transparent"
    if preset not in S.audiolab.PRESETS:
        raise ValueError("unknown mastering preset: %s" % preset)
    if not os.path.exists(_model(SR_FILE)):
        raise RuntimeError("the high-frequency model is not installed (audiocpp_model_manager install universr_audio_orig)")
    rate = pick_rate(xo)
    dur = S.audiolab.duration(src)
    t_start = time.time()
    work = os.path.join(S.SONGS, ".work-" + job.id)
    os.makedirs(work, exist_ok=True)
    log_path = os.path.join(d, "air.log")
    if os.path.exists(log_path):
        os.remove(log_path)
    try:
        orig = os.path.join(work, "orig.wav")
        _ff(["-y", "-i", src, "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le", orig], "decoding the song")
        n48 = _nsamples(orig)
        mode, side_rel = _stereo_mode(orig, want)
        cdir, cflac, cjson = _cache_paths(d, rate, mode, seed)
        st = os.stat(src)
        key = {"size": st.st_size, "mtime": int(st.st_mtime), "rate": rate, "mode": mode, "seed": seed, "opts": SR_OPTS,
               "chunk": [CHUNK_S, OVERLAP_S]}
        cached = os.path.exists(cflac) and (S.read_json(cjson, {}) or {}).get("key") == key
        passes = 1 if mode == "mid" else 2
        gen_s = 0 if cached else SR_LOAD_S + dur * passes * SR_RTF
        job.tracker = _tracker(job, [["Preparing", 4, "__prepared__"],
                                     ["Generating highs", max(1, gen_s), "__run_end__ Generating highs"],
                                     ["Blending", 6 + dur * 0.06, "__blended__"],
                                     ["Mastering and measuring", 12 + dur * 0.25, None]], "Generating highs", 0)
        job.tracker.line("__prepared__")
        if job.cancel:
            raise S.Cancelled()
        chans = ["M"] if mode == "mid" else ["L", "R"]
        gen_seconds = 0.0
        if cached:
            job.detail = "using the highs generated earlier"
            full = {}
            for i, ch in enumerate(chans):
                full[ch] = os.path.join(work, "gen%s.wav" % ch)
                _ff(["-y", "-i", cflac, "-af", "pan=mono|c0=c%d,apad=whole_len=%d,atrim=end_sample=%d" % (i, n48, n48),
                     "-c:a", "pcm_f32le", full[ch]], "reading the cached highs")
        else:
            t0 = time.time()
            full = _generate_highs(job, orig, work, rate, mode, seed, log_path, n48)
            gen_seconds = time.time() - t0
            os.makedirs(cdir, exist_ok=True)
            if len(chans) == 2:
                _ff(["-y", "-i", full["L"], "-i", full["R"], "-filter_complex",
                     "[0:a][1:a]join=inputs=2:channel_layout=stereo[o]", "-map", "[o]", "-c:a", "flac", "-sample_fmt", "s32",
                     cflac], "caching the highs")
            else:
                _ff(["-y", "-i", full["M"], "-c:a", "flac", "-sample_fmt", "s32", cflac], "caching the highs")
            S.write_json(cjson, {"key": key, "created": time.time(), "seconds": round(gen_seconds, 1)})
        job.tracker.line("__run_end__ Generating highs")
        if job.cancel:
            raise S.Cancelled()

        job.detail = "blending above %.1f kHz" % (xo / 1000.0)
        mix = os.path.join(work, "mix.wav")
        match, natural, gain = blend(orig, full, mode, xo, rate, amount, mix, work)
        hp = hp_filter(xo)
        null_db = null_test(mix, orig, xo)
        if null_db is None or null_db > NULL_LIMIT_DB:
            raise RuntimeError("null test failed: the mix below %d Hz changed (%s dB, limit %.0f dB)" % (xo, null_db, NULL_LIMIT_DB))
        job.tracker.line("__blended__")
        if job.cancel:
            raise S.Cancelled()

        job.detail = "mastering"
        before_l = S.audiolab.loudness(orig)
        target = p.get("target")
        if target in (None, ""):
            target = before_l["i"] if before_l["i"] is not None else -14.0
        out = os.path.join(work, "air.wav")
        mres = S.audiolab.master(mix, out, preset, target, log=S.log)
        job.detail = "measuring"
        names = S.audiolab.BAND_NAMES
        b0, b_mix, b1 = S.audiolab.bands(orig), S.audiolab.bands(mix), S.audiolab.bands(out)
        fold = "pan=mono|c0=0.5*c0+0.5*c1"
        m0, m1 = _bands(orig, fold), _bands(mix, fold)
        hi = [i for i, n in enumerate(names) if n in ("Brilliance", "Air")]
        c0, c1 = S.audiolab.correlation(orig), S.audiolab.correlation(mix)
        mono = {"corr_before": c0[0], "corr_after": c1[0], "corr_min_before": c0[1], "corr_min_after": c1[1],
                "highs_corr_before": _phase(orig, hp), "highs_corr_after": _phase(mix, hp),
                "lift_in_mono_db": dict((names[i], _delta(m0[i], m1[i])) for i in hi)}
        report = {"amount": amount, "crossover_hz": xo, "model_input_rate": rate, "stereo": mode, "side_vs_mid_db": side_rel,
                  "seed": seed, "sampler": SR_OPTS, "cached_highs": bool(cached), "band_names": names,
                  "bands_before": b0, "bands_after": b1, "bands_before_master": b_mix,
                  "lift_db": dict((names[i], _delta(b0[i], b_mix[i])) for i in hi),
                  "null_db": null_db, "null_limit_db": NULL_LIMIT_DB, "null_ok": True,
                  "null_after_master_db": (null_test(out, orig, xo, mres["passes"][-1]["gain"])
                                           if preset == "transparent" else None),
                  "level_match_db": match, "highs_above_crossover": natural, "added_gain_db": round(gain, 2), "mono": mono,
                  "master": {"preset": preset, "target": mres["target"], "lufs": mres["meters"].get("lufs"),
                             "true_peak": mres["meters"].get("true_peak"), "gain": mres["passes"][-1]["gain"]},
                  "lufs_before": before_l["i"], "generate_seconds": round(gen_seconds, 1)}
        title = "%s · air" % (pm.get("title") or "song")
        extra = {"tools_used": sorted(set((pm.get("tools_used") or []) + ["universr"])),
                 "edits": [{"t": time.time(), "what": "air: highs above %.1f kHz generated with UniverSR, amount %.2f, "
                                                        "%s master at %.1f LUFS" % (xo / 1000.0, amount, preset, mres["target"])}],
                 "air": {k: report[k] for k in ("amount", "crossover_hz", "stereo", "null_db", "lift_db")}}
        if p.get("project"):
            extra["project"] = p["project"]
        new = S.derive_song(job, sid, out, title, kind="air", note=AIR_NOTE % (xo / 1000.0, amount), extra=extra)
        nd = S.song_dir(new)
        report["seconds"] = round(time.time() - t_start, 1)
        S.write_json(os.path.join(nd, "air.json"), report)
        S.write_json(os.path.join(nd, "meters.json"), mres["meters"])
        job.result = dict(report, song=new)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---- extract ------------------------------------------------------------------------------------------------------

def _index_path(d):
    return os.path.join(d, "stems", INDEX)


def get_extracts(q):
    sid = q.get("song") or ""
    d = S.song_dir(sid)
    out = []
    for e in S.read_json(_index_path(d), []) or []:
        if os.path.exists(os.path.join(d, "stems", e.get("file") or "")):
            e = dict(e, url="/files/songs/%s/stems/%s" % (sid, e["file"]))
            if e.get("residual"):
                e["residual_url"] = "/files/songs/%s/stems/%s" % (sid, e["residual"])
            out.append(e)
    return {"extracts": out}


def job_extract(job):
    p = job.params
    sid = p.get("song") or ""
    d, meta, _, _ = S.load_song(sid)
    src = os.path.join(d, "song.wav")
    if not os.path.exists(src):
        raise ValueError("this song has no audio")
    prompt = re.sub(r"\s+", " ", (p.get("prompt") or "")).strip()
    slug = slugify(prompt)
    if not slug:
        raise ValueError("describe the sound to pull out, e.g. \"sitar\"")
    if len(prompt) > 200:
        raise ValueError("keep the description under 200 characters")
    anchors = parse_anchors(p.get("anchors"))
    if not os.path.exists(_model(SAM_FILE)):
        raise RuntimeError("the separation model is not installed (audiocpp_model_manager install sam_audio_base_q8_0)")
    try:
        seed = int(p.get("seed", 42))
    except (TypeError, ValueError):
        raise ValueError("seed must be a number")
    name = "x-" + slug
    dur = S.audiolab.duration(src)
    t_start = time.time()
    work = os.path.join(S.SONGS, ".work-" + job.id)
    os.makedirs(work, exist_ok=True)
    log_path = os.path.join(d, "extract.log")
    if os.path.exists(log_path):
        os.remove(log_path)
    try:
        mono = os.path.join(work, "mono.wav")
        _ff(["-y", "-i", src, "-ar", "48000", "-ac", "1", "-c:a", "pcm_s24le", mono], "decoding the song")
        n48 = _nsamples(mono)
        plan = chunk_plan(n48, 48000, SAM_CHUNK_S, SAM_OVERLAP_S, SAM_MIN_TAIL_S)
        job.tracker = _tracker(job, [["Preparing", 3, "__prepared__"],
                                     ["Pulling out the sound", SAM_LOAD_S + dur * SAM_RTF, "__run_end__ Pulling out the sound"],
                                     ["Saving", 4, None]], "Pulling out the sound", len(plan))
        seq = []
        for i, (s, n) in enumerate(plan):
            f = os.path.join(work, "in%03d.wav" % i)
            _ff(["-y", "-i", mono, "-af", "atrim=start_sample=%d:end_sample=%d,asetpts=PTS-STARTPTS" % (s, s + n),
                 "-c:a", "pcm_s24le", f], "cutting parts")
            opts = {"seed": str(seed)}
            if anchors:
                t0, t1 = s / 48000.0, (s + n) / 48000.0
                local = [[a[0], round(max(a[1], t0) - t0, 3), round(min(a[2], t1) - t0, 3)] for a in anchors
                         if a[2] > t0 and a[1] < t1]
                local = [a for a in local if a[2] - a[1] > 0.02]
                if local:
                    opts["anchors"] = json.dumps(local)
            seq.append({"id": "p%03d" % i, "audio": f, "text": prompt, "options": opts})
        seq_path = os.path.join(work, "sequence.json")
        S.write_json(seq_path, seq)
        gen = os.path.join(work, "out")
        os.makedirs(gen, exist_ok=True)
        job.tracker.line("__prepared__")
        S.run_cli(job, S.tool_args("sam_audio", _model(SAM_FILE), "s2s") + ["--request-sequence", seq_path, "--out-dir", gen,
                                                                           "--out-format", "pcm24"],
                  "Pulling out the sound", log_path)
        sd = os.path.join(d, "stems")
        os.makedirs(sd, exist_ok=True)
        entry = {"name": name, "prompt": prompt, "file": name + ".wav", "created": time.time(), "anchors": anchors,
                 "seed": seed, "channels": 1, "sample_rate": 48000}
        for kind, fname in (("target", name + ".wav"), ("residual", name + "-residual.wav")):
            files = [_find_output(gen, "p%03d" % i, kind) for i in range(len(plan))]
            tmp = os.path.join(work, kind + ".wav")
            _stitch(files, [n for _, n in plan], int(SAM_OVERLAP_S * 48000), "tri", tmp,
                    post="apad=whole_len=%d,atrim=end_sample=%d" % (n48, n48), what="joining the parts")
            _ff(["-y", "-i", tmp, "-c:a", "pcm_s16le", os.path.join(sd, fname)], "saving the stem")
        entry["residual"] = name + "-residual.wav"
        st = S.audiolab.stats(os.path.join(sd, entry["file"]))
        rs = S.audiolab.stats(os.path.join(sd, entry["residual"]))
        mix_rms = _rms(mono)
        entry.update({"rms_db": None if st["rms"] is None else round(st["rms"], 1),
                      "peak_db": None if st["peak"] is None else round(st["peak"], 1),
                      "residual_rms_db": None if rs["rms"] is None else round(rs["rms"], 1),
                      "mix_rms_db": None if mix_rms is None else round(mix_rms, 1),
                      "duration": round(n48 / 48000.0, 2), "seconds": round(time.time() - t_start, 1)})
        entry["silent"] = entry["rms_db"] is None or entry["rms_db"] < -60
        entry["profile_db"], entry["profile_step_s"] = _profile(os.path.join(sd, entry["file"])), PROFILE_S
        entry.update(activity(entry["profile_db"]))
        idx = [e for e in (S.read_json(_index_path(d), []) or []) if e.get("name") != name]
        idx.append(entry)
        S.write_json(_index_path(d), idx)
        _add_tool(d, "sam_audio")
        job.result = {"song": sid, "stem": name, "prompt": prompt, "rms_db": entry["rms_db"], "peak_db": entry["peak_db"],
                      "residual_rms_db": entry["residual_rms_db"], "mix_rms_db": entry["mix_rms_db"],
                      "silent": entry["silent"], "active_share": entry["active_share"],
                      "active_from": entry["active_from"], "url": "/files/songs/%s/stems/%s" % (sid, entry["file"]),
                      "seconds": entry["seconds"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _find_output(gen, rid, kind):
    """The engine names multi-output requests in its own way; accept the layouts it uses."""
    for cand in (os.path.join(gen, rid, kind + ".wav"), os.path.join(gen, "%s_%s.wav" % (rid, kind)),
                 os.path.join(gen, "%s.%s.wav" % (rid, kind)), os.path.join(gen, "%s-%s.wav" % (rid, kind))):
        if os.path.exists(cand):
            return cand
    raise RuntimeError("the engine wrote no %s audio for part %s" % (kind, rid))


JOBS = {"air": job_air, "extract": job_extract}
GET = {"extracts": get_extracts}
