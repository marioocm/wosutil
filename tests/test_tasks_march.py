"""Unit tests for march deployment and world-map gathering helpers."""

import os
import unittest
from unittest.mock import patch

from tests.helpers import make_session, start_patches
from wosutil.config import (
    INTEL_BEAST_MARCH_SENT_WAIT_SECONDS,
    INTEL_BEAST_MAX_WAIT_SECONDS,
    TEMPLATE_PATHS,
)
from wosutil.tool.tasks.tasks.march import (
    KILL_BEAST_MARCH_POSITIONS,
    KILL_BEAST_MARCH_SCROLL_END,
    KILL_BEAST_MARCH_SCROLL_START,
    gather_tile,
    kill_beast,
    send_march,
)

SESSION = make_session(0)


class TestKillBeast(unittest.TestCase):
    """Test cases for the kill_beast function."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.click_on_coordinates,
            self.scroll_screen,
            self.read_screen_time,
            self.no_troops_left,
            self.take_screenshot,
            self.find_text_center,
            self.delete_screenshot,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.march.click_on_coordinates",
            "wosutil.tool.tasks.tasks.march.scroll_screen",
            "wosutil.tool.tasks.tasks.march.read_screen_time",
            "wosutil.tool.tasks.tasks.march.is_game_on_screen",
            "wosutil.tool.tasks.tasks.march.take_screenshot",
            "wosutil.tool.tasks.tasks.march.find_text_center_on_screen",
            "wosutil.tool.tasks.tasks.march.delete_temp_screenshot",
        )
        self.no_troops_left.return_value = False
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.find_text_center.return_value = (True, (552, 1216))

    def _run_kill_beast(self, march=8, timer=100):
        with patch("wosutil.tool.tasks.tasks.march.get_kill_beast_march", return_value=march):
            self.read_screen_time.return_value = timer
            return kill_beast(SESSION)

    def test_no_timer_returns_none(self):
        """Test that without a timer and without the Deploy button None is returned."""
        self.find_text_center.return_value = (False, None)
        result = self._run_kill_beast(timer=None)

        self.assertIsNone(result)

    def test_no_timer_with_no_troops_returns_false(self):
        """Test that when no timer is read and no troops remain the kill is skipped."""
        self.no_troops_left.return_value = True
        result = self._run_kill_beast(timer=None)

        self.assertFalse(result)
        self.no_troops_left.assert_called_once_with(SESSION, "no_troops_left", screenshot_path="/tmp/shot.png")

    def test_no_timer_with_deploy_returns_short_wait(self):
        """Test that with no timer but the Deploy button on screen the march is sent."""
        result = self._run_kill_beast(timer=None)

        self.assertEqual(result, INTEL_BEAST_MARCH_SENT_WAIT_SECONDS)
        self.click_on_coordinates.assert_any_call(552, 1216, SESSION)
        self.no_troops_left.assert_called_once_with(SESSION, "no_troops_left", screenshot_path="/tmp/shot.png")

    def test_no_timer_without_deploy_does_not_send(self):
        """Test that without timer and without the Deploy button the march is not sent."""
        self.find_text_center.return_value = (False, None)
        result = self._run_kill_beast(timer=None)

        self.assertIsNone(result)
        calls = [c.args[:2] for c in self.click_on_coordinates.call_args_list]
        self.assertNotIn((552, 1216), calls)

    def test_timer_success_ignores_no_troops_check(self):
        """Test that a successful timer read never checks the no-troops template."""
        result = self._run_kill_beast(timer=100)

        self.assertEqual(result, min(100 * 2, INTEL_BEAST_MAX_WAIT_SECONDS))
        self.no_troops_left.assert_not_called()
        self.click_on_coordinates.assert_any_call(552, 1216, SESSION)

    def test_selects_every_march_and_scrolls_only_above_8(self):
        """Every configured march is clicked; marches 9-12 scroll the row first."""
        for march in range(1, 13):
            with self.subTest(march=march):
                self.click_on_coordinates.reset_mock()
                self.scroll_screen.reset_mock()
                result = self._run_kill_beast(march, timer=100)
                self.assertEqual(result, min(100 * 2, INTEL_BEAST_MAX_WAIT_SECONDS))
                calls = [c.args[:2] for c in self.click_on_coordinates.call_args_list]
                self.assertIn(KILL_BEAST_MARCH_POSITIONS[march], calls)
                self.assertEqual(self.click_on_coordinates.call_count, 3)
                if march > 8:
                    self.scroll_screen.assert_called_once_with(
                        KILL_BEAST_MARCH_SCROLL_START[0],
                        KILL_BEAST_MARCH_SCROLL_START[1],
                        KILL_BEAST_MARCH_SCROLL_END[0],
                        KILL_BEAST_MARCH_SCROLL_END[1],
                        200,
                        SESSION,
                        delay=0.5,
                    )
                else:
                    self.scroll_screen.assert_not_called()


class TestSendMarch(unittest.TestCase):
    """Test the shared march deployment helper."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.take_screenshot,
            self.read_screen_time,
            self.is_game_on_screen,
            self.find_text_center,
            self.click_coords,
            self.delete_screenshot,
            self.get_roi,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.march.take_screenshot",
            "wosutil.tool.tasks.tasks.march.read_screen_time",
            "wosutil.tool.tasks.tasks.march.is_game_on_screen",
            "wosutil.tool.tasks.tasks.march.find_text_center_on_screen",
            "wosutil.tool.tasks.tasks.march.click_on_coordinates",
            "wosutil.tool.tasks.tasks.march.delete_temp_screenshot",
            "wosutil.tool.tasks.tasks.march.get_roi",
        )
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.read_screen_time.return_value = 100
        self.is_game_on_screen.return_value = False
        self.find_text_center.return_value = (True, (552, 1216))
        self.get_roi.return_value = (501, 1138, 118, 29)

    def test_reuses_one_screenshot_and_returns_double_timer(self):
        """The timer, troops check and Deploy search share a single capture."""
        result = send_march(SESSION)

        self.assertEqual(result, min(100 * 2, INTEL_BEAST_MAX_WAIT_SECONDS))
        self.take_screenshot.assert_called_once_with(SESSION)
        self.read_screen_time.assert_called_once()
        self.assertEqual(self.read_screen_time.call_args.kwargs["roi"], (501, 1138, 118, 29))
        self.assertEqual(self.read_screen_time.call_args.kwargs["screenshot_path"], "/tmp/shot.png")
        self.is_game_on_screen.assert_not_called()
        self.find_text_center.assert_called_once_with(
            "/tmp/shot.png",
            "Deploy",
            session=SESSION,
            debug_label="click_text_Deploy",
            last=True,
        )
        self.click_coords.assert_any_call(552, 1216, SESSION)
        self.delete_screenshot.assert_called_once_with("/tmp/shot.png")


