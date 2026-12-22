# OffBeat Lab 2: twenty more tools (started 2026-12-05)

Same plug-in system and the same rules as `docs/LAB.md` §0 (loader, helpers on `S`, job conventions, engine lock,
code rules, tests, evidence). Read that section first: everything in it applies here unchanged. In short:
- stdlib + ffmpeg on the server
- numpy and friends only in `tools/*.py` run with `uv run`
- never `import songstudio` in lab code
- no model names in titles, filenames or tags
- derived versions never overwrite the parent
- no git commits

Derived test versions go in project **"Lab tests 2"**.

**This ffmpeg build lacks** `rubberband`, `drawtext`, `subtitles`/libass. It has `deesser`, `stereotools`,
`extrastereo`, `showwaves`, `showspectrum`, `afir`, `firequalizer`, `atempo`, `asetrate`. If you need more, get it
another way: `uv run --with <pkg>`, or `brew install <formula>` (never sudo). Say what you installed.

**Songs are YuE2.** Anything that generates a *song* uses YuE2 (the user's standing rule). Other models may make
parts: drums, effects, restoration, analysis.

## Features

| # | Feature | Module | Where in the UI |
|---|---|---|---|
| 1 | **Stem mixer**: per-stem gain/pan/mute/solo, bounce to a new version | `lab/mixpro.py` | Mix tab |
| 2 | **Reference match**: match tonal balance, loudness and width to a reference song | `lab/mixpro.py` | Mix tab |
| 3 | **Stereo and mono check**: correlation, per-band width, mono fold-down loss, fix (bass mono, width) | `lab/mixpro.py` | Mix tab |
| 4 | **Restore**: clean codec artefacts and smeared highs with the restoration model (Apollo, installed) | `lab/mixpro.py` | Mix tab |
| 5 | **Key and tempo**: shift key by semitones / change BPM with formant-safe stretching | `lab/edit.py` | new Edit tab |
| 6 | **Radio edit / length cut**: cut to a target length on bar and section boundaries with crossfades | `lab/edit.py` | Edit tab |
| 7 | **Mashup**: vocals of song A over the instrumental of song B, key- and tempo-matched | `lab/edit.py` | Edit tab |
| 8 | **Harmonies**: scale-aware harmony vocals (3rd/5th/octave) from the lead, mixed in | `lab/edit.py` | Vocal tab |
| 9 | **Structure map**: self-similarity matrix, repeats, detected sections vs. the written score | `lab/insight.py` | Emotion → Understand |
| 10 | **Chords and MIDI**: chord timeline with Roman numerals and borrowed chords, MIDI export (melody/chords/bass/drums) | `lab/insight.py` | Score tab |
| 11 | **Instrument timeline**: what plays when (tagging over time windows) | `lab/insight.py` | Emotion → Understand |
| 12 | **Sounds like**: library search by sound (tempo, key, timbre, mood, groove); near-duplicate warning | `lab/insight.py` | Library + song header |
| 13 | **Raga lens**: likely raga/thaat from vocal pitch-class histogram + characteristic phrases | `lab/raga.py` | Emotion → Understand |
| 14 | **Taal lens**: rhythm cycle (teentaal, keherwa, dadra, rupak, bhangra chaal...) from the drum grid | `lab/raga.py` | Groove tab |
| 15 | **Lyric lab**: rhyme scheme, syllables per line vs. melody notes, hook repetition, rhyme suggestions (Hindi/Punjabi romanised + English) | `lab/lyriclab.py` | Create (lyrics editor) |
| 16 | **Hum to song**: record or upload a hum → melody → score → YuE2 song that follows it | `lab/create.py` | Create |
| 17 | **Take farm**: N seeds of one prompt queued, auto-ranked (take check + groove + genre fit), best kept | `lab/create.py` | Create |
| 18 | **Prompt coach**: learns from your library (ratings, QC, favourites) which prompt words work | `lab/create.py` | Create |
| 19 | **Lyric video + Shorts**: MP4 with cover art, waveform and synced lyrics; best 15/30/60 s vertical clip | `lab/share.py` | Release tab |
| 20 | **Karaoke / sing-along**: instrumental + scrolling lyrics + live mic pitch vs. the singer's notes, score | `lab/share.py` + web | Player (Karaoke button) |

Each module documents its endpoints in its own section below ("As built"): job kinds and params, GET/POST names,
result shapes. The UI worker builds against those sections.

## Ownership

| Worker | Files | Test song (read-only; derive versions from it) |
|---|---|---|
| mixpro | `lab/mixpro.py`, `tools/mixpro_*.py`, `tests/test_lab_mixpro.py`, `docs/lab/mixpro.md` | Chann Di Raat `20261205-082902-0425`; reference SAANJH `20261205-065033-ref0` |
| edit | `lab/edit.py`, `tools/edit_*.py`, `tests/test_lab_edit.py`, `docs/lab/edit.md` (may *call* `tools/f0_*.py`, not edit them) | Raat Di Sadak `20261205-083836-2333`; mashup partner Maa Di Bukkal (source) `20261205-084042-b5cb` |
| insight | `lab/insight.py`, `tools/insight_*.py`, tests + doc | Ek Naya Raag (YuE2) `20261203-223845-bf57` |
| raga + lyriclab | `lab/raga.py`, `lab/lyriclab.py`, `lab/data/ragas.json`, `lab/data/taals.json`, `lab/data/rhymes_*`, tools + tests + docs | Kaali Aankhen classical `20261203-232322-a9be`, Ragatrance 11.5 `20261202-195219-5998`; lyrics: Pardesi Shaam `20261205-080631-517a` |
| create | `lab/create.py`, `tools/create_*.py`, tests + doc | makes new YuE2 songs in "Lab tests 2" (keep them short: 30-40 s) |
| share | `lab/share.py`, `tools/share_*.py`, tests + doc | Mitti Di Khushboo `20261205-081957-c6dd` |
| UI | `web/*`, `tools/ui-test.mjs`, the server process (restart it to load new modules) | all |
| coordinator | `songstudio.py`, `audiolab.py`, `rights.py`, README, CLAUDE.md, `docs/API.md` | |

Need a change in a file you don't own? Don't make it. Put the exact diff in your final report and work around it.

## As built

(each worker fills in its own section)

### mixpro

`lab/mixpro.py` (how-to + measured numbers: `docs/lab/mixpro.md`). Meters: `tools/mixpro_dsp.py` (numpy via uv).
Measurements are cached in `outputs/mixpro/<song id>/` (FILES area `mixpro` → `/files/x/mixpro/...`); library song
folders are never written to. Every job takes `project?`; new versions carry `kind` = job kind and the settings in
`meta.mix` / `meta.ref_match` / `meta.stereo_fix` / `meta.restore`. Mastering everywhere is `audiolab.master`
(`preset?` default `transparent`, `target?` LUFS default = the parent's loudness, ref-match: the reference's).

**1. Stem mixer**

| Endpoint | In | Out |
|---|---|---|
| GET `mixer` | `song` | `{song, stems_ready, stem_names, pan_law: "web-audio-stereo-panner", gain_range_db: [-60, 12], headroom_db, duration, song_url, settings: {stems: {<name>: {gain_db, pan, mute, solo}}, preset, target}, stems: [{name, url, preview_url, rms_db, peaks: [800 floats]}], needs?: "mix-prepare"}`. `stems` is `[]` and `needs` is set when the song has no stems. First call builds the previews (~5 s), then instant |
| job `mix-prepare` | `song` | `{"song": id, stems: [...names], mixer: [...as GET mixer stems]}`: 6-stem split if missing (RoFormer + 6-stem, ~2-3 min), then the previews |
| POST `mixer-save` | `song`, `stems` (as below), `preset?`, `target?` | `{ok, settings}`: stored for GET `mixer` (no audio made) |
| job `mix-bounce` | `song`, `stems` (object or JSON string; omitted stems = unity), `preset?`, `target?` | `{"song": new id, parent, stems (normalised), audible: [names], headroom_db, pre_master_peak_db, pre_master_clipped, master: {preset, target, lufs, true_peak, lra, gain}, lufs_before, neutral_null_db (only for all-unity settings), seconds}`; title `· remix`; `mix.json` in the new version |

Stems: `vocals, drums, bass, guitar, piano, other` (`vocals` includes the splitter's vocal bleed, `other` the
residual, so the six at unity rebuild the mix: measured -60.6 dB null). Per stem `{gain_db: -60..12 (≤ -60 = off),
pan: -1..1, mute, solo}`; any `solo` → only soloed stems play. **Preview in the browser**: fetch the six
`preview_url`s (AAC 256k, decode aligned with the WAVs, lag 0), one `GainNode` + `StereoPannerNode` per stem, start
all `AudioBufferSourceNode`s with the same `when`/offset. The bounce uses the same pan law as `StereoPannerNode`
(balance law for stereo input; pan 0 = untouched), so what you hear is what is bounced. Stems are pulled down
`6 dB + the largest boost` before the sum, then mastered back.

**2. Reference match**

| Endpoint | In | Out |
|---|---|---|
| GET `ref-curves` | `song` + `reference` (library song id) or `upload` (file in uploads), `strength?` 0-1 (default 1), `max_db?` (default 4, max 6), `width?` (default true) | the plan, no audio made: `{planned: true, centers: [28 Hz], before: [dB], reference: [dB], eq_db: [dB], predicted: [dB], width_db, distance_before, distance_predicted, song_id, reference_label, reference_song, levels: {crest_db, side_mid_db, corr_mean, peak_db, rms_db}, reference_levels: {...}}` (~2 s uncached) |
| GET `ref-curves` | `song` = a version made by `ref-match` (no reference) | the stored report (shape of the job result below) |
| job `ref-match` | `song`, `reference` or `upload`, `strength?`, `max_db?`, `width?` (bool), `loudness?` (bool, default true = master to the reference's LUFS) | `{"song": new id, song_id (same), parent, centers, before: [dB], reference: [dB], after: [dB], eq_db, width_db, strength, max_db, distance_before, distance_after, distance_predicted, improved, reference_label, reference_song, loudness: {before, reference, target, after}, crest_db: {before, reference, after}, side_mid_db: {...}, corr_mean: {...}, master, seconds, curves: url}`; title `· matched`; `refmatch.json` in the new version |

Curves are tonal balance in dB per third-octave band (31.5 Hz-16 kHz), each levelled on its mean over 50 Hz-12.5 kHz,
so loudness drops out. Chart: `before`, `after` (or `predicted` in a plan), `reference`, and `eq_db` (the EQ applied). Distance = RMS dB
difference to the reference over the 28 bands. EQ: difference smoothed over neighbours, re-centred, capped ±`max_db`,
× `strength`, no boost above the song's own HF cut-off; linear-phase (firequalizer). Width: side level moved toward
the reference's side/mid ratio (150 Hz-8 kHz), capped ±3 dB, above 120 Hz only.

**3. Stereo and mono check**

| Endpoint | In | Out |
|---|---|---|
| GET `stereo` | `song` | `{song, ok, side_mid_db, mono_loss_db, corr: {mean, low_mean, min, low_min, step_s, series: [..], low_series: [..]}, bands: [{name, hz, level_db, width_db, mono_loss_db, corr}] (10 octave bands 31.5 Hz-16 kHz), warnings: [{id, level: bad\|warn\|info, text}], suggest: {mono_below, width}}` (~1.5 s uncached) |
| job `stereo-fix` | `song`, `mono_below?` (Hz, default 120; 0 = off; 40-300), `width?` (% of side level above the split, default 100; 0-200), `preset?`, `target?` | `{"song": new id, parent, mono_below, width, before: {side_mid_db, corr_mean, low_corr, low_corr_min, mono_loss_db, width_db: [10], band_mono_loss_db: [10], band_names, warnings: [ids]}, after: {...}, master, lufs_before, seconds}`; title `· stereo fixed` |

`corr.series` / `low_series`: correlation (-1..1, `null` where silent) every `step_s` seconds, broadband and below
120 Hz. `min` / `low_min` count only points within 20 dB of the loudest. `width_db` = side minus mid; `mono_loss_db`
= mono fold-down level minus stereo level (0 = nothing lost, -3 = uncorrelated, below -3 = phase cancelling).
Warning ids: `bass-phase`, `bass-wide`, `mono-loss-<band>`, `corr-dips`, `narrow`, `wide`. The fix only touches the
side channel (mid untouched): side' = k·S + (g − k)·HP(S).

**4. Restore** (Apollo, `models/Apollo-GGUF/apollo-orig.gguf`, family `apollo`, task `s2s`, 44.1 kHz stereo)

| Endpoint | In | Out |
|---|---|---|
| job `restore` | `song`, `amount?` 0.05-1 (wet share, default 1), `preset?`, `target?` | `{"song": new id, parent, amount, before: {above_10k_db, above_16k_db, flatness_6_16k, cutoff_hz, crest_db, side_mid_db}, after: {...}, null: {db, fit_db, fit_gain_db, lag_ms, band_names, band_db: [10]}, model_seconds, rtf, master, lufs_before, chunk: {...}, seconds}`; title `· restored`; `restore.json` in the new version |
| GET `restore-info` | `song` (a restored version) | that report, or `{}` |

Restore runs the song in 10 s parts (one model load; ~0.5 s of compute per second of audio, so ~1.5 min for a
3-min song plus waiting for the engine). `chunk: {seconds, overlap}`. Copy for the UI: made for codec-damaged audio
(MP3/YouTube rips: SAANJH gained +23.6 dB above 16 kHz); on a clean YuE2 render it acts as a de-noiser and takes a
little air off (Chann Di Raat: -8 dB above 16 kHz), so suggest `amount` 0.3-0.5 there.

`caps.features` has `mixer, ref-match, stereo, stereo-fix, restore` booleans; `caps.models.apollo.installed`.

### edit

`lab/edit.py` + `tools/edit_dsp.py` (numpy via uv). Pitch/time: Rubber Band 4 CLI, R3 engine, `-F` formant preservation
on vocals, `--centre-focus` on stereo (`brew install rubberband`, GPL, run as a separate program). How-to + measured numbers: `docs/lab/edit.md`.
Every job takes `project?`; new versions get `kind` = job kind, `meta.edit = {tool, ...settings, verify: {...}}`,
`meta.tools_used` += `rubberband` (+ `mel_band_roformer` when stems are used), the tool named in `meta.note`/`edits`.
Times are seconds in the song's audio; section indices are those of `song-info.sections` / `cut-plan.sections`.

| Endpoint | In | Out |
|---|---|---|
| GET `song-info` | `song` | `{song, title, duration, bpm` (measured from the audio), `bpm_declared, bpm_hint, tempo_candidates, key` (e.g. "F# minor"), `key_source` (score\|analysis\|song\|measured), `key_fit, key_measured, key_candidates: [{key, tonic, mode, r}], declared_key, beats: [t], downbeats: [t], beats_per_bar, grid_steadiness, tracker_agree, sections: [{index, name, t, bar0, bar1, t0, t1, bars, snap_ms}], has_stems}`. Cached per song (`outputs/lab-edit/cache/`); first call ~3 s |
| job `retune-song` | `song`, `semitones` (int −6..+6, default 0), `bpm?` (target; 0.5×–1.6× the measured tempo), `formant?` (default true), `mode?` (`stems` default: vocal with formants kept + instrumental, summed \| `mix`: whole mix in one pass) | `{"song": new id, semitones, bpm_from, bpm_to, time_ratio, key_from, key_to, verify: {tempo: {target, measured, measured_folded, error_pct, candidates, grid_steadiness}, key: {from, to, key_source, measured_before, measured_after, chroma_shift, chroma_shift_r, shift_ok}, duration: {before, after, expected}, artefacts: {onset_crest_before/after, bands_db_before/after, band_change_db: [7], correlation_before/after, vocal_pitch: {before/after: {voiced_pct, jitter_cents}}}, lufs, true_peak, seconds}}`. Title `"<title> · +2 st"`, `"· 100 BPM"` or both; `meta.bpm`, `meta.key`, `meta.sections` updated; score/tokens not copied |
| GET `cut-plan` | `song`, `target_seconds` (≥ 15) **or** `keep` (section indices: `"0,1,2,4"` or JSON list) | `{song, duration, bpm, target, length, ending: "natural"\|"fade", fade_out, xfade, kept: [i], dropped: [i], seams: [out t], segments: [{index, name, part: whole\|start\|end, src_t0, src_t1, out_t0, out_t1, joined?: [i]}], sections: [as song-info], out_sections: [{t, name}]}` (no rendering; ~0 s once the grid is cached) |
| job `cut` | same as `cut-plan` | `{"song": new id, plan: {...cut-plan minus sections}, verify: {length, target, seams: [{t, from, to, src_out_beat_offset_ms, src_in_beat_offset_ms, phase_slip_ms, before_db, after_db, step_db}], span_phase_slip_ms: [per kept span], typical_step_db, p90_step_db, bpm_after, grid_steadiness_after, lufs, true_peak}}` (`phase_slip_ms` ≈ 0 = the cut kept the beat`. Title `"· radio edit"` (target ≥ 90 s) or `"· 60 s edit"` |
| GET `mashup-plan` | `a` (vocal source), `b` (instrumental source), `shift?` (semitones or `auto`), `fit?` (`extend` default: B is lengthened by whole bars of its longest vocal section, inserted before its last section \| `trim`: vocal fades one bar before B ends) | `{a, b, a_title, b_title, a_key, b_key, a_bpm, b_bpm, a_bpm_felt, time_ratio, stretch_pct, shift, shift_options: [{semitones, target, relation}], vocal_key_after, anchor: {a_section, a_time, b_section, b_time}, offset` (where A's 0 s lands in B), `fit, b_duration, vocal_span: [t0, t1], b_segments, b_extend: {bars, from_section, at, seconds}\|null, length, vocal_cut}`. 400 when the stretch would exceed 0.7–1.45× |
| job `mashup` | `a`, `b`, `shift?`, `fit?`, `vocal_db?` (extra vocal gain on top of the automatic balance) | `{"song": new id, plan: {...}, verify: {beat_error_ms: {median, p90, beats} (A's grid vs B's grid), downbeat_error_ms: {median, bars}, audio_beat_error_ms: {before_refine, after_refine, abs_median, abs_p90, beats} (beat analysis of the rendered, stretched A instrumental vs B's), align: {grid_offset, refine_ms, offset}, key: {vocal_key_after, b_key, vocal_chroma_key, vocal_fit_to_b_key, vocal_vs_backing_chroma_r, best_rotation, best_rotation_r, agrees}, balance_db: {b_original, a_original, target, mashup, vocal_gain_db}, length, lufs, true_peak, pre_master_peak_db}}`. Derived from **B** (parent = b), title `"<B title> · mashup"`; `meta.rights_flags` = union of both songs' flags, `meta.mashup = {a, b, a_title, b_title}`, `lyrics`/`language` from A, `bpm`/`key` from B |
| job `harmony` | `song`, `intervals` (1–4 of `3rd up, 3rd down, 4th up, 4th down, 5th up, 5th down, 6th up, 6th down, octave up, octave down`; list or comma string), `level_db?` (−24..0 under the lead, default −6), `sections?` (indices or kinds, e.g. `["chorus"]`; default everywhere), `width?` (0–1, default 1: delay/detune/pan), `key?` (override), `strict?` (default false: a diatonic 5th that is a tritone is replaced by the in-scale 4th; true keeps it) | `{"song": new id, intervals, key, key_source, level_db, verify: {voices: [{interval, notes, shifts: {semitones: notes}, tritones_replaced, voiced_frames, in_key_pct, on_target_pct}], key, key_source, ref_cents, lead_in_key_pct, harmony_bus_peak_db, mix_peak_db_before_master, true_peak, lufs, clipped}}`. Title `"· harmonies"`; score/tokens kept (timing unchanged) |

`CAPS()` → `{rubberband, numpy_tools, separator: {installed, model, license, install?}, intervals: [...], limits: {...},
features: {"retune-song", cut, mashup, harmony: bool}}`. Jobs needing stems run the vocal separator first when a song
has none (engine lock, ~0.65× song length). Measured on this Mac (107 s song, stems cached): `cut` 15 s, `retune-song`
63 s, `harmony` (3 voices) 48 s, `mashup` 137 s. Examples in project "Lab tests 2": cut `20261205-215833-c6d0`,
retune `20261205-220144-c3ed`, mashup `20261205-220757-9d67`, harmonies `20261205-221059-8098`.

### insight

`lab/insight.py` (module `insight`) + `tools/insight_features.py` (numpy via uv). How-to + measured numbers:
`docs/lab/insight.md`. Per-song caches in the song folder (nothing else is written there): `insight_features.json`
(beats, SSM, chords, vector; rebuilt when `song.wav` is newer or the tool version changes), `insight_vector.json`
(compact sounds-like vector), `insight_instruments.json` (tagger timeline), `insight.mid`. All times are seconds of
the song's **audio** (the written score is moved earlier by `S.song_lead(meta, abc)`, as everywhere). Structure, chords, MIDI, similar and
the map are CPU only: first call on a song ≈ 1-1.5 s (features), then cached (2-20 ms; similar ≈ 0.3 s). Only the
`instruments` job runs a model (CED tagger, engine lock).

| Endpoint | In | Out |
|---|---|---|
| GET `structure` | `song`, `fresh?` (1 = recompute) | `{song, duration, bpm, beats_per_bar, bar_seconds, form: "A B C D C", segments: [{index, t0, t1, label, bars, energy_db, score_name\|null}], boundaries: [t], novelty: {t: [beat times], v: [0-1 per beat]}, ssm: {size (≤200), step_beats, times: [t of each row/col], data: [[0-100]] (size×size, rank-normalised similarity)}, repeats: [{label, segments: [index], count, similarity 0-1}], params, computed, score: {source: "score", lead_s: 1.4, sections: [{name, t0, t1}]} \| null, agreement: {tolerance_s (= 1 bar), score_boundaries, detected, hits, recall, precision, f1, chance_recall, matched: [{score_t, name, detected_t, delta}], missed: [{t, name}], extra: [t], label_pairs, label_agree_pct} \| null}`. `score`/`agreement` only for songs with their own YuE2 score |
| GET `chords` | `song`, `source?` (`auto` default = first of `score` \| `transcribed` \| `audio`), `fresh?` | `{song, source, sources: [available], key: {name, tonic (0-11), mode, source, audio: {name, score}, score: K-value\|null, candidates: [{name, score}]}, chords: [{t0, t1, name, roman, degree (semitones above tonic), quality, diatonic, kind: diatonic\|borrowed\|secondary\|chromatic\|unknown, note}], summary: "i–VI–iv–VI loop in Bb minor, most of the song; cadences: plagal", loops: [{roman, count, size}], cadences: [{t, kind: authentic\|minor-v\|plagal\|subtonic\|leading-tone\|deceptive\|half, from, to, roman: "V→i", at_section_end}], borrowed: [{name, roman, kind, note, count}], counts: [{name, roman, count, seconds, kind, note}], agreement: {against: "audio", exact_pct, root_pct, seconds} \| null, audio_chords?: [[t0, t1, name, conf]]}`. Roman numerals: minor keys count from natural minor (i ii° III iv v VI VII); secondary dominants read `V/V` |
| GET `midi` | `song`, `align?` (`audio` default: 0 s = start of the audio; `score`: score bar 1 at 0 s), `tracks?` (comma list of `melody, lead, chords, bass, drums`; default all available) | `{song, file: "insight.mid", url: "/files/x/insight/<id>/insight.mid", align, tempo_bpm, ppq: 480, duration, lead_s, chord_source, tracks: [{name, channel (1-16), program (GM, null for drums), notes}], check: {ok, format, tracks, tempo_bpm, notes: {name: n}}}`. Type-1 file, one tempo; drums on channel 10. 400 when there is nothing to export |
| job `instruments` | `song`, `hop?` (s, default 2), `window?` (s, default 3), `sources?` (`mix` \| `mix+stems`, default `mix+stems` when the song has stems) | `{"song": id, groups: [names that play], seconds, agreement}`; writes `insight_instruments.json`. Engine time: ≈ 10 ms per window plus ~2 s load per source on an idle GPU (90 s song, mix + 5 stems: under 30 s); measured up to 0.45 s a window while the machine was busy (2 min) |
| GET `instruments` | `song` | `insight_instruments.json` or `{}`: `{song, created, window, hop, sources, threshold, model, times: [window centres], groups: [{name, label, source: "stem"\|"tagger", active_pct, peak, series: [tagger 0-1 per window], active: [bool per window], stem_db?: [stem minus mix dB per window], top_labels: [{label, mean}]}] (sorted by active_pct), spans: [{group, t0, t1}], agreement: {group: {stem, windows, agree_pct, corr, stem_active_pct, tagger_active_pct}}, agreement_mix_only?, tags_mean: {AudioSet label: mean}, seconds}`. Groups: vocals, drums, tabla, percussion, bass, guitar, sitar, flute, piano, organ, synth, strings, brass, bells (labels in `caps.groups`). `vocals`/`drums`/`bass` take `active` from their stem when the song has stems (`source: "stem"`), all others from the tagger (score ≥ `threshold`) |
| GET `similar` | `song`, `n?` (1-50, default 6) | `{song, title, indexed, missing, me: {key, bpm, lufs, centroid_hz}, results: [{song, title, score 0-100, parts: {tempo, key, timbre, tone, loudness, mood, groove, tags} (0-100 or null = not measurable), reason: "same key and tempo, brighter", duplicate, fingerprint 0-100, relation: "version"\|null, key, bpm}], duplicates: [ids]}`. Results = top `n` plus every duplicate. Indexes the asked song on the fly. `duplicate` = same recording (chroma fingerprint ≥ 95 at some lag within 5 s: masters, remixes, tuned versions; never fired on 2,536 unrelated pairs). `relation: "version"` = same lineage (parent chain) |
| GET `library-map` | — | `{points: [{song, title, x, y (-1..1), bpm, key, project, engine, parent}], explained: [pc1, pc2 variance shares], indexed, missing, axes}` (PCA, cached until a vector changes) |
| job `insight-index` | `songs?` (list or comma ids; default every song with audio), `fresh?` | `{"indexed", "computed", "skipped", "failed": [{song, error}], "seconds"}`; CPU only, ≈ 0.7 s a song (whole library: 49 s) |
| job `insight` | `song`, `fresh?` | `{"song": id, form, bpm, key, chords_summary, agreement: {recall, precision, f1, label_agree_pct} \| null}` (structure + chords as a job) |

FILES: `insight` → the songs folder (`/files/x/insight/<id>/insight.mid`). `caps`: `{installed, numpy_tools, models:
{ced: {installed, license}}, features: {structure, chords, midi, instruments, similar, library-map}, groups: [{name,
label}], notes}`. Measured: score-boundary recall 67% within ±1 bar (chance 21%) on 23 YuE2 songs; chord reader
43% exact vs. written chords; ABC reader = abc2midi note counts on all 63 scores.

### raga + lyriclab

Two modules, no model of their own (the raga job separates the vocal with the studio's separator only when the song
has no `stems/vocals.wav`). How-to and measured numbers: `docs/lab/raga.md`, `docs/lab/lyriclab.md`.
Swara names everywhere: `S r R g G m M P d D n N` (lower case = komal, `M` = tivra Ma); index = semitones above Sa.
A trailing `.` is the lower octave (`N.`), a trailing `'` the upper (`S'`).

**`lab/raga.py`** (module `raga`; data `lab/data/ragas.json`: 51 ragas + 10 thaats, `lab/data/taals.json`: 11 cycles)

| Endpoint | In | Out |
|---|---|---|
| job `raga` | `song`, `tonic?` (pitch name, e.g. `"D"`, `"C#"`, `"Bb"`: skip the Sa estimate), `fresh?` (bool: re-track the pitch) | `{"song": id, "tonic": "D", "confidence", "top": [{slug, name, score}], "verdict"}`; writes `raga.json`, caches `raga_f0.json` (contour) and `raga_chroma.json` (backing chroma), each keyed to its stem file. With stems present: CPU only, 2-4 s |
| GET `raga` | `song`, `tonic?` | `raga.json`, or `{}` when the job has not run. With `tonic`: rescored at that Sa from the cached pitch data, not saved (`tonic.source: "user"`, `tonic.confidence: "user"`, `rescored: true`); 400 if the job never ran |
| GET `ragas` | `q?` (name, aka, mood, time, thaat), `thaat?` (slug), `time?` (slot or words) | `{"ragas": [{slug, name, thaat, notes, aroha, avaroha, vadi, samvadi, time, slot, mood, light}], "thaats": [{slug, name, notes, western, time, mood, ragas: [slug]}], swaras, swara_names}` |
| GET `raga-info` | `slug` (raga or thaat) | the full entry + `kind: "raga"\|"thaat"`, `scale: [{swara, name, semitones}]`, `similar` (known slugs only). Raga fields: `aka, thaat` (null for Kirwani/Charukeshi/Chandrakauns, which have `closest_thaat`), `notes, weak, aroha_skip, aroha, avaroha, vadi, samvadi, vadi_note?, pakad: [phrase], time, slot` (`dawn`, `morning`, `late-morning`, `noon`, `afternoon`, `sunset`, `evening`, `night`, `late-night`, `any`), `mood, jati, light?, distinguish` |
| job `taal` | `song`, `source?` (`auto` = drums stem, else instrumental, else mix \| `drums` \| `instrumental` \| `mix`) | `{"song": id, "taal": slug, "name", "matras", "confidence", "score"}`; writes `taal.json`. CPU only, 1-2 s |
| GET `taal` | `song` | `taal.json`, or `{}` |
| GET `taals` | — | `{"taals": [entry + cycle: [{i, bol, mark, vibhag, expected: {bass, treble}}]], "bols": {bol: {bass, treble, note}}, "pulse_names"}`. Entry: `slug, name, aka, matras, vibhag, marks, theka, laya: [lo, hi] matras/min, pulses, use, western, feel, sam_is_khali?` |

`raga.json`:
```
{song, created, version, seconds, source: "vocal", match_ms,
 tuning_cents,                              # the singer's grid vs A440
 tonic: {name: "D", pc: 2, hz, confidence: "high"|"medium"|"low"|"user", source: "estimated"|"user",
         candidates: [{name, pc, score, raga, raga_name, why: [str], parts: {fit, sa, fifth, finals?, drone?, declared?}}]},
 swaras: ["S","r",...,"N"], hist12: [12 shares, index 0 = Sa], hist72: [72 shares, 16.7-cent bins, bin 0 = Sa],
 notes: [{swara, name, share, role: "strong"|"present"|"trace"|"absent"}],          # 12, index = semitones
 top: [{slug, name, thaat, score 0-100, confidence, evidence: [str], against: [str],
        parts: {notes, forbidden, coverage, vadi, phrases?, direction?} (0-1), phrases: [{phrase, count, lift}],
        aroha, avaroha, vadi, samvadi, time, mood, light}],                            # 3, best first
 confidence: "high"|"medium"|"low",          # of top[0]; "low" => read the verdict as "closest thaat/scale"
 alternatives: [{tonic, slug, name, score, tonic_score}],   # best raga at the next-best Sa choices (modal ambiguity)
 thaat: {slug, name, score, missing: [swara], extra: [swara], western},
 scale: {swaras: [..], name: "S R g m P n", western: "D natural minor without the flat 6th"},
 verdict: str,
 score_view?: {tonic, tonic_confidence, top: [{slug, name, score}], hist12, verdict,
               at_vocal_tonic: {top, hist12}, note} | {error},   # the same lens on the written vocal line (score.abc)
 sections: [{name, t0, t1, notes: [swara], held_s, top: slug|null, raga_name|null, score|null}],  # null: < 4 notes
 measured: {voiced_s, held_s, notes, phrases, tuning_strength}}
```

`taal.json`:
```
{song, created, version, seconds, source: "drums"|"instrumental"|"mix", bpm_source: "analysis"|"estimated",
 bpm, beat_sec,
 taal: {slug, name, matras, vibhag: [4,4,4,4], pulse: "beat"|"half"|"third", matra_sec, western, sam_is_khali},
 score 0-100, confidence: "high"|"medium"|"low", margin,     # margin over the best reading with another cycle length
 evidence: [str], note,
 candidates: [{slug, name, matras, pulse, score, template, periodicity, r, laya, rotation, matras_per_min}],  # 8
 periodicity: [{matras, pulse, r}],          # how strongly the pattern repeats every N pulses (N = 2..17)
 subdivision: {profile: {q1, t1, h, t2, q3}, triplet_share},   # >= 0.5: the beat divides in threes
 cycle: [{i (1-based), bol, mark: "X"|"0"|"2"|"3"|"4"|"1"|null, vibhag, expected: {bass, treble}, measured: {bass, treble}}],
 sams: [t, ...], first_sam, cycle_sec, sam_shifts}   # sams: seconds of every sam; sam_shifts: times the downbeat moved
```
`mark`: `X` = sam (clap), `0` = khali (wave), numbers = later claps (tali). Draw `cycle` as a circle, sam at the top.
Rupak has `sam_is_khali: true` (marks `0, 1, 2`: its sam is the open beat). A result with `taal: null` (too short / no
steady pulse) has only `confidence: "low"`, `note`, empty `candidates`.

**`lab/lyriclab.py`** (module `lyriclab`) — pure text, 3-10 ms per call warm (measured in `docs/lab/lyriclab.md`)

| Endpoint | In | Out |
|---|---|---|
| GET `analyze` / POST `analyze` | `lyrics?` (text with `[Section]` tags, at most 20000 chars), `song?` (supplies lyrics when `lyrics` is absent, plus score, word timings and title; when `lyrics` is given too, only the score and title are used: the old timings no longer apply), `lang?` (`auto`\|`en`\|`hi`\|`pa`), `title?` | analysis (below) |
| GET `rhymes` | `word` (romanised, English or script), `lang?`, `limit?` (1-200, default 40) | `{word, key, key2, lang: "en"\|"in", perfect: [str], slant: [str], more: [str]}` (same-language words first; `more` = spelling matches from the system dictionary for rare English endings) |
| GET `syllables` | `text`, `lang?` | `{count, words: [{word, syllables, lang}]}` |

```
{lang, default_lang: "en"|"in", ms, title: {text, count (sung whole), words_count (key word sung, also as a stem)},
 lines: [{i, section, section_index, text, syllables, words, end_word, rhyme_key, rhyme: "A".., lang: "en"|"in",
          notes?: n, fit?: "ok"|"long"|"short", t?: seconds, t_estimated?: bool}],
 sections: [{index, name, lines: [i], scheme: "AABB", score_label?,
             pairs: [{a, b, kind: "perfect"|"slant"|"identical", radif: n words of shared refrain looked past}]}],
 hooks: [{phrase, count, lines: [i], title: bool, first_t?}],          # best first, at most 6
 first_hook_t?, melody: {source: "score"|null, sections_matched, note},
 stats: {lines, sections, syllables_mean, syllables_sd, rhymed_pct},
 suggestions: [{line?: i, kind: "fit"|"rhyme"|"hook"|"balance"|"repeat", text}]}   # at most 6
```
Line times: from the take check's words where they agree with the score within 4 s, else from the score (written
time - `S.score_lead(abc)`, `t_estimated: true`). Without a score and words there is no `t`.

### create

`lab/create.py` (how-to + measured numbers: `docs/lab/create.md`). Songs are always YuE2: both jobs call the studio's
own `job_song` in-process on a child job (same length guard, take check, meta, rights), with `autofix` off.
Job progress: `job.stages` / `job.stage` are this module's stages; `job.detail` carries the inner YuE2 stage
(e.g. `"Making the song · Singing"`, `"Take 2/3 · Checking take · separating vocals"`).

| Endpoint | In | Out |
|---|---|---|
| job `hum-song` | `upload` (file from `/api/upload`: webm/ogg/wav/m4a/mp3, anything ffmpeg reads; at most 90 s used) **or** `song` (library id: its `stems/vocals.wav` if present, else the mix), `start?`, `end?` (s), `style` (required), `lyrics?` (with `[Verse]`/`[Chorus]` tags; empty = vocables "la la…" one per note), `language?`, `bpm?` (number; default: a "NN BPM" in the style line, else detected from the hum; `auto` = always detect), `key?` (e.g. `"A minor"`; default: a key named in the style line, else detected; `auto` = always detect; a given or style key transposes the hum into it), `max_seconds?` (default 45), `title?`, `seed?`, `steps?`, `cot?` (`melody` default \| `full`), `octave?` (`auto` \| integer octaves), `grid?` (2 = eighths default, 4 = sixteenths), `intro_bars?`/`outro_bars?` (default 1), `verify?` (default true), `project?` (default "Lab tests 2"), plus any normal create param (model, vae, sampling, guidance, loras) | `{"song": new id, bpm, bpm_source: "given"\|"style"\|"detected", key, key_source (same values), notes, bars, plan: ["verse","chorus"], vocables, dropped_sections, agreement?}` |
| GET `hum` | `song`, `full?` (1 = include raw notes) | `hum.json` of a hum song: `{source, hum_seconds, reader, notes_hum: [{t0,t1,midi}], notes: [{u0,u1,midi}] (score units, 32 per 4/4 bar), bpm, bpm_source, bpm_confidence, key, key_abc, key_source, key_detected, key_confidence, transpose, grid, snap_error_ms, offset, melody_bars, plan, dropped_sections, lyrics, vocables, abc, timeline: [{t0,t1,midi,section}] (score seconds), score_seconds, score_bars, seconds: {notes, song, verify}, agreement?}`; `{}` if none |
| job `take-farm` | a normal create params dict (`style` required, `lyrics`, `cot`, `max_seconds`, `steps`, ...) + `n` (2-8, default 3), `seeds?` (list or `"5,9"`; filled up with following numbers; default random), `weights?` (`{qc, lyric, genre, groove}`, default 1 each; JSON string ok), `genre?` (atlas slug/name; default: the atlas genre named in the style line, if any), `reference?` (song id with `analysis.json`, for the groove score), `analyze?` (`auto` = when genre or reference is set), `favorite_best?` (default false), `title?`, `project?` (default "Lab tests 2") | `{"farm": id, "songs": [ids], "best": id, "parts_used": ["qc","lyric",...], "table": [row...]}` |
| GET `farm` | `id` | `{id, created, finished?, status: running\|done\|failed\|cancelled, title, n, seeds, weights, genre, genre_source, reference, analyze, params, parts_used, best, margin?, takes: [...], table: [{rank, take, seed, song, title, score, parts: {qc, lyric, genre?, groove?}, verdict, duration, seconds, error}], summary}`; readable while the job runs (updated after every take); takes deleted since carry `deleted: true` |
| GET `farms` | — | `{"farms": [{id, title, created, status, n, done, best, best_score, style}]}` newest first |
| GET `coach` | `prompt?`, `engine?` (`yue2` default \| `ace_step` \| `all`), `min_n?` (default 2) | `{prompts, songs, engine, signals: {rating, favorite, qc, lyric, farm}, best_n, outcome, caveats: [], tags: [stat], words: [stat], works: [stat+text], struggles: [stat+text+note?], draft?: {prompt, terms: [{term, kind, n, effect, confidence, text, note?}], add: [...], remove: [...], note}}`; stat = `{term, kind: tag\|word, n (prompts), takes, mean_with, mean_without, effect, se, z, confidence: strong\|suggestive\|weak, in_best, best_n, liked, share_all, songs}` |

Details the UI relies on:
- Hum songs: `meta.kind = "hum"`, `meta.note = "from a hum · notes read with ROSVOT"`, `meta.hum = {bpm, key, bars, notes,
  source, melody_match_pct?, lag_s?, contour_pct?, chance_pct?}` (match/chance = time-locked exact %), `meta.bpm`, `meta.key`; files `hum.wav` (the cleaned
  hum, mono 44.1 kHz: play it next to the song) and `hum.json`. The score is a normal `score.abc` (Score tab works).
- `agreement` = `{notes_written, notes_sung, covered_pct, lag_s, shift, time_locked: {within_1_pct, exact_pct},
  sequence: {note_pct, contour_pct, interval_pct, steps}, chance: {time_locked_exact_pct, sequence_note_pct},
  per_section: [{section, t0, exact_pct, within_1_pct, contour_pct, covered_pct}], note}` (`sung_notes` only with
  `full=1`; `{error}` if the check failed). `lag_s` = where the singing sits against the score (audio = score + lag,
  searched within ±3 s); `shift` = transposition in semitones (octave errors folded out). Show
  `time_locked.exact_pct` against `chance.time_locked_exact_pct`: a take follows the hum when it is clearly above
  chance. (`within_1_pct` flatters stepwise tunes: neighbouring notes are a semitone or tone apart.)
- Farm takes: `meta.group = farm id`, `meta.take`, `meta.takes` (the Create tab's side-by-side takes view works),
  `meta.farm = {id, rank, of, score, best, parts}`; titles `"<title> · take i/n"`. The best take is only marked
  (`farm.best`), never favourited unless `favorite_best` is true; nothing is deleted.
- Rank score = weighted mean (0-100) of the parts every finished take has (`parts_used`); `lyric` is dropped when the
  lyrics have no real words; `genre`/`groove` need `analyze` (one `analyze` job per take, about 1.5-2 min each).
- Coach: one row per distinct prompt (takes of one prompt count once); outcome per song = weighted mean of rating
  (x2), favourite (x1.5), take-check score (x1), lyric match (x0.5), farm rank (x0.5), each scaled to -1..1.
  `confidence`: strong = n ≥ 5 and |z| ≥ 2; suggestive = n ≥ 3 and |z| ≥ 1; else weak. Show `caveats` and `text`.
  Language words are never suggested for removal (`note` explains why).

### share

`lab/share.py` (features 19-20), picture tool `tools/share_render.py`, how-to + measurements `docs/lab/share.md`.
No new model and, by default, no model run at all: lyrics are timed from the song's own score (its vocal notes),
checked against the separated vocal. The forced aligner is opt-in (`align: "always"`, engine lock) because it
measured worse on romanised Punjabi.

**Files.** Everything lands in `<song>/share/`, served through `FILES {"share": outputs/songs}` as
`/files/x/share/<song id>/share/<file>` (add `?download=1` for an attachment). Per render: `<name>.mp4`,
`<name>.png` (poster frame), `<name>.json` (sidecar). Names are ASCII with no model names:
`<title-slug>_lyric_16x9.mp4`, `<title-slug>_lyric_9x16_41-71.mp4` (a part), `<title-slug>_short_30s_9x16.mp4`,
`…_short_30s_9x16_at41.mp4` (start you chose). A render with the same name replaces the old one.
Also in `share/`: `align.json` (lyric alignment), `lyrics_timed.json` (cache), `cover.png/svg` (only when the song
has no `cover.png`), `karaoke_scores.json`. Karaoke data: `<song>/karaoke.json`.

| Endpoint | In | Out |
|---|---|---|
| job `lyric-video` | `song`, `size?` (`16:9` default \| `9:16` \| `1:1`), `start?`, `end?` (seconds; default whole song), `style?` (`cover` default \| `minimal`), `align?` (`always` = also run the forced aligner; anything else = no model) | `{"song": id, "clip": CLIP}` |
| job `short-clip` | `song`, `seconds` (15 \| 30 \| 60), `start?` (`auto` default or seconds: snapped to the nearest bar), `size?` (default `9:16`), `style?`, `align?` | `{"song": id, "clip": CLIP, "window": WINDOW}` |
| job `karaoke-prep` | `song`, `align?` | `{"song", "lines", "notes", "timing", "range", "replaced"}`; separates vocals if needed (cached in `stems/`; the only model it may run), times the lyrics, tracks the singer's pitch (`tools/f0_track.py`, or `vocal_notes.json` when the vocal lab made one), writes `karaoke.json`; ~1-2 s when stems exist |
| GET `clips` | `song` | `{"song", "clips": [{name, file, url, poster, download, bytes, kind, size, width, height, style, start, end, seconds, created, render_seconds, ok, timing, title, window?}]}` newest first |
| GET `best-window` | `song`, `seconds` (any; UI offers 15/30/60), `start?` | `WINDOW` (no render) |
| GET `lyrics-timed` | `song` | `{"song", "duration", "source", "counts", "lines": [LINE]}` |
| GET `karaoke` | `song` | `KARAOKE` (below) |
| POST `karaoke-score` | `{"song", "lines": [{"i", "accuracy" 0-100, "voiced_pct"?, "cents_mean"?, "frames"?}], "name"?, "mode"?, "difficulty"?, "offset_ms"?, "octave"?, "device"?, "duration"?}` | `{"ok", "song", "session": {t, score, grade, lines, sung_lines, total_lines, ...}, "rank", "sessions", "best"}` |
| POST `clip-delete` | `{"song", "name"}` (name with or without `.mp4`) | `{ok}` |

Stages: `Timing the lyrics` (only with `align: "always"`), `Isolating vocals` (karaoke-prep, only without stems),
`Rendering` / `Pitch track`. Render time on this Mac: about 0.3x real time for 16:9 on an idle machine (2:20 song in
40 s), up to 1x when other workers load the CPU.

**Shapes.**
- `LINE` = `{i, t0, t1, text, block, tag, source, words: [{w, t0, t1, src}]}`. Times are song seconds (same clock
  as `song.wav`/`song.m4a` and the stems). `source`, best first: `score` (the score's vocal notes, `S.song_lead`
  applied), `aligned` (forced aligner, opt-in), `heard` (take check words), `between` / `section` / `guess` (placed,
  not heard). `words[].src`: `score`, `aligned`, `heard`, `between`, `spread`. Top-level `source`: `score`, `aligned`,
  `heard`, `sections`, `aligned+heard`, `none`; `score_fit` = share of score-note time where the vocal stem is voiced
  (score timing is used only when it is ≥ 0.5, or when there is no stem to check).
- `CLIP` = sidecar: `{name, kind, file, url, poster, size, width, height, style, start, end, seconds, title, artist,
  lines_shown, timing, created, render_seconds, bytes, probe: {duration, bytes, video: {codec, profile, width, height,
  pix_fmt, fps}, audio: {codec, sample_rate, channels, kbps}}, checks: [{id, ok, text}] (resolution, video, audio,
  duration, faststart), leaks: [], ok, window?}`.
- `WINDOW` = `{song, start, end, seconds, score, parts: {chorus 0-1, hook_lines, energy 0-1, vocals 0-1, entry 0-1,
  boundary 0|1, ends_section 0|1, cut_lines}, why: [text], bar (s), grid ("score"|"bpm"|"none"),
  candidates: [{start, score}] (top 5)}`.
- `KARAOKE` = `{song, title, artist, ready, missing: ["instrumental"|"guide"|"pitch"], prep_job: "karaoke-prep"|null,
  audio: {mix, instrumental?, guide?} (URLs), duration, timing, timing_counts, lines: [LINE + {notes, target_seconds}],
  pitch: {hop: 0.02, t0: 0, unit: "midi", midi: [float, 0 = no target], source, dropped_frames} | null, notes: [{t0, t1, midi, cents,
  line}], range: {low, high, median} (MIDI), key, scoring: {tolerance_cents, octave_free, latency_window_s,
  min_target_frames, grades: [[min score, letter]]}, history: {sessions, best, recent: [session]}, created}`.
  Without `karaoke.json` the lines are still returned (sing-along without a score) and `ready` is false.

**Karaoke scoring contract (browser).** Detect the mic pitch every 20 ms (autocorrelation/YIN in an AudioWorklet or
AnalyserNode, 2048-sample window, 70-1100 Hz, clarity ≥ 0.85 else unvoiced) → `m = 69 + 12·log2(f/440)`. For each
frame where `pitch.midi[k] > 0` (k = round(t / hop), t = playback time minus `offset_ms`): `d` = the smallest
|m − target| in cents over targets within ±`latency_window_s`, folded by octaves when `octave_free` (so a lower voice
singing an octave down scores), hit when `d ≤ tolerance_cents`. Line accuracy = hits / target frames inside
`[t0, t1]` × 100 (skip lines with fewer than `min_target_frames`). POST the lines you sang; the server weights them by
`target_seconds`. Draw the lane from `notes` (bars) or `pitch.midi` (contour) on a MIDI axis around `range`.

### UI

Files: `web/lab2.js` (endpoint table `X2`, shared helpers, Edit view, Harmonies), `web/lab2-mix.js` (Mix tab),
`web/lab2-insight.js` (Understand, chords/MIDI, taal, Sounds like, library map), `web/lab2-create.js` (lyric lab,
prompt coach, hum, take farm), `web/lab2-share.js` (videos, karaoke), `web/lab2.css`. Hooks into the existing UI are
one-liners in `lab.js` (`lab2SongChanged/ViewChanged/EmoSub/Tab/CapsChanged/OnTick`), `arrange.js` (stem channels now
have a `StereoPannerNode` + analyser and a shared mix bus), `panels.js` (`renderMix` → `mixerRender`) and
`emotion.js` (the `edit` view). Every endpoint name lives in one table, `X2` at the top of `lab2.js`
(feature → module, GET/POST/job, name): a renamed endpoint is a one-line change there.

**Off states.** Each panel asks `x2Why(feature)` first: module not installed / failed to load / endpoint missing /
model missing → the panel explains itself (with "About this tool" for load errors) and every action button is
disabled with the reason as its tooltip (`labAct`). GETs that return `{}` ("not analysed yet") show the job button
instead. Job progress uses the shared strip (`labStrip`); finished jobs refresh the panel through `LAB.done[kind]`.

| # | Feature | Where | Notes |
|---|---|---|---|
| 1 | Stem mixer | **Mix** tab, first card (replaces the old Stems card) | Vertical fader + live meter per stem, pan, M/S, master meter. Shares its channels with the stem lanes in Arrange (moving one moves the other). "Hear the stems" = Web Audio monitor. **Bounce** → `mix-bounce` with `stems: {name: {gain_db, pan, mute, solo}}` (+ `preset`/`target` when "master the result" is on); settings also stored with `mixer-save`. Without mixpro the button falls back to the old Print remix |
| 2 | Reference match | Mix tab | Library song picker (defaults to the `…ref0` reference track); SVG chart of `before` / `reference` / `predicted` (or `after`) on a log-frequency axis, gap shaded; tone distance now → after; Tone / Loudness / Width chips and Amount (= `strength`) → `ref-match` |
| 3 | Stereo & mono check | Mix tab | `dB in mono`, lowest correlation, side vs mid; correlation-over-time chart (below 0 in red, click to seek, playhead); width per band; warnings; mono-bass Hz + width sliders (seeded from `suggest`) → `stereo-fix` |
| 4 | Restore | Mix tab | Light / Medium / Strong (`amount` 0.35 / 0.65 / 1); disabled with a reason when the restoration model is missing |
| 5 | Key & tempo | **Edit** view (view switch, key **D**) | Uses `song-info` (measured BPM, key + source). Semitone slider with the new key name and a mini keyboard, BPM slider (0.6–1.4×), "Preview tempo" plays the new tempo in the browser (pitch kept), "keep the voice natural" = `formant` → `retune-song` |
| 6 | Radio edit | Edit view | Waveform + section blocks with the cut plan drawn on it (hatched cuts, crossfade marks, playhead); length chips / target input → `cut-plan` (`target_seconds`, clamped below the song length); "Hear the cut" plays here skipping the cuts; Render → `cut` |
| 7 | Mashup | Edit view | Vocals from A / music from B pickers, key + tempo fit from `mashup-plan` (shift, stretch, extension), "Lengthen the music / Fade the vocal" (= `fit`) → `mashup` (new version of B) |
| 8 | Harmonies | **Vocal** view, above Voices | Up to 4 voices (3rd/5th/octave above, 3rd/6th/octave below), Choruses / All sung parts / Everywhere, level, spread → `harmony` |
| 9 | Structure map | **Emotion → Understand** | SSM heat map on a canvas (crosshair follows playback, click to seek), form letters, "matches the score" (F1), repeats with seek links, Heard vs Written section bars |
| 10 | Instrument timeline | Understand | One lane per instrument group from `series`, opacity = confidence, section strip on top, playhead; "Find the instruments" runs `instruments` when there is no timeline yet |
| 11 | Raga lens | Understand | 12-swara radial histogram (`hist12`, Sa on top, swaras outside the top raga greyed), top 3 with score bar, aroha/avaroha, vadi/samvadi, evidence and phrases; "Read the raga" runs `raga` |
| 12 | Chords + MIDI | **Score** tab, under the sheet | Chord blocks sized by duration with Roman numerals, borrowed/secondary marked, current chord follows playback, click to hear; loop + cadence summary; MIDI part chips (melody, lead, chords, bass, drums) → `midi` GET, file downloads |
| 13 | Taal lens | **Groove** view, after the groove card | SVG wheel: matras, bols, X / 0 / tali marks per `cycle`, vibhag arcs, a hand that turns with the song (from `first_sam` + `cycle_sec`), "Play the theka" on the built-in drum voices, candidates and evidence; "Find the taal" runs `taal` |
| 14 | Sounds like | Song header chip (turns into "Near-duplicate" with a warning) | Popover: similar songs with score bar, reason and part tags, play/open; "Index the library" runs `insight-index` when songs are missing |
| 15 | Library map | Library header button (scatter icon) and the Sounds like popover | Dialog with an SVG scatter (`library-map` x/y), coloured by project, current song + its nearest songs linked and labelled; click a dot to open the song |
| 16 | Lyric lab | **Create** tab, inside the lyrics editor (debounced 0.7 s, POST `analyze`) | Rhyme letters in a margin (coloured by rhyme sound), hook lines highlighted behind the text, syllables/notes per line (green fits, amber near, red off) when the song in the player supplies a score, a bar with scheme / fit / hook / rhymed %, tips; select a word → `rhymes` chips (perfect, then slant dashed); click a chip to replace the selection |
| 17 | Hum to song | Create tab, "Hum to song" panel | Record (MediaRecorder, level meter, timer, stops at 90 s) or drop/upload a file, preview, "use the style and lyrics above" → upload + `hum-song`. A hum song in the player shows its hum (`hum.wav`) and "follows the hum X% (chance Y%)" |
| 18 | Take farm | Create tab, "Take farm" panel | 2/3/4/6 takes, rank by take check / words understood / genre fit / groove (→ `weights`, `analyze`), time estimate → `take-farm`; ranked table of the latest farm (`farms` + `farm`), best starred, play/open each take |
| 19 | Prompt coach | Create tab, under the style box (debounced) | "Works for you" chips with their effect (click to add), "Has not worked" (highlighted when in the style; click to remove), suggestions and caveats from `coach` |
| 20 | Lyric video + Shorts | **Release** tab | 16:9 / 9:16 / 1:1 and look → `lyric-video`; 15/30/60 s and the best window (`best-window`, with why) → `short-clip`; list from `clips` with inline `<video>`, checks, download, delete (`clip-delete`) |
| 21 | Karaoke | Player bar mic button, or key **K** | Full-screen: instrumental (`audio.instrumental`, else stems with the voice muted, else the mix), optional guide vocal, scrolling lyrics with a word wipe, target-note lane around `range`, live mic pitch (YIN on an AnalyserNode, octave-free, tolerance from `scoring`), per-line score, total, "Prepare karaoke" (`karaoke-prep`) when not ready, result POSTed to `karaoke-score` (best and rank shown). Esc closes; works without a microphone (no score) |

Tests: `node tools/ui-test.mjs lab2` (W/H env for the size) walks every panel above on real endpoints and tolerates
missing modules (it checks the explained off state instead).

**Layout and accessibility (2026-12-06).**
- Song views are ordered Arrange · Edit · Vocal · Groove · Emotion. The Mix tab groups its cards: Listen, Meters, Master,
  Stem mixer, then *Fix and polish* (Stereo & mono, Reference match, Air, Restore) and *Pull out parts* (Extract, Audio to
  MIDI). Every side-panel card with an id folds from its header; the state is kept in `store.fold` (`web/fold.js`).
- Emotion visuals are 2-D: `web/emochart.js` (D3 v7, vendored, lazy-loaded) draws the circumplex map, the timeline and
  the Arc target-vs-actual chart as SVG, with ≤ 1000 points per series. No WebGL, no animation loop: the dot and the
  playheads move from the app's playback tick only while audio plays. Opening Emotion went from 1.4–2.5 s of main-thread
  long tasks (three.js, ~2.2 MB) to none (d3, 273 kB).
- Panels that point at other songs drop the ones that were deleted: Sounds like and the library map skip them, a farm
  take that is gone reads "deleted", a reference / mashup partner that is gone falls back to the default.
- Library delete: row actions, context menu, multi-select bar and the header trash all go through one confirm dialog
  (`confirmDelete` / `deleteSongs` in `app.js`); `DELETE /api/songs/<id>` answers 404 for a song that is not there.
- Focus: one coral ring (`:focus-visible`, 2 px) on every control incl. fields; tablists use roving tabindex with ←/→;
  Esc closes the topmost menu/popover/dialog and returns focus; dialogs are native `<dialog>` (modal, focus trapped).
- `node tools/ui-test.mjs ux` covers the delete flow on two disposable songs it makes and removes, focus rings, Esc,
  icon-button names, contrast and songs with a deleted original.
