"""Unit tests for the island idle income task."""

import unittest
from unittest.mock import patch

from tests.helpers import make_session
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import claim_island_idle

ROI_SIDEMENU = (0, 173, 484, 759)
ROI_ESSENCE = (0, 63, 633, 1041)
SESSION = make_session(0)


class TestClaimIslandIdle(unittest.TestCase):
    """Test cases for claiming island idle income."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.daily.go_island"),
            patch("wosutil.tool.tasks.tasks.daily.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.daily.get_template_path"),
            patch("wosutil.tool.tasks.tasks.daily.get_roi"),
            patch("wosutil.tool.tasks.tasks.daily.take_screenshot"),
            patch("wosutil.tool.tasks.tasks.daily.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.daily.find_multiple_templates"),
            patch("wosutil.tool.tasks.tasks.daily.go_cityworld"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.go_island,
            self.click_coords,
            self.get_template_path,
            self.get_roi,
            self.take_screenshot,
            self.delete_temp_screenshot,
            self.find_templates,
            self.go_cityworld,
        ) = self.mocks
        self.go_island.return_value = True
        self.get_template_path.return_value = "/tmp/life_essence.png"
        self.get_roi.side_effect = lambda name: ROI_SIDEMENU if name == "sidemenu" else ROI_ESSENCE
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_navigates_to_island(self):
        """The island navigation helper is used to reach the island."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.find_templates.return_value = []
        claim_island_idle(SESSION)
        self.go_island.assert_called_once_with(SESSION)

    def test_success_clicks_life_essence(self):
        """Found life essences are clicked and the task ends on the world map."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.find_templates.return_value = [(100, 200, 30, 20)]
        self.assertEqual(claim_island_idle(SESSION), TaskResult(True))
        self.click_coords.assert_any_call(100 + 15, 200 + 10, SESSION, delay=1.0)
        self.go_cityworld.assert_called_once_with(SESSION)

    def test_returns_false_when_island_not_reached(self):
        """The task fails when the island cannot be reached."""
        self.go_island.return_value = False
        self.assertEqual(claim_island_idle(SESSION), TaskResult(False))
        self.take_screenshot.assert_not_called()

    def test_returns_false_when_no_essence(self):
        """The task fails and returns to the world map when no life essence is found."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.find_templates.return_value = []
        self.assertEqual(claim_island_idle(SESSION), TaskResult(False))
        self.go_cityworld.assert_called_once_with(SESSION)


if __name__ == "__main__":
    unittest.main()
