"""Unit tests for bear trap rally selection and joining."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session, start_patches
from wosutil.tool.tasks.tasks.bear_trap import (
    BEAR_RALLY_MARGIN_SECONDS,
    BEAR_RALLY_RETRY_SECONDS,
    BEAR_TRAP_OWN_RALLY_PREP_SECONDS,
    _pick_valid_rally,
    _read_join_rally_buttons,
    _read_rally_countdowns,
    call_bear_rally,
    join_bear_rally,
)

SESSION = make_session(0)


class TestPickValidRally(unittest.TestCase):
    """Test the rally selection logic."""

    def test_picks_join_button_below_countdown(self):
        """The join button immediately below a valid countdown is chosen."""
        countdowns = [(156, (479, 208, 203, 25)), (210, (479, 615, 203, 25))]
        buttons = [(642, 392), (642, 800)]
        seconds, button = _pick_valid_rally(countdowns, buttons)
        self.assertEqual(seconds, 156)
        self.assertEqual(button, (642, 392))

    def test_picks_highest_rally_when_both_valid(self):
        """When two rallies are valid the one higher on the screen wins.

        It wins even if its countdown is not the first in reading order.
        """
        countdowns = [(210, (479, 615, 203, 25)), (156, (479, 208, 203, 25))]
        buttons = [(642, 800), (642, 392)]
        seconds, button = _pick_valid_rally(countdowns, buttons)
        self.assertEqual(seconds, 156)
        self.assertEqual(button, (642, 392))

    def test_discards_rallies_starting_too_soon(self):
        """A countdown below the minimum is skipped for the next rally."""
        countdowns = [(10, (479, 208, 203, 25)), (210, (479, 615, 203, 25))]
        buttons = [(642, 392), (642, 800)]
        seconds, button = _pick_valid_rally(countdowns, buttons)
        self.assertEqual(seconds, 210)
        self.assertEqual(button, (642, 800))

    def test_never_clicks_button_above_countdown(self):
        """A join button above the countdown text is never chosen."""
        countdowns = [(156, (479, 615, 203, 25))]
        buttons = [(642, 392)]
        self.assertIsNone(_pick_valid_rally(countdowns, buttons))

    def test_returns_none_without_valid_rally(self):
        """No valid countdown with a button below yields None."""
        self.assertIsNone(_pick_valid_rally([], [(642, 392)]))
        self.assertIsNone(_pick_valid_rally([(10, (479, 208, 203, 25))], [(642, 800)]))


class TestReadRallyHelpers(unittest.TestCase):
    """Test reading countdowns and join buttons from a screenshot."""

    def test_parses_rallying_countdowns(self):
        """Only 'Rallying: HH:MM:SS' lines are returned, in full-screen coords."""
        roi = (393, 173, 323, 817)
        lines = [
            ("Rallying: 00:02:36", (479, 208, 203, 25)),
            ("ion Toby", (393, 267, 94, 25)),
            ("Rallying: 00:03:30", (479, 615, 203, 25)),
        ]
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_roi", return_value=roi), patch("wosutil.tool.tasks.tasks.bear_trap.read_text_lines_on_screen", return_value=lines) as mock_read:
            countdowns = _read_rally_countdowns("/tmp/shot.png")

        self.assertEqual(countdowns, [(156, (479, 208, 203, 25)), (210, (479, 615, 203, 25))])
        mock_read.assert_called_once_with("/tmp/shot.png", roi=roi)

    def test_join_buttons_centers_sorted(self):
        """Join button centers are returned top to bottom, matched in color at 0.96."""
        roi = (393, 173, 323, 817)
        boxes = [(617, 778, 48, 44), (617, 371, 48, 44)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.get_roi", return_value=roi),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_template_path", return_value="/tmp/join.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_multiple_templates", return_value=boxes) as mock_find,
        ):
            buttons = _read_join_rally_buttons("/tmp/shot.png")

        self.assertEqual(buttons, [(641, 393), (641, 800)])
        mock_find.assert_called_once_with("/tmp/join.png", "/tmp/shot.png", roi=roi, threshold=0.96)


class TestJoinBearRally(unittest.TestCase):
    """Test the join_bear_rally helper."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.go_rally_tab,
            self.take_screenshot,
            self.delete_screenshot,
            self.read_countdowns,
            self.read_buttons,
            self.click_coords,
            self.select_march,
            self.send_march,
            self.back_button,
            self.stop_wait,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.bear_trap.go_rally_tab",
            "wosutil.tool.tasks.tasks.bear_trap.take_screenshot",
            "wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.bear_trap._read_rally_countdowns",
            "wosutil.tool.tasks.tasks.bear_trap._read_join_rally_buttons",
            "wosutil.tool.tasks.tasks.bear_trap.click_on_coordinates",
            "wosutil.tool.tasks.tasks.bear_trap.select_march",
            "wosutil.tool.tasks.tasks.bear_trap.send_march",
            "wosutil.tool.tasks.tasks.bear_trap.press_android_back_button",
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
        )
        self.go_rally_tab.return_value = True
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.read_countdowns.return_value = [(156, (479, 208, 203, 25))]
        self.read_buttons.return_value = [(642, 392)]
        self.send_march.return_value = 60

    def test_joins_valid_rally_and_returns_timer_plus_margin(self):
        """A valid rally is joined with the given march and the cooldown is returned."""
        with patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=1000.0):
            result = join_bear_rally(SESSION, 5)

        self.assertEqual(result, 156 + BEAR_RALLY_MARGIN_SECONDS)
        self.go_rally_tab.assert_called_once_with(SESSION)
        self.click_coords.assert_any_call(642, 392, SESSION, delay=0.8)
        self.select_march.assert_called_once_with(SESSION, 5)
        self.send_march.assert_called_once_with(SESSION)
        self.assertEqual(self.back_button.call_count, 2)
        self.back_button.assert_called_with(SESSION)
        self.stop_wait.assert_not_called()

    def test_retries_when_no_valid_rally(self):
        """Without a valid rally the panel is closed and it retries after the wait."""
        self.read_countdowns.side_effect = [[], [(156, (479, 208, 203, 25))]]
        with patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=1000.0):
            result = join_bear_rally(SESSION, 3)

        self.assertEqual(result, 156 + BEAR_RALLY_MARGIN_SECONDS)
        self.stop_wait.assert_any_call(BEAR_RALLY_RETRY_SECONDS)
        self.assertEqual(self.go_rally_tab.call_count, 2)
        self.assertEqual(self.read_countdowns.call_count, 2)
        # Two backs to close the panel without rallies, two more after sending.
        self.assertEqual(self.back_button.call_count, 4)
        self.back_button.assert_called_with(SESSION)

    def test_returns_none_when_no_troops(self):
        """When send_march reports no troops the join is skipped."""
        self.send_march.return_value = False
        with patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=1000.0):
            result = join_bear_rally(SESSION, 3)

        self.assertIsNone(result)
        self.send_march.assert_called_once_with(SESSION)
        self.assertEqual(self.back_button.call_count, 3)

    def test_retries_when_send_march_screen_not_confirmed(self):
        """When the Deploy screen never opens the join is retried, not counted as sent."""
        self.send_march.side_effect = [None, 60]
        with patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=1000.0):
            result = join_bear_rally(SESSION, 3)

        self.assertEqual(result, 156 + BEAR_RALLY_MARGIN_SECONDS)
        self.send_march.assert_has_calls([call(SESSION), call(SESSION)])
        self.stop_wait.assert_any_call(BEAR_RALLY_RETRY_SECONDS)
        self.assertEqual(self.go_rally_tab.call_count, 2)
        self.assertEqual(self.click_coords.call_count, 2)
        # Two backs to close the panel after the stale join, two more after sending.
        self.assertEqual(self.back_button.call_count, 4)

    def test_stop_interrupts_the_retry_wait(self):
        """A stop request aborts the retry wait instead of sleeping through it."""
        from wosutil.stop import ToolStopped

        self.read_countdowns.return_value = []
        self.stop_wait.return_value = True
        with self.assertRaises(ToolStopped):
            join_bear_rally(SESSION, 3)


