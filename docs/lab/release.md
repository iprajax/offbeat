# Release pack

One click turns a finished song into a folder you can upload: masters at each platform's loudness, clean tags,
cover art, lyrics (synced when possible), a description, credits with an AI disclosure, and a report of what was
measured. No model is used: ffmpeg, the studio's meters, and Quick Look to draw the cover.

Nothing in a pack names a model or a studio label. That is checked on the finished files, and one hit fails the pack.

| Step | What it does | Time |
|---|---|---|
| **Readiness** | Checks the song against each platform before you build | 4 s the first time, then instant |
| **Song details** | Title, artist, album, genre, year, ISRC, language, explicit, description | instant |
| **Cover art** | Draws a 3000 × 3000 cover from the song's emotion path | 1-5 s |
| **Synced lyrics** | Times each written line from the sung words | instant (needs a take check first) |
| **Build the pack** | Masters, encodes, tags, scans, zips | 25-45 s for a 1:34 song, four platforms |

## Readiness

`GET /api/x/release/preview?song=<id>&platforms=soundcloud,spotify,apple,youtube&stems=1`

Returns the files the pack will contain, the release details, and a list of checks `{id, ok, level, text}` where
`level` is `ok`, `info` (a note), `warn` (look at this) or `bad` (the pack will fail or the upload will be wrong):

- **Loudness and true peak per platform.** Spotify and YouTube play at about -14 LUFS, Apple Music at about -16; all
  want true peaks at or under -1 dBTP. SoundCloud does not normalise, so the level you upload is the level people hear:
  the song is kept as it is unless it is louder than about -9 LUFS or peaks above -1 dBTP.
- **Clipping**, **silence** before the first note (over 1 s) and after the last (over 4 s), and an **abrupt ending**.
- **Details**: title, artist, genre and year must be set; language, explicit and your own description are asked for.
- **Rights** status and the AI rule of each platform, as recorded in the studio (information, not legal advice).
- **Leak check** on the title, artist, album, genre, description and lyrics.

## Song details and the clean title

`POST /api/x/release/metadata {"song": "<id>", "title": "...", "artist": "...", "album": "", "genre": "...",
"year": "2026", "isrc": "", "language": "...", "explicit": false, "description": "..."}`

- Saved as the song's release details. The library song is never renamed.
- If you do not set a title, the pack uses a cleaned one: `Ek Naya Raag (YuE2)` becomes `Ek Naya Raag`,
  `Remake · Night Drive` and `Night Drive · take 3/4` become `Night Drive`, and a derived version
  (`Song · slow burn arc`) uses its parent's title. Ordinary words are left alone.
- The artist comes from your release details. It is never invented: with no artist the pack still builds, and says so.
- The description starts as a draft (genre, tempo, key, a line about the mood, the AI disclosure). Edit it.
- If a word on the strict list really is part of your title ("Take Me Home", "Ace of Hearts"), send
  `"allow_words": ["take"]` with the details. Model names can never be allowed.

## Cover art

`POST /api/x/release/cover {"song": "<id>", "style": "bloom", "seed": 11}` returns `{svg_url, png_url}`.

The picture is drawn from the song's own emotion path, so every song gets a different one, and no image model is
involved. Colours: graphite ground, coral to amber for energy, teal for valence. Title and artist are typeset bottom left.

- `bloom`: time runs clockwise, energy is the radius; the teal ring is valence; ticks mark section starts.
- `ridges`: stacked energy lines, each row looking at a later part of the song; the teal line is valence.
- `orbit`: the path drawn on the valence/arousal plane from its first moment (ring) to its last (dot).
- With no `style` the look follows the `seed`, so "make another" can change both.
- `cover.svg` and `cover.png` are saved in the song's folder. The PNG is checked to be exactly 3000 × 3000 and not
  blank; if Quick Look fails, `sips` and then headless Chrome are tried.

## Synced lyrics

`GET /api/x/release/lrc?song=<id>` returns `{lrc, synced, matched, total, note}`.

