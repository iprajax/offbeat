# OffBeat HTTP API (backend: songstudio.py, port 7870)

All JSON. Jobs run one at a time in a queue (one engine process per job). Poll `GET /api/status` (all jobs) or
`GET /api/jobs/<id>`. A job object: `{id, kind, status: queued|running|done|failed|cancelled, stage, stages[],
stage_index, progress 0..1, detail, eta (s), error, result, title, group, take, elapsed}`. Waiting jobs are saved and
continue after a restart. The server only answers requests addressed to this computer from its own pages (`Host` and
`Origin` are checked); JSON bodies are limited in size and a bad request gets a 400 with `{error}`.

## Read
| Route | Returns |
|---|---|
| `GET /api/capabilities` | `{cli, engine_version, models[], vaes[], flash_models[], flash_text_limit, languages{flash|ace: {name: code}}, tools{sheetsage2, asr, separator, stems, aligner, vad, tagger, midi, ace, flash, abc2midi, ffmpeg}, agent, fps, rates, loras[{name,mb}], presets[{key,label,target,desc}], exports[{key,label}], licenses{}, platforms[], licenses_verified}` |
| `GET /api/status` | `{ok, jobs[], queue}` |
| `GET /api/songs` | `{songs:[meta]}` newest first |
| `GET /api/songs/<id>` | meta + `abc` (score text or null) |
| `GET /api/songs/<id>/peaks` | `{peaks:[0..1 x1600]}` waveform envelope of song.wav |
| `GET /api/songs/<id>/qc` | take check: `{score 0-100, verdict ok|warn|bad, checks[{key,ok,level,msg}], lyric_match, loops[{t0,t1,phrase,repeats}], fix{kind,at}|null, heard, vocal_sections[{name,t0,t1,db}], lines[{line,section,t,estimated?}], meters}` ({} if never checked) |
| `GET /api/songs/<id>/words` | `{words:[{word,t0,t1}]}` sung words with times (seconds of the song) |
| `GET /api/songs/<id>/stems` | `{stems:[{name, file:"stems/x.wav", rms, peak, peaks[800]}]}` names: vocals drums bass guitar piano other bleed residual |
| `GET /api/songs/<id>/meters` | `{lufs, lra, true_peak, sample_peak, plr, clipped, corr_mean, corr_min, bands[7] dB, band_names[7], tone_hint air|deharsh|none, warnings[]}` (cached) |
| `GET /api/songs/<id>/release` | `{rights{light green|amber|red, reasons[]}, disclosure{classification, short, youtube, distributor, credits}, platforms[{name,status,rule}], models[{name,license,outputs,note,url}], verified, edits[], authorship}` |
| `GET /api/songs/<id>/provenance` | provenance record |
| `GET /files/songs/<id>/<file>` | song.wav, song.m4a, score.abc, score.mid, master-<preset>.wav/.m4a, mix-remix.wav, audio-*.mid, semantic.json … (`?download` for attachment) |
| `GET /files/songs/<id>/stems/<name>.wav` | stem audio |
| `GET /files/songs/<id>/exports/<file>` | exported files |
| `GET /files/uploads/<file>` | uploaded audio |

## Song meta fields (selection)
`id, kind (create|plan|render|switch|cover|replace|extend|autofix|ace-repaint|ace-extend|...), engine (yue2|ace_music|ace_step),
title, style, lyrics, cot, seed, steps, guidance, model, vae, parent, note, group, take, takes, duration, frames,
sections[{t,name}], lead, lead_drift[per second, around second] (how far the audio runs ahead of the written score, measured by the take check), has_score, has_audio, favorite, created, truncated, length_guard, qc{score,verdict,lyric_match,loops,fix},
meters{lufs,true_peak,lra,plr}, masters[{file,preview,preset,label,target,moves,monobass,source,created}],
master_meters, stems[{name,file,rms}], has_stems, midis[], remix{gains,file}, rights{light,reasons}, rights_flags[],
project, notes, rating, tags, edits[{t,what}], region[t0,t1], reference, language, bpm, key`

