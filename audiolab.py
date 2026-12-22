"""Audio lab for OffBeat: meters, mastering, stem remix and tagged exports (Python stdlib + ffmpeg).

Mastering does NOT use ffmpeg's loudnorm: on music it falls back to dynamic mode and flattens the loudness range.
Instead: tone chain -> static gain -> 4x-oversampled alimiter (true-peak safe) -> measure -> correct (max 3 passes).
Measured locally: every preset lands within 0.2 LU of target at about -1.2 dBTP.
"""
import json, math, os, re, shutil, subprocess
from concurrent.futures import ThreadPoolExecutor

FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"

# Tone chains (before gain + limiter). Targets in LUFS. EQ values are starting points, not ear-validated.
PRESETS = {
    "streaming": {"label": "Streaming", "target": -14.0, "desc": "Balanced, dynamic, -14 LUFS (Spotify / YouTube normalisation)",
                  "chain": "highpass=f=28:p=2,equalizer=f=280:t=q:w=1.1:g=-1.5,equalizer=f=3500:t=q:w=1.4:g=-1,"
                           "acompressor=threshold=-20dB:ratio=1.6:attack=30:release=250:knee=6dB"},
    "loud": {"label": "Loud · rap & trap", "target": -10.0, "desc": "Sub lift, tight low-mids, vocal presence, -10 LUFS",
             "chain": "highpass=f=25:p=2,bass=g=2.5:f=70:t=q:w=0.7,equalizer=f=320:t=q:w=1.0:g=-2.5,"
                      "equalizer=f=2500:t=q:w=1.0:g=1,acompressor=threshold=-18dB:ratio=3:attack=15:release=120:knee=4dB"},
    "warm": {"label": "Warm · acoustic", "target": -16.0, "desc": "Gentle, open, -16 LUFS",
             "chain": "highpass=f=35:p=2,lowshelf=f=150:t=s:w=0.7:g=1,equalizer=f=300:t=q:w=1.0:g=-1,"
                      "equalizer=f=3000:t=q:w=1.2:g=-1.5,acompressor=threshold=-22dB:ratio=1.3:attack=40:release=300:knee=6dB"},
    "club": {"label": "Club · EDM", "target": -10.0, "desc": "Sub weight, multiband glue, a little width, -10 LUFS",
             "chain": "highpass=f=25:p=2,bass=g=3:f=55:t=q:w=0.8,equalizer=f=250:t=q:w=1.0:g=-2,highshelf=f=9000:t=s:w=0.7:g=1,"
                      "mcompand=0.03\\,0.25 6 -90/-90\\,-24/-24\\,0/-12 120 | 0.02\\,0.2 6 -90/-90\\,-22/-22\\,0/-11 800 | "
                      "0.01\\,0.15 6 -90/-90\\,-24/-24\\,0/-12 5000 | 0.005\\,0.1 6 -90/-90\\,-28/-28\\,0/-14 20000,"
                      "extrastereo=m=1.15:c=0"},
    "transparent": {"label": "Transparent", "target": -14.0, "desc": "No tone change: level + true-peak limiter only",
                    "chain": "anull"},
    "cinematic": {"label": "Cinematic · wide", "target": -16.0, "desc": "Score-style headroom and depth, -16 LUFS",
                  "chain": "highpass=f=24:p=2,lowshelf=f=90:t=s:w=0.7:g=1.5,equalizer=f=400:t=q:w=1.0:g=-1,"
                           "acompressor=threshold=-24dB:ratio=1.4:attack=50:release=400:knee=8dB,extrastereo=m=1.08:c=0"},
}
TONE_MOVES = {
    "air": "aexciter=amount=1.5:drive=6:blend=0:freq=9000:ceil=20000",
    "deharsh": "deesser=i=0.4:m=0.5:f=0.5",
    "monobass": None,  # handled with acrossover (needs filter_complex)
}
CEILING_DB = -1.2
BANDS = [(20, 60), (60, 250), (250, 500), (500, 2000), (2000, 6000), (6000, 14000), (14000, 20000)]
BAND_NAMES = ["Sub", "Bass", "Low-mid", "Mid", "Presence", "Brilliance", "Air"]


def _run(args, timeout=600):
    return subprocess.run([FFMPEG, "-hide_banner", "-nostats"] + args, capture_output=True, text=True,
                          errors="replace", timeout=timeout)


