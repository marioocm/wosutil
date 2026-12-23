"""Unit tests for the experimental Alliance Shop item capture task."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np

from tests.helpers import make_session, start_patches
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.alliance_shop import (
    ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS,
    ALLIANCE_SHOP_ITEM_COLUMNS,
    _capture_alliance_shop_tab,
    _discount_for_cell,
    capture_alliance_shop_items,
    crop_alliance_shop_item,
    detect_alliance_shop_item_rows,
    is_alliance_shop_item_duplicate,
    load_alliance_shop_item_templates,
    parse_alliance_shop_discounts,
    save_alliance_shop_item,
)

SESSION = make_session(0)
CARD_BACKGROUND_BGR = (230, 180, 5)  # cyan RGB (5, 180, 230)
ICON_LEFT_MARGIN = 52
ICON_WIDTH = 104
ICON_HEIGHT = 110


def _item_icon(seed):
    """Return a deterministic, visually unique synthetic icon box."""
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (ICON_HEIGHT, ICON_WIDTH, 3), dtype=np.uint8)


def _write_shop_screenshot(path, rows):
    """Write a 720x1280 shop screenshot with icons as (row_y, column_index, icon)."""
    image = np.full((1280, 720, 3), CARD_BACKGROUND_BGR, dtype=np.uint8)
    for row_y, column_index, icon in rows:
        left = ALLIANCE_SHOP_ITEM_COLUMNS[column_index] - ICON_LEFT_MARGIN
        image[row_y : row_y + ICON_HEIGHT, left : left + ICON_WIDTH] = icon
    self_ok = cv2.imwrite(path, image)
    assert self_ok


class TestAllianceShopImageHelpers(unittest.TestCase):
    """Detection, cropping, dedupe and persistence helpers."""

    def setUp(self):
        """Create a temporary workspace for images and templates."""
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, True)

    def test_detects_only_full_icon_rows(self):
        """Full 110 px icons in all three columns become rows; short bars and clipped icons do not."""
        image = np.full((1280, 720, 3), CARD_BACKGROUND_BGR, dtype=np.uint8)
        for row_y in (366, 650, 933):
            for column_index, center_x in enumerate(ALLIANCE_SHOP_ITEM_COLUMNS):
                left = center_x - ICON_LEFT_MARGIN
                image[row_y : row_y + ICON_HEIGHT, left : left + ICON_WIDTH] = _item_icon(row_y + column_index)
        # Price-bar-like run (90 px tall) and clipped runs at the viewport edges.
        for center_x in ALLIANCE_SHOP_ITEM_COLUMNS:
            left = center_x - ICON_LEFT_MARGIN
            image[1100:1190, left : left + ICON_WIDTH] = _item_icon(999)[:90]
            image[300:350, left : left + ICON_WIDTH] = _item_icon(1000)[:50]
            image[1150:1195, left : left + ICON_WIDTH] = _item_icon(1001)[:45]

        self.assertEqual(detect_alliance_shop_item_rows(image), [366, 650, 933])

    def test_crop_excludes_left_badge_strip(self):
        """The crop keeps the icon area to the right of the discount badge."""
        image = np.full((1280, 720, 3), CARD_BACKGROUND_BGR, dtype=np.uint8)
        icon = _item_icon(1)
        left = ALLIANCE_SHOP_ITEM_COLUMNS[0] - ICON_LEFT_MARGIN
        image[366 : 366 + ICON_HEIGHT, left : left + ICON_WIDTH] = icon

        crop = crop_alliance_shop_item(image, 366, ALLIANCE_SHOP_ITEM_COLUMNS[0])

        self.assertEqual(crop.shape, (ICON_HEIGHT, 88, 3))
        np.testing.assert_array_equal(crop, icon[:, 16:])

    def test_dedupe_matches_saved_and_slightly_shifted_items_only(self):
        """Saved crops match themselves and 1 px shifts while a new icon does not."""
        directory = os.path.join(self.temp_dir, "alliance_shop")
        item_a = _item_icon(10)
        item_b = _item_icon(11)
        item_c = _item_icon(12)

        saved_a = save_alliance_shop_item(item_a, directory)
        saved_b = save_alliance_shop_item(item_b, directory)

        self.assertTrue(saved_a.endswith("alliance_shop_item_001.png"))
        self.assertTrue(saved_b.endswith("alliance_shop_item_002.png"))
        templates = load_alliance_shop_item_templates(directory)
        self.assertEqual(len(templates), 2)
        self.assertTrue(is_alliance_shop_item_duplicate(item_a, templates))
        self.assertTrue(is_alliance_shop_item_duplicate(item_b, templates))
        self.assertTrue(is_alliance_shop_item_duplicate(np.roll(item_b, 1, axis=0), templates))
        self.assertFalse(is_alliance_shop_item_duplicate(item_c, templates))

    def test_parses_and_assigns_discounts_to_cells(self):
        """Discount OCR lines are parsed and mapped to the card under each badge."""
        lines = [
            ("-50%", (29, 319, 76, 61)),
            ("-10%", (468, 320, 77, 55)),
            ("Thanks to Baldur's help, you enjoy a 10%", (142, 212, 457, 35)),
            ("Limit: 5", (312, 483, 96, 30)),
        ]

        discounts = parse_alliance_shop_discounts(lines)

        self.assertEqual([percent for percent, _ in discounts], [50, 10])
        self.assertEqual(_discount_for_cell(discounts, 366, 140), 50)
        self.assertIsNone(_discount_for_cell(discounts, 366, 360))
        self.assertEqual(_discount_for_cell(discounts, 366, 580), 10)


class TestCaptureAllianceShopTab(unittest.TestCase):
    """Screenshot loop, scrolling and persistence across runs."""

    def setUp(self):
        """Create screenshots of a 3-row grid and its scrolled state."""
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, True)
        self.templates_dir = os.path.join(self.temp_dir, "alliance_shop")

        top_icons = {f"{row}{col}": _item_icon(100 + row * 3 + col) for row in range(3) for col in range(3)}
        new_icons = [_item_icon(200 + col) for col in range(3)]

        top_path = os.path.join(self.temp_dir, "top.png")
        scrolled_path = os.path.join(self.temp_dir, "scrolled.png")
        _write_shop_screenshot(
            top_path,
            [(row_y, col, top_icons[f"{row}{col}"]) for row, row_y in enumerate((366, 650, 933)) for col in range(3)],
        )
        _write_shop_screenshot(
            scrolled_path,
            [(401, col, top_icons[f"1{col}"]) for col in range(3)] + [(685, col, top_icons[f"2{col}"]) for col in range(3)] + [(968, col, new_icons[col]) for col in range(3)],
        )
        self.top_path = top_path
        self.scrolled_path = scrolled_path

    def test_scrolls_captures_new_items_and_skips_duplicates(self):
        """Takes top and scrolled shots, saves 12 unique icons and stops when rows repeat."""
        take_screenshot, delete_screenshot, scroll_screen, *_ = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.scroll_screen",
            patch("wosutil.tool.tasks.tasks.alliance_shop.ALLIANCE_SHOP_TEMPLATES_DIR", self.templates_dir),
            patch("wosutil.tool.tasks.tasks.alliance_shop._read_alliance_shop_discounts", return_value=[]),
        )
        take_screenshot.side_effect = [self.top_path, self.scrolled_path, self.scrolled_path]

        saved = _capture_alliance_shop_tab(SESSION, "Today")

        self.assertEqual(saved, 12)
        files = sorted(os.listdir(self.templates_dir))
        self.assertEqual(len(files), 12)
        self.assertEqual(files[0], "alliance_shop_item_001.png")
        self.assertEqual(files[-1], "alliance_shop_item_012.png")
        self.assertEqual(scroll_screen.call_count, 2)
        self.assertEqual(delete_screenshot.call_count, 3)

        # A second run against the same screenshots saves nothing new.
        take_screenshot.side_effect = [self.top_path, self.scrolled_path, self.scrolled_path]
        self.assertEqual(_capture_alliance_shop_tab(SESSION, "Today"), 0)
        self.assertEqual(len(os.listdir(self.templates_dir)), 12)


class TestCaptureAllianceShopTask(unittest.TestCase):
    """Task flow, tabs, failure handling and rescheduling."""

    def setUp(self):
        """Patch the task boundaries."""
        (
            self.go_shop,
            self.click_text,
            self.scroll_top,
            self.capture_tab,
            self.midnight,
            self.back,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.go_alliance_shop",
            "wosutil.tool.tasks.tasks.alliance_shop.click_on_text",
            "wosutil.tool.tasks.tasks.alliance_shop._scroll_alliance_shop_to_top",
            "wosutil.tool.tasks.tasks.alliance_shop._capture_alliance_shop_tab",
            "wosutil.tool.tasks.tasks.alliance_shop.midnight_reschedule",
            "wosutil.tool.tasks.tasks.alliance_shop.press_android_back_button",
        )
        self.go_shop.return_value = True
        self.click_text.return_value = True
        self.capture_tab.side_effect = [5, 2]
        self.midnight.return_value = 3600

    def test_captures_today_and_week_and_reschedules_to_midnight(self):
        """Both tabs are captured in order and the task reschedules to 00:00 UTC."""
        result = capture_alliance_shop_items(SESSION)

        self.assertEqual(result, TaskResult(True, 3600))
        self.go_shop.assert_called_once_with(SESSION)
        self.assertEqual(
            self.click_text.call_args_list,
            [
                call("Today", SESSION, roi="alliance_shop_tabs", delay=1.0),
                call("Week", SESSION, roi="alliance_shop_tabs", delay=1.0),
            ],
        )
        self.assertEqual(self.capture_tab.call_args_list, [call(SESSION, "Today"), call(SESSION, "Week")])
        self.assertEqual(self.scroll_top.call_count, 2)
        self.midnight.assert_called_once_with(SESSION, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
        self.assertEqual(self.back.call_count, 2)

    def test_missing_tab_or_capture_failure_aborts(self):
        """A missing tab or failed capture returns failure with the fallback reschedule."""
        self.click_text.side_effect = [True, False]
        self.assertEqual(capture_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.assertEqual(self.capture_tab.call_count, 1)
        self.assertEqual(self.back.call_count, 2)

        self.click_text.side_effect = None
        self.click_text.return_value = True
        self.capture_tab.side_effect = [None]
        self.assertEqual(capture_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.assertEqual(self.back.call_count, 4)

    def test_navigation_failure_returns_without_clicking_tabs(self):
        """When the alliance shop cannot be opened no tab is clicked."""
        self.go_shop.return_value = False
        self.assertEqual(capture_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.click_text.assert_not_called()
        self.back.assert_not_called()

    def test_go_alliance_shop_opens_alliance_tab_and_clicks_shop_entry(self):
        """Navigation goes through the alliance tab and clicks the shop entry coordinate."""
        from wosutil.tool.tasks.navigation import go_alliance_shop

        go_alliance_tab, click_coords = start_patches(
            self,
            "wosutil.tool.tasks.navigation.go_alliance_tab",
            "wosutil.tool.tasks.navigation.click_on_coordinates",
        )
        go_alliance_tab.return_value = True

        self.assertTrue(go_alliance_shop(SESSION))
        go_alliance_tab.assert_called_once_with(SESSION)
        click_coords.assert_called_once_with(196, 934, SESSION, delay=1.5)

        go_alliance_tab.return_value = False
        click_coords.reset_mock()
        self.assertFalse(go_alliance_shop(SESSION))
        click_coords.assert_not_called()


if __name__ == "__main__":
    unittest.main()
