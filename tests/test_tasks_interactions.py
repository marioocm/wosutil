"""Unit tests for generic template and text interaction helpers."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session, start_patches
from wosutil.config import (
    CLICK_DELAY,
    SCREEN_CHECK_THRESHOLD,
)
from wosutil.tool.tasks.interactions import click_first_found_template, click_leftmost_template, click_on_template, click_on_text

SESSION = make_session(0)


class TestClickOnTemplate(unittest.TestCase):
    """Test cases for the generic find and click template helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.take_screenshot, self.get_template_path, self.find_center, self.click_coords = start_patches(
            self,
            "wosutil.tool.tasks.interactions.take_screenshot",
            "wosutil.tool.tasks.interactions.get_template_path",
            "wosutil.tool.tasks.interactions.find_template_center_on_screen",
            "wosutil.tool.tasks.interactions.click_on_coordinates",
        )
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/template.png"

    def test_clicks_template_center(self):
        """The center of the found template is clicked."""
        self.find_center.return_value = (True, (50, 60))
        self.assertTrue(click_on_template("my_template", SESSION, delay=1.5))
        self.click_coords.assert_called_once_with(50, 60, SESSION, delay=1.5)

    def test_returns_false_when_not_found(self):
        """No click happens when the template is not found."""
        self.find_center.return_value = (False, None)
        self.assertFalse(click_on_template("my_template", SESSION))
        self.click_coords.assert_not_called()

    def test_returns_false_without_screenshot(self):
        """No click happens when a screenshot cannot be taken."""
        self.take_screenshot.return_value = None
        self.assertFalse(click_on_template("my_template", SESSION))
        self.find_center.assert_not_called()

    def test_reuses_provided_screenshot(self):
        """A provided screenshot is reused instead of capturing a new one."""
        self.find_center.return_value = (True, (50, 60))
        self.assertTrue(click_on_template("my_template", SESSION, screenshot_path="/tmp/existing.png"))
        self.take_screenshot.assert_not_called()
        self.find_center.assert_called_once()
        args, kwargs = self.find_center.call_args
        self.assertEqual(args[1], "/tmp/existing.png")
        self.click_coords.assert_called_once_with(50, 60, SESSION, delay=CLICK_DELAY)

    def test_gray_variant_uses_gray_matching(self):
        """The gray flag selects gray-scale matching on the unified finder."""
        self.find_center.return_value = (True, (10, 20))
        self.assertTrue(click_on_template("my_template", SESSION, gray=True, delay=0.5))
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=0.5)
        self.find_center.assert_called_once()
        _args, kwargs = self.find_center.call_args
        self.assertTrue(kwargs.get("grayscale"))

    def test_min_saturation_is_forwarded_to_the_finder(self):
        """The color guard is passed through to the template finder."""
        self.find_center.return_value = (True, (10, 20))
        self.assertTrue(click_on_template("my_template", SESSION, min_saturation=42))
        _args, kwargs = self.find_center.call_args
        self.assertEqual(kwargs.get("min_saturation"), 42)
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=CLICK_DELAY)

    def test_resolves_roi_name(self):
        """An ROI name is resolved via get_roi before searching."""
        self.find_center.return_value = (True, (10, 20))
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=(1, 2, 3, 4)) as get_roi:
            self.assertTrue(click_on_template("my_template", SESSION, roi="my_roi"))
        get_roi.assert_called_once_with("my_roi")
        self.find_center.assert_called_once()
        _args, kwargs = self.find_center.call_args
        self.assertEqual(kwargs.get("roi"), (1, 2, 3, 4))
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=CLICK_DELAY)

    def test_returns_false_when_roi_name_missing(self):
        """A missing ROI name fails without taking a screenshot."""
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=None):
            self.assertFalse(click_on_template("my_template", SESSION, roi="missing_roi"))
        self.take_screenshot.assert_not_called()
        self.find_center.assert_not_called()
        self.click_coords.assert_not_called()

    def test_clicks_multiple_times_with_single_search(self):
        """Multiple clicks reuse one template match and one screenshot."""
        self.find_center.return_value = (True, (50, 60))

        self.assertTrue(click_on_template("my_template", SESSION, roi=(1, 2, 3, 4), delay=0.1, clicks=10))

        self.take_screenshot.assert_called_once_with(SESSION)
        self.find_center.assert_called_once_with(
            "/tmp/template.png",
            "/tmp/shot.png",
            threshold=SCREEN_CHECK_THRESHOLD,
            roi=(1, 2, 3, 4),
            grayscale=False,
            min_saturation=None,
        )
        self.assertEqual(self.click_coords.call_count, 10)
        self.assertTrue(all(call_args == call(50, 60, SESSION, delay=0.1) for call_args in self.click_coords.call_args_list))


