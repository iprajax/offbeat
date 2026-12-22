import os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import songstudio as S  # noqa: E402
from lab import cover2  # noqa: E402


class Cover2(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(cover2.tags_line({"tags": "topic:[hope]; genre:[folk]"}), "topic:[hope]; genre:[folk]")
        self.assertEqual(cover2.tags_line({"tags": "indian classical, sitar"}), "genre:[indian classical, sitar]")
        self.assertEqual(cover2.tags_line({"genre": "ghazal", "instrument": ["harmonium", "tabla"], "mood": "wistful"}),
                         "genre:[ghazal]; instrument:[harmonium, tabla]; mood:[wistful]")

    def test_source_errors(self):
        with self.assertRaises(ValueError):
            cover2.resolve_source({})
        with self.assertRaises(ValueError):
            cover2.resolve_source({"source": "no-such-song-0000"})

    def test_registered_and_flagged(self):
        self.assertIn("mulacover", S.RUNNERS)
        caps = S.lab_info()["modules"]["cover2"]["caps"]
        self.assertIn("non-commercial", caps["license"])
        self.assertEqual(S.rights.commercial({"engine": "mulacover", "rights_flags": ["nc_output"]})["light"], "red")


class Job(unittest.TestCase):
    """The job on a throwaway library; the model is a stub that writes three seconds of a tone."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for obj, name, value in ((S, "SONGS", os.path.join(self.tmp, "songs")), (S, "UPLOADS", os.path.join(self.tmp, "uploads")),
                                 (S, "LOGS", os.path.join(self.tmp, "logs")), (cover2, "model_path", lambda: __file__)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        for d in (S.SONGS, S.UPLOADS, S.LOGS):
            os.makedirs(d)
        self.tone(os.path.join(S.UPLOADS, "ref.wav"), 12)

    def tone(self, path, seconds):
        subprocess.run([S.audiolab.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=%d:r=44100" % seconds,
                        "-ac", "2", path], check=True)

    def run_job(self, fail=False, **params):
        def model(job, args, label, log_path):
            self.heard = S.audiolab.duration(args[args.index("--audio") + 1])
            self.asked = [a for a in args if a.startswith("duration_sec=")][0]
            with open(log_path, "w") as f:
                f.write("model log")
            if fail:
                raise RuntimeError("model failed")
            self.tone(args[args.index("--out") + 1], 3)
            return 1.0
        job = S.Job("mulacover", dict({"source": "ref.wav", "lyrics": "la la", "tags": "folk"}, **params))
        try:
            with mock.patch.object(S, "run_cli", model):
                cover2.job_mulacover(job)
        finally:
            job.cleanup()
        return job

    def test_cover_lands_in_the_library(self):
        d = S.song_dir(self.run_job().result["song"])
        meta = S.read_json(os.path.join(d, "meta.json"))
        self.assertEqual((meta["duration"], meta["rights"]["light"], meta["engine"]), (3.0, "red", "mulacover"))
        self.assertEqual(S.read_text(os.path.join(d, "run.log.txt")), "model log")
        self.assertFalse([f for f in os.listdir(d) if f in ("reference.wav", "cut.wav", "run.log")])
        self.assertEqual(len(os.listdir(S.SONGS)), 1)

    def test_nothing_is_left_after_a_failure(self):
        with self.assertRaises(RuntimeError):
            self.run_job(fail=True)
        self.assertEqual(os.listdir(S.SONGS), [])

    def test_part_of_the_reference(self):
        for part, seconds in (({"source_start": 4, "source_end": 9}, 5), ({"source_start": 4}, 8), ({"source_end": 5}, 5),
                              ({"source_start": 4, "source_end": 90}, 8), ({}, 12)):
            self.run_job(**part)
            self.assertAlmostEqual(self.heard, seconds, delta=0.05, msg=str(part))
            self.assertEqual(self.asked, "duration_sec=%d" % seconds, part)
        for part in ({"source_start": 20}, {"source_start": 20, "source_end": 30}, {"source_start": 9, "source_end": 4}):
            with self.assertRaises(ValueError, msg=str(part)):
                self.run_job(**part)

    def test_source_must_be_a_file(self):
        os.makedirs(os.path.join(S.UPLOADS, "folder"))
        with self.assertRaises(ValueError):
            cover2.resolve_source({"source": "folder"})


if __name__ == "__main__":
    unittest.main()
