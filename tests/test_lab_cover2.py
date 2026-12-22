import os, sys, unittest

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


if __name__ == "__main__":
    unittest.main()