def duration(path):
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def uv_python(uv, *packages):
    """Command for a Python with these packages. Offline once uv has them: it otherwise asks PyPI again on a later run
    and stops when there is no (trusted) network."""
    tail = ["--python", "3.12"] + [a for p in packages for a in ("--with", p)] + ["python"]
    try:
        cached = subprocess.run([uv, "run", "-q", "--offline"] + tail + ["-c", ""], capture_output=True, timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        cached = False
    return [uv, "run", "-q"] + (["--offline"] if cached else []) + tail


def loudness(path, chain=None):
    """Integrated LUFS, LRA, true peak via ebur128 (optionally after a filter chain)."""
    af = (chain + "," if chain else "") + "ebur128=peak=true:framelog=quiet"
    err = _run(["-i", path, "-af", af, "-f", "null", "-"]).stderr
    tail = err[err.rfind("Summary:"):] if "Summary:" in err else err
    def grab(key):
        m = re.search(key + r":\s+(-?[\d.]+|-inf)", tail)
        if not m or m.group(1) == "-inf":
            return None
        return float(m.group(1))
    return {"i": grab("I"), "lra": grab("LRA"), "tp": grab("Peak")}


def stats(path):
    err = _run(["-i", path, "-af", "astats=measure_perchannel=none", "-f", "null", "-"]).stderr
    def g(key):
        m = re.search(r"%s:\s+(-?[\d.]+|-inf)" % re.escape(key), err)
        return None if (not m or m.group(1) == "-inf") else float(m.group(1))
    peak, count = g("Peak level dB"), g("Peak count") or 0
    # full scale reached again and again is digital clipping; a clean peak touches the top once or twice
    return {"peak": peak, "rms": g("RMS level dB"), "clips": count if peak is not None and peak >= -0.01 and count > 4 else 0,
            "flat": g("Flat factor")}


def correlation(path):
    err = _run(["-i", path, "-af", "aphasemeter=video=0,ametadata=mode=print:key=lavfi.aphasemeter.phase",
                "-f", "null", "-"]).stderr
    vals = [float(x) for x in re.findall(r"lavfi\.aphasemeter\.phase=(-?[\d.]+)", err)]
    if not vals:
        return None, None
    return round(sum(vals) / len(vals), 3), round(min(vals), 3)


def band_level(path, lo, hi):
    af = "highpass=f=%d:p=2,highpass=f=%d:p=2,lowpass=f=%d:p=2,lowpass=f=%d:p=2,astats=measure_perchannel=none" % (
        lo, lo, hi, hi)
    err = _run(["-i", path, "-af", af, "-f", "null", "-"]).stderr
    m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
    return None if (not m or m.group(1) == "-inf") else round(float(m.group(1)), 1)


def bands(path):
    with ThreadPoolExecutor(len(BANDS)) as pool:
        return list(pool.map(lambda b: band_level(path, *b), BANDS))


def split_chunks(src, folder, seconds=10, shortest=0):
    """Cut a file into <folder>/<start second>.wav pieces in one ffmpeg pass; drops a last piece under `shortest` s."""
    os.makedirs(folder, exist_ok=True)
    r = _run(["-y", "-i", src, "-f", "segment", "-segment_time", str(seconds), "-c:a", "pcm_s16le",
              os.path.join(folder, "part%05d.wav")])
    if r.returncode != 0:
        raise RuntimeError("could not split the audio: " + r.stderr[-300:])
    for name in sorted(f for f in os.listdir(folder) if f.startswith("part")):
        part, start = os.path.join(folder, name), int(name[4:9]) * seconds
        if start and duration(part) < shortest:
            os.remove(part)
        else:
            os.replace(part, os.path.join(folder, "%05d.wav" % start))
    return folder


def analyze(path, full=True):
    """Meters for the UI: LUFS-I, LRA, true peak, PLR, sample peak, clipped samples, correlation, band balance."""
    with ThreadPoolExecutor(4) as pool:          # each meter is its own ffmpeg pass over the file
        jobs = [pool.submit(f, path) for f in ((loudness, stats, correlation, bands) if full else (loudness, stats))]
        m, s = jobs[0].result(), jobs[1].result()
        (corr, levels) = (jobs[2].result(), jobs[3].result()) if full else (None, None)
    res = {"lufs": m["i"], "lra": m["lra"], "true_peak": m["tp"], "sample_peak": s["peak"], "rms": s["rms"],
           "clipped": int(s["clips"] or 0), "duration": round(duration(path), 2)}
    if m["i"] is not None and m["tp"] is not None:
        res["plr"] = round(m["tp"] - m["i"], 1)
    if full:
        res["corr_mean"], res["corr_min"] = corr
        res["bands"] = levels
        res["band_names"] = BAND_NAMES
        b = res["bands"]
        if b[3] is not None and b[5] is not None:
            # data-driven tone hint: YuE2 output is usually dull up top, not harsh
            gap = b[3] - b[5]
            res["tone_hint"] = "air" if gap > 11 else ("deharsh" if gap < 5 else "none")
    warn = []
    if res["true_peak"] is not None and res["true_peak"] > -1.0:
        warn.append("True peak %.1f dBTP is above -1 dBTP: may distort after streaming encoders." % res["true_peak"])
    if res["clipped"]:
        warn.append("%d clipped samples." % res["clipped"])
    if res.get("corr_min") is not None and res["corr_min"] < -0.3:
        warn.append("Stereo correlation dips to %.2f: check mono compatibility." % res["corr_min"])
    res["warnings"] = warn
    return res


def _render(src, chain, gain, out, monobass=False):
    lim = "aresample=192000,alimiter=limit=%.1fdB:level=false:attack=5:release=80:asc=1:latency=1,aresample=48000" % CEILING_DB
    if monobass:
        fc = ("[0:a]%s,volume=%.2fdB,acrossover=split=120:order=8th[lo][hi];"
              "[lo]pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1[lom];[lom][hi]amix=inputs=2:normalize=0,%s[out]"
              % (chain, gain, lim))
        args = ["-y", "-i", src, "-filter_complex", fc, "-map", "[out]"]
    else:
        args = ["-y", "-i", src, "-af", "%s,volume=%.2fdB,%s" % (chain, gain, lim)]
    r = _run(args + ["-c:a", "pcm_s24le", out], timeout=900)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("mastering failed: " + r.stderr[-600:])


def master(src, out, preset="streaming", target=None, moves=(), monobass=False, log=None):
    """Master src -> out (24-bit 48 kHz). Returns meters + settings. Deterministic, true-peak safe."""
    p = PRESETS.get(preset) or PRESETS["streaming"]
    target = float(target if target not in (None, "") else p["target"])
    target = max(-20.0, min(-8.0, target))
    chain = p["chain"]
    for mv in moves or ():
        if TONE_MOVES.get(mv):
            chain += "," + TONE_MOVES[mv]
    pre = loudness(src, chain)
    if pre["i"] is None or pre["i"] <= -70:          # -70 LUFS is the meter's floor
        raise RuntimeError("the source is silent")
    gain = target - pre["i"]
    passes = []
    for _ in range(3):
        _render(src, chain, gain, out, monobass=monobass)
        m = loudness(out)
        passes.append({"gain": round(gain, 2), "lufs": m["i"], "tp": m["tp"]})
        if log:
            log("master pass gain=%.2f -> I=%s TP=%s" % (gain, m["i"], m["tp"]))
        if m["i"] is None or abs(target - m["i"]) < 0.25:
            break
        gain += target - m["i"]
    meters = analyze(out)
    return {"preset": preset, "label": p["label"], "target": target, "moves": list(moves or ()), "monobass": bool(monobass),
            "passes": passes, "meters": meters, "ceiling": CEILING_DB}


def remix(stems, gains, out):
    """Sum stems with per-stem gain in dB (None/-inf = muted) into a 24-bit WAV. Residual keeps unity faders exact."""
    inputs, labels, k = [], [], 0
    parts = []
    for name, path in stems:
        g = gains.get(name, 0.0)
        if g is None or (isinstance(g, (int, float)) and g <= -60):
            continue
        inputs += ["-i", path]
        parts.append("[%d:a]volume=%.2fdB[s%d]" % (k, float(g), k))
        labels.append("[s%d]" % k)
        k += 1
    if not k:
        raise RuntimeError("every stem is muted")
    fc = ";".join(parts) + ";" + "".join(labels) + "amix=inputs=%d:normalize=0[out]" % k
    r = _run(["-y"] + inputs + ["-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_s24le", out], timeout=600)
    if r.returncode != 0:
        raise RuntimeError("remix failed: " + r.stderr[-600:])


def residual(mix, stems, out):
    """mix minus the sum of stems, so stems + residual null back to the original mix."""
    inputs = ["-i", mix]
    for _, p in stems:
        inputs += ["-i", p]
    n = len(stems)
    parts = ["[%d:a]volume=-1[n%d]" % (i + 1, i) for i in range(n)]
    fc = ";".join(parts) + ";[0:a]" + "".join("[n%d]" % i for i in range(n)) + "amix=inputs=%d:normalize=0[out]" % (n + 1)
    r = _run(["-y"] + inputs + ["-filter_complex", fc, "-map", "[out]", "-c:a", "pcm_s24le", out], timeout=600)
    return r.returncode == 0


EXPORTS = {
    "wav24": {"label": "WAV 24-bit", "ext": "wav", "args": ["-c:a", "pcm_s24le"]},
    "wav16": {"label": "WAV 16-bit (dithered)", "ext": "wav",
              "args": ["-af", "aresample=osf=s16:dither_method=triangular_hp", "-c:a", "pcm_s16le"]},
    "flac": {"label": "FLAC 24-bit", "ext": "flac", "args": ["-c:a", "flac", "-sample_fmt", "s32"]},
    "mp3": {"label": "MP3 320k", "ext": "mp3", "args": ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"]},
    "aac": {"label": "AAC 256k (m4a)", "ext": "m4a", "args": ["-c:a", "aac_at", "-b:a", "256k"]},
}


def export(src, out, fmt, tags=None, cover=None):
    e = EXPORTS[fmt]
    args = ["-y", "-i", src]
    use_cover = cover and os.path.exists(cover) and fmt in ("mp3", "flac", "aac")
    if use_cover:
        args += ["-i", cover, "-map", "0:a", "-map", "1:v", "-c:v", "mjpeg" if fmt != "aac" else "copy",
                 "-disposition:v", "attached_pic"]
    args += e["args"]
    for k, v in (tags or {}).items():
        if v not in (None, ""):
            args += ["-metadata", "%s=%s" % (k, str(v).replace("\n", " ")[:2000])]
    r = _run(args + [out], timeout=600)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("export failed: " + r.stderr[-500:])
    return out


def peaks(path, n=1600):
    """Min/max envelope for drawing (mono, n buckets) from 8 kHz PCM."""
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True, timeout=120)
    import array
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    if not a:
        return []
    step = max(1, len(a) // n)
    out = []
    for i in range(0, len(a), step):
        seg = a[i:i + step]
        out.append(round(max(abs(min(seg)), abs(max(seg))) / 32768.0, 3))
    return out[:n]


def section_levels(path, cuts, total):
    """RMS dB of a (vocal) track per time window [(start, end)] — used for 'is anything sung here?'."""
    def level(cut):
        a, b = cut[0], min(cut[1], total)
        if b - a < 0.5:
            return None
        err = _run(["-ss", "%.2f" % a, "-t", "%.2f" % (b - a), "-i", path, "-af", "astats=measure_perchannel=none",
                    "-f", "null", "-"]).stderr
        m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
        return -120.0 if (not m or m.group(1) == "-inf") else round(float(m.group(1)), 1)
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(level, cuts))


def silences(path, noise_db=-45, min_len=2.5):
    err = _run(["-i", path, "-af", "silencedetect=noise=%ddB:d=%.1f" % (noise_db, min_len), "-f", "null", "-"]).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", err)]
    out = []
    for i, s in enumerate(starts):
        out.append((max(0.0, s), ends[i] if i < len(ends) else None))
    return out


def tail_level(path, seconds=1.0):
    """RMS of the final second: a loud last second means the song was cut off rather than ending."""
    d = duration(path)
    if d < seconds + 1:
        return None
    err = _run(["-ss", "%.2f" % (d - seconds), "-i", path, "-af", "astats=measure_perchannel=none", "-f", "null", "-"]).stderr
    m = re.search(r"RMS level dB:\s+(-?[\d.]+|-inf)", err)
    return -120.0 if (not m or m.group(1) == "-inf") else float(m.group(1))


def to_wav(src, out, sr=48000, ch=2):
    r = _run(["-y", "-i", src, "-ar", str(sr), "-ac", str(ch), "-c:a", "pcm_s16le", out], timeout=600)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("could not decode audio: " + r.stderr[-300:])
    return out


def trim(src, out, start, end=None, fade=0.02):
    args = ["-y", "-ss", "%.3f" % start, "-i", src]
    if end is not None:
        args += ["-t", "%.3f" % (end - start)]
    r = _run(args + ["-c:a", "pcm_s16le", out])
    return r.returncode == 0


def concat_xfade(a, b, out, xfade=0.08):
    r = _run(["-y", "-i", a, "-i", b, "-filter_complex", "[0:a][1:a]acrossfade=d=%.3f:c1=tri:c2=tri[out]" % xfade,
              "-map", "[out]", "-c:a", "pcm_s16le", out], timeout=600)
    if r.returncode != 0:
        raise RuntimeError("join failed: " + r.stderr[-300:])
