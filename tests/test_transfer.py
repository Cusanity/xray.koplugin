import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import calibre_browser
import webdav_sync as dav


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "xray_data.json"
        self.dest.write_bytes(b'{"characters": []}')
        self.cfg = dav.WebDavConfig("http://localhost/books")

    def test_unsuccessful_download_preserves_previous_analysis(self):
        for body in (b'{"characters":', b'<html>Offline</html>', b'{}', b'{"characters":1}'):
            with self.subTest(body=body), patch.object(dav, "_request", return_value=(200, {}, body)):
                with self.assertRaises(dav.WebDavError):
                    dav.download_book(self.cfg, "book.sdr", str(self.dest))
                self.assertEqual(self.dest.read_bytes(), b'{"characters": []}')

    def test_download_replaces_only_on_success(self):
        body = b'{"locations": []}'
        with patch.object(dav, "_request", return_value=(200, {}, body)) as request:
            dav.download_book(self.cfg, "A B.sdr", str(self.dest))
            request.assert_called_once_with(self.cfg, "GET", "http://localhost/books/A%20B.sdr/xray_analysis/xray_data.json")
        self.assertEqual(self.dest.read_bytes(), body)

    def test_failed_preferences_replace_preserves_original_and_cleans_up(self):
        with patch.object(calibre_browser, "_PREFS_FILE", str(self.dest)):
            self.assertTrue(calibre_browser._save_preferences({"gui_lang": "zh"}))
            with patch("os.replace", side_effect=OSError("disk full")):
                self.assertFalse(calibre_browser._save_preferences({"gui_lang": "en"}))
            self.assertEqual(calibre_browser._load_preferences(), {"gui_lang": "zh"})
            self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