class TestGatherTile(unittest.TestCase):
    """Test cases for the world-map gathering helper."""

    def setUp(self):
        """Set up shared mocks."""
        (
            self.go_search,
            self.get_roi,
            self.click_text,
            self.click_template,
            self.take_screenshot,
            self.find_text,
            self.read_time,
            self.send_march,
            self.click_leftmost,
            self.delete_screenshot,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.march.go_worldmap_search",
            "wosutil.tool.tasks.tasks.march.get_roi",
            "wosutil.tool.tasks.tasks.march.click_on_text",
            "wosutil.tool.tasks.tasks.march.click_on_template",
            "wosutil.tool.tasks.tasks.march.take_screenshot",
            "wosutil.tool.tasks.tasks.march.find_text_on_screen",
            "wosutil.tool.tasks.tasks.march.read_screen_time",
            "wosutil.tool.tasks.tasks.march.send_march",
            "wosutil.tool.tasks.tasks.march.click_leftmost_template",
            "wosutil.tool.tasks.tasks.march.delete_temp_screenshot",
        )
        self.go_search.return_value = True
        roi_by_name = {
            "worldmap_search": (0, 843, 718, 435),
            "gathering_tile_info": (117, 200, 488, 563),
            "worldmap": (0, 95, 718, 1008),
        }
        self.get_roi.side_effect = lambda name: roi_by_name.get(name, (501, 1138, 118, 29))
        self.click_text.return_value = True
        self.click_template.return_value = True
        self.take_screenshot.return_value = "/tmp/march.png"
        self.find_text.return_value = (True, (190, 514, 150, 24))
        self.read_time.return_value = 120
        self.send_march.return_value = 60
        self.click_leftmost.return_value = True

    def test_gathers_selected_resource_and_returns_round_trip_time(self):
        """The helper searches, deploys the march, and returns the round trip."""
        result = gather_tile(SESSION, "wood")

        self.assertEqual(result, 60)
        self.go_search.assert_called_once_with(SESSION)
        self.click_template.assert_any_call("worldmap_search_wood", SESSION, roi="worldmap_search")
        self.click_text.assert_any_call("Search", SESSION, roi="worldmap_search", delay=3.0, last=True)
        self.click_text.assert_any_call("Gather", SESSION, roi="gathering_tile_info", last=True)
        self.click_leftmost.assert_called_once_with(SESSION, "remove_hero", delay=1.0)
        self.send_march.assert_called_once_with(SESSION)
        self.click_template.assert_any_call(
            "gather_tile_increase_level",
            SESSION,
            roi="worldmap_search",
            gray=False,
            threshold=0.92,
            clicks=10,
        )
        self.find_text.assert_called_once_with(
            "/tmp/march.png",
            "Gathering Time",
            session=SESSION,
            debug_label="gathering_tile_time",
        )

    def test_each_resource_clicks_its_own_icon_template(self):
        """Every gather resource maps to its building icon template."""
        for resource in ("meat", "wood", "coal", "iron"):
            with self.subTest(resource=resource):
                self.click_template.reset_mock()
                self.assertEqual(gather_tile(SESSION, resource), 60)
                self.click_template.assert_any_call(f"worldmap_search_{resource}", SESSION, roi="worldmap_search")

    def test_worldmap_search_icon_templates_exist_on_disk(self):
        """The four building icon templates must exist in TEMPLATE_PATHS."""
        for resource in ("meat", "wood", "coal", "iron"):
            with self.subTest(resource=resource):
                path = TEMPLATE_PATHS.get(f"worldmap_search_{resource}")
                self.assertIsNotNone(path)
                assert path is not None
                self.assertTrue(os.path.exists(path), f"missing template file: {path}")

    def test_invalid_resource_is_rejected_before_navigation(self):
        """An unsupported resource does not interact with the emulator."""
        self.assertIsNone(gather_tile(SESSION, "gold"))
        self.go_search.assert_not_called()
        self.click_template.assert_not_called()


if __name__ == "__main__":
    unittest.main()
