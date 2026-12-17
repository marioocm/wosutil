"""Unit tests for daily task flows."""

import unittest

from tests.helpers import make_session, start_patches
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import claim_storehouse_stamina

SESSION = make_session(0)


class TestClaimStorehouseStamina(unittest.TestCase):
    """Test the storehouse stamina flow through the city shortcut."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.ensure_city,
            self.click_on,
            self.click_on_template,
            self.get_roi,
            self.read_screen_time,
            self.back_button,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.daily.ensure_city_screen",
            "wosutil.tool.tasks.tasks.daily.click_on",
            "wosutil.tool.tasks.tasks.daily.click_on_template",
            "wosutil.tool.tasks.tasks.daily.get_roi",
            "wosutil.tool.tasks.tasks.daily.read_screen_time",
            "wosutil.tool.tasks.tasks.daily.press_android_back_button",
        )
        self.ensure_city.return_value = True
        self.click_on_template.return_value = False
        self.get_roi.return_value = (0, 0, 1, 1)
        self.read_screen_time.return_value = 500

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

    def test_missing_timer_reschedules_with_the_documented_default(self):
        """When the timer cannot be read, the task falls back to 4 hours."""
        self.read_screen_time.return_value = None

        self.assertEqual(claim_storehouse_stamina(SESSION), TaskResult(False, 4 * 60 * 60))
        self.back_button.assert_not_called()


if __name__ == "__main__":
    unittest.main()
