"""Offline regression tests for book completion, retry and device feedback."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import generator


def write_epub(book):
    with zipfile.ZipFile(book, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", """
            <container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
              <rootfiles><rootfile full-path="book.opf"/></rootfiles>
            </container>""")
        archive.writestr("book.opf", """
            <package xmlns="http://www.idpf.org/2007/opf">
              <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
                <dc:title>Beacon</dc:title><dc:creator>Test</dc:creator>
              </metadata>
              <manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/></manifest>
              <spine><itemref idref="one"/></spine>
            </package>""")
        archive.writestr("one.xhtml", """
            <html xmlns="http://www.w3.org/1999/xhtml"><body>
            <h1>Dawn</h1><p>Mira lit the beacon at dawn.</p></body></html>""")


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.book = Path(temp.name) / "book.epub"
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(generator, "get_xray_base_dir", return_value=temp.name))
        self.enterContext(patch.object(generator, "get_selected_api", return_value="local"))
        self.enterContext(patch.object(generator, "_fatal_raises", True))
        self.enterContext(patch.object(generator, "get_ai_cache", return_value=None))
        self.enterContext(patch.object(generator, "save_ai_cache"))
        self.enterContext(patch.object(generator, "set_cache_dir"))

    def generate(self):
        generator.process_book(str(self.book), None, "fixture")

    def test_stop_is_nonblocking_and_cancel_runs_in_batch_worker(self):
        write_epub(self.book)
        with patch.object(generator.ai_client, "cancel_active_gemini_batch") as cancel, \
             patch.object(generator, "get_selected_api", return_value="gemini"), \
             patch.object(generator.ai_client, "is_gemini_batch_enabled", return_value=True), \
             patch.object(generator.ai_client, "submit_gemini_batch_chunks") as submit:
            def stop_during_submit(**kwargs):
                generator.request_stop()
                cancel.assert_not_called()
                return SimpleNamespace(name="pending")
            submit.side_effect = stop_during_submit
            self.addCleanup(generator.set_gui_hooks, None, False)
            with self.assertRaises(generator.UserStoppedError):
                self.generate()
            cancel.assert_called_once()

    def test_cli_never_pushes_a_failed_book(self):
        self.book.write_bytes(b"broken")
        with patch("sys.argv", ["generator.py", str(self.book)]), \
             patch.object(generator, "_ask_koreader_device", return_value="reader"), \
             patch.object(generator, "display_api_selector", return_value="openai"), \
             patch.object(generator, "display_model_selector", return_value="fixture"), \
             patch.object(generator, "configure_ai"), \
             patch.object(generator, "create_client"), \
             patch.object(generator, "_get_target_paths_from_browser", return_value=None), \
             patch.object(generator, "_push_all_to_koreader") as push, \
             patch("traceback.print_exc"):
            generator.main()
            push.assert_not_called()

    def test_bad_epub_is_a_book_failure(self):
        self.book.write_bytes(b"broken")
        with self.assertRaises(generator.FatalChunkError):
            self.generate()

    def test_generation_and_completed_retry(self):
        write_epub(self.book)
        message = SimpleNamespace(content=json.dumps({"characters": [
            {"name": "Mira", "description": "Keeper", "events": [
                {"event": "Lit beacon", "anchor": "Mira lit the beacon", "percent": 50}
            ]}
        ]}))
        response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=message)])
        with patch.object(generator, "call_ai_with_retry", return_value=response) as provider:
            self.generate()
            self.generate()
            provider.assert_called_once()
        data = json.loads(next(self.book.parent.rglob("xray_data.json")).read_text("utf-8"))
        self.assertTrue(data["analysis_complete"])
        self.assertEqual(data["timeline"][0]["anchor"], "Mira lit the beacon")

    def test_resume_keeps_first_unfinished_chunk(self):
        chunks = [([], "a", 1, []), ([], "b", 2, []), ([], "c", 3, [])]
        step = generator._calculate_start_step(
            34, {"analysis_progress": 34}, chunks, 3, generator.MasterData(), "T", "A", 3
        )
        self.assertEqual(step, 2)

    def test_only_unique_body_quotes_can_reveal_an_event_early(self):
        chapters = [
            ("Opening", "Hello.".ljust(100), 0),
            ("Only header", "Opening".ljust(100), 1),
            ("Ending", "Hello.".ljust(100), 2),
        ]
        [(_, text, end, ranges)] = generator.build_chunks(chapters, max_chunk_size=500)
        events = [{}, {"anchor": ""}, {"anchor": "Hello."}, {"anchor": "Missing"},
                  {"anchor": "Only header"}, {"anchor": "Opening"}]
        generator._annotate_events_for_chunk([{"events": events}], text, ranges, 0, end, 10, 90)
        for event in events[:-1]:
            with self.subTest(anchor=event.get("anchor")):
                self.assertEqual(event["xref"], {"spine": 2, "offset": 100, "chapter_len": 100})
                self.assertEqual(event["absolute_percent"], 90)
        self.assertEqual(events[-1]["xref"], {"spine": 1, "offset": 0, "chapter_len": 100})

    def test_missing_batch_result_and_failed_recovery_cannot_complete(self):
        write_epub(self.book)
        with patch.object(generator, "get_selected_api", return_value="gemini"), \
             patch.object(generator.ai_client, "is_gemini_batch_enabled", return_value=True), \
             patch.object(generator.ai_client, "submit_gemini_batch_chunks", side_effect=TimeoutError), \
             patch.object(generator, "_process_chunk_worker", return_value=None) as retry:
            with self.assertRaises(generator.FatalChunkError):
                self.generate()
            retry.assert_called_once()
        self.assertFalse(list(self.book.parent.rglob("xray_data.json")))

    def test_missing_chunk_does_not_advance_checkpoint(self):
        write_epub(self.book)
        with patch.object(generator, "get_max_chunk_size", return_value=10), \
             patch.object(generator, "_process_chunk_worker",
                          side_effect=lambda *args: None if args[7] == 1 else {"themes": ["Light"]}):
            with self.assertRaises(generator.FatalChunkError):
                self.generate()
        self.assertFalse(list(self.book.parent.rglob("xray_data.json")))

    def test_failed_write_preserves_previous_checkpoint(self):
        path = self.book.parent / "xray_data.json"
        path.write_bytes(b'{"analysis_progress": 42}')
        with patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                generator._finalize_output(generator.MasterData(), str(path.parent))
        self.assertEqual(json.loads(path.read_bytes()), {"analysis_progress": 42})

    def test_push_uses_status_line_and_reports_bad_port(self):
        self.book.write_bytes(b"{}")
        with patch("socket.create_connection") as connect:
            self.assertFalse(generator.push_to_koreader(str(self.book), "reader:no"))
            connect.assert_not_called()
            sock = connect.return_value.__enter__.return_value
            for status, success in [(500, False), (200, True)]:
                sock.makefile.return_value = io.BytesIO(
                    f"HTTP/1.0 {status} Response\r\nContent-Length: 200\r\n".encode()
                )
                self.assertIs(generator.push_to_koreader(str(self.book), "reader"), success)
