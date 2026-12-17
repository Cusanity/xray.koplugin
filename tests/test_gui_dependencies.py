import builtins
import importlib
import os
import runpy
import subprocess
import sys
import types
import unittest
from unittest.mock import patch


SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "generator_gui.py"))


class ImportsReachedQt(Exception):
    pass


class GuiDependencyTests(unittest.TestCase):
    def run_startup(self, missing_count, *, run_name="__main__", install_error=None,
                    missing_module="dotenv"):
        original_import = builtins.__import__
        attempts = 0

        def fake_import(name, *args, **kwargs):
            nonlocal attempts
            if name == missing_module:
                attempts += 1
                if attempts <= missing_count:
                    raise ModuleNotFoundError(f"No module named {name!r}", name=name)
            if name == "dotenv":
                return types.SimpleNamespace(load_dotenv=lambda *args, **kwargs: None)
            if name == "PyQt6.QtCore":
                raise ImportsReachedQt
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=fake_import), \
             patch.object(subprocess, "run", side_effect=install_error) as install, \
             patch.object(importlib, "invalidate_caches") as invalidate:
            try:
                runpy.run_path(SCRIPT, run_name=run_name)
            except (ImportsReachedQt, ModuleNotFoundError, subprocess.CalledProcessError) as error:
                return error, attempts, install.call_args_list, invalidate.call_count
        self.fail("Startup unexpectedly completed")

    def test_missing_dependency_installs_and_retries(self):
        error, attempts, calls, invalidations = self.run_startup(1)
        self.assertIsInstance(error, ImportsReachedQt)
        self.assertEqual(attempts, 2)
        self.assertEqual(calls, [unittest.mock.call(
            [sys.executable, "-m", "pip", "install", "-r",
             os.path.join(os.path.dirname(SCRIPT), "requirements.txt")],
            check=True,
        )])
        self.assertEqual(invalidations, 1)

    def test_missing_dependency_after_install_is_not_retried(self):
        error, attempts, calls, _ = self.run_startup(2)
        self.assertIsInstance(error, ModuleNotFoundError)
        self.assertEqual(attempts, 2)
        self.assertEqual(len(calls), 1)

    def test_missing_pyqt_installs_and_retries(self):
        error, attempts, calls, _ = self.run_startup(1, missing_module="PyQt6.QtCore")
        self.assertIsInstance(error, ImportsReachedQt)
        self.assertEqual(attempts, 2)
        self.assertEqual(len(calls), 1)

    def test_install_failure_is_propagated(self):
        failure = subprocess.CalledProcessError(1, "pip")
        error, attempts, calls, invalidations = self.run_startup(1, install_error=failure)
        self.assertIs(error, failure)
        self.assertEqual(attempts, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(invalidations, 0)

    def test_importing_gui_does_not_install(self):
        error, attempts, calls, _ = self.run_startup(1, run_name="generator_gui")
        self.assertIsInstance(error, ModuleNotFoundError)
        self.assertEqual(attempts, 1)
        self.assertEqual(calls, [])

    def test_no_missing_dependency_does_not_install(self):
        error, attempts, calls, _ = self.run_startup(0)
        self.assertIsInstance(error, ImportsReachedQt)
        self.assertEqual(attempts, 1)
        self.assertEqual(calls, [])

    def test_frozen_gui_does_not_run_pip(self):
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "_MEIPASS", os.path.dirname(SCRIPT), create=True):
            error, attempts, calls, _ = self.run_startup(1)
        self.assertIsInstance(error, ModuleNotFoundError)
        self.assertEqual(attempts, 1)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
