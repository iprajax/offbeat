# OffBeat Lab — spec and task list (started 2026-12-05)

Nine features, built as plug-in modules in `lab/*.py`, loaded by `songstudio.load_lab()`.
This file is the contract between the backend modules and the UI. If a module has to deviate, update its
section here in the same change.

## 0. Shared rules (every module)

**Loader.** `lab/<name>.py` may define:

| Name | Meaning |
|---|---|
| `register(S)` | called once with the running `songstudio` module. Keep it: `global S; S = S_`. **Never `import songstudio`** inside lab code (the server runs as `__main__`; importing it again makes a second copy with its own job queue). |
| `JOBS = {"kind": fn(job)}` | job runners, submitted with `POST /api/generate {"kind": ..., ...params}`; one job runs at a time under the engine lock |
| `GET = {"name": fn(params: dict) -> dict}` | `GET /api/x/<module>/<name>?k=v` (params are strings) |
| `POST = {"name": fn(body: dict) -> dict}` | `POST /api/x/<module>/<name>` with a JSON body |
| `FILES = {"area": root_dir}` | served read-only at `/files/x/<area>/<relative path>` |
| `CAPS() -> dict` | shown under `GET /api/capabilities` → `lab.modules.<name>.caps`; must include `installed: bool` per model it needs, and `license` notes |

Raise `ValueError("message")` for bad input (returned as HTTP 400 `{"error": ...}`). `GET /api/x` lists every loaded
module, its endpoints, job kinds, caps, and load errors.

**Helpers on `S`** (read `songstudio.py` for exact behaviour): `S.ROOT, S.OUT, S.SONGS, S.UPLOADS, S.MODELS, S.CLI, S.THREADS`,
`S.song_dir(sid)`, `S.read_json(path, default)`, `S.write_json(path, obj)`, `S.load_song(sid) -> (dir, meta, tokens, abc)`,
`S.new_id()`, `S.Tracker(job, [[label, seconds, end_marker], ...])`, `S.run_cli(job, args, label, log_path)` (streams the
engine log, sets `job.outputs`, raises on failure/cancel), `S.tool_args(family, model_path, task)`,
`S.separate_vocals(job, sid, log_path) -> (vocals.wav, instrumental.wav)` (cached in `stems/`), `S.job_stems(job)` (6 stems;
needs `job.params["song"]`), `S.job_analyze(job)`, `S.check_song(job, sid)` (take check → qc.json),
`S.derive_song(job, parent_sid, wav, title, kind="remix", note="", extra=None) -> new id` (adds a rendered mix to the
library as a child version; copies score/tokens; inherits rights flags + project), `S.Cancelled`, `S.audiolab` (ffmpeg:
`duration, stats, loudness, bands, analyze, master, remix, to_wav, trim, peaks, _run`), `S.qc`, `S.rights`, `S.log`.
`S.run_inline(kind, params) -> Job` runs a job in-process under the engine lock (use it to test your jobs).

**Job conventions.** `job.params["song"]` is the song id. Check `job.cancel` between steps and raise `S.Cancelled()`.
Set `job.tracker = S.Tracker(...)` with honest stage estimates and `job.detail` for sub-steps. A job that makes a new
version sets `job.result = {"song": <new id>, ...}`; one that annotates a song sets `{"song": <same id>, ...}`.
Derived versions never overwrite the parent's audio. Title pattern: `"<parent title> · <what>"` (e.g. `· tuned`).
**No model names in titles, filenames or audio tags** (the user uploads these). Put the tool used in `meta["note"]`
and `meta["edits"]`.

**Engine lock.** Only one heavy model may run at a time on this 24 GB Mac. Studio jobs take the lock automatically.
For ad-hoc CLI experiments use `python3 tools/gpu_run.py engine/audiocpp_cli ...`; for job tests use
`python3 -c "import songstudio as S; j = S.run_inline('kind', {...}); print(j.result)"`. Never start a model any
other way. Expect to wait when another worker holds the lock. CPU-only work (ffmpeg, Python) needs no lock.

