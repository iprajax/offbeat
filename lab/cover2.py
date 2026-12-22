"""Second cover engine (MuLaCover): a new song that follows a reference recording's melody and chords, with new
lyrics and style. Upstream restricts weights AND outputs to non-commercial use, so every result is flagged."""
import os

S = None
MODEL_DIR = "MuLaCover-GGUF"
MODEL_FILE = "mulacover-q8_0.gguf"


def register(studio):
    global S
    S = studio


def model_path():
    return os.path.join(S.MODELS, MODEL_DIR, MODEL_FILE)


def CAPS():
    return {"installed": os.path.exists(model_path()), "model": "MuLaCover Q8 (8.2 GB)",
            "license": "non-commercial: weights and generated audio (upstream MODEL_LICENSE)",
            "install": "audiocpp_model_manager install mulacover_q8_0",
            "limits": "reference must contain a singable lead melody; prompt + audio must fit 8,192 tokens "
                      "(about 5 minutes); output is 48 kHz stereo"}


def tags_line(p):
    """MuLaCover wants 'topic:[..]; genre:[..]; instrument:[..]; mood:[..]'. Accept that form, or build it from
    plain fields / a comma-separated style line."""
    t = (p.get("tags") or "").strip()
    if ":[" in t:
        return t
    parts = []
    for key in ("topic", "genre", "instrument", "mood", "vocal", "language"):
        v = p.get(key)
        if isinstance(v, (list, tuple)):
            v = ", ".join(str(x) for x in v if x)
        if v:
            parts.append("%s:[%s]" % (key, str(v).strip()))
    if not parts and t:
        parts.append("genre:[%s]" % t)
    return "; ".join(parts)


def resolve_source(p):
    """-> (path, source_upload name or None, parent song id or None)"""
    src = (p.get("source") or p.get("upload") or "").strip()
    if not src:
        raise ValueError("choose a reference recording (an upload or a library song)")
    up = os.path.join(S.UPLOADS, os.path.basename(src))
    if os.path.exists(up):
        return up, os.path.basename(src), None
    d = S.song_dir(src)
    if os.path.exists(os.path.join(d, "song.wav")):
        return os.path.join(d, "song.wav"), None, src
    raise ValueError("reference not found: %s" % src)


def job_mulacover(job):
    p = job.params
    if not os.path.exists(model_path()):
        raise RuntimeError("The second cover engine is not installed (run: audiocpp_model_manager install mulacover_q8_0)")
    lyrics = (p.get("lyrics") or "").strip()
    if not lyrics:
        raise RuntimeError("write the lyrics first (with [Verse] / [Chorus] section tags)")
    src, upload, parent = resolve_source(p)
    sid = S.new_id()
    work = os.path.join(S.SONGS, ".work-" + sid)
    os.makedirs(work, exist_ok=True)
    log_path = os.path.join(work, "run.log")
    ref = S.audiolab.to_wav(src, os.path.join(work, "reference.wav"), sr=48000)
    ref_dur = S.audiolab.duration(ref)
    start, end = float(p.get("source_start") or 0), float(p.get("source_end") or 0)
    if end > start:
        cut = os.path.join(work, "cut.wav")
        S.audiolab.trim(ref, cut, start, end)
        ref, ref_dur = cut, end - start
    dur = float(p.get("duration") or 0) or min(300.0, ref_dur)
    seed = S.pick_seed(p) % (2 ** 31)
    tags = tags_line(p)
    out = os.path.join(work, "song.wav")
    # 12.5 code frames/s; the engine's own log has no per-frame marker we rely on, so stages are time estimates
    job.tracker = S.Tracker(job, [["Reading the reference melody", 25 + ref_dur * 0.25, None],
                                  ["Singing the cover", 20 + dur * 2.5, None]])
    args = S.tool_args("mulacover", model_path(), "gen") + [
        "--text", lyrics, "--audio", ref, "--request-option", "tags=" + tags,
        "--request-option", "seed=%d" % seed, "--request-option", "duration_sec=%d" % int(round(dur)), "--out", out]
    if p.get("bpm"):
        args += ["--request-option", "bpm=%s" % p["bpm"]]
    for k in ("temperature", "top_k", "guidance_scale", "num_inference_steps", "codec_guidance_scale"):
        if p.get(k) not in (None, ""):
            args += ["--request-option", "%s=%s" % (k, p[k])]
    t = S.run_cli(job, args, "Second cover engine", log_path)
    for f in ("reference.wav", "cut.wav"):
        if os.path.exists(os.path.join(work, f)):
            os.remove(os.path.join(work, f))
    if not os.path.exists(out):
        raise RuntimeError("the cover engine wrote no audio (does the reference have a clear lead melody?)")
    flags = set(p.get("rights_flags") or [])
    flags.update(["nc_output", "cover"])
    if upload and "-yt." in upload:
        flags.add("youtube")
    pm = S.read_json(os.path.join(S.song_dir(parent), "meta.json"), {}) if parent else {}
    flags.update(pm.get("rights_flags") or [])
    meta = {"id": sid, "engine": "mulacover", "kind": "cover", "title": p.get("title") or S.title_from(lyrics, tags),
            "style": tags, "lyrics": lyrics, "seed": seed, "model": "", "vae": "", "cot": "", "parent": parent,
            "job": job.id, "seconds_taken": round(t, 1), "language": p.get("language") or pm.get("language") or "",
            "note": "cover from a reference recording (second cover engine; non-commercial output)",
            "source_upload": upload, "project": p.get("project") or pm.get("project"),
            "rights_flags": sorted(flags), "duration": round(S.audiolab.duration(out), 1)}
    if os.path.exists(log_path):                       # finish_song drops *.log; keep the run log with the song
        os.rename(log_path, os.path.join(work, "run.log.txt"))
    S.finish_song(job, sid, work, meta)
    d = S.song_dir(sid)
    meta = S.read_json(os.path.join(d, "meta.json"))
    meta["duration"] = round(S.audiolab.duration(os.path.join(d, "song.wav")), 1)
    meta["rights"] = S.rights.commercial(meta)
    S.write_json(os.path.join(d, "meta.json"), meta)
    job.result = {"song": sid, "non_commercial": True}


JOBS = {"mulacover": job_mulacover}
