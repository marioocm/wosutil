"""Tests for the shared automation runtime and per-instance sessions."""

import time
import unittest
from unittest.mock import MagicMock

from wosutil.runtime import AutomationRuntime, InstanceSession
from wosutil.tool.utc_time import (
    get_cached_bear_hunt_times,
    get_cached_utc_time,
    set_cached_bear_hunt_times,
    set_cached_utc_time,
)


class TestRuntimeAndSessions(unittest.TestCase):
    """Behavior covered by the per-run runtime and per-instance session split."""

    def test_sessions_keep_clock_and_bear_hunt_state_independent(self):
        """Cached clock and schedule state belong to one session only."""
        runtime = AutomationRuntime(MagicMock())
        first = InstanceSession(0, runtime)
        second = InstanceSession(1, runtime)

        set_cached_utc_time(first, (8, 10, 11, 12, 26))
        set_cached_bear_hunt_times(first, [(2026, 8, 11, 19, 0)])

        self.assertEqual(get_cached_utc_time(first), (8, 10, 11, 12, 26))
        self.assertEqual(get_cached_bear_hunt_times(first), [(2026, 8, 11, 19, 0)])
        self.assertIsNone(get_cached_utc_time(second))
        self.assertEqual(get_cached_bear_hunt_times(second), [])

    def test_two_instances_do_not_share_backend_or_clock(self):
        """Sessions from different runtimes keep their own backend and clock."""
        backend_a = MagicMock()
        backend_b = MagicMock()
        session_a = InstanceSession(0, AutomationRuntime(backend_a))
        session_b = InstanceSession(1, AutomationRuntime(backend_b))

        set_cached_utc_time(session_a, (1, 2, 3, 4, 5))

        self.assertIs(session_a.backend, backend_a)
        self.assertIs(session_b.backend, backend_b)
        self.assertIsNot(session_a.runtime, session_b.runtime)
        self.assertEqual(get_cached_utc_time(session_a), (1, 2, 3, 4, 5))
        self.assertIsNone(get_cached_utc_time(session_b))

    def test_clear_cached_times_clears_only_its_session(self):
        """Backend switching clears one session's cache without touching another."""
        runtime = AutomationRuntime(MagicMock())
        first = InstanceSession(0, runtime)
        second = InstanceSession(1, runtime)
        set_cached_utc_time(first, (8, 10, 11, 12, 26))
        set_cached_bear_hunt_times(first, [(2026, 8, 11, 19, 0)])
        set_cached_utc_time(second, (8, 10, 12, 0, 0))

        first.clear_cached_times()

        self.assertIsNone(get_cached_utc_time(first))
        self.assertEqual(get_cached_bear_hunt_times(first), [])
        self.assertEqual(get_cached_utc_time(second), (8, 10, 12, 0, 0))

    def test_backend_switch_clears_runtime_adb_state(self):
        """Switching backend drops previous ADB verification and restart state."""
        runtime = AutomationRuntime(MagicMock())
        runtime.adb_verified_cache["127.0.0.1:16384"] = time.time()
        runtime.last_adb_restart_time = time.time()
        new_backend = MagicMock()

        runtime.set_backend(new_backend)

        self.assertIs(runtime.backend, new_backend)
        self.assertEqual(runtime.adb_verified_cache, {})
        self.assertEqual(runtime.last_adb_restart_time, 0.0)


if __name__ == "__main__":
    unittest.main()