**Engine.** `engine/audiocpp_cli` 0.9.9 (`./install_engine.sh`), backend `metal`. Model docs: `docs/models/*.md` in
the audio.cpp repository at tag `v0.9.9`.
Install packages with `audiocpp_model_manager install <id>` from the repo root (they land in `models/`).
Read `CLAUDE.md` first: it lists hard-won gotchas (`ls`/`cat` are aliased: use `/bin/ls`, `command cat`; RoFormer needs
44.1 kHz; never `loudnorm`; pull gains down before mastering or the sum clips; audio runs ahead of the score: use `S.song_lead(meta, abc)`).

**Code rules.** Server-side code is Python stdlib + ffmpeg only (must also run on 3.9: no `match`, no `X | Y` types).
Numeric helpers that need numpy go in `tools/<name>.py`, run as a subprocess with
`uv run --python 3.12 --with numpy python tools/<name>.py ...` (see `job_match` for the pattern). No `sudo`, no pip
installs into the system. No git commits.

**Files you may touch.** Your own `lab/<module>.py`, `lab/data/<yours>`, `tools/<yours>.py`,
`tests/test_lab_<module>.py`, `docs/lab/<module>.md` (short user-facing how-to + measured timings/quality), and your
section of this file. Do **not** edit `songstudio.py`, `audiolab.py`, `qc.py`, `rights.py`, `emotion.py`, `web/*`,
`README.md`, `CLAUDE.md`, or another module's files; if you need a change there, say so in your final report
(exact diff wanted). Do not start, stop or restart the studio server (the UI worker owns it).

**Test data.** Never delete or overwrite existing library songs. Each worker has its own test song (below); other
songs are read-only. Put experiment output in your scratch dir, and derived test versions in project `"Lab tests"`
(`extra={"project": "Lab tests"}`); delete failed experiments, keep one good example per feature.

**Tests.** `tests/test_lab_<module>.py`, stdlib `unittest`, fast (no model runs: skip those unless
`LAB_SLOW=1`). `python3 -m unittest discover -s tests` must pass before you finish.

**Evidence.** Measure, don't assert: time each model on this Mac, report peak memory if you can
(`/usr/bin/time -l`), and verify outputs with the existing meters (`audiolab.analyze`, `tools/groove_match.py`,
take checks). You cannot listen: say what the numbers show and what they cannot.

## 1. `lab/kits.py` — real drum sounds, groove engine, ear candy, layers

