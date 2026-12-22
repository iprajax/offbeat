"""Licences, provenance and release disclosure for OffBeat (informational, not legal advice).

Registry facts were checked on 2026-12-03.
"""
import json, os, time

VERIFIED = "2026-12-03"
LICENSES = {
    "yue2": {"name": "YuE2-3B", "license": "CC BY-NC 4.0 + individual-creator permission", "outputs": "individual",
             "note": "Individuals may publish, sell and monetise outputs (MODEL_LICENSE amended 2026-09-16). "
                     "Companies need a separate commercial licence. Hugging Face copies still show plain CC BY-NC.",
             "url": "https://github.com/multimodal-art-projection/YuE2/blob/main/MODEL_LICENSE"},
    "ace_step": {"name": "ACE-Step 1.5", "license": "MIT", "outputs": "yes",
                 "note": "Code and weights MIT; commercial use of outputs allowed.",
                 "url": "https://github.com/ace-step/ACE-Step-1.5"},
    "ace_music": {"name": "ACE Music v1 Flash", "license": "ACE Music v1 Flash Community License", "outputs": "revenue",
                  "note": "Commercial use is free while your yearly revenue, affiliates included, is US$500,000 or less; "
                          "above that TimeDomain sells a separate licence. No claim on your songs. Do not imitate real "
                          "singers without consent, train other models on the output, or sell it as a generation "
                          "service. Apps built on it must show an ACE Music link. Checked 2026-12-22.",
                  "url": "https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE"},
    "sheetsage2": {"name": "SheetSage2", "license": "CC BY-NC 4.0", "outputs": "no",
                   "note": "Melody transcription for covers; no creator waiver. Treat transcribed melodies as non-commercial.",
                   "url": "https://huggingface.co/audio-cpp/SheetSage2-GGUF"},
    "qwen3_asr": {"name": "Qwen3-ASR", "license": "Apache-2.0", "outputs": "yes", "note": "Lyrics transcription.", "url": ""},
    "mel_band_roformer": {"name": "Mel-Band RoFormer", "license": "MIT", "outputs": "yes", "note": "Vocal separation.", "url": ""},
    "htdemucs": {"name": "HTDemucs", "license": "MIT", "outputs": "yes", "note": "Stem separation.", "url": ""},
    "dettato": {"name": "Dettato", "license": "Apache-2.0", "outputs": "yes", "note": "Audio to MIDI (experimental).", "url": ""},
    "ced": {"name": "CED", "license": "Apache-2.0", "outputs": "yes", "note": "Audio tagging.", "url": ""},
    "apollo": {"name": "Apollo", "license": "CC BY-SA 4.0", "outputs": "yes", "note": "Restoration of lossy sources.", "url": ""},
    "audiocpp": {"name": "audio.cpp", "license": "Apache-2.0", "outputs": "yes", "note": "Inference engine.", "url": ""},
    # Lab tools (added 2026-12-05 from the engine's model docs; "check" = not independently re-verified)
    "stable_audio": {"name": "Stable Audio 3 Small", "license": "Stability AI Community License", "outputs": "check",
                     "note": "Drum one-shots, transition effects and texture layers. The community licence allows "
                             "commercial use below US$1M annual revenue; confirm on the model card.", "url": ""},
    "magenta_rt2": {"name": "Magenta RealTime 2", "license": "CC BY 4.0 (weights) + upstream usage terms", "outputs": "check",
                    "note": "Instrumental texture layers.", "url": "https://huggingface.co/google/magenta-realtime-2"},
    "rosvot": {"name": "ROSVOT", "license": "MIT", "outputs": "yes", "note": "Sung-note transcription.", "url": ""},
    "soulx_singer": {"name": "SoulX-Singer SVC", "license": "Apache-2.0", "outputs": "yes", "note": "Singing voice conversion.",
                     "url": "https://huggingface.co/Soul-AILab/SoulX-Singer"},
    "universr": {"name": "UniverSR", "license": "see model card", "outputs": "check", "note": "High-frequency restoration.", "url": ""},
    "sam_audio": {"name": "SAM Audio", "license": "Meta SAM License", "outputs": "check",
                  "note": "Text-described sound separation.", "url": ""},
    "music_flamingo": {"name": "Music Flamingo", "license": "NVIDIA non-commercial", "outputs": "analysis",
                       "note": "Listening notes only: text about the song, never part of the audio.", "url": ""},
    "mulacover": {"name": "MuLaCover", "license": "non-commercial (weights and outputs)", "outputs": "no",
                  "note": "Second cover engine. Upstream restricts generated audio to non-commercial use.",
                  "url": "https://github.com/HeartMuLa/MuLaCover"},
}

# Platform matrix (dated; re-check before relying on it — several rows come from secondary sources).
PLATFORMS = [
    {"name": "Spotify", "status": "accepts", "rule": "AI music accepted; disclose AI credits via your distributor; no unauthorised voice impersonation."},
    {"name": "Apple Music", "status": "accepts", "rule": "Transparency Tag required where AI made a material portion."},
    {"name": "YouTube", "status": "accepts", "rule": "Tick the altered/synthetic content disclosure for AI-generated music; monetisation unaffected by disclosure alone."},
    {"name": "Deezer", "status": "limited", "rule": "Fully AI tracks are tagged and excluded from algorithmic recommendations."},
    {"name": "Tidal", "status": "limited", "rule": "No royalties on fully AI-generated tracks."},
    {"name": "Bandcamp", "status": "no", "rule": "Bans music generated wholly or in substantial part by AI."},
    {"name": "Distributors", "status": "check", "rule": "Policies vary (some reject AI content or AI covers). Check your distributor's current rules."},
]


