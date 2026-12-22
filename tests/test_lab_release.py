"""Release pack (lab/release.py): clean titles, leak scan, synced lyrics, cover art and a whole pack on a synthetic
song. ffmpeg + Quick Look only, no model.
Run: python3 -m unittest tests.test_lab_release -v"""
import http.client, os, re, shutil, struct, subprocess, sys, tempfile, threading, unittest, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import release as R  # noqa: E402

FF = S.audiolab.FFMPEG
LYRICS = ("[Intro]\n\n[Verse]\nwalking through the amber light\ntake my hand and hold it tight\n\n"
          "[Chorus]\nballe balle chann di raat\nballe balle teri meri baat\n\n[Outro]\n")


def ff(*args):
    subprocess.run([FF, "-v", "error", "-y"] + list(args), check=True)


def W(text, t0, step=0.4):
    return [{"word": w, "t0": round(t0 + i * step, 2), "t1": round(t0 + i * step + 0.3, 2)} for i, w in enumerate(text.split())]


def hue(hexcol):
    r, g, b = (int(hexcol[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 0.08:
        return None                                             # a grey: no hue
    if mx == r:
        h = (g - b) / (mx - mn) % 6
    elif mx == g:
        h = (b - r) / (mx - mn) + 2
    else:
        h = (r - g) / (mx - mn) + 4
    return h * 60


class Titles(unittest.TestCase):
    def test_model_names_and_studio_labels_are_removed(self):
        for raw, want in (("Ek Naya Raag (YuE2)", "Ek Naya Raag"), ("Night Drive (YuE2-3B) take 2", "Night Drive"),
                          ("Remake · Night Drive", "Night Drive"), ("Night Drive · take 3/4", "Night Drive"),
                          ("ACE test · Slow Rain", "Slow Rain"), ("Cover · Tum Hi Ho (ACE-Step 1.5)", "Tum Hi Ho"),
                          ("Saanjh (acoustic)", "Saanjh (acoustic)"), ("Dil - yue2", "Dil"), ("", "Untitled"),
                          ("Night Drive (ACE Music v1 Flash) take 2", "Night Drive"), ("Night Drive - ACE Music", "Night Drive"),
                          ("ace-music-v1-flash · Slow Rain", "Slow Rain"), ("Chann Di Raat", "Chann Di Raat"), ("Night\nDrive", "Night Drive")):
            self.assertEqual(R.clean_title(raw), want, raw)

    def test_ordinary_words_stay(self):
        for raw in ("Take Me Home", "Ace of Hearts", "Stable Ground", "Space Race", "Mistakes", "Flash Gordon", "Flashback",
                    "Song (Flash)", "Space Music", "Palace Music", "Ace Music Night", "Ace Musicians", "In a Flash"):
            self.assertEqual(R.clean_title(raw), raw)

    def test_a_derived_version_gets_its_parents_title(self):
        self.assertEqual(R.clean_title("Chann Di Raat · slow burn arc", "Chann Di Raat", True), "Chann Di Raat")
        self.assertEqual(R.clean_title("Chann Di Raat · slow burn arc", "Chann Di Raat", False), "Chann Di Raat · slow burn arc")


class Leaks(unittest.TestCase):
    def test_strict_list_matches_whole_words_only(self):
        for text, hits in (("Song (YuE2)", ["yue", "yue2"]), ("ACE-Step demo", ["ace", "acestep"]), ("take 3", ["take"]),
                           ("Remake · X", ["remake"]), ("made with audio.cpp", ["audiocpp"]), ("Stable Audio", ["stable", "stableaudio"]),
                           ("SoulX", ["soulx"]), ("Music Flamingo", ["flamingo", "musicflamingo"]), ("Space Race", []),
                           ("Mistaken, unstable, taken", []), ("Chann Di Raat", []), ("replace the tape", [])):
            self.assertEqual(R.find_leaks(text, True), sorted(hits), text)

    def test_free_text_only_flags_real_model_names(self):
        self.assertEqual(R.find_leaks("take my hand, ace of hearts, a stable ground", False), [])
        self.assertEqual(R.find_leaks("generated with YuE2-3B and ACE Step", False), ["acestep", "yue2"])
        self.assertEqual(R.find_leaks("stems by htdemucs", False), ["htdemucs"])
        for text in ("ACE Music", "made with ACE Music v1 Flash", "ace_music", "ace-music-v1-flash-q8_0.gguf", "ace music v1", "acemusic.ai"):
            self.assertEqual(R.find_leaks(text, False), ["acemusic"], text)
        for text in ("space music", "an ace musician in a flash", "Ace music on the radio", "Palace Music", "flash flood", "ACE MUSIC NIGHT"):
            self.assertEqual(R.find_leaks(text, False), [], text)

    def test_allowed_words_pass_but_model_names_never_do(self):
        self.assertEqual(R.find_leaks("Take Me Home", True, ["take"]), [])
        self.assertEqual(R.find_leaks("Take Me Home (YuE2)", True, ["take", "yue"]), ["yue2"])

    def test_every_contract_word_is_in_the_strict_list(self):
        for w in ("yue", "ace", "audiocpp", "stable", "flamingo", "soulx", "remake", "take"):
            self.assertTrue(R.find_leaks("x %s y" % w, True), w)
            self.assertIn(w, R.CONTRACT_WORDS)


class ScanFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="release-scan-")
        self.src = os.path.join(self.tmp, "src.wav")
        ff("-f", "lavfi", "-i", "sine=f=440:d=1:r=48000", "-ac", "2", "-c:a", "pcm_s16le", self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self, fmt, tags, name=None):
        out = os.path.join(self.tmp, name or "Clean Song." + S.audiolab.EXPORTS[fmt]["ext"])
        return R.export_audio(self.src, out, fmt, tags)

    def test_clean_exports_pass_in_every_format(self):
        tags = [("title", "Clean Song"), ("artist", "Some Artist"), ("genre", "Folk"), ("date", "2026"), ("lyrics", "take my hand\nace of hearts")]
        for fmt in ("wav24", "wav16", "mp3", "flac", "aac"):
            f = self.export(fmt, tags)
            self.assertEqual(R.scan_file(f, os.path.basename(f)), [], fmt)

    def test_source_tags_do_not_survive_an_export(self):
        dirty = os.path.join(self.tmp, "dirty.wav")
        ff("-i", self.src, "-metadata", "comment=YuE2-3B seed 42", "-metadata", "title=Song (YuE2)", "-c:a", "copy", dirty)
        self.assertTrue(R.scan_file(dirty, "dirty.wav"))
        out = R.export_audio(dirty, os.path.join(self.tmp, "Clean Song.flac"), "flac", [("title", "Clean Song")])
        tags = dict((k.lower(), v) for _, k, v in R.probe_tags(out))
        self.assertEqual(tags.get("title"), "Clean Song")
        self.assertNotIn("comment", tags)
        self.assertNotIn("encoder", tags)
        self.assertEqual(R.scan_file(out, "Clean Song.flac"), [])

    def test_a_tag_leak_is_found_in_each_format(self):
        for fmt in ("wav24", "mp3", "flac"):
            f = self.export(fmt, [("title", "Song (YuE2)"), ("artist", "Some Artist")])
            where = set(l["where"] for l in R.scan_file(f, os.path.basename(f)))
            self.assertTrue(any("tag" in w for w in where), (fmt, where))
            self.assertIn("header bytes", where, fmt)
        f = self.export("mp3", [("title", "चाँद take 2")])                      # non-Latin text is stored as UTF-16
        hits = R.scan_file(f, "x.mp3")
        self.assertIn(("header bytes", "take"), [(l["where"], l["word"]) for l in hits])

    def test_a_studio_label_in_a_short_tag_is_a_leak_but_the_same_word_in_lyrics_is_not(self):
        f = self.export("flac", [("title", "Remake · Night"), ("lyrics", "we take the long road")])
        self.assertEqual(sorted(set(l["word"] for l in R.scan_file(f, "x.flac"))), ["remake"])
        f = self.export("flac", [("title", "Night"), ("lyrics", "we take the long road")])
        self.assertEqual(R.scan_file(f, "x.flac"), [])
        f = self.export("mp3", [("title", "Take Me Home"), ("lyrics", "take me home")])
        self.assertEqual(sorted(set(l["word"] for l in R.scan_file(f, "x.mp3"))), ["take"])
        self.assertEqual(R.scan_file(f, "x.mp3", ["take"]), [])

    def test_a_file_name_leak_is_found(self):
        f = self.export("wav24", [("title", "Night")], "Night take 2.wav")
        self.assertEqual([(l["where"], l["word"]) for l in R.scan_file(f, "masters/Night take 2.wav")], [("file name", "take")])

    def test_text_hidden_in_a_chunk_ffprobe_does_not_read_is_found(self):
        f = self.export("wav24", [("title", "Night")])
        with open(f, "rb") as fh:
            data = fh.read()
        i = data.index(b"data")
        note = b"made with audiocpp yue2"
        note += b"\x00" * (len(note) & 1)
        data = data[:i] + b"note" + struct.pack("<I", len(note)) + note + data[i:]
        data = data[:4] + struct.pack("<I", len(data) - 8) + data[8:]
        with open(f, "wb") as fh:
            fh.write(data)
        self.assertFalse([t for t in R.probe_tags(f) if "audiocpp" in t[2]])     # ffprobe does not show it
        words = set(l["word"] for l in R.scan_file(f, "Night.wav"))
        self.assertTrue({"audiocpp", "yue"} <= words, words)

    def test_text_files(self):
        lyr = os.path.join(self.tmp, "lyrics.txt")
        with open(lyr, "w") as f:
            f.write("take my hand\nwe are stable now\n")
        self.assertEqual(R.scan_file(lyr, "lyrics.txt"), [])                     # a lyric may use the words
        with open(lyr, "w") as f:
            f.write("take my hand\n(generated with YuE2)\n")
        self.assertEqual([l["word"] for l in R.scan_file(lyr, "lyrics.txt")], ["yue2"])
        cred = os.path.join(self.tmp, "credits.txt")
        with open(cred, "w") as f:
            f.write("Mixed from take 3\n")
        self.assertEqual([l["word"] for l in R.scan_file(cred, "credits.txt")], ["take"])    # the studio's own files: strict

    def test_mp3_lyrics_are_a_real_lyrics_frame(self):
        f = self.export("mp3", [("title", "Night"), ("lyrics", "line one\nline two ਚੰਨ")])
        with open(f, "rb") as fh:
            head = fh.read(4000)
        self.assertIn(b"USLT", head)
        self.assertNotIn(b"TXXX", head)
        tags = dict((k.lower(), v) for _, k, v in R.probe_tags(f))
        # ffprobe 8 names a frame of no stated language lyrics-XXX, ffprobe 9 plain lyrics
        self.assertEqual(tags.get("lyrics", tags.get("lyrics-xxx")), "line one\nline two ਚੰਨ")
        i = head.index(b"USLT")
        body = head[i + 10:i + 10 + struct.unpack(">I", head[i + 4:i + 8])[0]]
        self.assertEqual(body[:4], b"\x01XXX")
        self.assertEqual(body[8:].decode("utf-16"), "line one\nline two ਚੰਨ")
        self.assertEqual(tags.get("title"), "Night")
        self.assertIsNotNone(S.audiolab.loudness(f)["i"])                        # still decodes


class Lyrics(unittest.TestCase):
    SECS = [("intro", 0.0, 10.0), ("verse", 10.0, 20.0), ("chorus", 20.0, 30.0), ("outro", 30.0, 40.0)]

    def test_plain_lyrics_drop_the_section_tags(self):
        self.assertEqual(R.plain_lyrics(LYRICS), "walking through the amber light\ntake my hand and hold it tight\n\n"
                                                 "balle balle chann di raat\nballe balle teri meri baat")
        self.assertEqual(R.plain_lyrics("[Intro]\n\n[Outro]\n"), "")

    def test_lines_start_where_their_words_are_sung(self):
        words = (W("walking through the amber light", 11.0) + W("take my hand and hold it tight", 15.2)
                 + W("balle balle chann di raat", 21.0) + W("balle balle teri meri baat", 25.4))
        lines = R.sync_lines(LYRICS, words, self.SECS, 40.0)
        self.assertEqual([l["source"] for l in lines], ["heard"] * 4)
        self.assertEqual([l["t"] for l in lines], [11.0, 15.2, 21.0, 25.4])

    def test_devanagari_hearing_matches_romanised_lyrics(self):
        words = W("बल्ले बल्ले चन्न दी रात", 21.0) + W("बल्ले बल्ले तेरी मेरी बात", 25.4)
        lines = R.sync_lines(LYRICS, words, self.SECS, 40.0)
        self.assertEqual([(l["source"], l["t"]) for l in lines[2:]], [("heard", 21.0), ("heard", 25.4)])
        self.assertEqual([l["source"] for l in lines[:2]], ["section", "section"])      # nothing heard: the score's section
        self.assertTrue(10.0 <= lines[0]["t"] < lines[1]["t"] < 20.0)

    def test_a_repeated_chorus_is_not_pulled_to_the_wrong_repeat(self):
        lyr = LYRICS.replace("[Outro]", "[Verse]\nla la la one more\nla la la two more\n\n[Chorus]\nballe balle chann di raat\nballe balle teri meri baat\n")
        secs = [("intro", 0, 10), ("verse", 10, 20), ("chorus", 20, 30), ("verse", 30, 40), ("chorus", 40, 50), ("outro", 50, 60)]
        words = W("balle balle chann di raat", 41.0) + W("balle balle teri meri baat", 45.0)      # only the second chorus was heard
        lines = R.sync_lines(lyr, words, secs, 60.0)
        self.assertEqual([(l["source"], l["t"]) for l in lines[-2:]], [("heard", 41.0), ("heard", 45.0)])
        self.assertTrue(all(20.0 <= l["t"] < 30.0 for l in lines[2:4]), lines[2:4])
        ts = [l["t"] for l in lines]
        self.assertEqual(ts, sorted(ts))

    def test_times_never_run_backwards_and_missing_lines_sit_between_neighbours(self):
        words = W("walking through the amber light", 11.0) + W("balle balle teri meri baat", 25.4)
        lines = R.sync_lines(LYRICS, words, self.SECS, 40.0)
        ts = [l["t"] for l in lines]
        self.assertEqual(ts, sorted(ts))
        self.assertEqual(lines[1]["source"], "between")
        self.assertTrue(11.0 < lines[1]["t"] < 20.5)
        self.assertEqual(R.sync_lines(LYRICS, [], None, 40.0)[0]["source"], "guess")

    def test_stamp(self):
        self.assertEqual(R.lrc_stamp(0), "[00:00.00]")
        self.assertEqual(R.lrc_stamp(61.4), "[01:01.40]")
        self.assertEqual(R.lrc_stamp(599.994), "[09:59.99]")


class Cover(unittest.TestCase):
    PATH = [(i / 29.0, -0.4 + 0.8 * i / 29.0, -0.6 + 1.2 * (i / 29.0) ** 2) for i in range(30)]

    def test_svg_has_the_title_and_only_warm_colours(self):
        for style in R.COVER_STYLES:
            svg = R.cover_svg(self.PATH, "Raat & <ਚੰਨ>", "Some Artist", style, 3, [0.25, 0.5])
            self.assertTrue("Raat &amp; &lt;ਚੰਨ&gt;" in svg, style)               # typeset, and escaped
            self.assertTrue("SOME ARTIST" in svg, style)
            self.assertTrue('viewBox="0 0 3000 3000"' in svg, style)
            self.assertTrue("#00a888" in svg, style)                             # valence is the teal line
            for col in set(re.findall(r"#[0-9a-fA-F]{6}\b", svg)):
                h = hue(col)
                self.assertFalse(h is not None and 190 <= h <= 330, "%s in %s is blue or purple" % (col, style))
            self.assertEqual(R.find_leaks(svg, False), [])
        self.assertNotEqual(R.cover_svg(self.PATH, "T", "", "bloom", 1), R.cover_svg(self.PATH, "T", "", "bloom", 2))
        self.assertEqual(R.cover_svg(self.PATH, "T", "", "bloom", 1), R.cover_svg(self.PATH, "T", "", "bloom", 1))

    def test_long_titles_wrap_inside_the_square(self):
        fs, lines = R.wrap_title("A Very Long Song Title That Keeps Going Past The Edge Of Any Sensible Cover")
        self.assertLessEqual(len(lines), 3)
        self.assertTrue(all(len(l) * 0.6 * fs <= 2600 for l in lines))
        self.assertEqual(R.wrap_title("Saanjh")[1], ["Saanjh"])

    @unittest.skipUnless(R.rasteriser(), "no SVG rasteriser on this machine")
    def test_png_is_3000_square_and_not_blank(self):
        tmp = tempfile.mkdtemp(prefix="release-cover-")
        try:
            svg, png = os.path.join(tmp, "c.svg"), os.path.join(tmp, "c.png")
            with open(svg, "w", encoding="utf-8") as f:
                f.write(R.cover_svg(self.PATH, "Night Drive", "Some Artist", "ridges", 5))
            R.rasterise(svg, png)
            self.assertEqual(R.png_size(png), (3000, 3000))
            sd, away = R.image_stats(png)
            self.assertGreater(sd, 3.0)
            self.assertGreater(away, 0.01)
            blank = os.path.join(tmp, "b.png")
            ff("-f", "lavfi", "-i", "color=c=0x121212:s=3000x3000", "-frames:v", "1", blank)
            self.assertLess(R.image_stats(blank)[0], 1.0)                        # what a failed render looks like
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Platforms(unittest.TestCase):
    def test_targets(self):
        self.assertEqual((R.PLATFORMS["spotify"]["lufs"], R.PLATFORMS["spotify"]["tp"]), (-14.0, -1.0))
        self.assertEqual((R.PLATFORMS["apple"]["lufs"], R.PLATFORMS["apple"]["tp"]), (-16.0, -1.0))
        self.assertEqual((R.PLATFORMS["youtube"]["lufs"], R.PLATFORMS["youtube"]["tp"]), (-14.0, -1.0))
        self.assertEqual((R.PLATFORMS["soundcloud"]["lufs"], R.PLATFORMS["soundcloud"]["max_lufs"], R.PLATFORMS["soundcloud"]["tp"]), (None, -9.0, -1.0))
        known = set(p["name"] for p in S.rights.PLATFORMS)
        self.assertTrue({"Spotify", "Apple Music", "YouTube"} <= known)             # same names as the rights table

    def test_one_master_per_loudness(self):
        plan = R.master_plan({"lufs": -11.6, "true_peak": -1.2}, ["soundcloud", "spotify", "apple", "youtube"])
        self.assertEqual([(x["platforms"], x["target"]) for x in plan],
                         [(["soundcloud"], None), (["spotify", "youtube"], -14.0), (["apple"], -16.0)])
        hot = R.master_plan({"lufs": -7.0, "true_peak": 0.3}, ["soundcloud"])
        self.assertEqual(hot[0]["target"], -9.0)                                     # too loud for SoundCloud: pulled down
        peaky = R.master_plan({"lufs": -12.0, "true_peak": -0.2}, ["soundcloud"])
        self.assertEqual(peaky[0]["target"], -12.0)                                  # level kept, peak fixed
        self.assertEqual(R.master_plan({"lufs": -14.2, "true_peak": -1.5}, ["spotify", "youtube"])[0]["target"], None)
        self.assertEqual(R.platform_list("spotify, Apple Music"), ["spotify", "apple"])
        with self.assertRaises(ValueError):
            R.platform_list(["myspace"])


class Meters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="release-meters-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clipped_samples_are_counted(self):
        hot, fine = os.path.join(self.tmp, "hot.wav"), os.path.join(self.tmp, "fine.wav")
        ff("-f", "lavfi", "-i", "sine=f=220:d=2:r=48000", "-af", "volume=30dB", "-c:a", "pcm_s16le", hot)     # driven far past full scale
        ff("-f", "lavfi", "-i", "sine=f=220:d=2:r=48000", "-af", "volume=12dB", "-c:a", "pcm_s16le", fine)
        self.assertGreater(R.clipped_samples(hot), 1000)
        self.assertEqual(R.clipped_samples(fine), 0)
        m = R.song_meters(hot)
        self.assertGreater(m["clipped"], 1000)
        self.assertGreater(m["true_peak"], -1.0)

    def test_a_file_rewritten_within_a_second_is_measured_again(self):
        f = os.path.join(self.tmp, "x.wav")
        for db, ns in ((0, 100), (-10, 900)):
            ff("-f", "lavfi", "-i", "sine=f=220:d=3:r=48000", "-af", "volume=%ddB" % db, "-c:a", "pcm_s16le", f)
            os.utime(f, ns=(10 ** 18 + ns, 10 ** 18 + ns))
            m = R.song_meters(f)
        self.assertEqual(m["lufs"], S.audiolab.loudness(f)["i"])

    def test_silence_at_both_ends_is_measured(self):
        f = os.path.join(self.tmp, "gaps.wav")
        ff("-f", "lavfi", "-i", "sine=f=220:d=3:r=48000", "-af", "adelay=2000:all=1,apad=pad_dur=5", "-c:a", "pcm_s16le", f)
        m = R.song_meters(f)
        self.assertAlmostEqual(m["head_silence"], 2.0, delta=0.1)
        self.assertAlmostEqual(m["tail_silence"], 5.0, delta=0.1)
        self.assertAlmostEqual(m["duration"], 10.0, delta=0.1)


class Pack(unittest.TestCase):
    """A whole pack for a 12 s synthetic song whose library title carries a model name and a take marker."""

    @classmethod
    def setUpClass(cls):
        cls.songs, cls.tmp = S.SONGS, tempfile.mkdtemp(prefix="release-songs-")
        S.SONGS = cls.tmp
        cls.sid = "20260101-000000-rel0"
        cls.d = os.path.join(cls.tmp, cls.sid)
        os.makedirs(os.path.join(cls.d, "stems"))
        ff("-f", "lavfi", "-i", "sine=f=220:d=12:r=48000", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:r=48000:a=0.2:s=5", "-filter_complex",
           "[0:a][1:a]amix=inputs=2:normalize=0,volume=0.5,afade=t=in:d=0.05,afade=t=out:st=10.5:d=1.2,aformat=channel_layouts=stereo",
           "-metadata", "comment=YuE2-3B seed 42", "-c:a", "pcm_s16le", os.path.join(cls.d, "song.wav"))
        ff("-f", "lavfi", "-i", "sine=f=660:d=12:r=44100", "-ac", "2", "-c:a", "pcm_s16le", os.path.join(cls.d, "stems", "vocals.wav"))
        cls.meta = {"id": cls.sid, "title": "Night Drive (YuE2) take 2", "kind": "song", "engine": "yue2", "model": "yue2-3b-q8_0.gguf",
                    "seed": 42, "style": "female vocal, Punjabi folk pop, 96 BPM", "bpm": 96, "key": "E minor", "language": "punjabi",
                    "lyrics": LYRICS, "duration": 12.0, "has_audio": True, "created": 1796000000.0,
                    "sections": [{"t": 0.0, "name": "intro"}, {"t": 2.0, "name": "verse"}, {"t": 6.0, "name": "chorus"}, {"t": 10.0, "name": "outro"}]}
        S.write_json(os.path.join(cls.d, "meta.json"), cls.meta)

    @classmethod
    def tearDownClass(cls):
        S.SONGS = cls.songs
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        S.write_json(os.path.join(self.d, "meta.json"), dict(self.meta))
        for f in ("words.json", "cover.png", "cover.svg"):
            if os.path.exists(os.path.join(self.d, f)):
                os.remove(os.path.join(self.d, f))
        shutil.rmtree(os.path.join(self.d, "exports"), ignore_errors=True)

    def run_pack(self, **params):
        job = S.Job("release-pack", dict({"song": self.sid, "cover_style": "ridges"}, **params))
        R.job_release_pack(job)
        return job.result

    def test_preview_suggests_a_clean_title_without_renaming(self):
        r, code = S.lab_call("GET", "release", "preview", {"song": self.sid})
        self.assertEqual(code, 200)
        self.assertEqual(r["meta"]["title"], "Night Drive")
        self.assertEqual(r["meta"]["title_suggested"], "Night Drive")
        self.assertEqual(r["meta"]["library_title"], "Night Drive (YuE2) take 2")
        self.assertEqual(r["meta"]["artist"], "")                                   # never invented
        self.assertEqual(r["meta"]["genre"], "Punjabi folk pop")
        self.assertEqual(S.read_json(os.path.join(self.d, "meta.json"))["title"], "Night Drive (YuE2) take 2")
        ids = [c["id"] for c in r["checks"]]
        for want in ("loudness-soundcloud", "loudness-spotify", "loudness-apple", "loudness-youtube", "clipping", "metadata", "leak",
                     "rights", "disclosure", "lyrics", "cover"):
            self.assertIn(want, ids)
        for c in r["checks"]:
            self.assertEqual(sorted(k for k in c if k != "words"), ["id", "level", "ok", "text"])
            self.assertEqual(R.find_leaks(c["text"], False), [], c["text"])         # no model names in what the user reads
        names = [f["name"] for f in r["files"]]
        self.assertIn("Night Drive.wav", names)
        self.assertIn("cover.png", names)
        self.assertNotIn("lyrics.lrc", names)                                       # no take check yet
        self.assertEqual(S.lab_call("GET", "release", "preview", {"song": "nope"})[1], 400)

    def test_metadata_is_saved_validated_and_cleared(self):
        r, code = S.lab_call("POST", "release", "metadata", {"song": self.sid, "artist": "Some Artist", "year": "2025", "explicit": "no",
                                                             "isrc": "qz-abc-26-00001", "album": "First EP", "title": "Night Drive Home"})
        self.assertEqual(code, 200)
        m = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual(m["release_meta"], {"artist": "Some Artist", "year": "2025", "explicit": False, "isrc": "QZABC2600001",
                                             "album": "First EP", "title": "Night Drive Home"})
        self.assertEqual(m["title"], "Night Drive (YuE2) take 2")                    # the library song keeps its name
        self.assertEqual(r["meta"]["title"], "Night Drive Home")
        self.assertEqual(S.lab_call("POST", "release", "metadata", {"song": self.sid, "year": "26"})[1], 400)
        self.assertEqual(S.lab_call("POST", "release", "metadata", {"song": self.sid, "isrc": "123"})[1], 400)
        r, code = S.lab_call("POST", "release", "metadata", {"song": self.sid, "title": "", "album": ""})
        self.assertEqual(r["meta"]["title"], "Night Drive")                          # back to the suggestion
        self.assertNotIn("album", S.read_json(os.path.join(self.d, "meta.json"))["release_meta"])

    def test_a_silent_song_is_reported_not_a_crash(self):
        sid = "20260101-000001-rel0"
        d = os.path.join(self.tmp, sid)
        os.makedirs(d)
        ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "5", "-c:a", "pcm_s16le", os.path.join(d, "song.wav"))
        S.write_json(os.path.join(d, "meta.json"), dict(self.meta, id=sid))
        r, code = S.lab_call("GET", "release", "preview", {"song": sid})
        self.assertEqual((code, r["ok"]), (200, False))
        self.assertIn("silent", dict((c["id"], c["text"]) for c in r["checks"])["loudness-spotify"])
        with self.assertRaisesRegex(RuntimeError, "silent"):
            R.job_release_pack(S.Job("release-pack", {"song": sid}))

    def test_a_star_or_rename_during_a_save_is_kept(self):
        other = threading.Thread(target=lambda: [S.update_meta(self.sid, lambda m: m.update(n=m.get("n", 0) + 1)) for _ in range(300)])
        other.start()
        while other.is_alive():
            R.post_metadata({"song": self.sid, "artist": "Some Artist"})
        self.assertEqual(S.read_json(os.path.join(self.d, "meta.json"))["n"], 300)

    def test_a_pack_that_is_not_in_this_song_is_not_offered(self):
        S.update_meta(self.sid, {"release": {"zip": "exports/parent-release-pack.zip", "url": "/files/songs/parent/exports/parent-release-pack.zip"}})
        self.assertIsNone(S.lab_call("GET", "release", "preview", {"song": self.sid})[0]["last_pack"])

    def test_the_music_model_is_not_named_in_the_rights_text(self):
        for name in ("ACE Music v1 Flash", "YuE2", "ACE-Step 1.5"):
            text = R.scrub("%s output may be sold." % name)
            self.assertEqual(R.find_leaks(text, True), [], text)

    def test_source_must_be_a_file_of_the_song(self):
        with self.assertRaises(ValueError):
            self.run_pack(source="../../../etc/hosts")

    @unittest.skipUnless(R.rasteriser(), "no SVG rasteriser on this machine")
    def test_a_pack_with_an_indic_title_downloads(self):
        srv = S.ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for title, name in (("चन्न दी रात", r"[a-z-]+-release-pack\.zip"), ("ਚੰਨ ਦੀ ਰਾਤ", r"chann-di-raat-release-pack\.zip"), ("Café: \"go/stop\"", r"Cafe-gostop-release-pack\.zip")):
                S.lab_call("POST", "release", "metadata", {"song": self.sid, "title": title})
                r = self.run_pack(platforms=["spotify"], formats=["wav24"])
                self.assertRegex(r["zip"], "^exports/%s$" % name)
                c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
                try:
                    c.request("GET", r["url"])
                    resp = c.getresponse()
                    self.assertEqual((resp.status, len(resp.read())), (200, r["bytes"]))
                finally:
                    c.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_lrc_needs_a_take_check_then_syncs(self):
        r, code = S.lab_call("GET", "release", "lrc", {"song": self.sid})
        self.assertEqual((code, r["synced"]), (200, False))
        self.assertIn("take check", r["note"])
        self.assertEqual(r["lrc"].strip(), R.plain_lyrics(LYRICS))
        S.write_json(os.path.join(self.d, "words.json"), W("walking through the amber light", 2.2, 0.3) + W("take my hand and hold it tight", 4.0, 0.25)
                     + W("balle balle chann di raat", 6.1, 0.3) + W("balle balle teri meri baat", 8.0, 0.3))
        r, code = S.lab_call("GET", "release", "lrc", {"song": self.sid})
        self.assertEqual((r["synced"], r["matched"], r["total"]), (True, 4, 4))
        body = [l for l in r["lrc"].splitlines() if re.match(r"^\[\d\d:\d\d\.\d\d\]", l)]
        self.assertEqual(body[:4], ["[00:02.20]walking through the amber light", "[00:04.00]take my hand and hold it tight",
                                    "[00:06.10]balle balle chann di raat", "[00:08.00]balle balle teri meri baat"])
        self.assertIn("[ti:Night Drive]", r["lrc"])
        self.assertEqual(R.find_leaks(r["lrc"], False), [])

    @unittest.skipUnless(R.rasteriser(), "no SVG rasteriser on this machine")
    def test_pack_is_complete_clean_and_on_target(self):
        S.lab_call("POST", "release", "metadata", {"song": self.sid, "artist": "Some Artist", "explicit": False})
        S.write_json(os.path.join(self.d, "words.json"), W("walking through the amber light", 2.2, 0.3) + W("balle balle chann di raat", 6.1, 0.3))
        r = self.run_pack(stems=True)
        zp = os.path.join(self.d, r["zip"])
        self.assertTrue(os.path.exists(zp))
        self.assertEqual(r["url"], "/files/songs/%s/exports/%s" % (self.sid, os.path.basename(zp)))
        self.assertTrue(re.fullmatch(r"[\w.-]+", os.path.basename(zp)))               # the studio's file route serves it
        out = os.path.join(self.tmp, "unzipped")
        with zipfile.ZipFile(zp) as z:
            self.assertIsNone(z.testzip())
            names = sorted(z.namelist())
            z.extractall(out)
        base = "Some Artist - Night Drive"
        for want in ("%s.wav", "%s.mp3", "%s.flac"):
            self.assertIn("%s/%s" % (base, want % base), names)
        for want in ("cover.png", "lyrics.txt", "lyrics.lrc", "description.txt", "credits.txt", "checks.txt", "stems/Night Drive - vocals.wav"):
            self.assertIn("%s/%s" % (base, want), names)
        self.assertEqual(sorted(f["name"] for f in r["files"]), sorted(n[len(base) + 1:] for n in names))
        self.assertTrue(any(n.startswith(base + "/masters/") for n in names))
        # every file: scanned again here, from the zip
        for n in names:
            self.assertEqual(R.scan_file(os.path.join(out, n), n[len(base) + 1:]), [], n)
            self.assertEqual(R.find_leaks(n, True), [], n)
        # tags: clean title, artist, genre, year; nothing from the source file
        for ext in ("wav", "mp3", "flac"):
            tags = dict((k.lower(), v) for w, k, v in R.probe_tags(os.path.join(out, base, "%s.%s" % (base, ext))) if w == "container")
            self.assertEqual((tags.get("title"), tags.get("artist"), tags.get("genre")), ("Night Drive", "Some Artist", "Punjabi folk pop"), ext)
            self.assertIn("2026", tags.get("date", ""))
            self.assertNotIn("comment", tags)
        # 24-bit WAV, every file true-peak safe, platform masters on target
        probe = subprocess.run([S.audiolab.FFPROBE, "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0",
                                os.path.join(out, base, base + ".wav")], capture_output=True, text=True).stdout.strip()
        self.assertEqual(probe, "pcm_s24le")
        for f in r["files"]:
            if f["kind"] in ("audio", "master"):
                self.assertLessEqual(f["true_peak"], -1.0, f["name"])
                for k in f["platforms"]:
                    if R.PLATFORMS[k]["lufs"] is not None and f["name"].endswith(".wav"):
                        self.assertLessEqual(abs(f["lufs"] - R.PLATFORMS[k]["lufs"]), 0.6, f["name"])
        self.assertEqual(R.png_size(os.path.join(out, base, "cover.png")), (3000, 3000))
        checks = dict((c["id"], c) for c in r["checks"])
        self.assertTrue(checks["leak-scan"]["ok"])
        self.assertTrue(checks["cover"]["ok"])
        self.assertTrue(all(checks["loudness-" + k]["ok"] for k in ("soundcloud", "spotify", "apple", "youtube")))
        with open(os.path.join(out, base, "credits.txt"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("AI-generated", text)                                           # disclosed, without naming a tool
        self.assertEqual(R.find_leaks(text, True), [])
        # the library song is untouched apart from the release notes
        m = S.read_json(os.path.join(self.d, "meta.json"))
        self.assertEqual(m["title"], "Night Drive (YuE2) take 2")
        self.assertEqual(m["release"]["zip"], r["zip"])
        r2, _ = S.lab_call("GET", "release", "preview", {"song": self.sid})
        self.assertEqual(r2["last_pack"]["url"], r["url"])
        self.assertIn("png_url", r2["cover"])

    @unittest.skipUnless(R.rasteriser(), "no SVG rasteriser on this machine")
    def test_a_leak_fails_the_pack_and_writes_no_zip(self):
        S.lab_call("POST", "release", "metadata", {"song": self.sid, "title": "Stable Ground"})
        with self.assertRaises(ValueError) as e:                                     # caught before any work
            self.run_pack(platforms=["soundcloud"], formats=["wav24"])
        self.assertIn("stable", str(e.exception))
        r = self.run_pack(platforms=["soundcloud"], formats=["wav24"], allow=["stable"])    # the user says it is the name
        self.assertTrue(dict((c["id"], c) for c in r["checks"])["leak-scan"]["ok"])
        os.remove(os.path.join(self.d, r["zip"]))
        S.lab_call("POST", "release", "metadata", {"song": self.sid, "title": "Night Drive"})
        tags, R.audio_tags = R.audio_tags, lambda em, lyr, fmt: tags(em, lyr, fmt) + [("comment", "made with YuE2")]
        try:
            with self.assertRaises(RuntimeError) as e:
                self.run_pack(platforms=["soundcloud"], formats=["wav24"])
        finally:
            R.audio_tags = tags
        self.assertIn("Leak scan failed", str(e.exception))
        self.assertFalse([f for f in os.listdir(os.path.join(self.d, "exports")) if f.endswith(".zip")]
                         if os.path.isdir(os.path.join(self.d, "exports")) else [])

    def test_caps(self):
        c = R.CAPS()
        self.assertTrue(c["installed"])
        self.assertIsNone(c["model"])
        self.assertEqual([p["key"] for p in c["platforms"]], ["soundcloud", "spotify", "apple", "youtube"])
        self.assertIn("wav24", c["formats"])
        self.assertEqual(c["cover_px"], 3000)


if __name__ == "__main__":
    unittest.main()