Models: Stable Audio 3 Small SFX (`stable_audio_3_small_sfx_q8_0`), Small Music (`stable_audio_3_small_music_q8_0`),
optionally Magenta RealTime 2 small (`magenta_realtime_2_small_q8_0`). Existing code to absorb:
`tools/groove_beat.py` (synth drums on a reference's step grid; keep it working as a thin CLI), `tools/groove_match.py`.

| Endpoint | In | Out |
|---|---|---|
| job `kit` | `name, style` (free text, e.g. "punjabi dhol, warm, close mic"), `pieces?` (default kick, dagga, tilli, clap, snare, hat, shaker, conga_lo, conga_hi, rim), `seed?`, `takes?` (candidates per piece, best kept) | `{"kit": slug}`; writes `outputs/kits/<slug>/<piece>.wav` (trimmed to the onset, faded, peak-normalised, mono or stereo) + `kit.json` |
| GET `kits` | — | `{"kits": [{slug, name, style, source: "generated"\|"synth", created, pieces: [{name, url, dur, peak_db, centroid_hz}]}]}` (always includes the built-in `synth` kit) |
| POST `kit-delete` | `kit` | `{ok}` |
| GET `templates` | — | `{"templates": [{id, name, kind: "song"\|"genre", bpm, swing, meter, steps, steps_per_beat, grids}]}`: every analysed song, plus every genre-atlas pattern and variant (`genre.kit_templates()`; `steps_per_beat` 4/3/2/1 sets how fast the cycle plays) |
| job `groove` | `song`, `template` (id from `templates`), `kit` (slug), `keep?` (stems kept, default vocals+guitar+piano+other), `bass?` (default true), `swing?` (override), `humanize?` (ms), `level_db?`, `master?` (default true) | `{"song": new id, "groove_score": {...}}`; runs `stems` first if the song has none |
| job `candy` | `song`, `kinds?` (riser, impact, downlifter, reverse, ambience), `density?` (1–3), `seed?`, `level_db?`, `source?` ("synth" = computed effects, no model) | `{"song": new id, "placed": [{kind, t, dur}]}`: transition FX at section boundaries (riser ends on the chorus downbeat, impact on it), from `meta.sections` |
| job `layer` | `song`, `prompt`, `start?`, `end?`, `level_db?`, `engine?` | `{"song": new id}`: a generated texture (pad, drone, ambience) under a region. Experimental: say what works |

Requirements: one-shots must be real one-shots (reject takes with more than one onset, or silence); quality-rank
candidates by simple features (attack time, spectral centroid in the expected band for that piece, length). The groove
engine sequences kit samples with velocity + round-robin variation, measured swing, humanised timing, and the bass
from the song's own chords. Prove it: run `groove` on the test song with a generated kit and with the synth kit, score
both with `tools/groove_match.py` against `outputs/analysis/saanjh/analysis.json`, and compare the tagger's labels
(the synth kit was heard as "electronic/house"; the goal is fewer electronic tags and Afrobeat/percussion tags).
Test song: `20261205-080935-a275` (Mitti Di Khushboo source, Punjabi, has stems + analysis).
Licence: Stability AI Community License (free under US$1M revenue): record in CAPS.

## 2 + 3. `lab/vocal.py` — vocal lab: notes, tuning, clarity, voice swap

Models: ROSVOT (`models/ROSVOT-GGUF/rosvot-f32.gguf`: its pitch stage slows sharply past ~30 s per request, so the
vocal is sent in pieces of at most 28 s, cut at silences, sung stretches only) and SoulX-Singer SVC
(`soulx_singer_svc_q8_0`, 24 kHz mono out, same chunking). ROSVOT returns notes only, so the pitch contour comes from
`tools/f0_track.py`, and per-note correction from `tools/f0_tune.py` (numpy, run through `uv`; no rubberband in this
ffmpeg). SoulX-Singer SVS (re-sing from notes) supports only Mandarin/English/Cantonese and needs phoneme metadata, so
it is out of scope: say so in the UI copy (`caps.resing.note`). How-to and measured numbers: `docs/lab/vocal.md`.

| Endpoint | In | Out |
|---|---|---|
| job `vocal-notes` | `song` | `{"song": id, "pitch_score": n, in_key_pct, mean_abs_cents, notes, off, key, range}`; writes `vocal_notes.json`: `{notes: [{t0, t1, midi, cents, word_index, group, voiced?, label?, unsure?, vibrato?}], f0: {hop, hz: [...]}` (50 fps, 0 = unvoiced), `range: {low, high, median}` (MIDI), `key`, `key_source`, `key_candidates`, `in_key_pct`, `in_tune_pct`, `mean_abs_cents`, `ref_cents`, `off: [{t0, t1, cents, midi}]` (held notes ≥ 0.25 s more than 35 cents off), `pitch_score` 0–100, `vibrato?: {rate_hz, extent_cents, notes}`, `counts`} |
| GET `notes` | `song` | that JSON, or `{}` |
| job `vocal-tune` | `song`, `strength` 0–1 (default 0.8), `scale` (`key`\|`chromatic`, default `key`), `max_cents?` (default 60), `verify?` (`full`\|`quick`), `fresh?` | `{"song": new id, "before": {pitch_score, mean_abs_cents, in_tune_pct, in_key_pct, off_notes}, "after": {...}, "after_same_notes": {...}, notes_moved, mean_move_cents, key}`: per-note correction on the vocal stem, remix with the instrumental, master |
| job `vocal-clarity` | `song`, `amount` (`light`\|`medium`\|`strong`), `duck?` (bool: sidechain the instrumental about 1.5 dB under the vocal) | `{"song": new id, "lyric_match_before", "lyric_match_after", "vocal_db_before", "vocal_db_after", "balance_db_before", "balance_db_after", "qc_before", "qc_after", "duck_db"}`: HPF, mud cut, compression, presence + air EQ, de-ess, measured level lift; then a real take check on the new version |
| POST `voice-add` | `upload` (file name from `/api/upload`), `name`, `consent: true` (JSON `true`, nothing else: "this is my voice or I have permission"), `notes?`, `start?`, `end?` (seconds) | `{"voice": slug, name, dur, median_midi?, warnings[]}`; stores `outputs/voices/<slug>/ref.wav` (mono 44.1 kHz, at most 25 s, silence trimmed, peak −3 dBFS) + `voice.json` (with the consent record) |
| GET `voices` | — | `{"voices": [{slug, name, url, dur, created, notes, median_midi?, warnings?}]}` |
| POST `voice-delete` | `voice` | `{ok}` |
| job `voice-swap` | `song`, `voice`, `pitch_shift?` (semitones or `"auto"` = the whole octave that fits the stored voice), `mix?` (0–1 share of the new voice, default 1), `steps?` (default 32), `seed?` | `{"song": new id, voice, pitch_shift, mix, voice_change: {median_midi_before/after, centroid_hz_before/after, envelope_db_to_original, envelope_db_to_voice_before/after, melody_kept_pct, lag_ms, model_seconds, ...}, warnings}`: SVC on the vocal stem (chunked), back to 48 kHz, remix + master; `meta.rights_flags` gains `"voice_clone"`, `meta.voice` = slug |