- A take check (Check on the song) writes the timed sung words. Without it you get the plain lyrics and a note.
- Each written line is matched to the sung words by sound, so Devanagari or Gurmukhi hearing meets romanised lyrics.
  A line that was heard starts at its first word. Lines that were not heard are placed between their timed neighbours
  or spread across their section from the score. `matched` says how many lines were really heard.
- Repeated choruses are kept apart by matching each lyric block only against the words heard in its own section.
- Check the times by ear when `matched` is low: unheard lines are estimates.

## Build the pack

`POST /api/generate {"kind": "release-pack", "song": "<id>", "platforms": ["soundcloud", "spotify", "apple", "youtube"],
"formats": ["wav24", "mp3", "flac"], "stems": false}`

The result has the zip's URL, the file list with each audio file's measured loudness and true peak, and all checks.
The zip is saved in the song's `exports/` folder. Inside (`<Artist - Title>/`):

| File | What |
|---|---|
| `<name>.wav` | 24-bit WAV for the first platform in your list |
| `<name>.mp3`, `<name>.flac` | the same master, with tags, lyrics and the cover embedded |
| `masters/<name> [<platforms> <LUFS>].wav` | one 24-bit master per other loudness target; platforms that want the same loudness share a file |
| `stems/<title> - <stem>.wav` | the separated stems, when asked for and split |
| `cover.png` | 3000 × 3000 |
| `lyrics.txt`, `lyrics.lrc` | plain lyrics; synced lyrics when a take check exists |
| `description.txt` | the upload description |
| `credits.txt` | details, credits, AI disclosure, each platform's AI rule, rights status |
| `checks.txt` | every measurement and check |

- Masters use the Transparent preset: tone untouched, static gain, true-peak limiter at -1.2 dBTP. A song that already
  meets a platform is passed through unchanged.
- Tags written: title, artist, album, genre, year, language, ISRC and lyrics. Everything the source file carried is
  dropped, and no encoder or tool names are written.
- An MP3 that peaks above -1 dBTP after encoding is turned down slightly and encoded again.
- The AI disclosure says the music was AI-generated (or AI-assisted, when you recorded your own part in the song's
  authorship) without naming a tool. The full provenance record with tools, settings and seed stays in the studio.

### The leak scan

Run on every file after export, before the zip is written:

1. **File names**: the strict list `yue`, `ace`, `audiocpp`, `stable`, `flamingo`, `soulx`, `remake`, `take`, as whole
   words ("Space" and "Mistake" pass, "take 2" and "ACE-Step" do not).
2. **Tags read back from the file**: the strict list for title, artist, album, genre and every other short tag.
   For lyrics, comment and description only real model names count, because a lyric may say "take my hand".
3. **Header and tag bytes** of WAV, MP3, FLAC and PNG files, including chunks that tag readers skip and text stored
   as UTF-16: the strict list, except words that the file's own lyrics explain.
4. **The first 256 KB and last 64 KB** of every file: model names in any readable run of six or more characters.
5. **Text files**: the strict list for `credits.txt` and `checks.txt` (the studio writes them); model names for the
   lyrics and description (you write them).

A hit fails the job with the word, the file and the place, and no zip is written.

### Measured on the test song

Chann Di Raat (1:34, source -11.6 LUFS, -1.2 dBTP), four platforms, WAV + MP3 + FLAC: see `checks.txt` in the pack.

| File | LUFS | True peak |
|---|---|---|
| main WAV / FLAC (SoundCloud, unchanged) | -11.6 | -1.2 dBTP |
| main MP3 320k | -11.6 | -1.1 dBTP |
| Spotify + YouTube master | -14.0 | -3.6 dBTP |
| Apple Music master | -16.0 | -5.6 dBTP |

### Limits

- Synced lyrics are only as good as the take check. On the test song it heard 4 of 12 lines (one chorus); the other
  8 are placed from the score's sections.
- The stems are separated stems. They do not sum exactly to a master and carry separation artefacts.
- M4A files get the tag and first-bytes checks, not the header-bytes check.
- The platform numbers are the commonly published playback levels. Platforms change them; the AI rules come from the
  studio's rights table and should be re-read before a release.