def engine_key(meta):
    return meta["engine"] if meta.get("engine") in ("ace_step", "ace_music", "mulacover") else "yue2"


def engines_used(meta):
    used = ["audiocpp", engine_key(meta)]
    if meta.get("kind") == "cover" or meta.get("source_upload"):
        used += ["sheetsage2", "qwen3_asr", "mel_band_roformer"]
    for t in meta.get("tools_used") or []:
        if t not in used:
            used.append(t)
    return used


def commercial(meta, lineage_flags=()):
    """Traffic light. Never says 'cleared' — states which rule fired."""
    reasons, light = [], "green"
    used = engines_used(meta)
    for k in used:
        lic = LICENSES.get(k, {})
        if lic.get("outputs") == "no":
            light = "red"
            reasons.append("%s output is non-commercial (%s)." % (lic["name"], lic["license"]))
        elif lic.get("outputs") == "individual":
            if light == "green":
                light = "amber"
            reasons.append("%s: OK for individual creators; companies need a licence." % lic["name"])
        elif lic.get("outputs") == "revenue":
            if light == "green":
                light = "amber"
            reasons.append("%s: OK to sell while your yearly revenue (affiliates included) is US$500,000 or less; "
                           "above that you need a licence from TimeDomain." % lic["name"])
        elif lic.get("outputs") == "check":
            if light == "green":
                light = "amber"
            reasons.append("%s (%s): check its licence before selling this track." % (lic["name"], lic["license"]))
    flags = set(lineage_flags) | set(meta.get("rights_flags") or [])
    if "cover" in flags:
        light = "red"
        reasons.append("Cover of an existing song: needs a mechanical licence for the composition and lyrics.")
    if "youtube" in flags:
        light = "red"
        reasons.append("Built from YouTube audio: YouTube's terms prohibit downloading without permission. Personal use only.")
    if "sampled" in flags:
        light = "red"
        reasons.append("Built on audio from an existing recording (beat/sample): needs a sample licence from its owners.")
    if "nc_output" in flags:
        light = "red"
        reasons.append("Made with a model whose outputs are non-commercial only.")
    if "voice_clone" in flags:
        if light == "green":
            light = "amber"
        reasons.append("Vocal converted to a stored voice: release it only if the voice is yours or you have the "
                       "singer's written permission. Platforms ban unauthorised voice impersonation.")
    if "asr_lyrics" in flags:
        if light == "green":
            light = "amber"
        reasons.append("Lyrics were transcribed from a recording — they are not your own words.")
    if not reasons:
        reasons.append("All models used allow commercial use of outputs.")
    return {"light": light, "reasons": reasons}


def provenance(meta, edits=None):
    return {
        "schema": "songstudio.provenance.v1",
        "written": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "song_id": meta.get("id"),
        "title": meta.get("title"),
        "engine": meta.get("engine") or "yue2",
        "model": meta.get("model"),
        "vae": meta.get("vae"),
        "seed": meta.get("seed"),
        "settings": {k: meta.get(k) for k in ("cot", "steps", "guidance", "sampling", "max_seconds", "route", "lora",
                                               "loop_depth", "decoder", "flash_lora", "rendered_by")
                     if meta.get(k) not in (None, "", {})},
        "style_prompt": meta.get("style"),
        "lyrics": meta.get("lyrics"),
        "parent": meta.get("parent"),
        "kind": meta.get("kind"),
        "models": [dict(LICENSES[k], key=k) for k in engines_used(meta) if k in LICENSES],
        "authorship": meta.get("authorship") or {
            "lyrics": "human" if meta.get("lyrics") and "asr_lyrics" not in (meta.get("rights_flags") or []) else "unknown",
            "composition": "ai (score planned by the model)" if meta.get("abc_source") != "supplied" else "human-edited score",
            "vocals": "ai", "instrumentation": "ai", "post_production": "see edits", "artwork": "none"},
        "human_edits": edits or meta.get("edits") or [],
        "rights_flags": meta.get("rights_flags") or [],
        "licenses_verified": VERIFIED,
    }


def disclosure_text(meta):
    eng = LICENSES[engine_key(meta)]["name"]
    a = (meta.get("authorship") or {})
    human = [k for k, v in a.items() if isinstance(v, str) and v.startswith("human")]
    if human:
        kind = "AI-assisted"
        line = "Music and vocals generated with %s; %s written by the artist." % (eng, ", ".join(human))
    else:
        kind = "AI-generated"
        line = "Music and vocals generated with %s from the artist's prompt." % eng
    return {"classification": kind, "short": "%s. %s" % (kind, line),
            "youtube": "Altered or synthetic content: yes. %s" % line,
            "distributor": "AI disclosure: %s. Tools: %s. Lyrics: %s." % (kind, eng, a.get("lyrics", "unknown")),
            "credits": "Produced with %s (AI) by the artist." % eng}


def tags_for_export(meta, extra=None):
    d = disclosure_text(meta)
    t = {"title": meta.get("title") or "Untitled", "artist": (extra or {}).get("artist") or "",
         "album": (extra or {}).get("album") or "", "genre": (meta.get("style") or "").split(",")[0][:40],
         "comment": d["short"] + " Seed %s." % meta.get("seed"),
         "description": d["short"], "lyrics": meta.get("lyrics") or ""}
    if meta.get("bpm"):
        t["bpm"] = meta["bpm"]
    if meta.get("key"):
        t["key"] = meta["key"]
    return t


def write_provenance(song_dir, meta):
    path = os.path.join(song_dir, "provenance.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(provenance(meta), f, ensure_ascii=False, indent=1)
    return path
