"""Run the real Qt controls without touching the user's settings or providers."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class DesktopSettingsTests(unittest.TestCase):
    def test_desktop_state(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            for path in root.glob("*.py"):
                shutil.copy(path, tmp)
            shutil.copytree(root / "prompts", Path(tmp, "prompts"))
            result = subprocess.run(
                [sys.executable, __file__, "--isolated"], cwd=tmp, timeout=60,
                env=dict(os.environ, QT_QPA_PLATFORM="offscreen", XRAY_GUI_LANG="en",
                         XRAY_TEST_ROOT=tmp),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__" and sys.argv[1:] == ["--isolated"]:
    import json
    from unittest.mock import patch

    if Path.cwd() != Path(os.environ["XRAY_TEST_ROOT"]) or Path(".env").exists():
        raise RuntimeError("Expected isolated test directory")
    patch("socket.socket.connect", side_effect=OSError("Offline test")).start()
    sys.path.insert(0, os.getcwd())
    import generator_gui as gui

    class WidgetTests(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            cls.app, cls.win = gui._headless_window()

        def test_apply_button(self):
            path = Path(".env")
            path.write_text("# keep\nCUSTOM=preserve", encoding="utf-8")
            edit = self.win._key_edits["XRAY_API_KEY"]
            edit.setText("test-key")
            self.win.findChild(gui.QPushButton, "apply_btn").click()
            prefs = json.loads(Path(".xray_prefs.json").read_text(encoding="utf-8"))
            self.assertEqual(prefs["api_keys"]["XRAY_API_KEY"], "test-key")
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertIn("XRAY_API_KEY=test-key", lines)
            self.assertIn("CUSTOM=preserve", lines)
            self.assertIn("# keep", lines)
            with patch.dict(os.environ, XRAY_API_KEY=""):
                reopened = gui.MainWindow(headless=True)
                self.assertEqual(reopened._key_edits["XRAY_API_KEY"].text(), "test-key")
                self.assertTrue(reopened._key_edits["XRAY_API_KEY"].accessibleName())

        def test_failed_env_save(self):
            with patch.object(gui, "write_bytes", side_effect=PermissionError("read-only")), \
                    patch.object(self.win, "_warn") as warn:
                self.assertFalse(self.win._apply_config())
                warn.assert_called_once()
            self.assertEqual(self.win.statusBar().currentMessage(), gui.tr("Settings not saved"))
            self.assertTrue(self.win._apply_config())

        def test_compact_chain(self):
            window = gui.MainWindow(headless=True)
            window.resize(760, 600)
            window.show()
            for _ in range(7):
                window._chain_add_row(lazy=True)
            self.app.processEvents()
            # Offscreen fonts can be wider than native fonts. In that case
            # every control must remain reachable by scrolling.
            self.assertNotEqual(window._config_scroll.horizontalScrollBarPolicy(),
                                gui.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.assertGreater(window.chain_on_exhausted.y(), window.chain_inter_wait.y())
            self.assertGreater(window.chain_table.verticalScrollBar().maximum(), 0)
            self.assertNotEqual(window.chain_table.verticalScrollBarPolicy(),
                                gui.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            window.hide()

        def test_no_client(self):
            worker = gui.ProcessWorker(["book.epub"], "openai", "test", "", False)
            results = []
            worker.book_finished.connect(lambda *args: results.append(args))
            with patch.object(gui.ai_client, "create_client", return_value=None):
                worker.run()
            self.assertEqual([row[:2] for row in results], [("book.epub", False)])

        def test_multiple_books_cannot_overwrite_one_open_book(self):
            paths = ["first.epub", "second.epub"]
            with patch.object(self.win, "_selected_paths", return_value=paths), \
                    patch.object(self.win, "_warn") as warn, \
                    patch.object(gui.QMessageBox, "warning"):
                self.win._push_selected()
                warn.assert_called_once()
                plan = dict(self.win._analysis_plan(), device="localhost", auto_push=True, model="test")
                with patch.object(self.win, "_analysis_plan", return_value=plan), \
                        patch.object(self.win, "_provider_key_present", return_value=True):
                    self.assertFalse(self.win._begin_analysis(paths))
                self.assertEqual(warn.call_count, 2)

        def test_provider_expiry_is_a_failure(self):
            import generator
            worker = gui.ProcessWorker(["book.epub"], "openai", "test", "", False)
            results = []
            worker.book_finished.connect(lambda *args: results.append(args))
            with patch.object(gui.ai_client, "create_client"), \
                    patch.object(generator, "process_book", side_effect=generator.UserStoppedError("expired")):
                worker.run()
            self.assertEqual(results, [("book.epub", False, "expired")])

        def test_wizard_offers_optional_openai_key_without_waiting_for_network(self):
            with patch.object(gui, "fetch_models_for", return_value=[]) as fetch:
                wizard = gui.SetupWizard(self.win)
                wizard.w_provider_combo.setCurrentIndex(wizard.w_provider_combo.findData("openai"))
                fetch.assert_not_called()
                self.assertFalse(wizard.w_api_key_edit.isHidden())
                wizard.w_api_key_edit.setText("wizard-key")
                wizard.w_model_combo.setEditText("wizard-model")
                self.assertTrue(wizard.apply_to_parent())
                self.assertIn("XRAY_API_KEY=wizard-key", Path(".env").read_text().splitlines())
                prefs = json.loads(Path(".xray_prefs.json").read_text(encoding="utf-8"))
                self.assertEqual(prefs["retry_chain"][0]["model"], "wizard-model")
                self.assertEqual(prefs["api_keys"]["XRAY_API_KEY"], "wizard-key")

        def test_stopped(self):
            self.win._proc_worker = gui.ProcessWorker(["book.epub"], "openai", "test", "", False)
            self.win._proc_worker._stop = True
            self.win._on_batch_finished()
            self.assertEqual(self.win.overall_label.text(), gui.tr("Batch stopped"))

    unittest.main(argv=[sys.argv[0], "WidgetTests"])
