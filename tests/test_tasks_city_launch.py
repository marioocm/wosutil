"""Unit tests for reaching and relaunching the city screen."""

import unittest
from unittest.mock import patch

from tests.helpers import make_session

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
            from wosutil.tool.tasks.navigation import ensure_city_screen

            result = ensure_city_screen(SESSION)

        self.assertFalse(result)
        mock_launch.assert_not_called()
        SESSION.backend.stop_instance.assert_not_called()
        SESSION.backend.start_instance.assert_not_called()


class TestLaunchAndReachCityScreen(unittest.TestCase):
    """The game launch unifies process checks and city-screen navigation."""

    def setUp(self):
        """Patch the launch flow so no real ADB or sleeps are used."""
        self.patches = [
            patch("wosutil.tool.tasks.navigation.force_stop_game"),
            patch("wosutil.tool.tasks.navigation.launch_game_activity"),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_wos_running", return_value=True),
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.go_cityworld"),
            patch("wosutil.tool.tasks.navigation.press_android_back_button"),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for p in self.patches:
            p.stop()

    def test_reaches_city_screen_and_stops_early(self):
        """The launch ends on the first check the city screen appears."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, launch_and_reach_city_screen, press_android_back_button

        is_game_on_city_screen.side_effect = [False, True]
        result = launch_and_reach_city_screen(SESSION)

        self.assertTrue(result)
        self.assertEqual(is_game_on_city_screen.call_count, 2)
        press_android_back_button.assert_called_once_with(SESSION)

    def test_aborts_when_process_disappears(self):
        """A missing game process fails the launch immediately."""
        from wosutil.tool.tasks.navigation import is_wos_running, launch_and_reach_city_screen

        is_wos_running.return_value = False
        self.assertFalse(launch_and_reach_city_screen(SESSION))

    def test_aborts_during_wait_when_stop_is_requested(self):
        """A long wait checks the runtime's shared stop signal."""
        from wosutil.stop import StopSignal, ToolStopped
        from wosutil.tool.tasks.navigation import launch_and_reach_city_screen

        stop = StopSignal()
        stop.set()
        session = make_session(0, stop_signal=stop)
        with self.assertRaises(ToolStopped):
            launch_and_reach_city_screen(session)

    def test_switches_from_world_screen(self):
        """A world screen is switched back to the city instead of pressing back."""
        from wosutil.tool.tasks.navigation import go_cityworld, is_game_on_world_screen, launch_and_reach_city_screen, press_android_back_button

        is_game_on_world_screen.side_effect = [True] + [False] * 9
        self.assertFalse(launch_and_reach_city_screen(SESSION))
        go_cityworld.assert_called_once_with(SESSION)
        self.assertEqual(press_android_back_button.call_count, 9)

    def test_gives_up_after_ten_checks(self):
        """Without a city screen the launch fails after 10 navigations."""
        from wosutil.tool.tasks.navigation import launch_and_reach_city_screen, press_android_back_button

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.assertEqual(press_android_back_button.call_count, 10)

    def test_waits_for_boot_before_navigating(self):
        """No screenshot or back happens until the game process appears."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen, press_android_back_button

        is_wos_running.side_effect = [False, False, True, True]
        is_game_on_city_screen.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))
        self.assertGreaterEqual(is_wos_running.call_count, 3)
        press_android_back_button.assert_not_called()

    def test_aborts_without_navigating_when_process_never_boots(self):
        """A game that never spawns fails before any navigation."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen, press_android_back_button

        is_wos_running.return_value = False

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        is_game_on_city_screen.assert_not_called()
        press_android_back_button.assert_not_called()

    def test_survives_transient_missing_process(self):
        """A single empty pidof is re-checked instead of failing the launch."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen

        is_wos_running.side_effect = [True, False, True, True]
        is_game_on_city_screen.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))

    def test_aborts_when_process_still_missing_after_recheck(self):
        """Two consecutive empty pidofs still fail the launch."""
        from wosutil.tool.tasks.navigation import is_wos_running, launch_and_reach_city_screen

        is_wos_running.side_effect = [True, False, False]

        self.assertFalse(launch_and_reach_city_screen(SESSION))



if __name__ == "__main__":
    unittest.main()