class TestClickLeftmostTemplate(unittest.TestCase):
    """Test cases for the left-most occurrence template helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.take_screenshot, self.get_template_path, self.find_multiple, self.click_coords, self.delete_screenshot = start_patches(
            self,
            "wosutil.tool.tasks.interactions.take_screenshot",
            "wosutil.tool.tasks.interactions.get_template_path",
            "wosutil.tool.tasks.interactions.find_multiple_templates",
            "wosutil.tool.tasks.interactions.click_on_coordinates",
            "wosutil.tool.tasks.interactions.delete_temp_screenshot",
        )
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/template.png"

    def test_clicks_leftmost_match_center(self):
        """The left-most match is clicked and the owned screenshot deleted."""
        self.find_multiple.return_value = [(400, 100, 30, 30), (200, 100, 30, 30)]

        self.assertTrue(click_leftmost_template(SESSION, "remove_hero", delay=1.0))

        self.click_coords.assert_called_once_with(215, 115, SESSION, delay=1.0)
        self.delete_screenshot.assert_called_once_with("/tmp/shot.png")

    def test_returns_false_when_no_match(self):
        """A screenshot without matches is cleaned up and reports failure."""
        self.find_multiple.return_value = []

        self.assertFalse(click_leftmost_template(SESSION, "remove_hero"))

        self.click_coords.assert_not_called()
        self.delete_screenshot.assert_called_once_with("/tmp/shot.png")


class TestClickFirstFoundTemplate(unittest.TestCase):
    """Test cases for the ordered template fallback helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.take_screenshot, self.click_template = start_patches(
            self,
            "wosutil.tool.tasks.interactions.take_screenshot",
            "wosutil.tool.tasks.interactions.click_on_template",
        )
        self.take_screenshot.return_value = "/tmp/shot.png"

    def test_returns_first_clicked_template(self):
        """The first matching template (with its gray flag) is clicked."""
        self.click_template.side_effect = [False, True]
        result = click_first_found_template(SESSION, [("first", True), "second"], roi=(1, 2, 3, 4), delay=2.0)
        self.assertEqual(result, "second")
        self.click_template.assert_has_calls(
            [
                call("first", SESSION, roi=(1, 2, 3, 4), delay=2.0, gray=True, screenshot_path="/tmp/shot.png"),
                call("second", SESSION, roi=(1, 2, 3, 4), delay=2.0, gray=False, screenshot_path="/tmp/shot.png"),
            ]
        )

    def test_takes_single_screenshot_for_all_templates(self):
        """Only one screenshot is captured for the whole template list."""
        self.click_template.side_effect = [False, False, True]
        click_first_found_template(SESSION, ["a", "b", "c"])
        self.take_screenshot.assert_called_once_with(SESSION)

    def test_returns_none_when_nothing_found(self):
        """None is returned when no template matches."""
        self.click_template.return_value = False
        self.assertIsNone(click_first_found_template(SESSION, ["a", "b"]))
        self.take_screenshot.assert_called_once_with(SESSION)

    def test_returns_none_when_screenshot_fails(self):
        """None is returned when the screenshot cannot be captured."""
        self.take_screenshot.return_value = None
        self.assertIsNone(click_first_found_template(SESSION, ["a", "b"]))
        self.click_template.assert_not_called()

    def test_resolves_roi_name(self):
        """An ROI name is resolved once and the tuple is forwarded."""
        self.click_template.side_effect = [True]
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=(1, 2, 3, 4)) as get_roi:
            result = click_first_found_template(SESSION, ["a"], roi="my_roi")
        self.assertEqual(result, "a")
        get_roi.assert_called_once_with("my_roi")
        self.click_template.assert_called_once_with("a", SESSION, roi=(1, 2, 3, 4), delay=CLICK_DELAY, gray=False, screenshot_path="/tmp/shot.png")

    def test_returns_none_when_roi_name_missing(self):
        """A missing ROI name fails without taking a screenshot."""
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=None):
            self.assertIsNone(click_first_found_template(SESSION, ["a"], roi="missing_roi"))
        self.take_screenshot.assert_not_called()
        self.click_template.assert_not_called()


