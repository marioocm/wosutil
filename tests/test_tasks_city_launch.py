"""Unit tests for reaching and relaunching the city screen."""

import unittest
from unittest.mock import MagicMock, patch

from tests.helpers import make_session, start_patches
from wosutil.stop import StopSignal, ToolStopped
from wosutil.tool.tasks.navigation import ensure_city_screen, launch_and_reach_city_screen

SESSION = make_session(0)


class TestEnsureCityScreenNotInstalled(unittest.TestCase):
    """The city-screen flow aborts early when the game is not installed."""

    def test_aborts_without_launching_when_game_missing(self):
        """Missing game: clear error and no launch/restart of the emulator."""
        with (
            patch("wosutil.tool.tasks.navigation.is_wos_running", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_wos_installed", return_value=False),
            patch("wosutil.tool.tasks.navigation.launch_and_reach_city_screen") as mock_launch,
        ):
            result = ensure_city_screen(SESSION)

        self.assertFalse(result)
        mock_launch.assert_not_called()
        SESSION.backend.stop_instance.assert_not_called()
        SESSION.backend.start_instance.assert_not_called()


class TestEnsureCityScreenRestart(unittest.TestCase):
    """The emulator restart fallback addresses the backend by instance index."""

    def test_restart_stops_and_starts_the_session_instance_index(self):
        """Session objects must never leak into the backend lifecycle calls."""
        backend = MagicMock()
        backend.start_instance.return_value = True
        session = make_session(3, backend=backend)
        with (
            patch("wosutil.tool.tasks.navigation.is_wos_running", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_wos_installed", return_value=True),
            patch("wosutil.tool.tasks.navigation.retry_operation", return_value=False),
            patch("wosutil.tool.tasks.navigation.launch_and_reach_city_screen", return_value=True) as mock_launch,
            patch.object(session.runtime.stop_signal, "wait", return_value=False),
        ):
            result = ensure_city_screen(session)

        self.assertTrue(result)
        backend.stop_instance.assert_called_once_with(3)
        backend.start_instance.assert_called_once_with(3)
        mock_launch.assert_called_once_with(session)


class TestLaunchAndReachCityScreen(unittest.TestCase):
    """The game launch unifies process checks and city-screen navigation."""

    def setUp(self):
        """Patch the launch flow so no real ADB or sleeps are used."""
        (
            self.force_stop,
            self.launch,
            self.stop_wait,
            self.is_running,
            self.on_city,
            self.on_world,
            self.go_cityworld,
            self.back,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.navigation.force_stop_game",
            "wosutil.tool.tasks.navigation.launch_game_activity",
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            "wosutil.tool.tasks.navigation.is_wos_running",
            "wosutil.tool.tasks.navigation.is_game_on_city_screen",
            "wosutil.tool.tasks.navigation.is_game_on_world_screen",
            "wosutil.tool.tasks.navigation.go_cityworld",
            "wosutil.tool.tasks.navigation.press_android_back_button",
        )
        self.is_running.return_value = True
        self.on_city.return_value = False
        self.on_world.return_value = False

    def test_reaches_city_screen_and_stops_early(self):
        """The launch ends on the first check the city screen appears."""
        self.on_city.side_effect = [False, True]

        result = launch_and_reach_city_screen(SESSION)

        self.assertTrue(result)
        self.assertEqual(self.on_city.call_count, 2)
        self.back.assert_called_once_with(SESSION)

    def test_aborts_during_wait_when_stop_is_requested(self):
        """A long wait checks the runtime's shared stop signal."""
        stop = StopSignal()
        stop.set()
        session = make_session(0, stop_signal=stop)
        with self.assertRaises(ToolStopped):
            launch_and_reach_city_screen(session)

    def test_switches_from_world_screen(self):
        """A world screen is switched back to the city instead of pressing back."""
        self.on_world.side_effect = [True] + [False] * 9

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.go_cityworld.assert_called_once_with(SESSION)
        self.assertEqual(self.back.call_count, 9)

    def test_gives_up_after_ten_checks(self):
        """Without a city screen the launch fails after 10 navigations."""
        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.assertEqual(self.back.call_count, 10)

    def test_waits_for_boot_before_navigating(self):
        """No screenshot or back happens until the game process appears."""
        self.is_running.side_effect = [False, False, True, True]
        self.on_city.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))
        self.assertGreaterEqual(self.is_running.call_count, 3)
        self.back.assert_not_called()

    def test_aborts_without_navigating_when_process_never_boots(self):
        """A game that never spawns fails before any navigation."""
        self.is_running.return_value = False

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.on_city.assert_not_called()
        self.back.assert_not_called()

    def test_survives_transient_missing_process(self):
        """A single empty pidof is re-checked instead of failing the launch."""
        self.is_running.side_effect = [True, False, True, True]
        self.on_city.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))

    def test_aborts_when_process_still_missing_after_recheck(self):
        """Two consecutive empty pidofs still fail the launch."""
        self.is_running.side_effect = [True, False, False]

        self.assertFalse(launch_and_reach_city_screen(SESSION))

    def test_aborts_immediately_when_the_launch_command_fails(self):
        """A failed launch command skips boot polling and navigation entirely."""
        self.launch.return_value = False

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.is_running.assert_not_called()
        self.on_city.assert_not_called()
        self.back.assert_not_called()


if __name__ == "__main__":
    unittest.main()
