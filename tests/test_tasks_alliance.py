"""Unit tests for alliance task flows."""

import unittest
from unittest.mock import patch

from tests.helpers import make_session
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.alliance import turn_on_autojoin

SESSION = make_session(0)


class TestTurnOnAutojoin(unittest.TestCase):
    """Test the turn_on_autojoin flow through the rally tab."""

    def test_goes_through_rally_tab(self):
        """It reaches the rally tab via go_rally_tab before enabling auto-join."""
        with (
            patch("wosutil.tool.tasks.tasks.alliance.go_rally_tab", return_value=True) as go_rally,
            patch("wosutil.tool.tasks.tasks.alliance.click_on_coordinates") as click_coords,
            patch("wosutil.tool.tasks.tasks.alliance.press_android_back_button") as back_button,
        ):
            result = turn_on_autojoin(SESSION)

        self.assertEqual(result, TaskResult(True))
        go_rally.assert_called_once_with(SESSION)
        self.assertEqual(click_coords.call_count, 3)
        self.assertEqual(back_button.call_count, 3)

    def test_returns_false_when_rally_tab_unreachable(self):
        """When the rally tab cannot be reached it returns False without clicking."""
        with (
            patch("wosutil.tool.tasks.tasks.alliance.go_rally_tab", return_value=False),
            patch("wosutil.tool.tasks.tasks.alliance.click_on_coordinates") as click_coords,
            patch("wosutil.tool.tasks.tasks.alliance.press_android_back_button") as back_button,
        ):
            result = turn_on_autojoin(SESSION)

        self.assertEqual(result, TaskResult(False))
        click_coords.assert_not_called()
        back_button.assert_not_called()



if __name__ == "__main__":
    unittest.main()
