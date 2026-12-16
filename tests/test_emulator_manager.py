"""Unit tests for the emulator manager scroll gesture helpers."""

import subprocess
import time
import unittest
from unittest.mock import MagicMock, mock_open, patch

import wosutil.emulator.emulator_manager as emulator_manager
from tests.helpers import make_session
from wosutil.emulator.emulator_manager import (
    WHITEOUT_PACKAGE,
    AdbCommandError,
    _scroll_with_hold,
    click_on_coordinates,
    force_restart_emulator,
    force_stop_game,
    is_wos_installed,
    restart_adb_server,
    scroll_screen,
    take_screenshot,
    verify_adb_connected,
)
from wosutil.runtime import AutomationRuntime, InstanceSession

SHELL = "shell"
INPUT = "input"


def _ok():
    """A CompletedProcess that reports success."""
    return subprocess.CompletedProcess(args=[], returncode=0)


def _fail():
    """A CompletedProcess that reports failure (command unsupported)."""
    return subprocess.CompletedProcess(args=[], returncode=1)


class TestIsWosInstalled(unittest.TestCase):
    """Test cases for the resilient game-installed check."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.emulator.emulator_manager.execute_adb_command"),
            patch("wosutil.emulator.emulator_manager.verify_adb_connected"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.execute_adb_command, self.verify_adb_connected, self.time_sleep = self.mocks
        self.session = make_session(0)
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_installed_when_package_present(self):
        """A reachable device reporting the package is installed."""
        self.verify_adb_connected.return_value = True
        self.execute_adb_command.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout=f"package:{WHITEOUT_PACKAGE}\n")
        self.assertTrue(is_wos_installed(self.session))

    def test_not_installed_when_absent_but_reachable(self):
        """A reachable device without the package is definitively not installed."""
        self.verify_adb_connected.return_value = True
        self.execute_adb_command.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="package:com.other.app\n")
        self.assertFalse(is_wos_installed(self.session))

    def test_assumes_installed_when_adb_unreachable(self):
        """An unreachable device must not produce a false 'not installed'."""
        self.verify_adb_connected.return_value = False
        self.assertTrue(is_wos_installed(self.session))
        # It should have retried the connection before giving up.
        self.assertGreaterEqual(self.verify_adb_connected.call_count, 2)

    def test_assumes_installed_when_package_query_fails(self):
        """A failing package query (e.g. Android still booting) is not 'not installed'."""
        self.verify_adb_connected.return_value = True
        # "cmd: Can't find service: package" — the package manager is not up yet.
        self.execute_adb_command.return_value = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="cmd: Can't find service: package\n")
        self.assertTrue(is_wos_installed(self.session))
        # The query should have been retried before giving up.
        self.assertGreaterEqual(self.execute_adb_command.call_count, 3)

    def test_not_installed_requires_a_successful_query(self):
        """Only a successful query without the package is definitive."""
        self.verify_adb_connected.return_value = True
        self.execute_adb_command.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="package:com.other.app\n"),
        ]
        self.assertFalse(is_wos_installed(self.session))
        self.assertEqual(self.execute_adb_command.call_count, 2)


class TestRestartAdbServerRateLimit(unittest.TestCase):
    """The shared ADB server must not be restarted on every single failure."""

    def setUp(self):
        """Create a runtime with a stub backend for each test."""
        from wosutil.stop import stop_signal

        stop_signal.clear()
        self.backend = MagicMock()
        self.backend.get_serial.return_value = "127.0.0.1:16384"
        self.runtime = AutomationRuntime(self.backend)
        self.session = InstanceSession(0, self.runtime)

    def test_second_restart_within_interval_is_skipped(self):
        """Back-to-back restarts would disconnect the healthy instances too."""
        self.assertTrue(restart_adb_server(self.runtime))
        self.assertFalse(restart_adb_server(self.runtime))
        self.assertEqual(self.backend.adb.restart_server.call_count, 1)

    def test_restart_allowed_after_interval(self):
        """A restart after the cooldown is honored again."""
        self.assertTrue(restart_adb_server(self.runtime))
        self.runtime.last_adb_restart_time -= emulator_manager.ADB_RESTART_MIN_INTERVAL_SECONDS + 1
        self.assertTrue(restart_adb_server(self.runtime))
        self.assertEqual(self.backend.adb.restart_server.call_count, 2)

    def test_verify_does_not_restart_server_when_restart_is_recent(self):
        """A missing device with a recently restarted server only reconnects."""
        self.runtime.last_adb_restart_time = time.time()
        with (
            patch("wosutil.emulator.emulator_manager._list_adb_devices", return_value={"127.0.0.1:9999": "device"}),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
        ):
            self.assertFalse(verify_adb_connected(self.session, max_attempts=1, wait=0))
            self.backend.adb.restart_server.assert_not_called()


class TestAdbVerificationCache(unittest.TestCase):
    """Stale ADB verifications must not survive a restart or a backend switch."""

    def test_runtime_set_backend_clears_cache_and_restart_timer(self):
        """A backend switch must verify ADB again and allow a restart."""
        runtime = AutomationRuntime(MagicMock())
        runtime.adb_verified_cache["127.0.0.1:16384"] = time.time()
        runtime.last_adb_restart_time = time.time()

        runtime.set_backend(MagicMock())

        self.assertEqual(runtime.adb_verified_cache, {})
        self.assertEqual(runtime.last_adb_restart_time, 0.0)

    def test_force_restart_invalidates_the_serial_verification(self):
        """A restart must not trust the ADB success cached before it."""
        backend = MagicMock()
        backend.get_serial.return_value = "127.0.0.1:16384"
        runtime = AutomationRuntime(backend)
        session = InstanceSession(0, runtime)
        runtime.adb_verified_cache["127.0.0.1:16384"] = time.time()

        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", return_value=True),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(runtime.stop_signal, "wait", return_value=False),
        ):
            self.assertTrue(force_restart_emulator(session, boot_timeout=1))

        self.assertNotIn("127.0.0.1:16384", runtime.adb_verified_cache)
        backend.stop_instance.assert_called_once_with(0)
        backend.start_instance.assert_called_once_with(0)


class TestScrollScreen(unittest.TestCase):
    """Test cases for the scroll gesture helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.emulator.emulator_manager.execute_adb_command"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.execute_adb_command, self.time_sleep = self.mocks
        self.execute_adb_command.return_value = _ok()
        self.session = make_session(0)
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_plain_swipe_without_hold(self):
        """Without a hold the regular input swipe command is used."""
        scroll_screen(13, 500, 13, 0, 200, self.session)
        self.execute_adb_command.assert_called_once_with(self.session, [SHELL, INPUT, "swipe", "13", "500", "13", "0", "200"])
        self.time_sleep.assert_not_called()

    def test_delay_sleeps_after_scroll(self):
        """A positive delay sleeps after the scroll completes."""
        scroll_screen(13, 500, 13, 0, 200, self.session, delay=1.0)
        self.execute_adb_command.assert_called_once_with(self.session, [SHELL, INPUT, "swipe", "13", "500", "13", "0", "200"])
        self.time_sleep.assert_called_once_with(1.0)

    def test_delay_sleeps_after_held_scroll(self):
        """A positive delay sleeps after a held scroll completes."""
        scroll_screen(13, 500, 13, 0, 200, self.session, hold_end_ms=150, delay=0.5)
        self.time_sleep.assert_called_with(0.5)

    def test_hold_uses_continuous_motionevent_gesture(self):
        """A held scroll sends DOWN, moves, an anti-fling wiggle, waits and lifts."""
        self.execute_adb_command.return_value = _ok()
        _scroll_with_hold(13, 500, 13, 0, 400, 150, self.session, steps=4)
        commands = [c.args[1] for c in self.execute_adb_command.call_args_list]
        self.assertEqual(commands[0], [SHELL, INPUT, "touchscreen", "motionevent", "DOWN", "13", "500"])
        self.assertEqual(commands[-1], [SHELL, INPUT, "touchscreen", "motionevent", "UP", "13", "0"])
        moves = [c for c in commands if c[1] == INPUT and c[2] == "touchscreen" and c[3] == "motionevent" and c[4] == "MOVE"]
        self.assertEqual(len(moves), 6)
        self.assertEqual(moves[0][5:], ["13", "375"])
        self.assertEqual(moves[-3][5:], ["13", "0"])
        self.assertEqual(moves[-2][5:], ["1", "0"])
        self.assertEqual(moves[-1][5:], ["13", "0"])
        self.time_sleep.assert_called()

    def test_hold_wiggle_runs_perpendicular_on_horizontal_swipes(self):
        """A horizontal held scroll wiggles vertically instead of sideways."""
        self.execute_adb_command.return_value = _ok()
        _scroll_with_hold(0, 500, 400, 500, 400, 150, self.session, steps=2)
        commands = [c.args[1] for c in self.execute_adb_command.call_args_list]
        self.assertEqual(commands[-1], [SHELL, INPUT, "touchscreen", "motionevent", "UP", "400", "500"])
        moves = [c for c in commands if c[1] == INPUT and c[2] == "touchscreen" and c[3] == "motionevent" and c[4] == "MOVE"]
        self.assertEqual(len(moves), 4)
        self.assertEqual(moves[-2][5:], ["400", "488"])
        self.assertEqual(moves[-1][5:], ["400", "500"])

    def test_hold_falls_back_when_motionevent_unsupported(self):
        """When motionevent fails a slow swipe plus a press at the end is used."""
        self.execute_adb_command.side_effect = [_fail(), _ok(), _ok()]
        _scroll_with_hold(13, 500, 13, 0, 400, 150, self.session, steps=4)
        swipes = [c.args[1] for c in self.execute_adb_command.call_args_list if c.args[1][1] == INPUT and c.args[1][2] == "swipe"]
        self.assertEqual(
            swipes,
            [
                [SHELL, INPUT, "swipe", "13", "500", "13", "0", "550"],
                [SHELL, INPUT, "swipe", "13", "0", "13", "0", "150"],
            ],
        )

    def test_plain_swipe_failure_is_reported(self):
        """A failed regular swipe cannot be reported as successful."""
        self.execute_adb_command.return_value = _fail()

        with self.assertRaises(AdbCommandError):
            scroll_screen(13, 500, 13, 0, 200, self.session)

    def test_fallback_failure_is_reported(self):
        """A failed fallback swipe is surfaced to the task runner."""
        self.execute_adb_command.side_effect = [_fail(), _fail()]

        with self.assertRaises(AdbCommandError):
            _scroll_with_hold(13, 500, 13, 0, 400, 150, self.session, steps=4)