## Write
| Route | Body | Result |
|---|---|---|
| `POST /api/generate` | `{kind, ...params}` | job object (see kinds below) |
| `POST /api/jobs/<id>/cancel` | | `{ok}` |
| `POST /api/jobs/<id>/retry` | | a new job with the same kind and params (failed or cancelled jobs) |
| `POST /api/upload` (raw body, header `X-Filename`) | audio bytes | `{upload}`; with header `X-Kind: lora` → saves an adapter `{lora, loras[]}` |
| `POST /api/fetch-url` | `{url}` | `{upload, name, duration}` (yt-dlp) |
| `POST /api/songs/<id>` | any of `{title, favorite, notes, rating, tags[], project, authorship{lyrics,composition,vocals,instrumentation,post_production,artwork}, artist, edit:"text to append to the edit log"}` | meta |
| `DELETE /api/songs/<id>` | | `{ok}` |
| `POST /api/songs/<id>/export` | `{fmt: wav24|wav16|flac|mp3|aac, source: "song.wav"|"master-loud.wav"|"mix-remix.wav"|"stems/vocals.wav", artist, album}` | `{file, url}` tagged with title/artist/AI disclosure/lyrics |
| `POST /api/songs/<id>/score-midi` | | `{file:"score.mid", lead}` (abc2midi; the song's audio starts `lead` seconds into the MIDI) |
| `POST /api/songs/<id>/bundle` | `{stems: true}` | `{file, url}` release zip: best master, score, MIDI, provenance.json, LICENSES.txt, DISCLOSURE.txt, lyrics, stems |
| `POST /api/score-check` | `{abc, lyrics, bpm, key}` | `{ok, issues[{level,msg}], length, sections[], key, tempo}` |
| `POST /api/sections` | `{abc}` | `{sections}` |
| `POST /api/strip-chords` | `{abc}` | `{abc}` |
| `POST /api/agent`, `/api/agent-prompt` | `{feedback, style, lyrics, abc}` | revision / prompt |

## Job kinds (`POST /api/generate`)
| kind | params | result |
|---|---|---|
| `song` (YuE2) | `style, lyrics, cot full|melody|off, abc?, max_seconds?, steps 8|16|32, seed, guidance (1.0; 1.2 = follow the words more), model q8_0|q4_0|bf16, vae f16|f32, sampling{semantic_penalty_window, abc_penalty_window, semantic_repetition_penalty, semantic_temperature, ...}, length_guard (default true), auto_check (default true), autofix (default true), ar_lora, ar_lora_scale, nar_lora, nar_lora_scale, parent?, from_seconds? (redo from playhead), mode (create|variation|restyle|cover|...), title, group/take/takes (takes), project, bpm, key, source_upload (cover), lyrics_from_asr (cover)` | `{song, autofix_job?}`. Auto check adds a "Checking take" stage; if a loop/silent section is found an auto-fix redo job is queued once. |
| `flash` (ACE Music v1 Flash) | `style (required), lyrics, language (name or code; empty = automatic), max_seconds 5..600, seed, score (default true: write a score first), score_only, abc (sing this score), loop_depth 1..3 (passes, default 2), flash_steps (15), flash_model q8_0|q4_0, decoder "gpu" (default: Neural Engine), flash_lora, flash_lora_scale, auto_check (default true), mode (create|cover|...), title, group/take/takes, project, bpm, key, source_upload, lyrics_from_asr (cover)` | `{song}` with score.abc and semantic.json, so `render`, `replace`, `extend`, `switch` and redo (`song` + parent + from_seconds) work on it with YuE2. style + lyrics over `flash_text_limit` characters are refused. |
| `plan` | same as song | score only (`stop_after=abc`) |
| `render` | `parent, steps, vae, model` | re-render same tokens (studio render) |
| `switch` | `parent, style_b, at_seconds` | style switch mid-song |
| `replace` (YuE2) | `parent, start, end (s), seed?, style?` | keeps before start + after end, re-sings the window (seam can be audible — experimental) |
| `extend` (YuE2) | `parent, extend_seconds` | continues the tokens (direct mode, no score) — experimental: in testing the extension drifted into humming ("aha" ×156); prefer `ace` route `extend` |
| `ace` (ACE-Step 1.5 Turbo, MIT) | `route text2music|repaint|extend|cover|cover-nofsq|lego|complete (cover/lego/complete take upload or parent as source, plus source_start, source_end, loop_to (s), track_name e.g. vocals, cover_strength 0..1; they set rights_flags cover/sampled), style, lyrics, language (sanskrit/hindi/... or code), bpm, keyscale ("C# minor"), timesignature, max_seconds (duration), seed, negative, reference (upload name: timbre/style reference), parent + start/end (repaint) or extend_seconds (extend), repaint_mode balanced|conservative|aggressive, repaint_strength 0..1, ace_lora, title, group/take/takes, project` | `{song}`. Measured on this Mac: 30 s song ≈ 47 s, peak 12.6 GB. |
| `transcribe` | `upload | song, separate, lyrics, restore (Apollo restoration of lossy/YouTube sources first)` | cover prep `{transcript{abc, abc_full, lyrics, lyrics_raw, lead_swapped, upload}}` |
| `check` | `song` | re-run the take check |
| `stems` | `song` | vocals (RoFormer) + drums/bass/guitar/piano/other/bleed (HTDemucs 6) + residual |
| `master` | `song, preset streaming|loud|warm|club|cinematic|transparent, target (LUFS -20..-8), moves ["air"|"deharsh"], monobass, source ("song.wav" default, or "mix-remix.wav")` | `{master{file, preview, meters, passes, ...}}` true-peak ≤ -1.2 dBTP |
| `remix` | `song, gains{vocals:+2, drums:0, bass:-1, ...} (dB, ≤-60 = mute), master?, preset?` | `mix-remix.wav` (+ master) |
| `midi` | `song, source ("song.wav" or "stems/bass.wav")` | `{midi:"audio-<src>.mid"}` (Dettato, experimental) |
| `match` | `song, reference (upload name), source?` | "Master like this reference" (Matchering 2.0 via uv, then the true-peak limiter) → `master-match.wav` |
| `describe` | `upload | song` | `{describe{meters, tags[{label,score}], tempo, key, metre, vocal_db, style}}` name-free style line |