class TestClickOnText(unittest.TestCase):
    """Test cases for the text-based find and click helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.take_screenshot, self.delete_temp_screenshot, self.find_center, self.click_coords = start_patches(
            self,
            "wosutil.tool.tasks.interactions.take_screenshot",
            "wosutil.tool.tasks.interactions.delete_temp_screenshot",
            "wosutil.tool.tasks.interactions.find_text_center_on_screen",
            "wosutil.tool.tasks.interactions.click_on_coordinates",
        )
        self.take_screenshot.return_value = "/tmp/shot.png"

    def test_clicks_text_center(self):
        """The found text center is clicked, choosing the lowest occurrence when requested."""
        cases = [
            ("Tundra Trek", False, 1.5, (50, 60)),
            ("Pet Adventure", True, CLICK_DELAY, (10, 20)),
        ]
        for text, last, delay, center in cases:
            with self.subTest(text=text, last=last):
                self.find_center.reset_mock()
                self.click_coords.reset_mock()
                self.find_center.return_value = (True, center)
                self.assertTrue(click_on_text(text, SESSION, delay=delay, last=last))
                self.find_center.assert_called_once_with("/tmp/shot.png", text, roi=None, session=SESSION, debug_label=f"click_text_{text}", last=last)
                self.click_coords.assert_called_once_with(center[0], center[1], SESSION, delay=delay)

    def test_returns_false_when_not_found(self):
        """No click happens when the text is not found."""
        self.find_center.return_value = (False, None)
        self.assertFalse(click_on_text("Missing", SESSION))
        self.click_coords.assert_not_called()

    def test_skips_debug_capture_when_disabled(self):
        """save_debug=False omits the debug label so intermediate retries do not save captures."""
        self.find_center.return_value = (False, None)
        self.assertFalse(click_on_text("Missing", SESSION, save_debug=False))
        self.find_center.assert_called_once_with("/tmp/shot.png", "Missing", roi=None, session=SESSION, debug_label=None, last=False)

    def test_returns_false_without_screenshot(self):
        """No click happens when a screenshot cannot be taken."""
        self.take_screenshot.return_value = None
        self.assertFalse(click_on_text("City", SESSION))
        self.find_center.assert_not_called()

    def test_reuses_provided_screenshot(self):
        """A provided screenshot is reused and not deleted."""
        self.find_center.return_value = (True, (10, 20))
        self.assertTrue(click_on_text("City", SESSION, screenshot_path="/tmp/existing.png"))
        self.take_screenshot.assert_not_called()
        self.delete_temp_screenshot.assert_not_called()
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=CLICK_DELAY)

    def test_deletes_owned_screenshot(self):
        """The screenshot captured by the helper is deleted afterwards."""
        self.find_center.return_value = (True, (10, 20))
        self.assertTrue(click_on_text("City", SESSION))
        self.delete_temp_screenshot.assert_called_once_with("/tmp/shot.png")

    def test_resolves_roi_name(self):
        """An ROI name is resolved via get_roi before searching."""
        self.find_center.return_value = (True, (10, 20))
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=(1, 2, 3, 4)) as get_roi:
            self.assertTrue(click_on_text("City", SESSION, roi="my_roi"))
        get_roi.assert_called_once_with("my_roi")
        self.find_center.assert_called_once_with("/tmp/shot.png", "City", roi=(1, 2, 3, 4), session=SESSION, debug_label="click_text_City", last=False)
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=CLICK_DELAY)

    def test_returns_false_when_roi_name_missing(self):
        """A missing ROI name fails without taking a screenshot."""
        with patch("wosutil.tool.tasks.interactions.get_roi", return_value=None):
            self.assertFalse(click_on_text("City", SESSION, roi="missing_roi"))
        self.take_screenshot.assert_not_called()
        self.find_center.assert_not_called()
        self.click_coords.assert_not_called()


if __name__ == "__main__":
    unittest.main()
