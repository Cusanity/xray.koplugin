import json
import os
import subprocess
import sys
import unittest


SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "generator_gui.py"))


class HeadlessGenerateTests(unittest.TestCase):
    def run_generate(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, "--generate", *args],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    def test_missing_book_cannot_start(self):
        result = self.run_generate(os.path.join(os.path.dirname(SCRIPT), "missing-book.epub"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("EPUB not found", result.stderr)

    def test_no_book_shows_usage(self):
        result = self.run_generate()
        self.assertEqual(result.returncode, 2)
        self.assertIn("--generate", result.stderr)

    def test_describe_prints_the_settings_generate_uses(self):
        result = subprocess.run(
            [sys.executable, SCRIPT, "--describe"],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        info = json.loads(result.stdout)
        self.assertEqual(
            set(info),
            {"models", "apiKeyPresent", "outputDir", "pushToDevice", "webdavUpload", "geminiBatch"},
        )
        for entry in info["models"]:
            self.assertEqual(set(entry), {"provider", "model"})
        self.assertTrue(os.path.isabs(info["outputDir"]))


if __name__ == "__main__":
    unittest.main()
