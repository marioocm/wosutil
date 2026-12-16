"""Unit tests for daily task flows."""

import unittest
from unittest.mock import patch

from tests.helpers import make_session
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import claim_storehouse_stamina

SESSION = make_session(0)


class TestClaimStorehouseStamina(unittest.TestCase):
    """Test the storehouse stamina flow through the city shortcut."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.daily.ensure_city_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.daily.click_on"),
            patch("wosutil.tool.tasks.tasks.daily.click_on_template", return_value=False),
            patch("wosutil.tool.tasks.tasks.daily.get_roi", return_value=(0, 0, 1, 1)),
            patch("wosutil.tool.tasks.tasks.daily.read_screen_time", return_value=500),
            patch("wosutil.tool.tasks.tasks.daily.press_android_back_button"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.ensure_city,
            self.click_on,
            self.click_on_template,
            self.get_roi,
            self.read_screen_time,
            self.back_button,
        ) = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_uses_city_stamina_shortcut(self):
        """The stamina shortcut is clicked directly and one back press returns to the city."""
        result = claim_storehouse_stamina(SESSION)

        self.assertEqual(result, TaskResult(True, 500))
        self.click_on.assert_called_once_with("stamina", SESSION, delay=0.7)
        self.click_on_template.assert_called_once_with("storehouse_claim_stamina", SESSION, roi="storehouse_claim_stamina", delay=0.7)
        self.back_button.assert_called_once_with(SESSION)

    def test_aborts_when_city_screen_is_not_reached(self):
        """No clicks happen when the city screen cannot be reached."""
        self.ensure_city.return_value = False

        self.assertEqual(claim_storehouse_stamina(SESSION), TaskResult(False))
        self.click_on.assert_not_called()
        self.click_on_template.assert_not_called()
        self.back_button.assert_not_called()



if __name__ == "__main__":
    unittest.main()