class TestCallBearRally(unittest.TestCase):
    """Test the call_bear_rally helper."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.ensure_world,
            self.click_template,
            self.click_coords,
            self.select_march,
            self.send_march,
            self.back_button,
            self.get_march,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen",
            "wosutil.tool.tasks.tasks.bear_trap.click_on_template",
            "wosutil.tool.tasks.tasks.bear_trap.click_on_coordinates",
            "wosutil.tool.tasks.tasks.bear_trap.select_march",
            "wosutil.tool.tasks.tasks.bear_trap.send_march",
            "wosutil.tool.tasks.tasks.bear_trap.press_android_back_button",
            "wosutil.tool.tasks.tasks.bear_trap.get_bear_rally_call_march",
        )
        self.ensure_world.return_value = True
        self.click_template.return_value = True
        self.send_march.return_value = 60
        self.get_march.return_value = 4

    def test_calls_rally_and_returns_double_march_time_plus_prep(self):
        """A successful rally returns march time x2 plus the preparation time."""
        result = call_bear_rally(SESSION)

        self.assertEqual(result, 60 * 2 + BEAR_TRAP_OWN_RALLY_PREP_SECONDS)
        self.ensure_world.assert_called_once_with(SESSION)
        self.click_template.assert_any_call("bear_trap_icon", SESSION, delay=2.0)
        self.click_template.assert_any_call("bear_trap_rally", SESSION, delay=0.8)
        self.click_coords.assert_called_once_with(360, 812, SESSION, delay=0.8)
        self.select_march.assert_called_once_with(SESSION, 4)
        self.send_march.assert_called_once_with(SESSION)
        self.back_button.assert_not_called()

    def test_returns_none_when_not_on_world_screen(self):
        """Without the world screen the rally is not attempted."""
        self.ensure_world.return_value = False
        result = call_bear_rally(SESSION)

        self.assertIsNone(result)
        self.ensure_world.assert_called_once_with(SESSION)
        self.click_template.assert_not_called()
        self.click_coords.assert_not_called()
        self.select_march.assert_not_called()
        self.back_button.assert_not_called()

    def test_returns_none_when_icon_not_found(self):
        """Without the bear trap icon the rally is not attempted."""
        self.click_template.side_effect = [False]
        result = call_bear_rally(SESSION)

        self.assertIsNone(result)
        self.click_coords.assert_not_called()
        self.select_march.assert_not_called()
        self.back_button.assert_not_called()

    def test_returns_none_when_rally_button_not_found(self):
        """Without the rally button the panel is closed and the call is skipped."""
        self.click_template.side_effect = [True, False]
        result = call_bear_rally(SESSION)

        self.assertIsNone(result)
        self.click_coords.assert_not_called()
        self.back_button.assert_called_once_with(SESSION)

    def test_returns_false_without_troops(self):
        """When send_march reports no troops the call is skipped."""
        self.send_march.return_value = False
        result = call_bear_rally(SESSION)

        self.assertFalse(result)
        self.back_button.assert_called_once_with(SESSION)

    def test_returns_none_when_send_march_screen_not_confirmed(self):
        """When the Deploy screen never opens the call is retried later."""
        self.send_march.return_value = None
        result = call_bear_rally(SESSION)

        self.assertIsNone(result)
        self.back_button.assert_called_once_with(SESSION)


if __name__ == "__main__":
    unittest.main()
