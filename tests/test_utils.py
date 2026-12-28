"""Unit tests for utility functions."""

import json
import logging
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from wosutil.stop import StopSignal, ToolStopped
from wosutil.utils import (
    RecoverableRotatingFileHandler,
    _detached_creation_flags,
    _hidden_startupinfo,
    _no_window_creation_flags,
    _terminate_process_tree,
    ensure_directory_exists,
    get_current_instance,
    instance_log_context,
    load_json_file,
    log_message,
    retry_operation,
    run_process_robust,
    safe_int,
    save_json_file,
    set_current_instance,
)


class TestUtils(unittest.TestCase):
    """Test cases for utility functions."""

    def setUp(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.test_file = os.path.join(self.temp_dir, "test.json")

    def tearDown(self):
        """Clean up test fixtures."""
        import shutil

        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_ensure_directory_exists(self):
        """Test directory creation."""
        test_dir = os.path.join(self.temp_dir, "new_dir", "sub_dir")

        # Test creating new directory
        result = ensure_directory_exists(test_dir)
        self.assertTrue(result)
        self.assertTrue(os.path.exists(test_dir))

        # Test existing directory
        result = ensure_directory_exists(test_dir)
        self.assertTrue(result)

    def test_load_json_file_success(self):
        """Test successful JSON file loading."""
        test_data = {"key": "value", "number": 42}
        with open(self.test_file, "w") as f:
            json.dump(test_data, f)

        result = load_json_file(self.test_file)
        self.assertEqual(result, test_data)

    def test_load_json_file_not_found(self):
        """Test loading non-existent JSON file."""
        result = load_json_file("nonexistent.json")
        self.assertIsNone(result)

    def test_load_json_file_invalid_json(self):
        """Test loading invalid JSON file."""
        with open(self.test_file, "w") as f:
            f.write("invalid json content")

        result = load_json_file(self.test_file)
        self.assertIsNone(result)

    def test_load_json_file_with_default(self):
        """Test loading JSON file with default value."""
        default_value = {"default": "value"}
        result = load_json_file("nonexistent.json", default_value)
        self.assertEqual(result, default_value)

    def test_save_json_file_success(self):
        """Test successful JSON file saving."""
        test_data = {"key": "value", "number": 42}

        result = save_json_file(self.test_file, test_data)
        self.assertTrue(result)

        # Verify file was created and contains correct data
        with open(self.test_file) as f:
            saved_data = json.load(f)
        self.assertEqual(saved_data, test_data)

    def test_save_json_file_creates_directory(self):
        """Test that save_json_file creates parent directory."""
        nested_file = os.path.join(self.temp_dir, "nested", "dir", "test.json")
        test_data = {"key": "value"}

        result = save_json_file(nested_file, test_data)
        self.assertTrue(result)
        self.assertTrue(os.path.exists(nested_file))

    def test_save_json_file_preserves_previous_data_on_serialization_failure(self):
        """A failed save must not truncate the existing JSON file."""
        original_data = {"existing": True}
        with open(self.test_file, "w", encoding="utf-8") as f:
            json.dump(original_data, f)

        self.assertFalse(save_json_file(self.test_file, {"invalid": object()}))

        self.assertEqual(load_json_file(self.test_file), original_data)
        self.assertEqual(os.listdir(self.temp_dir), ["test.json"])

    def test_safe_int_valid(self):
        """Test safe_int with valid values."""
        self.assertEqual(safe_int("42"), 42)
        self.assertEqual(safe_int(42), 42)
        self.assertEqual(safe_int(42.0), 42)

    def test_safe_int_invalid(self):
        """Test safe_int with invalid values."""
        self.assertEqual(safe_int("invalid"), 0)
        self.assertEqual(safe_int(None), 0)
        self.assertEqual(safe_int("invalid", 10), 10)

    def test_retry_operation_success(self):
        """Test retry_operation with successful operation."""
        mock_operation = MagicMock(return_value="success")

        result = retry_operation(mock_operation, max_attempts=3)
        self.assertEqual(result, "success")
        self.assertEqual(mock_operation.call_count, 1)

    def test_retry_operation_failure_then_success(self):
        """Test retry_operation with failure then success."""
        mock_operation = MagicMock(side_effect=[Exception("fail"), Exception("fail"), "success"])

        result = retry_operation(mock_operation, max_attempts=3, delay=0.1)
        self.assertEqual(result, "success")
        self.assertEqual(mock_operation.call_count, 3)

    def test_retry_operation_can_retry_false_results(self):
        """Boolean failures are retried when explicitly requested."""
        mock_operation = MagicMock(side_effect=[False, False, "success"])

        result = retry_operation(mock_operation, max_attempts=3, delay=0, retry_on_false=True)

        self.assertEqual(result, "success")
        self.assertEqual(mock_operation.call_count, 3)

    def test_retry_operation_returns_false_after_false_results_are_exhausted(self):
        """The final boolean failure is returned instead of raised."""
        mock_operation = MagicMock(return_value=False)

        result = retry_operation(mock_operation, max_attempts=3, delay=0, retry_on_false=True)

        self.assertFalse(result)
        self.assertEqual(mock_operation.call_count, 3)

    def test_retry_operation_rejects_invalid_configuration(self):
        """Invalid retry settings fail early with a useful error."""
        with self.assertRaises(ValueError):
            retry_operation(lambda: True, max_attempts=0)
        with self.assertRaises(ValueError):
            retry_operation(lambda: True, delay=-1)

    def test_retry_operation_all_failures(self):
        """Test retry_operation with all failures."""
        mock_operation = MagicMock(side_effect=Exception("fail"))

        with self.assertRaises(Exception):  # noqa: B017
            retry_operation(mock_operation, max_attempts=2, delay=0.1)

        self.assertEqual(mock_operation.call_count, 2)

    def test_retry_operation_tool_stopped_not_retried(self):
        """Test that retry_operation does not retry when ToolStopped is raised."""
        mock_operation = MagicMock(side_effect=ToolStopped)

        with self.assertRaises(ToolStopped):
            retry_operation(mock_operation, max_attempts=3, delay=0.1)

        self.assertEqual(mock_operation.call_count, 1)


class TestStopSignal(unittest.TestCase):
    """Test cases for the StopSignal cooperative cancellation mechanism."""

    def test_check_raises_when_set(self):
        """Test that check() raises ToolStopped once the signal is set."""
        signal = StopSignal()
        signal.set()
        with self.assertRaises(ToolStopped):
            signal.check()

    def test_check_ok_when_clear(self):
        """Test that check() does nothing while the signal is clear."""
        signal = StopSignal()
        self.assertIsNone(signal.check())

    def test_is_set_and_clear(self):
        """Test is_set() and clear() round trip."""
        signal = StopSignal()
        self.assertFalse(signal.is_set())
        signal.set()
        self.assertTrue(signal.is_set())
        signal.clear()
        self.assertFalse(signal.is_set())

    def test_wait_returns_true_when_set(self):
        """Test that wait() returns True when the signal is set."""
        signal = StopSignal()
        signal.set()
        self.assertTrue(signal.wait(timeout=0.1))

    def test_wait_timeout_returns_false(self):
        """Test that wait() returns False on timeout while the signal is clear."""
        signal = StopSignal()
        self.assertFalse(signal.wait(timeout=0.05))


class TestRecoverableRotatingFileHandler(unittest.TestCase):
    """The file handler keeps logging after a broken stream or failed rollover."""

    def setUp(self):
        """Create a temp log file and a logger using the recoverable handler."""
        self.temp_dir = tempfile.mkdtemp()
        self.log_path = os.path.join(self.temp_dir, "app.log")
        self.handler = RecoverableRotatingFileHandler(self.log_path, maxBytes=1024, backupCount=1, encoding="utf-8")
        self.logger = logging.getLogger(f"recoverable_test_{id(self)}")
        self.logger.setLevel(logging.DEBUG)
        self.logger.addHandler(self.handler)

    def tearDown(self):
        """Close the handler and remove the temp directory."""
        import shutil

        self.logger.removeHandler(self.handler)
        self.handler.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _content(self):
        """Read the full log file content."""
        with open(self.log_path, encoding="utf-8") as f:
            return f.read()

    def test_logs_survive_a_broken_stream(self):
        """A closed/dropped stream is reopened on the next record."""
        self.logger.info("before")
        self.handler.stream.close()
        self.handler.stream = None

        self.logger.info("after")

        content = self._content()
        self.assertIn("before", content)
        self.assertIn("after", content)

    def test_logs_survive_a_failed_rollover(self):
        """A rollover failure (stream closed, rename error) does not kill logging."""
        self.logger.info("before")

        def broken_rollover(*_args, **_kwargs):
            # doRollover closes the stream first, then fails (e.g. the backup
            # file is locked by another process on Windows).
            self.handler.stream.close()
            self.handler.stream = None
            raise PermissionError("backup log file is locked")

        with patch.object(self.handler, "doRollover", side_effect=broken_rollover):
            self.logger.info("during")

        self.logger.info("after")

        content = self._content()
        self.assertIn("before", content)
        self.assertIn("after", content)


class TestInstanceLogPrefix(unittest.TestCase):
    """Worker logs carry their instance index as a [i] prefix."""

    def tearDown(self):
        """Do not leak the thread-local instance into other tests."""
        set_current_instance(None)

    def test_no_prefix_outside_worker_context(self):
        """Main/GUI thread logs keep their plain message."""
        self.assertIsNone(get_current_instance())
        with self.assertLogs("wosutil", level="INFO") as logs:
            log_message("plain message", level="info")
        self.assertTrue(any("plain message" in line for line in logs.output))
        self.assertFalse(any("[0] plain message" in line for line in logs.output))

    def test_prefix_added_inside_worker_context(self):
        """Every message from the worker thread shows its instance."""
        with instance_log_context(2):
            self.assertEqual(get_current_instance(), 2)
            with self.assertLogs("wosutil", level="INFO") as logs:
                log_message("hello", level="info")
                log_message("something failed", level="error")
        self.assertTrue(any("[2] hello" in line for line in logs.output))
        self.assertTrue(any("[2] something failed" in line for line in logs.output))

    def test_context_restores_previous_instance(self):
        """Nested/exiting contexts never leak the index to other threads."""
        with instance_log_context(1):
            with instance_log_context(3):
                self.assertEqual(get_current_instance(), 3)
            self.assertEqual(get_current_instance(), 1)
        self.assertIsNone(get_current_instance())

    def test_already_prefixed_message_is_not_doubled(self):
        """A message starting with [ is left untouched."""
        with instance_log_context(1), self.assertLogs("wosutil", level="INFO") as logs:
            log_message("[1] already tagged", level="info")
        self.assertTrue(any("[1] already tagged" in line for line in logs.output))
        self.assertFalse(any("[1] [1]" in line for line in logs.output))


class TestNoConsoleFlash(unittest.TestCase):
    """Child consoles must never flash a CMD window over the windowed exe."""

    def test_no_window_flags_are_zero_outside_windows(self):
        """Linux CI has no Win32 flags: helpers degrade to 0/None."""
        import wosutil.utils as utils

        with patch.object(utils.os, "name", "posix"):
            self.assertEqual(_no_window_creation_flags(), 0)
            self.assertIsNone(_hidden_startupinfo())
            self.assertEqual(_detached_creation_flags(), 0)

    def test_detached_flags_include_no_window_on_windows(self):
        """Emulator launches (incl. ldconsole) must not flash a console."""
        import subprocess

        import wosutil.utils as utils

        with (
            patch.object(utils.os, "name", "nt"),
            patch.object(subprocess, "DETACHED_PROCESS", 0x8, create=True),
            patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, create=True),
            patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True),
        ):
            flags = _detached_creation_flags()
        self.assertTrue(flags & 0x08000000)

    def test_hidden_startupinfo_hides_window_on_windows(self):
        """Console helpers use SW_HIDE so taskkill/adb never appear."""
        import subprocess

        import wosutil.utils as utils

        class FakeStartupInfo:
            def __init__(self):
                self.dwFlags = 0
                self.wShowWindow = None

        with (
            patch.object(utils.os, "name", "nt"),
            patch.object(subprocess, "STARTUPINFO", FakeStartupInfo, create=True),
            patch.object(subprocess, "STARTF_USESHOWWINDOW", 1, create=True),
            patch.object(subprocess, "SW_HIDE", 0, create=True),
        ):
            info = _hidden_startupinfo()
        self.assertIsNotNone(info)
        self.assertTrue(info.dwFlags & 1)
        self.assertEqual(info.wShowWindow, 0)

    def test_run_process_robust_hides_console_window(self):
        """Adb and every helper via run_process_robust get no-window flags."""
        import wosutil.utils as utils

        sentinel_flags = 0x08000000
        sentinel_info = object()
        mock_proc = MagicMock()
        mock_proc.wait.return_value = 0
        mock_proc.returncode = 0
        with (
            patch.object(utils, "_no_window_creation_flags", return_value=sentinel_flags),
            patch.object(utils, "_hidden_startupinfo", return_value=sentinel_info),
            patch("subprocess.Popen", return_value=mock_proc) as mock_popen,
        ):
            run_process_robust(["adb", "devices"], timeout=5)
        _, kwargs = mock_popen.call_args
        self.assertEqual(kwargs.get("creationflags"), sentinel_flags)
        self.assertIs(kwargs.get("startupinfo"), sentinel_info)

    def test_terminate_process_tree_hides_taskkill_window(self):
        """Taskkill must not flash when a hung adb command times out."""
        import wosutil.utils as utils

        sentinel_flags = 0x08000000
        sentinel_info = object()
        proc = MagicMock()
        proc.pid = 1234
        with (
            patch.object(utils.os, "name", "nt"),
            patch.object(utils, "_no_window_creation_flags", return_value=sentinel_flags),
            patch.object(utils, "_hidden_startupinfo", return_value=sentinel_info),
            patch("subprocess.Popen"),
            patch("subprocess.run", return_value=MagicMock(returncode=0)) as mock_run,
            patch("subprocess.DEVNULL", MagicMock()),
        ):
            _terminate_process_tree(proc)
        _, kwargs = mock_run.call_args
        self.assertEqual(kwargs.get("creationflags"), sentinel_flags)
        self.assertIs(kwargs.get("startupinfo"), sentinel_info)
        proc.kill.assert_not_called()

    def test_terminate_process_tree_kills_directly_when_taskkill_fails(self):
        """A failed taskkill still terminates the process directly."""
        import wosutil.utils as utils

        proc = MagicMock()
        proc.pid = 1234
        with (
            patch.object(utils.os, "name", "nt"),
            patch.object(utils, "_no_window_creation_flags", return_value=0),
            patch.object(utils, "_hidden_startupinfo", return_value=None),
            patch("subprocess.Popen"),
            patch("subprocess.run", return_value=MagicMock(returncode=1)),
            patch("subprocess.DEVNULL", MagicMock()),
        ):
            _terminate_process_tree(proc)
        proc.kill.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