Details the UI relies on:
- `word_index` points into `GET /api/songs/<id>/words` (the take check's timed words, 0-based) and is `null` when no
  take check has run or no word overlaps the note. `group` is the note model's own word number (no text).
- `midi` is the semitone nearest to what was sung and `cents` the distance from it (−50..50), both against the
  backing's tuning (`ref_cents`); `label` is the note model's pitch when it differs; `unsure` notes (the two disagree
  by half an octave or more) have `cents: null` and are neither scored nor tuned.
- `key` is the first of score `K:` → `analysis.json` → `meta.key` that fits the sung notes about as well as the key
  estimated from them; otherwise the estimate (`key_source: "estimated"`). `meta.key` is what was asked for in the
  prompt, which is not always what was sung (test song: asked B minor, sung C# minor).
- `scale: "key"` moves a note to the key when a scale note lies within `max_cents`, else to the nearest semitone.
  Notes further than `max_cents` from their target stay as they are. `verify: "quick"` skips the second separation
  and reports `after` from the tuned stem on the parent's note boundaries (about 3 minutes faster).
- Every job takes `project?`. New versions have `kind` = the job kind, `meta.vocal_edit` (settings + numbers),
  `meta.tools_used` and the tool named in `meta.note` / `meta.edits`; titles end `· tuned`, `· clearer vocal`,
  `· new voice`.

Requirements: refuse `voice-add` without consent; never ship a bundled voice of a real person (for tests, make a
reference from one of the user's own YuE2 vocal stems). Prove each tool with before/after numbers.
Test song: `20261205-075438-dd3a` (Pardesi Shaam source: QC 58, lyric match 48%).

## 4. `lab/listen.py` — a listening model for song understanding

Model: Music Flamingo (`music_flamingo_2601_q8_0`, 9.3 GB, up to 20 min, `--task asr --family audio_flamingo`,
`instruct=`). Use one model load for several questions (`--request-sequence`; check `audiocpp_cli --help`).
Licence: NVIDIA non-commercial: analysis text only, record in CAPS and in `listen.json`.

| Endpoint | In | Out |
|---|---|---|
| job `listen` | `song`, `depth?` (`quick` = 3 questions, `full` = all) | `{"song": id}`; writes `listen.json`: `{model, created, summary, genre: {primary, sub: [], fusion: []}, tempo_feel, instruments: [], vocals, mood: [], structure, production, strengths: [], weaknesses: [], suggestions: [], raw: {question: answer}, qa: []}`; sets `meta.listen = {genre, mood, summary}` |
| GET `notes` | `song` | that JSON, or `{}` |
| job `ask` | `song`, `question` | `{"song": id, "answer": text}`; appended to `qa` |

Requirements: parse answers into the structured fields robustly (the model returns prose); cross-check the model's
tempo/key claims against `analysis.json` and mark disagreements (`checks: [{claim, measured, agrees}]`) rather than
trusting either blindly. Test on `20261203-223845-bf57` (Ek Naya Raag) and the reference `20261205-065033-ref0`.
Built (docs/lab/listen.md): `listen.json` also has `license, depth, duration, seconds, claims {bpm, meter, key}`,
`checks: [{topic, claim, measured, agrees, note?, source?}]` (topics: tempo, key, meter, instrument, vocals, language,
missed, production, duration, structure), `unchecked: [{claim, why}]`, `raw_by_id`, `prompts`. `qa` entries are
`{q, a, t, seconds, checks?}`. `GET notes` redoes the checks when `analysis.json` is newer than the notes.

## 5. `lab/genre.py` — genre atlas and DNA profiles

No model. Data: `lab/data/genres.json`, at least 40 genres with real depth, strong on South Asian styles (bhangra,
Punjabi folk/tappe, qawwali, ghazal, filmi/Bollywood eras, Hindustani and Carnatic classical forms, bhajan/kirtan,
Sufi rock, Indo-house, desi hip hop, garba, lavani, Rabindra sangeet) alongside the global set (afrobeats, amapiano,
afro house, reggaeton, trap, drill, boom bap, house, techno, trance, DnB, dubstep, lo-fi, R&B, soul, funk, disco,
pop, rock, metal, punk, jazz, blues, country, reggae, dancehall, K-pop, synthwave, ambient, cinematic/orchestral).
No real people's names anywhere in the data (UI rule).

Each genre: `slug, name, family, aka, tempo: [lo, hi, typical], meter, feel` (straight/swing/shuffle + off-beat
position), `grids: {kick, snare, hat, perc, bass}` (16-step arrays 0–1; several named variants where the genre has
them), `harmony: {scales_or_ragas, progressions, chord_colour}`, `melody`, `form` (section order + bar counts),
`instruments: {core, colour}`, `vocals`, `lyrics` (themes, structure, language notes), `production: {lufs, low_end,
width, tone, signature_fx}`, `emotion: {valence, arousal, words}`, `prompt` (a YuE2 style line), `pitfalls` (what
makes it sound fake), `fusions`.

| Endpoint | In | Out |
|---|---|---|
| GET `genres` | `q?`, `family?` | `{"genres": [{slug, name, family, tempo, meter, emotion, tags}], "families": []}` |
| GET `genre` | `slug` | the full entry |
| GET `profiles` | — | `{"profiles": [{slug, name, songs, created, summary}]}` |
| POST `profile-build` | `name`, `songs: [ids]` (need `analysis.json`), `genre?` | `{"profile": slug}`; `outputs/profiles/<slug>.json`: aggregated tempo range, swing, mean groove grids, chord loops, tonal balance, stem balance, loudness/LRA, emotion stats + mean path, form, tags |
| POST `profile-delete` | `profile` | `{ok}` |
| GET `match` | `song`, and `profile` or `genre` | `{score, parts: {tempo, swing, groove, harmony, tone, balance, loudness, emotion, form}, advice: [{part, text}]}` (generalises `tools/groove_match.py`) |
| GET `classify` | `song` | `{"top": [{slug, name, score, why}]}` from feature distance to the atlas; adds the listening model's genre if `listen.json` exists |
| GET `suggest` | `genre` or `profile`, `topic?`, `language?` | `{style, bpm, keys: [], structure: [{name, bars}], lyric_tips: [], template, master_preset}` to prefill Create |

Requirements: validate the data file in tests (every field present, 16-step grids, tempo ranges sane, no duplicated
slugs). Sanity-check `classify` on the analysed library songs and report the confusion you see.

As built (additive to the table above; how-to and measured numbers in `docs/lab/genre.md`):
- Entries also carry `tags`, `origin`, `steps` (cycle length; 16 = one 4/4 bar), `feel.steps_per_beat` (4 sixteenths,
  3 compound, 2 adi-tala halves, 1 one matra per step), `variants: [{name, note, grids, steps?, steps_per_beat?, tempo?}]`
  (a top-level list, not inside `grids`), `fusions: [{with: slug, how}]`, `form: {sections: [{name, label, bars}], note}`
  and `dna` (the numeric targets the scorers use). `feel.offbeat` is on the scale of `groove.offbeat_position`.
- GET `genre` adds `patterns: [{name, note, steps, steps_per_beat, tempo, grids}]` (main grid + variants in one list).
- `match` parts are objects `{score 0-100 | null, note, ...detail}`; null = not measurable (e.g. a tala has no 16-step
  grid). Also returns `target` and `measured`. `song` may be `analysis:<folder>` (outputs/analysis).
- `classify` items add `family`, `parts`; the listening model's genre is appended with `source: "listen"`; the result
  adds `confidence` (`high` | `medium` | `low`) and `measured`.
- `suggest` adds `source` and `avoid` (the pitfalls); structure items carry the genre's own `label`.
- `genre.kit_templates()` returns every pattern as a groove template in `lab/kits.py`'s shape, with `steps_per_beat`.
- FILES: `profiles` → `outputs/profiles/`.

## 6. `lab/arc.py` — emotion arc as an input

No model (ffmpeg + `emotion.py`).

| Endpoint | In | Out |
|---|---|---|
| GET `presets` | — | `{"presets": [{slug, name, desc, points: [[t 0–1, valence, arousal]]}]}`: slow burn, wave, drop, plateau-and-release, rise, fall, journey-and-return, plus `like:<song id>` for each analysed song |
| POST `plan` | `arc` (`{points}` or preset slug), `duration`, `genre?`, `bpm?`, `key?`, `language?` | `{sections: [{name, t0, t1, bars, v, a, word, energy 1–5, density, hint}], style_additions, lyrics_skeleton, notes}` to prefill Create |
| POST `set` | `song`, `arc` | saves `meta.arc` |
| GET `fit` | `song`, `arc?` (JSON or preset; default `meta.arc`) | `{score 0–100, rmse_v, rmse_a, corr_a, sections: [{name, target_a, got_a, delta}], series: {t, target_v, target_a, got_v, got_a}}` |
| job `arc-shape` | `song`, `arc`, `strength` 0–1, `master?` | `{"song": new id, "fit_before", "fit_after"}`: stem automation per section (drum/bass/other/vocal gains, brightness tilt, level) to move the measured arousal toward the target; needs stems |

Requirements: the shaping must be audibly sane (limit moves to ±6 dB, ramp across section boundaries, no clicks) and
must actually improve `fit` on the test song: report before/after. Test song: `20261205-082902-0425` (Chann Di Raat).

## 8. `lab/finish.py` — finishing tools

Models: UniverSR audio (`models/UniverSR-GGUF/universr-audio-orig.gguf`, mono 48 kHz out: process L/R or mid/side),
SAM Audio (`sam_audio_base_q8_0`, text-described separation, mono 48 kHz out).

| Endpoint | In | Out |
|---|---|---|
| job `air` | `song`, `amount` 0–1, `crossover_hz?` (default ~9000) | `{"song": new id, "bands_before", "bands_after"}`: keep the original below the crossover, add generated highs above it, level-matched, then master |
| job `extract` | `song`, `prompt` (e.g. "sitar"), `anchors?` | `{"song": id, "stem": name}`: writes `stems/x-<slug>.wav` (+ residual) and lists it in `GET extracts` |
| GET `extracts` | `song` | `{"extracts": [{name, prompt, url, rms_db, created}]}` |

Requirements: `air` must not change the mix below the crossover (null test below the crossover within −40 dB) and must
measurably lift the Brilliance/Air bands; report mono compatibility. Test song: `20261203-223845-bf57`.
Built (docs/lab/finish.md): `air` also takes `stereo` (auto|lr|mid), `preset`, `target`, `seed`, `project`; result adds
`lift_db, null_db, null_after_master_db, mono {...}, master {...}` and is saved as `air.json` in the new version.
Extract entries also carry `residual, residual_url, peak_db, residual_rms_db, mix_rms_db, silent, profile_db` (RMS per
5 s), `active_share, active_from`; the job result repeats the levels.

## 9. `lab/release.py` — release pack

No model. Existing code to reuse: `song_action` export/bundle in `songstudio.py`, `rights.py` (provenance, disclosure,
`tags_for_export`), `audiolab.master/export`.

| Endpoint | In | Out |
|---|---|---|
| GET `preview` | `song` | `{files: [], checks: [{id, ok, level, text}], meta}`: loudness and true peak per platform, clipping, head/tail silence, metadata complete, rights status, model-name leak scan |
| POST `metadata` | `song`, `title, artist, album, genre, year, isrc, language, explicit, description` | saved as `meta.release_meta` |
| GET `lrc` | `song` | `{"lrc": text}` synced lyrics from `words.json` (falls back to plain lyrics) |
| POST `cover` | `song`, `style?`, `seed?` | `{svg_url, png_url}`: generative cover art from the song's emotion path and palette, 3000×3000 PNG (title + artist typeset; no model names) |
| job `release-pack` | `song`, `platforms: []`, `stems?`, `formats?` | `{"song": id, "url": zip, "files": [], "checks": []}`: per-platform masters, WAV 24-bit + MP3/FLAC with clean tags and cover, stems, lyrics.txt, lyrics.lrc, description.txt, credits + AI disclosure, checks report |

Requirements: after export, scan every file's tags and first bytes for model names (`yue`, `ace`, `audiocpp`, `stable`,
`flamingo`, `soulx`, `remake`, `take`); the pack fails if any leak. Test song: `20261205-082902-0425`.

## 7. `lab/cover2.py` — second cover engine (coordinator)

Model: MuLaCover (`mulacover_q8_0`, 8.2 GB). Upstream restricts weights **and outputs** to non-commercial use, so every
song it makes carries `rights_flags: ["nc_output"]` and the UI says so. YuE2 stays the default cover path.
Job `mulacover`: `source` (upload name or song id), `lyrics`, `tags`, `bpm?`, `duration?`, `seed?` → `{"song": new id}`.

## 10. UI (`web/`)

One worker owns `web/*`, `tools/ui-test.mjs` and the server process. Build against the endpoints above; feature-detect
with `GET /api/capabilities` → `lab` (hide or explain anything whose module failed to load or whose model is missing).
Details are in that worker's brief.

## Ownership

| Worker | Files |
|---|---|
| kits | `lab/kits.py`, `tools/groove_beat.py`, `tools/groove_match.py`, `tests/test_lab_kits.py`, `docs/lab/kits.md` |
| vocal | `lab/vocal.py`, `tools/f0_*.py`, `tests/test_lab_vocal.py`, `docs/lab/vocal.md` |
| listen + finish | `lab/listen.py`, `lab/finish.py`, tests + docs for both |
| genre | `lab/genre.py`, `lab/data/genres.json`, tests + doc |
| arc + release | `lab/arc.py`, `lab/release.py`, tests + docs for both |
| UI | `web/*`, `tools/ui-test.mjs`, the server process |
| coordinator | `songstudio.py`, `audiolab.py`, `rights.py`, `emotion.py`, `tools/analyze_track.py`, `lab/cover2.py`, README, CLAUDE.md, `docs/API.md`, downloads |