class TestInputAndScreenshotFailures(unittest.TestCase):
    """Input commands and screenshots fail safely instead of reporting success."""

    def setUp(self):
        """Create a session with a stub backend."""
        self.session = make_session(0)

    def test_click_raises_when_adb_fails(self):
        """A failed ADB tap is surfaced to the caller."""
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="device offline")
        with (
            patch("wosutil.emulator.emulator_manager.execute_adb_command", return_value=failed),
            patch("wosutil.emulator.emulator_manager.time.sleep") as sleep,
            self.assertRaisesRegex(AdbCommandError, "device offline"),
        ):
            click_on_coordinates(10, 20, self.session)
        sleep.assert_not_called()

    def test_force_stop_raises_when_adb_fails(self):
        """A failed force-stop is surfaced instead of being ignored."""
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="permission denied")
        with patch("wosutil.emulator.emulator_manager.execute_adb_command", return_value=failed), self.assertRaisesRegex(AdbCommandError, "permission denied"):
            force_stop_game(self.session)

    def test_take_screenshot_removes_local_file_when_exec_out_fails(self):
        """A failed exec-out removes the local placeholder and returns None."""
        local_path = "temporary/wosutil_test.png"
        from wosutil.stop import stop_signal

        stop_signal.clear()
        session = InstanceSession(0, AutomationRuntime())
        with (
            patch("wosutil.emulator.emulator_manager.verify_adb_connected", return_value=True),
            patch("wosutil.emulator.emulator_manager.tempfile.mkstemp", return_value=(123, local_path)),
            patch("wosutil.emulator.emulator_manager.os.close"),
            patch("wosutil.adb.run_process_robust_bytes", return_value=None),
            patch("wosutil.emulator.emulator_manager.delete_temp_screenshot") as delete,
        ):
            self.assertIsNone(take_screenshot(session))

        delete.assert_called_once_with(local_path)

    def test_take_screenshot_rejects_non_png_payload(self):
        """An exec-out payload without the PNG signature is not kept."""
        local_path = "temporary/wosutil_test.png"
        garbage = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"error: device offline", stderr=b"")
        from wosutil.stop import stop_signal

        stop_signal.clear()
        session = InstanceSession(0, AutomationRuntime())
        with (
            patch("wosutil.emulator.emulator_manager.verify_adb_connected", return_value=True),
            patch("wosutil.emulator.emulator_manager.tempfile.mkstemp", return_value=(123, local_path)),
            patch("wosutil.emulator.emulator_manager.os.close"),
            patch("wosutil.adb.run_process_robust_bytes", return_value=garbage),
            patch("wosutil.emulator.emulator_manager.delete_temp_screenshot") as delete,
        ):
            self.assertIsNone(take_screenshot(session))

        delete.assert_called_once_with(local_path)

    def test_take_screenshot_keeps_local_file_after_success(self):
        """A successful exec-out writes the PNG bytes for its caller."""
        local_path = "temporary/wosutil_test.png"
        png = b"\x89PNG\r\n\x1a\n" + b"fake-image-bytes"
        success = subprocess.CompletedProcess(args=[], returncode=0, stdout=png, stderr=b"")
        file_handle = mock_open()
        from wosutil.stop import stop_signal

        stop_signal.clear()
        session = InstanceSession(0, AutomationRuntime())
        with (
            patch("wosutil.emulator.emulator_manager.verify_adb_connected", return_value=True),
            patch("wosutil.emulator.emulator_manager.tempfile.mkstemp", return_value=(123, local_path)),
            patch("wosutil.emulator.emulator_manager.os.close"),
            patch("wosutil.adb.run_process_robust_bytes", return_value=success),
            patch("builtins.open", file_handle),
            patch("wosutil.emulator.emulator_manager.delete_temp_screenshot") as delete,
        ):
            self.assertEqual(take_screenshot(session), local_path)

        file_handle.assert_any_call(local_path, "wb")
        file_handle().write.assert_called_once_with(png)
        delete.assert_not_called()


