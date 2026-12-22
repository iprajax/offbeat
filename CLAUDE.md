# OffBeat — notes for Claude
Local song studio for Apple silicon with 24 GB: ACE Music v1 Flash, YuE2-3B and ACE-Step 1.5. User docs: README.md. API:
docs/API.md. Speeds from before 2026-12-22 are from a base M5 MacBook Air, later ones from an M5 Pro.
Backend modules: songstudio.py (server, jobs), audiolab.py (ffmpeg meters/master/export/remix), qc.py (take checks),
rights.py (licences, provenance, disclosure). Tests: `python3 -m unittest discover -s tests -v`.
- Run with `./start.sh` / `./status.sh` / `./stop.sh` (port 7870). Backend is `songstudio.py`. It is NOT `studio.py`, so that
  qwen-image-studio's `pkill -f "python3 studio.py"` can't kill it.
- Engine: `engine/audiocpp_cli` (audio.cpp 0.9.9, pinned by `./install_engine.sh`; falls back to Homebrew's), one process
  per job. Flash and `--peak-policy lookahead` need 0.9.9. YuE2 progress comes
  from TIMING lines at stage ends (`yue2.semantic.abc_generate_ms`, `yue2.semantic_ms`, `yue2.nar_ms`,
  `yue2.vae_decode_ms`), with in-stage estimates from `outputs/rates.json`.
- The audio runs *ahead* of the written score by a different amount per song (0 to 3 s): it starts about at the score's
  first chord. `score_lead(abc)` reads that; `fit_lead()` measures it from the sung words in the take check and stores
  `meta.lead`, plus `meta.lead_drift` for songs over 2 minutes (the score's tempo is rounded: 0.6 s off by minute 4).
  Use `score_clock(meta, abc)` or `song_lead(meta, abc)`. Never a fixed 1.4 s: on 12 songs that put 47% of words on a
  note, the measured lead 82% (held-out half, songs where the fit is accepted). Waveform time = token frame / 25.
- ACE Music v1 Flash (`--family ace_music`): same 25/s tokens as YuE2, so every YuE2 remake works on its songs. The
  prompt is cut at 4,096 characters without a warning (`flash_text_size`). Default: decoder on the Neural Engine
  (`ace_music.exec_plan={"vae":{"impl":"ane"}}`) + `ace_music.pipeline_overlap=true`: 62 s for a 60 s song instead of 94 s,
  36 dB SNR against the GPU decoder. Languages: its makers list 30 (Hindi yes); its lyric_language.json takes 50 labels
  (`FLASH_CODES`, also Punjabi and Urdu; not Sanskrit, Marathi, Cantonese; Norwegian is `nb`). It garbles Devanagari
  (43-47% of the lyric heard back, 91-96% in Latin letters), so `job_flash` sends `qc.romanise()`; YuE2 and ACE-Step
  sing Devanagari as well as Latin, so they get the lyrics untouched. Licence: the "ACE Music" link to https://acemusic.ai must stay visible in the
  page footer and in README; free commercial use only up to US$500k yearly revenue including affiliates.
- `awake()` holds a `caffeinate -i` during each job: idle sleep once froze a take check for 5 minutes. Time engine runs only
  when `pmset -g log` shows no sleep in between.
- Never edit a shell script while it runs (`download_models.sh` takes many minutes): zsh reads it as it goes.
- Remakes use `semantic_prefix_file` and `stop_after` (see audio.cpp docs/models/yue2.md). cot full/melody + prefix
  requires the score (`abc_file`).
- Cover tools: SheetSage2 (`--task midi`, attention_tile_rows=1024); mel_band_roformer (`--task sep`, needs **44.1 kHz**
  input); qwen3_asr (`--task asr`, prints `text_output=` and writes no file). YouTube via yt-dlp (`/api/fetch-url`).
- Gotchas: `ls`→eza and `cat`→bat aliases (use /bin/ls, `command cat`); Python 3.9 stdlib only; abcjs's responsive
  mode sizes its own container, so render into an inner div.
- Design: Material 3 Expressive, neutral surfaces + one accent (default coral), no blue/purple.
- Covers: YuE2 hums through sections labelled intro/outro/inst, so it needs verse/chorus `%` labels to sing words.
  `fit_sections()` relabels the vocal blocks from the lyric sections, and `lead_to_vocal()` swaps the Ins melody into
  Vocal for instrumental sources. Verify covers by separating the vocals and running qwen3_asr on them; a vocal track
  near -90 dB means nothing was sung.
- Mastering never uses ffmpeg `loudnorm` (it goes dynamic on music and flattens LRA): tone chain → static gain →
  alimiter at 192 kHz (-1.2 dB) → measure → correct, max 3 passes.
- Take checks: separate vocals (cached in stems/), Qwen3-ASR with `--audio-chunk-mode fixed --audio-chunk-seconds 20`
  plus forced aligner + `qwen3_asr.vad_model_path=models/silero_vad` (the brew build has no bundled VAD; VAD chunking
  dropped rap verses). Aligner `start_sample` is in the INPUT file's sample rate. The aligner has no Hindi and returns
  no words for it: `align_words()` aligns the heard text in Latin letters as English (parts of 100 s: it refuses more than ~2 min). ASR hallucinates machine-gun "oh oh"
  runs over instrumentals: `qc.clean_words` drops them. Exact-repeat loop detection on YuE2 tokens does not work.
- ACE-Step: `--model models/ACE-Step1.5-GGUF/turbo/ace-step-1.5-turbo-bf16.gguf`, keep `use_cot_caption=false` so
  the planner keeps the prompt; 30 s song ≈ 47 s, 12.6 GB peak on this Mac. Don't use fully-q8 ACE (planner breaks).
- YuE2 licence: individuals may monetise outputs (GitHub MODEL_LICENSE, 2026-09-16); HF copies still say plain NC.
- Analysis: `emotion.py` (valence/arousal model) + `tools/analyze_track.py` (report). Qwen3-ASR ignores `--language`
  when the forced aligner is on: for Punjabi/Urdu songs it then outputs Chinese; run_stages.sh uses 10 s chunks with
  `--language hi` instead. Fold drum grids per 16 s chunk (tempo drift smears whole-song folds).
- YuE2 can't hit a reference groove from the prompt (afro/reggaeton/amapiano prompts scored 49-58 vs SAANJH).
  tools/groove_beat.py rebuilds drums+bass from the reference grid instead (scored 81). Remix gains must be pulled
  down before mastering, or the sum clips.
- Lab tools live in `lab/*.py` (loaded by `load_lab()`; contract in docs/LAB.md). Never `import songstudio` inside lab code
  (server runs as __main__): use the `S` passed to `register()`. Jobs share a cross-process engine lock
  (`outputs/.engine.lock`); manual engine runs go through `tools/gpu_run.py`. `audiocpp_model_manager install` hangs in its
  verify step on big files: use `hf download` (download_models.sh lab). Listening model peaks ~16 GB: never alongside YuE2.
- Rubber Band 4.0 (`brew install rubberband`) does key/tempo changes: `-3 -F` for vocals
  (formants kept), `--centre-focus` on stereo mixes. ffmpeg here has no rubberband/drawtext/libass filters.
