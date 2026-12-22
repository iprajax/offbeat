# OffBeat — notes for Claude
Local YuE2-3B + ACE-Step 1.5 song studio on a base M5 MacBook Air (24 GB). User docs: README.md. API: docs/API.md.
Backend modules: songstudio.py (server, jobs), audiolab.py (ffmpeg meters/master/export/remix), qc.py (take checks),
rights.py (licences, provenance, disclosure). Tests: `python3 -m unittest discover -s tests -v`.
- Run with `./start.sh` / `./status.sh` / `./stop.sh` (port 7870). Backend is `songstudio.py`. It is NOT `studio.py`, so that
  qwen-image-studio's `pkill -f "python3 studio.py"` can't kill it.
- Engine: `/opt/homebrew/bin/audiocpp_cli --task gen --family yue2 --backend metal`, one process per job. Progress comes
  from TIMING lines at stage ends (`yue2.semantic.abc_generate_ms`, `yue2.semantic_ms`, `yue2.nar_ms`,
  `yue2.vae_decode_ms`), with in-stage estimates from `outputs/rates.json`.
- The audio runs ~35 frames (1.4 s) *ahead* of the written score: section time = score time − 1.4 s.
  Waveform time = token frame / 25.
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
  dropped rap verses). Aligner `start_sample` is in the INPUT file's sample rate. ASR hallucinates machine-gun "oh oh"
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
- Rubber Band 4.0 is installed (`/opt/homebrew/bin/rubberband`, via brew) for key/tempo changes: `-3 -F` for vocals
  (formants kept), `--centre-focus` on stereo mixes. ffmpeg here has no rubberband/drawtext/libass filters.
