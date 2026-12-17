"""Unit tests for the shop tasks."""

import unittest
from unittest.mock import patch

from tests.helpers import make_session, start_patches
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.shops import claim_mystery_shop, claim_nomadic_shop_rss_and_vip

DEFAULT = 10 * 60 * 60
SESSION = make_session(0)


class TestShopTasks(unittest.TestCase):
    """Shared behavior of the nomadic and mystery shop tasks."""

    def setUp(self):
        """Set up the shop navigation and search boundaries."""
        (
            self.go_shop,
            self.click_text,
            self.take_screenshot,
            self.delete_screenshot,
            self.get_template_path,
            self.find_center,
            self.click_template,
            self.click_coords,
            self.utc_midnight,
            self.back_press,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.shops.go_shop",
            "wosutil.tool.tasks.tasks.shops.click_on_text",
            "wosutil.tool.tasks.tasks.shops.take_screenshot",
            "wosutil.tool.tasks.tasks.shops.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.shops.get_template_path",
            "wosutil.tool.tasks.tasks.shops.find_template_center_on_screen",
            "wosutil.tool.tasks.tasks.shops.click_on_template",
            "wosutil.tool.tasks.tasks.shops.click_on_coordinates",
            "wosutil.tool.tasks.tasks.daily.get_seconds_until_utc_midnight",
            "wosutil.tool.tasks.tasks.shops.press_android_back_button",
        )
        self.go_shop.return_value = True
        self.click_text.return_value = True
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/template.png"
        self.find_center.return_value = (False, None)
        self.click_template.return_value = False
        self.utc_midnight.return_value = 3600

    def _tasks(self):
        """Return (label, task function, tab label) for both shop tasks."""
        return [("nomadic", claim_nomadic_shop_rss_and_vip, "Nomadic"), ("mystery", claim_mystery_shop, "Mystery")]

    def test_clicks_shop_tab_and_reschedules(self):
        """Each task opens the shop, clicks its tab and reschedules to midnight."""
        for label, task, tab in self._tasks():
            with self.subTest(task=label), patch("wosutil.tool.tasks.tasks.shops.get_mystery_shop_level", return_value="free"):
                self.go_shop.reset_mock()
                self.click_text.reset_mock()
                self.assertEqual(task(SESSION), TaskResult(True, 3600))
                self.go_shop.assert_called_once_with(SESSION)
                self.click_text.assert_called_once_with(tab, SESSION, roi="shop_tabs", delay=1.0)

    def test_fails_when_shop_tab_missing(self):
        """A missing shop tab aborts before taking any screenshot."""
        self.click_text.return_value = False
        for label, task, _tab in self._tasks():
            with self.subTest(task=label), patch("wosutil.tool.tasks.tasks.shops.get_mystery_shop_level", return_value="free"):
                self.take_screenshot.reset_mock()
                self.assertEqual(task(SESSION), TaskResult(False, DEFAULT))
                self.take_screenshot.assert_not_called()

    def test_clicks_found_items_and_reschedules(self):
        """A found item is clicked, then the search ends when no refresh remains."""
        for label, task, _tab in self._tasks():
            with self.subTest(task=label), patch("wosutil.tool.tasks.tasks.shops.get_mystery_shop_level", return_value="free"):
                calls = 0

                def find_once(*_args, **_kwargs):
                    nonlocal calls
                    calls += 1
                    return (True, (123, 456)) if calls == 1 else (False, None)

                self.find_center.reset_mock(side_effect=True)
                self.find_center.side_effect = find_once
                self.click_coords.reset_mock()

                self.assertEqual(task(SESSION), TaskResult(True, 3600))

                self.assertGreater(calls, 1)
                self.assertEqual(self.click_coords.call_args_list[0].args[:3], (123, 456, SESSION))


if __name__ == "__main__":
    unittest.main()
