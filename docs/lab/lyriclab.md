# Lyric lab (`lab/lyriclab.py`)

No model, no GPU, pure text. Built to run on every debounced keystroke in the lyrics editor: measured 3 ms warm for
Pardesi Shaam (12 lines + score), 18 ms on the first call in a fresh process; 3 ms for Chann Di Raat and Soft morning
light, 10 ms for the 46 lines of Ragatrance 11.5. The rhyme index (17k words) is built in a background thread when the server
loads the module (about 0.15-0.5 s); before that, the first call that needs a rhyme suggestion pays for it once.

## What it shows

- **Syllables per line**, for English, romanised Hindi/Urdu/Punjabi, and Devanagari or Gurmukhi script.
- **Rhyme scheme per section** (`AABB`, `ABAB`, ...), with perfect and slant rhymes. A refrain that ends several
  lines (a *radif*, e.g. "... aaja ve") is looked past: the words before it decide the rhyme.
- **Lines vs. the melody**: when the song has a score, each line gets the number of notes the tune gives it, and a
  flag when the line is too long (`long`) or leaves many notes for few syllables (`short`, fine for a held,
  ornamented line).
- **Hooks**: repeated phrases, how often the title is sung (whole, and as a word stem: *pardesi* inside
  *pardesiya*), and when the first hook arrives (from the take check's word timings where they agree with the
  score, otherwise estimated from the score, earlier than written by `score_lead()`).
- **Rhyme suggestions** for any word (Hindi/Punjabi words first for a Hindi word, English first for an English one).
- **A few gentle suggestions** (at most six): too-long lines with the exact numbers, sections with no end rhymes (with
  candidate words), very uneven line lengths, a missing title, no repeated phrase, an overused hook.

## How it decides

| Part | Rule |
|---|---|
| language | per word: the English list (15k words) vs. the Hindi/Punjabi list (2.1k) and spelling cues (aa/ee/kh/-iyaan vs. th/-ight/-tion); ambiguous words take the line's majority. The song's `language` overrides `auto` for English songs. |
| syllables | English: CMUdict counts, else a vowel-group heuristic. Romanised: vowel groups, with aa, ee, ii, oo, uu, ai, au, ei, ae, ou as one vowel; final e and a are sung; *gaon/chhaon* are one syllable. Script: aksharas, with the inherent vowel dropped at the end of a word and between two sung vowels (dhad-kan, sa-majh-na). |
| rhyme | words go to one phonetic spelling (aspiration dropped, long vowels kept, ai = open e, final a long, -iyaan = -iyan, w = v, z = j); English dictionary words use their CMUdict rhyme part. **Perfect**: same last vowel + coda, and for open endings also the syllable before (sapna / apna, not sapna / jaana); English: same rhyme part from the stressed vowel. **Slant**: same vowel class with a similar coda (n/m/nasal, t/d, k/g, ...), consonance on short vowels (akh / ikk), or open endings that share only a long final vowel. |
| melody | the score's blocks with vocal notes are paired with the lyric's sections by label and order (an edit-distance alignment: an intro/outro/interlude block of hums can go unpaired cheaply). Inside a section the notes are cut into lines at the phrase break nearest each equal time split. `long`: syllables > 1.25 x notes + 2; `short`: syllables < 0.55 x notes - 1. |
| hooks | repeated 2-10 word phrases (at least two content words), ranked by count, length, opening a chorus, and carrying the title. |

## Endpoints

See `docs/LAB2.md` → *raga + lyriclab* for exact shapes. `GET /api/x/lyriclab/analyze?song=<id>` (or `lyrics=...`,
or `POST` with a JSON body for long text), `GET /api/x/lyriclab/rhymes?word=raat`, `GET /api/x/lyriclab/syllables?text=...`.

## Checked on the library

| Song | What it found |
|---|---|
| Pardesi Shaam `20261205-080631-517a` | verse AA (akh / ikk, slant), chorus ABAB with the refrain "aaja ve" looked past; hooks "aaja ve pardesiya aaja ve" x4, "kanak pakki khetan vich aaja ve" x4, "aaja ve" x12; first hook at 43.4 s; title not sung whole, *pardesi* sung inside *pardesiya*; lines 3 and 9 flagged long (10 syllables on the 6 notes of the first chorus bar pair). All four sections paired with the score. |
| Chann Di Raat (source) `20261205-082222-7373` | verse AA, chorus AAAA (raat / baat); hook "balle balle" x8; title sung 4 times. The score's intro block of hums is skipped. ASR word timings put chorus 1 on chorus 2's identical text; those are rejected because they disagree with the score by more than 4 s, so chorus 1 starts at 31.4 s (sections say 31.4). |
| Ragatrance 11.5 `20261202-195219-5998` | English, 46 lines, schemes mostly unrhymed (lines hold several sentences, so line ends are not the rhyme points); hook "After all this time" x7; 9 over-long lines flagged (the suggestions show the first six). 6 of the score's 9 blocks paired (intro, pre-chorus and outro unpaired). |
| Soft morning light `20261203-212237-17e0` | English: verse AABA (window / below is a slant rhyme: same ending, different stress), chorus AAAA (home / alone); 6 of 7 sections paired (the score's intro block is skipped; the one-line outro has no score block); line note counts 9-12 for 9-11 syllables. |

## Limits

- Counts come from spelling, not a pronunciation model. Romanised spelling varies; treat counts within one or two
  syllables as the same. Melisma (several notes on one syllable) is normal in Indian singing, so `short` is advice,
  not a fault.
- The line ↔ note split is an estimate: when a section's phrases do not line up with its lyric lines (call and
  response, fills), note counts can shift between neighbouring lines.
- The Hindi/Punjabi rhyme list is 2,140 hand-written words; rare or regional words will not be suggested. The
  English list is the 15k most frequent words in CMUdict; rarer English endings fall back to a spelling match against
  `/usr/share/dict/words` (`more`).
- Sources: CMUdict (BSD-2-Clause) and wordfreq ranks (CC BY-SA 4.0) for the English list, built once by
  `tools/raga_rhymes_en.py` (`uv run --with cmudict --with wordfreq`); the Hindi/Punjabi list was written for this studio.
