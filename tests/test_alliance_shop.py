"""Unit tests for the Alliance Shop automation task."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np

from tests.helpers import make_session, start_patches
from wosutil.preferences import (
    ALLIANCE_SHOP_DISCOUNT_ALL,
    ALLIANCE_SHOP_DISCOUNT_GT40,
    ALLIANCE_SHOP_DISCOUNT_GT70,
    ALLIANCE_SHOP_DISCOUNT_NONE,
)
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.alliance_shop import (
    ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS,
    ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET,
    ALLIANCE_SHOP_ITEM_COLUMNS,
    ALLIANCE_SHOP_ITEM_CROP_SIZE,
    ALLIANCE_SHOP_ITEM_CROP_TOP_OFFSET,
    ALLIANCE_SHOP_PURCHASE_CONFIRM_COORDINATES,
    ALLIANCE_SHOP_PURCHASE_DELAY,
    ALLIANCE_SHOP_PURCHASE_SELECT_COORDINATES,
    ALLIANCE_SHOP_SCROLL_END,
    ALLIANCE_SHOP_SCROLL_START,
    _discount_for_cell,
    _ensure_alliance_shop_screen,
    _has_alliance_shop_tabs,
    _process_alliance_shop_tab,
    _should_buy_alliance_shop_item,
    buy_alliance_shop_items,
    crop_alliance_shop_item,
    detect_alliance_shop_item_rows,
    load_alliance_shop_item_templates,
    match_alliance_shop_template,
    parse_alliance_shop_discounts,
    save_alliance_shop_debug_template,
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
    written = cv2.imwrite(path, image)
    assert written
    return image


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

    def test_crop_is_centered_square_without_border_or_badge(self):
        """The crop is an 88x88 square centered inside the icon box, excluding badge and frame."""
        image = np.full((1280, 720, 3), CARD_BACKGROUND_BGR, dtype=np.uint8)
        icon = _item_icon(1)
        center_x = ALLIANCE_SHOP_ITEM_COLUMNS[0]
        left = center_x - ICON_LEFT_MARGIN
        image[366 : 366 + ICON_HEIGHT, left : left + ICON_WIDTH] = icon

        crop = crop_alliance_shop_item(image, 366, center_x)

        size = ALLIANCE_SHOP_ITEM_CROP_SIZE
        self.assertEqual(crop.shape, (size, size, 3))
        # Crop starts 8 px inside the synthetic icon box (center - 44 vs center - 52)
        # and 9 px below the detected row top.
        np.testing.assert_array_equal(crop, icon[ALLIANCE_SHOP_ITEM_CROP_TOP_OFFSET : ALLIANCE_SHOP_ITEM_CROP_TOP_OFFSET + size, 8 : 8 + size])

    def test_loads_renamed_templates_and_numbers_debug_files_without_overwriting(self):
        """Renamed PNGs are loaded and kept, and debug captures continue the numeric sequence."""
        directory = os.path.join(self.temp_dir, "alliance_shop")
        os.makedirs(directory)
        item_a = _item_icon(10)
        item_b = _item_icon(11)
        item_c = _item_icon(12)
        renamed_path = os.path.join(directory, "speedup_training_1h.png")
        cv2.imwrite(renamed_path, item_a)
        existing_numeric = os.path.join(directory, "alliance_shop_item_001.png")
        cv2.imwrite(existing_numeric, item_b)

        saved = save_alliance_shop_debug_template(item_c, directory)

        self.assertTrue(saved.endswith("alliance_shop_item_002.png"))
        self.assertEqual(sorted(os.listdir(directory)), ["alliance_shop_item_001.png", "alliance_shop_item_002.png", "speedup_training_1h.png"])
        templates = load_alliance_shop_item_templates(directory)
        self.assertEqual([os.path.basename(path) for path, _ in templates], ["alliance_shop_item_001.png", "alliance_shop_item_002.png", "speedup_training_1h.png"])
        self.assertEqual(match_alliance_shop_template(item_a, templates), renamed_path)
        self.assertIsNotNone(match_alliance_shop_template(item_b, templates))
        self.assertIsNotNone(match_alliance_shop_template(item_c, templates))
        self.assertIsNotNone(match_alliance_shop_template(np.roll(item_c, 1, axis=0), templates))
        self.assertIsNotNone(match_alliance_shop_template(np.clip(item_c.astype(np.int16) + 8, 0, 255).astype(np.uint8), templates))
        self.assertIsNone(match_alliance_shop_template(_item_icon(13), templates))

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
        self.assertEqual(_discount_for_cell(discounts, 366, 139), 50)
        self.assertIsNone(_discount_for_cell(discounts, 366, 360))
        self.assertEqual(_discount_for_cell(discounts, 366, 580), 10)

    def test_purchase_eligibility_by_choice_and_discount(self):
        """All buys everything, > choices require strictly more discount, None skips."""
        cases = [
            (ALLIANCE_SHOP_DISCOUNT_ALL, 10, True),
            (ALLIANCE_SHOP_DISCOUNT_ALL, None, True),
            (ALLIANCE_SHOP_DISCOUNT_GT40, 50, True),
            (ALLIANCE_SHOP_DISCOUNT_GT40, 40, False),
            (ALLIANCE_SHOP_DISCOUNT_GT40, 39, False),
            (ALLIANCE_SHOP_DISCOUNT_GT70, 80, True),
            (ALLIANCE_SHOP_DISCOUNT_GT70, 70, False),
            (ALLIANCE_SHOP_DISCOUNT_GT70, None, False),
            (ALLIANCE_SHOP_DISCOUNT_NONE, 90, False),
        ]
        for choice, discount, expected in cases:
            with self.subTest(choice=choice, discount=discount):
                self.assertIs(_should_buy_alliance_shop_item(choice, discount), expected)

    def test_alliance_shop_screen_requires_both_tab_labels(self):
        """The shop screen is only confirmed when OCR finds Today and Week."""
        session = make_session(0)
        take_screenshot, delete_screenshot = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
        )
        take_screenshot.return_value = "/tmp/shot.png"
        with patch("wosutil.tool.tasks.tasks.alliance_shop.find_all_text_on_screen") as find_text:
            find_text.side_effect = [[(1, 2, 3, 4)], [(1, 2, 3, 4)]]
            self.assertTrue(_has_alliance_shop_tabs("/tmp/shot.png"))
            self.assertEqual(find_text.call_args_list[0].args[1], "Today")
            self.assertEqual(find_text.call_args_list[1].args[1], "Week")
            find_text.side_effect = [[], [(1, 2, 3, 4)]]
            self.assertFalse(_has_alliance_shop_tabs("/tmp/shot.png"))
        with patch("wosutil.tool.tasks.tasks.alliance_shop._has_alliance_shop_tabs", return_value=True):
            self.assertTrue(_ensure_alliance_shop_screen(session))
        delete_screenshot.assert_called_once_with("/tmp/shot.png")


class TestProcessAllianceShopTab(unittest.TestCase):
    """Screenshot loop, scrolling, purchases and debug-only template capture."""

    def setUp(self):
        """Create screenshots of a 3-row grid and its scrolled state."""
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, True)
        self.templates_dir = os.path.join(self.temp_dir, "alliance_shop")
        self.debug_dir = os.path.join(self.temp_dir, "alliance_shop_debug")
        os.makedirs(self.templates_dir)

        self.top_icons = {f"{row}{col}": _item_icon(100 + row * 3 + col) for row in range(3) for col in range(3)}
        new_icons = [_item_icon(200 + col) for col in range(3)]

        self.top_path = os.path.join(self.temp_dir, "top.png")
        self.scrolled_path = os.path.join(self.temp_dir, "scrolled.png")
        _write_shop_screenshot(
            self.top_path,
            [(row_y, col, self.top_icons[f"{row}{col}"]) for row, row_y in enumerate((366, 650, 933)) for col in range(3)],
        )
        _write_shop_screenshot(
            self.scrolled_path,
            [(401, col, self.top_icons[f"1{col}"]) for col in range(3)] + [(685, col, self.top_icons[f"2{col}"]) for col in range(3)] + [(968, col, new_icons[col]) for col in range(3)],
        )

    def _shop_patches(self, debug_mode):
        """Patch task boundaries and template folders for deterministic runs."""
        return (
            patch("wosutil.tool.tasks.tasks.alliance_shop.ALLIANCE_SHOP_TEMPLATES_DIR", self.templates_dir),
            patch("wosutil.tool.tasks.tasks.alliance_shop.ALLIANCE_SHOP_DEBUG_TEMPLATES_DIR", self.debug_dir),
            patch("wosutil.tool.tasks.tasks.alliance_shop._read_alliance_shop_lines", return_value=[]),
            patch("wosutil.tool.tasks.tasks.alliance_shop.load_preferences", return_value={}),
            patch("wosutil.tool.tasks.tasks.alliance_shop.get_debug_mode", return_value=debug_mode),
        )

    def test_today_does_one_long_scroll_and_skips_unknown_items_in_normal_mode(self):
        """Today scrolls once, never writes templates and skips unknown items without debug mode."""
        take_screenshot, delete_screenshot, scroll_screen, click_coords, *_ = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.scroll_screen",
            "wosutil.tool.tasks.tasks.alliance_shop.click_on_coordinates",
            *self._shop_patches(debug_mode=False),
        )
        take_screenshot.side_effect = [self.top_path, self.scrolled_path]

        self.assertEqual(_process_alliance_shop_tab(SESSION, "Today"), 0)

        self.assertEqual(os.listdir(self.templates_dir), [])
        self.assertFalse(os.path.exists(self.debug_dir))
        click_coords.assert_not_called()
        scroll_screen.assert_called_once_with(
            ALLIANCE_SHOP_SCROLL_START[0],
            ALLIANCE_SHOP_SCROLL_START[1],
            ALLIANCE_SHOP_SCROLL_END[0],
            ALLIANCE_SHOP_SCROLL_END[1],
            400,
            SESSION,
            hold_end_ms=400,
            delay=1.0,
        )
        self.assertEqual(delete_screenshot.call_count, 2)

        take_screenshot.side_effect = [self.top_path, self.scrolled_path]
        self.assertEqual(_process_alliance_shop_tab(SESSION, "Today"), 0)
        self.assertEqual(os.listdir(self.templates_dir), [])
        click_coords.assert_not_called()

    def test_debug_mode_saves_unknown_items_to_debug_folder_only(self):
        """Debug mode captures unique unknown icons into the debug folder and never buys them."""
        take_screenshot, delete_screenshot, scroll_screen, click_coords, *_ = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.scroll_screen",
            "wosutil.tool.tasks.tasks.alliance_shop.click_on_coordinates",
            *self._shop_patches(debug_mode=True),
        )
        take_screenshot.side_effect = [self.top_path, self.scrolled_path]

        self.assertEqual(_process_alliance_shop_tab(SESSION, "Today"), 0)

        self.assertEqual(os.listdir(self.templates_dir), [])
        files = sorted(os.listdir(self.debug_dir))
        self.assertEqual(len(files), 12)
        self.assertEqual(files[0], "alliance_shop_item_001.png")
        self.assertEqual(files[-1], "alliance_shop_item_012.png")
        self.assertEqual(delete_screenshot.call_count, 2)
        scroll_screen.assert_called_once()
        click_coords.assert_not_called()

        # A second run dedupes against the debug captures and writes nothing new.
        take_screenshot.side_effect = [self.top_path, self.scrolled_path]
        self.assertEqual(_process_alliance_shop_tab(SESSION, "Today"), 0)
        self.assertEqual(len(os.listdir(self.debug_dir)), 12)

    def test_week_does_not_scroll(self):
        """Week fits all 9 items on screen, so it takes one screenshot and never scrolls."""
        take_screenshot, delete_screenshot, scroll_screen, *_ = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.scroll_screen",
            *self._shop_patches(debug_mode=False),
        )
        take_screenshot.return_value = self.top_path

        self.assertEqual(_process_alliance_shop_tab(SESSION, "Week"), 0)
        take_screenshot.assert_called_once_with(SESSION)
        scroll_screen.assert_not_called()

    def test_buys_only_matching_discounts_and_clicks_below_icons(self):
        """Known templates follow their defaults and each purchase uses the three fixed clicks."""
        names = [
            ["speedup_training_1h.png", "shield_2h.png", "vip_10.png"],
            ["pet_food.png", "fragment_pack.png", "speedup_healing_1h.png"],
            ["tp_random.png", "tp_advanced.png", "pet_chest.png"],
        ]
        discounts_by_row = [[80, 90, 10], [90, 10, 80], [90, 80, 10]]
        lines = []
        expected_clicks = []
        for row, row_y in enumerate((366, 650, 933)):
            for col, center_x in enumerate(ALLIANCE_SHOP_ITEM_COLUMNS):
                icon = self.top_icons[f"{row}{col}"]
                cv2.imwrite(os.path.join(self.templates_dir, names[row][col]), icon[9:97, 8:96])
                lines.append((f"-{discounts_by_row[row][col]}%", (center_x - 73 - 38, row_y - 47, 76, 60)))
        # Row 3 column 3 is sold out: OCR still reports its discount badge, but it must not be bought.
        soldout_row_y = 933
        soldout_x = ALLIANCE_SHOP_ITEM_COLUMNS[2]
        lines.append(("Sold out", (soldout_x - 64, soldout_row_y + ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET - 18, 128, 36)))
        expected_buys = [(0, 0), (0, 2), (1, 1), (1, 2), (2, 1)]
        for row, col in expected_buys:
            row_y = (366, 650, 933)[row]
            center_x = ALLIANCE_SHOP_ITEM_COLUMNS[col]
            click_y = row_y + ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET
            expected_clicks.extend(
                [
                    (center_x, click_y, SESSION, {"delay": ALLIANCE_SHOP_PURCHASE_DELAY}),
                    (*ALLIANCE_SHOP_PURCHASE_SELECT_COORDINATES, SESSION, {"delay": ALLIANCE_SHOP_PURCHASE_DELAY}),
                    (*ALLIANCE_SHOP_PURCHASE_CONFIRM_COORDINATES, SESSION, {"delay": ALLIANCE_SHOP_PURCHASE_DELAY}),
                ]
            )
        take_screenshot, delete_screenshot, click_coords, *_ = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.take_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.alliance_shop.click_on_coordinates",
            patch("wosutil.tool.tasks.tasks.alliance_shop.ALLIANCE_SHOP_TEMPLATES_DIR", self.templates_dir),
            patch("wosutil.tool.tasks.tasks.alliance_shop.ALLIANCE_SHOP_DEBUG_TEMPLATES_DIR", self.debug_dir),
            patch("wosutil.tool.tasks.tasks.alliance_shop._read_alliance_shop_lines", return_value=lines),
            patch("wosutil.tool.tasks.tasks.alliance_shop.detect_alliance_shop_item_rows", return_value=[]),
            patch("wosutil.tool.tasks.tasks.alliance_shop.load_preferences", return_value={}),
            patch("wosutil.tool.tasks.tasks.alliance_shop.get_debug_mode", return_value=False),
        )
        take_screenshot.return_value = self.top_path

        self.assertEqual(_process_alliance_shop_tab(SESSION, "Week"), 5)

        actual = [call.args[:3] + (call.kwargs,) for call in click_coords.call_args_list]
        self.assertEqual(actual, expected_clicks)


class TestBuyAllianceShopTask(unittest.TestCase):
    """Task flow, tabs, failure handling and rescheduling."""

    def setUp(self):
        """Patch the task boundaries."""
        (
            self.go_shop,
            self.ensure_shop,
            self.click_text,
            self.process_tab,
            self.midnight,
            self.back,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.alliance_shop.go_alliance_shop",
            "wosutil.tool.tasks.tasks.alliance_shop._ensure_alliance_shop_screen",
            "wosutil.tool.tasks.tasks.alliance_shop.click_on_text",
            "wosutil.tool.tasks.tasks.alliance_shop._process_alliance_shop_tab",
            "wosutil.tool.tasks.tasks.alliance_shop.midnight_reschedule",
            "wosutil.tool.tasks.tasks.alliance_shop.press_android_back_button",
        )
        self.go_shop.return_value = True
        self.ensure_shop.return_value = True
        self.click_text.return_value = True
        self.process_tab.side_effect = [5, 2]
        self.midnight.return_value = 3600

    def test_buys_today_and_week_and_reschedules_to_midnight(self):
        """Both tabs are processed in order and the task reschedules to 00:00 UTC."""
        result = buy_alliance_shop_items(SESSION)

        self.assertEqual(result, TaskResult(True, 3600))
        self.go_shop.assert_called_once_with(SESSION)
        self.ensure_shop.assert_called_once_with(SESSION)
        self.assertEqual(
            self.click_text.call_args_list,
            [
                call("Today", SESSION, roi="alliance_shop_tabs", delay=1.0),
                call("Week", SESSION, roi="alliance_shop_tabs", delay=1.0),
            ],
        )
        self.assertEqual(self.process_tab.call_args_list, [call(SESSION, "Today"), call(SESSION, "Week")])
        self.midnight.assert_called_once_with(SESSION, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
        self.assertEqual(self.back.call_count, 2)

    def test_missing_tab_or_tab_failure_aborts(self):
        """A missing tab or failed tab processing returns failure with the fallback reschedule."""
        self.click_text.side_effect = [True, False]
        self.assertEqual(buy_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.assertEqual(self.process_tab.call_count, 1)
        self.assertEqual(self.back.call_count, 2)

        self.click_text.side_effect = None
        self.click_text.return_value = True
        self.process_tab.side_effect = [None]
        self.assertEqual(buy_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.assertEqual(self.back.call_count, 4)

    def test_navigation_failure_returns_without_clicking_tabs(self):
        """When the alliance shop cannot be opened no tab is clicked."""
        self.go_shop.return_value = False
        self.assertEqual(buy_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.ensure_shop.assert_not_called()
        self.click_text.assert_not_called()
        self.back.assert_not_called()

    def test_unconfirmed_shop_screen_aborts_before_tabs(self):
        """If Today/Week are not visible after navigating, the task aborts."""
        self.ensure_shop.return_value = False
        self.assertEqual(buy_alliance_shop_items(SESSION), TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS))
        self.click_text.assert_not_called()
        self.process_tab.assert_not_called()
        self.assertEqual(self.back.call_count, 2)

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