class TestForceRestartEmulator(unittest.TestCase):
    """Force restarts wait for the instance to boot before giving up."""

    def setUp(self):
        """Ensure the shared stop signal is clear and build a stub backend."""
        from wosutil.stop import stop_signal

        stop_signal.clear()
        self.manager = MagicMock()
        self.manager.get_serial.return_value = "127.0.0.1:16384"
        self.runtime = AutomationRuntime(self.manager)
        self.session = InstanceSession(0, self.runtime)

    def test_restart_waits_for_boot_up_to_timeout(self):
        """A restart is not declared failed while Android is still booting."""
        health = iter([False, False, True])  # booting, booting, ready

        def fake_health(_session):
            return next(health, True)

        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", side_effect=fake_health),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(self.runtime.stop_signal, "wait", return_value=False),
        ):
            result = force_restart_emulator(self.session, boot_timeout=60)

        self.assertTrue(result)
        self.manager.stop_instance.assert_called_once_with(0)
        self.manager.start_instance.assert_called_once_with(0)

    def test_restart_reconnects_adb_on_every_probe(self):
        """Each boot probe re-establishes the ADB connection explicitly."""

        def fake_health(_session):
            return True

        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", side_effect=fake_health),
            patch("wosutil.emulator.emulator_manager._connect_adb_device") as connect,
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(self.runtime.stop_signal, "wait", return_value=False),
        ):
            force_restart_emulator(self.session, boot_timeout=60)

        connect.assert_called()
        # The serial of instance 0 is the one being reconnected.
        self.assertEqual(connect.call_args[0][1], "127.0.0.1:16384")

    def test_restart_gives_up_after_timeout(self):
        """A restart that never boots within the timeout is a failure."""
        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", return_value=False),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(self.runtime.stop_signal, "wait", return_value=False),
        ):
            result = force_restart_emulator(self.session, boot_timeout=1)

        self.assertFalse(result)
        self.manager.stop_instance.assert_called_once_with(0)
        self.manager.start_instance.assert_called_once_with(0)

    def test_restart_aborts_when_stop_requested(self):
        """A requested stop aborts the boot wait instead of blocking."""
        from wosutil.stop import ToolStopped

        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", return_value=False),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(self.runtime.stop_signal, "wait", side_effect=[True]),
            self.assertRaises(ToolStopped),
        ):
            force_restart_emulator(self.session, boot_timeout=60)

    def test_restart_reports_manager_errors(self):
        """A failing stop/start is surfaced as a failed restart."""
        self.manager.start_instance.side_effect = RuntimeError("boom")
        with (
            patch("wosutil.emulator.emulator_manager.check_emulator_health", return_value=True),
            patch("wosutil.emulator.emulator_manager._connect_adb_device"),
            patch("wosutil.emulator.emulator_manager.time.sleep"),
            patch.object(self.runtime.stop_signal, "wait", return_value=False),
        ):
            result = force_restart_emulator(self.session, boot_timeout=60)

        self.assertFalse(result)


class TestClickCoordinatesClicks(unittest.TestCase):
    """The clicks parameter sends repeated taps on the same coordinates."""

    def setUp(self):
        """Create a session with a stub backend."""
        self.session = make_session(0)

    def test_single_click_by_default(self):
        """Omitting clicks preserves the original single-tap behavior."""
        with patch("wosutil.emulator.emulator_manager.execute_adb_command", return_value=_ok()) as execute, patch("wosutil.emulator.emulator_manager.time.sleep") as sleep:
            self.assertTrue(click_on_coordinates(10, 20, self.session))

        self.assertEqual(execute.call_count, 1)
        self.assertEqual(sleep.call_count, 1)

    def test_multiple_clicks_tap_and_wait_each_time(self):
        """Each repeated click issues its own tap and delay."""
        with patch("wosutil.emulator.emulator_manager.execute_adb_command", return_value=_ok()) as execute, patch("wosutil.emulator.emulator_manager.time.sleep") as sleep:
            self.assertTrue(click_on_coordinates(10, 20, self.session, delay=0.1, clicks=3))

        self.assertEqual(execute.call_count, 3)
        self.assertEqual(sleep.call_count, 3)


if __name__ == "__main__":
    unittest.main()
