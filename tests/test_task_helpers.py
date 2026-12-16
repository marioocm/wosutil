"""Unit tests for task helper functions."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session
from wosutil.config import (
    CLICK_DELAY,
    INTEL_BEAST_MARCH_SENT_WAIT_SECONDS,
    INTEL_BEAST_MAX_RETRIES,
    INTEL_BEAST_MAX_WAIT_SECONDS,
    INTEL_CLAIM_ALL_MIN_SATURATION,
    INTEL_EXECUTE_ALL_MAX_ROUNDS,
    INTEL_EXECUTE_ALL_WAIT_SECONDS,
    SCREEN_CHECK_THRESHOLD,
)
from wosutil.tool.tasks.interactions import click_first_found_template, click_on_template, click_on_text
from wosutil.tool.tasks.navigation import (
    SIDEMENU_SCROLL_DURATION_MS,
    SIDEMENU_SCROLL_END,
    SIDEMENU_SCROLL_HOLD_END_MS,
    SIDEMENU_SCROLL_START,
    WORLD_MAP_SEARCH_SCROLL_DURATION_MS,
    WORLD_MAP_SEARCH_SCROLL_END,
    WORLD_MAP_SEARCH_SCROLL_START,
    click_on_sidemenu_text,
    ensure_hero_recruit_screen,
    go_alliance_tab,
    go_hero_recruit_screen,
    go_island,
    go_pet_adventure,
    go_rally_tab,
    go_sidemenu_city,
    go_sidemenu_daily,
    go_tundra_trek,
    go_worldmap_search,
    is_game_on_hero_recruit_screen,
    is_game_on_screen,
)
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
from wosutil.tool.tasks.tasks.intel import (
    _click_intel_template,
    _read_execute_all_button,
    execute_all_intel_missions,
    kill_intel_beast,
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
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.march.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.march.scroll_screen"),
            patch("wosutil.tool.tasks.tasks.march.read_screen_time"),
            patch("wosutil.tool.tasks.tasks.march.is_game_on_screen"),
            patch("wosutil.tool.tasks.tasks.march.take_screenshot"),
            patch("wosutil.tool.tasks.tasks.march.find_text_center_on_screen"),
            patch("wosutil.tool.tasks.tasks.march.delete_temp_screenshot"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.click_on_coordinates,
            self.scroll_screen,
            self.read_screen_time,
            self.no_troops_left,
            self.take_screenshot,
            self.find_text_center,
            self.delete_screenshot,
        ) = self.mocks
        self.no_troops_left.return_value = False
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.find_text_center.return_value = (True, (552, 1216))
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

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

    def test_configured_march_clicked_before_timer_read(self):
        """Test that the configured march is selected right after the first click."""
        for march in range(1, 9):
            with self.subTest(march=march):
                self.click_on_coordinates.reset_mock()
                result = self._run_kill_beast(march, timer=100)
                self.assertEqual(result, min(100 * 2, INTEL_BEAST_MAX_WAIT_SECONDS))
                calls = [c.args[:2] for c in self.click_on_coordinates.call_args_list]
                self.assertIn(KILL_BEAST_MARCH_POSITIONS[march], calls)
                self.assertEqual(self.click_on_coordinates.call_count, 3)
                self.scroll_screen.assert_not_called()

    def test_march_above_8_scrolls_horizontally_first(self):
        """Test that marches above 8 scroll the formation row horizontally first."""
        for march in range(9, 13):
            with self.subTest(march=march):
                self._run_kill_beast(march, timer=100)
                self.scroll_screen.assert_called_once_with(
                    KILL_BEAST_MARCH_SCROLL_START[0],
                    KILL_BEAST_MARCH_SCROLL_START[1],
                    KILL_BEAST_MARCH_SCROLL_END[0],
                    KILL_BEAST_MARCH_SCROLL_END[1],
                    200,
                    SESSION,
                    delay=0.5,
                )
                calls = [c.args[:2] for c in self.click_on_coordinates.call_args_list]
                self.assertIn(KILL_BEAST_MARCH_POSITIONS[march], calls)
                self.assertEqual(self.click_on_coordinates.call_count, 3)
                self.scroll_screen.reset_mock()
                self.click_on_coordinates.reset_mock()


class TestSendMarch(unittest.TestCase):
    """Test the shared march deployment helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.march.take_screenshot"),
            patch("wosutil.tool.tasks.tasks.march.read_screen_time"),
            patch("wosutil.tool.tasks.tasks.march.is_game_on_screen"),
            patch("wosutil.tool.tasks.tasks.march.find_text_center_on_screen"),
            patch("wosutil.tool.tasks.tasks.march.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.march.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.march.get_roi"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.take_screenshot,
            self.read_screen_time,
            self.is_game_on_screen,
            self.find_text_center,
            self.click_coords,
            self.delete_screenshot,
            self.get_roi,
        ) = self.mocks
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.read_screen_time.return_value = 100
        self.is_game_on_screen.return_value = False
        self.find_text_center.return_value = (True, (552, 1216))
        self.get_roi.return_value = (501, 1138, 118, 29)
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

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


class TestGoWorldMapSearch(unittest.TestCase):
    """Test cases for opening the world-map search panel."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.ensure_world_screen"),
            patch("wosutil.tool.tasks.navigation.click_on_coordinates"),
            patch("wosutil.tool.tasks.navigation.scroll_screen"),
            patch("wosutil.tool.tasks.navigation.time.sleep"),
        ]
        self.ensure_world, self.click_coords, self.scroll_screen, self.sleep = [p.start() for p in self.patchers]
        self.ensure_world.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_opens_search_with_scroll_by_default(self):
        """The default navigation opens the search and scrolls the resources."""
        self.assertTrue(go_worldmap_search(SESSION))

        self.ensure_world.assert_called_once_with(SESSION)
        self.click_coords.assert_called_once_with(44, 878, SESSION)
        self.scroll_screen.assert_called_once_with(
            WORLD_MAP_SEARCH_SCROLL_START[0],
            WORLD_MAP_SEARCH_SCROLL_START[1],
            WORLD_MAP_SEARCH_SCROLL_END[0],
            WORLD_MAP_SEARCH_SCROLL_END[1],
            WORLD_MAP_SEARCH_SCROLL_DURATION_MS,
            SESSION,
            delay=1.0,
        )

    def test_opens_search_without_scroll_when_disabled(self):
        """The caller can open the search without changing the resource row."""
        self.assertTrue(go_worldmap_search(SESSION, scroll=False))

        self.click_coords.assert_called_once_with(44, 878, SESSION)
        self.scroll_screen.assert_not_called()
        self.sleep.assert_not_called()

    def test_returns_false_when_world_map_cannot_be_reached(self):
        """Navigation fails without opening the search when the map is unavailable."""
        self.ensure_world.return_value = False

        self.assertFalse(go_worldmap_search(SESSION))
        self.click_coords.assert_not_called()
        self.scroll_screen.assert_not_called()


class TestGatherTile(unittest.TestCase):
    """Test cases for the world-map gathering helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.march.go_worldmap_search"),
            patch("wosutil.tool.tasks.interactions.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.march.get_roi"),
            patch("wosutil.tool.tasks.interactions.get_roi"),
            patch("wosutil.tool.tasks.tasks.march.click_on_text"),
            patch("wosutil.tool.tasks.tasks.march.click_on_template"),
            patch("wosutil.tool.tasks.tasks.march.take_screenshot"),
            patch("wosutil.tool.tasks.interactions.take_screenshot"),
            patch("wosutil.tool.tasks.tasks.march.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.interactions.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.interactions.get_template_path"),
            patch("wosutil.tool.tasks.interactions.find_multiple_templates"),
            patch("wosutil.tool.tasks.tasks.march.find_text_on_screen"),
            patch("wosutil.tool.tasks.tasks.march.read_screen_time"),
            patch("wosutil.tool.tasks.tasks.march.send_march"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.go_search,
            self.click_coords,
            self.get_roi,
            self.nav_get_roi,
            self.click_text,
            self.click_template,
            self.take_screenshot,
            self.nav_take_screenshot,
            self.delete_screenshot,
            self.nav_delete_screenshot,
            self.nav_get_template_path,
            self.nav_find_multiple,
            self.find_text,
            self.read_time,
            self.send_march,
        ) = self.mocks
        self.go_search.return_value = True
        search_roi = (0, 843, 718, 435)
        tile_info_roi = (117, 200, 488, 563)
        roi_by_name = {
            "worldmap_search": search_roi,
            "gathering_tile_info": tile_info_roi,
            "worldmap": (0, 95, 718, 1008),
        }
        self.get_roi.side_effect = lambda name: roi_by_name.get(name, (501, 1138, 118, 29))
        self.nav_get_roi.side_effect = self.get_roi.side_effect
        self.click_text.return_value = True
        self.click_template.return_value = True
        self.take_screenshot.return_value = "/tmp/march.png"
        self.nav_take_screenshot.return_value = "/tmp/march.png"
        self.nav_get_template_path.return_value = "/tmp/remove_hero.png"
        self.nav_find_multiple.return_value = [(400, 100, 30, 30), (200, 100, 30, 30)]
        self.find_text.return_value = (True, (190, 514, 150, 24))
        self.read_time.side_effect = [120]
        self.send_march.return_value = 60
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_gathers_selected_resource_and_returns_round_trip_time(self):
        """The helper searches, deploys the march, and returns the round trip."""
        result = gather_tile(SESSION, "wood")

        self.assertEqual(result, 60)
        self.go_search.assert_called_once_with(SESSION)
        self.click_template.assert_any_call("worldmap_search_wood", SESSION, roi="worldmap_search")
        self.click_text.assert_any_call("Search", SESSION, roi="worldmap_search", delay=3.0, last=True)
        self.click_text.assert_any_call("Gather", SESSION, roi="gathering_tile_info", last=True)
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
        self.click_coords.assert_any_call(215, 115, SESSION, delay=1.0)

    def test_meat_uses_the_resource_icon_template(self):
        """Meat is selected via its building icon template instead of OCR text."""
        result = gather_tile(SESSION, "meat")

        self.assertEqual(result, 60)
        self.click_template.assert_any_call("worldmap_search_meat", SESSION, roi="worldmap_search")

    def test_each_resource_clicks_its_own_icon_template(self):
        """Every gather resource maps to its building icon template."""
        self.read_time.side_effect = [120, 120, 120, 120]
        for resource in ("meat", "wood", "coal", "iron"):
            with self.subTest(resource=resource):
                self.click_template.reset_mock()
                self.assertEqual(gather_tile(SESSION, resource), 60)
                self.click_template.assert_any_call(f"worldmap_search_{resource}", SESSION, roi="worldmap_search")

    def test_worldmap_search_icon_templates_exist_on_disk(self):
        """The four building icon templates must exist in TEMPLATE_PATHS."""
        import os

        from wosutil.config import TEMPLATE_PATHS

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
        self.click_coords.assert_not_called()


class TestMarchPositions(unittest.TestCase):
    """Test cases for the march position constants."""

    def test_positions_exist_for_all_marches(self):
        """Test that all 12 marches have a position defined."""
        self.assertEqual(sorted(KILL_BEAST_MARCH_POSITIONS.keys()), list(range(1, 13)))

    def test_scroll_horizontal_at_march_height(self):
        """Test that the scroll is horizontal and at the march row height."""
        self.assertEqual(KILL_BEAST_MARCH_SCROLL_START[1], KILL_BEAST_MARCH_SCROLL_END[1])
        self.assertGreater(KILL_BEAST_MARCH_SCROLL_START[0], KILL_BEAST_MARCH_SCROLL_END[0])


class TestIsGameOnHeroRecruitScreen(unittest.TestCase):
    """Test cases for the hero recruit screen detection."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.take_screenshot"),
            patch("wosutil.tool.tasks.navigation.get_template_path"),
            patch("wosutil.tool.tasks.navigation.get_roi"),
            patch("wosutil.tool.tasks.navigation.find_template_center_on_screen"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.take_screenshot, self.get_template_path, self.get_roi, self.find_template = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_detects_screen_when_template_found_in_roi(self):
        """The screen is detected when the template matches inside the configured ROI."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/hero_recruit_screen.png"
        self.get_roi.return_value = (583, 164, 134, 414)
        self.find_template.return_value = (True, (600, 200))
        self.assertTrue(is_game_on_hero_recruit_screen(SESSION))
        self.find_template.assert_called_once_with("/tmp/hero_recruit_screen.png", "/tmp/shot.png", threshold=SCREEN_CHECK_THRESHOLD, roi=(583, 164, 134, 414))

    def test_not_detected_when_template_does_not_match(self):
        """The screen is not detected when the template does not match."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/hero_recruit_screen.png"
        self.get_roi.return_value = (583, 164, 134, 414)
        self.find_template.return_value = (False, None)
        self.assertFalse(is_game_on_hero_recruit_screen(SESSION))

    def test_false_without_screenshot(self):
        """The check fails when no screenshot can be taken."""
        self.take_screenshot.return_value = None
        self.assertFalse(is_game_on_hero_recruit_screen(SESSION))
        self.find_template.assert_not_called()

    def test_false_without_template_path_or_roi(self):
        """The check fails when the template path or ROI is not configured."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = None
        self.get_roi.return_value = None
        self.assertFalse(is_game_on_hero_recruit_screen(SESSION))
        self.find_template.assert_not_called()


class TestEnsureHeroRecruitScreen(unittest.TestCase):
    """Test cases for navigating to the hero recruit screen."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.is_game_on_hero_recruit_screen"),
            patch("wosutil.tool.tasks.navigation.go_hero_recruit_screen"),
            patch("wosutil.tool.tasks.navigation.time.sleep"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.is_on_screen, self.go, self.time_sleep = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_returns_true_when_already_on_screen(self):
        """No navigation is needed when already on the hero recruit screen."""
        self.is_on_screen.return_value = True
        self.assertTrue(ensure_hero_recruit_screen(SESSION))
        self.go.assert_not_called()

    def test_navigates_then_succeeds(self):
        """A missing screen detection triggers navigation, then succeeds."""
        self.is_on_screen.side_effect = [False, True]
        self.assertTrue(ensure_hero_recruit_screen(SESSION))
        self.go.assert_called_once_with(SESSION)

    def test_returns_false_when_never_on_screen(self):
        """Returns False when the screen is never detected after retries."""
        self.is_on_screen.return_value = False
        self.assertFalse(ensure_hero_recruit_screen(SESSION))
        self.assertEqual(self.go.call_count, 3)

    def test_checks_the_screen_after_the_last_navigation(self):
        """A screen reached by the final navigation attempt is reported as reached."""
        self.is_on_screen.side_effect = [False, False, False, True]
        self.assertTrue(ensure_hero_recruit_screen(SESSION))
        self.assertEqual(self.go.call_count, 3)


class TestGoHeroRecruitScreen(unittest.TestCase):
    """Test cases for the navigation to the hero recruit screen."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.is_game_on_hero_recruit_screen"),
            patch("wosutil.tool.tasks.navigation.ensure_city_screen"),
            patch("wosutil.tool.tasks.navigation.click_on"),
            patch("wosutil.tool.tasks.navigation.click_on_coordinates"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.is_on_screen, self.ensure_city, self.click_on, self.click_coords = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_navigates_from_city_screen(self):
        """Navigation clicks the heroes button and the recruit tab."""
        self.is_on_screen.return_value = False
        self.ensure_city.return_value = True
        self.assertTrue(go_hero_recruit_screen(SESSION))
        self.ensure_city.assert_called_once_with(SESSION)
        self.click_on.assert_called_once_with("heroes", SESSION)
        self.click_coords.assert_called_once_with(535, 1215, SESSION, delay=0.7)

    def test_skips_navigation_when_already_on_screen(self):
        """Navigation is skipped when already on the hero recruit screen."""
        self.is_on_screen.return_value = True
        self.assertTrue(go_hero_recruit_screen(SESSION))
        self.ensure_city.assert_not_called()
        self.click_on.assert_not_called()
        self.click_coords.assert_not_called()

    def test_returns_false_when_city_screen_not_reached(self):
        """Navigation fails when the city screen cannot be ensured."""
        self.is_on_screen.return_value = False
        self.ensure_city.return_value = False
        self.assertFalse(go_hero_recruit_screen(SESSION))
        self.click_on.assert_not_called()


class TestGoSidemenuTab(unittest.TestCase):
    """Test cases for the side menu tab selectors."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.go_sidemenu"),
            patch("wosutil.tool.tasks.navigation.get_roi"),
            patch("wosutil.tool.tasks.navigation.click_on_text"),
            patch("wosutil.tool.tasks.navigation.click_on_template"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.go_sidemenu, self.get_roi, self.click_text, self.click_template = self.mocks
        self.go_sidemenu.return_value = True
        self.get_roi.return_value = (0, 173, 484, 759)
        self.click_text.return_value = True
        self.click_template.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_go_sidemenu_city_clicks_city_tab(self):
        """The City tab selector opens the side menu and clicks 'City'."""
        self.assertTrue(go_sidemenu_city(SESSION))
        self.go_sidemenu.assert_called_once_with(SESSION)
        self.click_text.assert_called_once_with("City", SESSION, roi="sidemenu", delay=1.0)

    def test_go_sidemenu_daily_clicks_daily_tab(self):
        """The Daily tab selector opens the side menu, clicks 'Daily', and unchecks the hide-completed-mission box."""
        self.assertTrue(go_sidemenu_daily(SESSION))
        self.go_sidemenu.assert_called_once_with(SESSION)
        self.click_text.assert_called_once_with("Daily", SESSION, roi="sidemenu", delay=1.0)
        self.click_template.assert_called_once_with("sidemenu_daily_hide_completed_mission", SESSION, roi="sidemenu")

    def test_returns_false_when_side_menu_not_opened(self):
        """The selectors fail when the side menu cannot be opened."""
        self.go_sidemenu.return_value = False
        self.assertFalse(go_sidemenu_city(SESSION))
        self.assertFalse(go_sidemenu_daily(SESSION))
        self.click_text.assert_not_called()
        self.click_template.assert_not_called()

    def test_returns_false_when_tab_missing(self):
        """The selectors fail when the tab text is not found."""
        self.click_text.return_value = False
        self.assertFalse(go_sidemenu_city(SESSION))
        self.assertFalse(go_sidemenu_daily(SESSION))
        self.click_template.assert_not_called()


class TestGoTundraTrek(unittest.TestCase):
    """Test cases for navigating to the tundra trek screen."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.go_sidemenu_daily"),
            patch("wosutil.tool.tasks.navigation.get_roi"),
            patch("wosutil.tool.tasks.navigation.scroll_screen"),
            patch("wosutil.tool.tasks.navigation.click_on_text"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.go_sidemenu_daily, self.get_roi, self.scroll_screen, self.click_text = self.mocks
        self.go_sidemenu_daily.return_value = True
        self.get_roi.return_value = (0, 173, 484, 759)
        self.click_text.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_navigates_through_daily_tab_and_entry(self):
        """The Daily tab is opened and the Tundra Trek entry is clicked by text."""
        self.assertTrue(go_tundra_trek(SESSION))
        self.go_sidemenu_daily.assert_called_once_with(SESSION)
        self.click_text.assert_called_once_with("Tundra Trek", SESSION, roi="sidemenu", delay=1.0, last=False)
        self.scroll_screen.assert_not_called()

    def test_returns_false_when_daily_tab_not_reached(self):
        """Navigation fails when the Daily tab cannot be reached."""
        self.go_sidemenu_daily.return_value = False
        self.assertFalse(go_tundra_trek(SESSION))
        self.click_text.assert_not_called()
        self.scroll_screen.assert_not_called()

    def test_scrolls_and_retries_when_entry_missing(self):
        """A missing entry triggers another scroll and a second search."""
        self.click_text.side_effect = [False, True]
        self.assertTrue(go_tundra_trek(SESSION))
        self.assertEqual(self.click_text.call_count, 2)
        self.scroll_screen.assert_called_once_with(
            SIDEMENU_SCROLL_START[0],
            SIDEMENU_SCROLL_START[1],
            SIDEMENU_SCROLL_END[0],
            SIDEMENU_SCROLL_END[1],
            SIDEMENU_SCROLL_DURATION_MS,
            SESSION,
            hold_end_ms=SIDEMENU_SCROLL_HOLD_END_MS,
            delay=1.0,
        )

    def test_returns_false_when_entry_missing(self):
        """Navigation fails when the Tundra Trek entry is not found."""
        self.click_text.return_value = False
        self.assertFalse(go_tundra_trek(SESSION))
        self.assertEqual(self.scroll_screen.call_count, 1)


class TestGoPetAdventure(unittest.TestCase):
    """Test cases for navigating to the pet adventure screen."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.go_sidemenu_daily"),
            patch("wosutil.tool.tasks.navigation.get_roi"),
            patch("wosutil.tool.tasks.navigation.scroll_screen"),
            patch("wosutil.tool.tasks.navigation.click_on_text"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.go_sidemenu_daily, self.get_roi, self.scroll_screen, self.click_text = self.mocks
        self.go_sidemenu_daily.return_value = True
        self.get_roi.return_value = (0, 173, 484, 759)
        self.click_text.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_navigates_through_daily_tab_and_pet_entry(self):
        """The Daily tab is opened and the lowest Pet Adventure entry is clicked by text."""
        self.assertTrue(go_pet_adventure(SESSION))
        self.go_sidemenu_daily.assert_called_once_with(SESSION)
        self.click_text.assert_called_once_with("Pet Adventure", SESSION, roi="sidemenu", delay=1.0, last=True)
        self.scroll_screen.assert_not_called()

    def test_returns_false_when_daily_tab_not_reached(self):
        """Navigation fails when the Daily tab cannot be reached."""
        self.go_sidemenu_daily.return_value = False
        self.assertFalse(go_pet_adventure(SESSION))
        self.click_text.assert_not_called()
        self.scroll_screen.assert_not_called()

    def test_returns_false_when_pet_entry_missing(self):
        """Navigation fails when the Pet Adventure entry is not found."""
        self.click_text.return_value = False
        self.assertFalse(go_pet_adventure(SESSION))
        self.assertEqual(self.scroll_screen.call_count, 1)


class TestGoIsland(unittest.TestCase):
    """Test cases for navigating to the island screen."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.go_sidemenu_daily"),
            patch("wosutil.tool.tasks.navigation.scroll_screen"),
            patch("wosutil.tool.tasks.navigation.click_on_text"),
            patch("wosutil.tool.tasks.navigation.click_on_coordinates"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.go_sidemenu_daily, self.scroll_screen, self.click_text, self.click_coords = self.mocks
        self.go_sidemenu_daily.return_value = True
        self.click_text.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_navigates_with_controlled_scroll_and_tree_click(self):
        """The Daily tab, a controlled 500px scroll and the Tree entry are used to reach the island."""
        self.assertTrue(go_island(SESSION))
        self.go_sidemenu_daily.assert_called_once_with(SESSION)
        self.scroll_screen.assert_called_once_with(13, 500, 13, 0, 500, SESSION, hold_end_ms=500, delay=1.0)
        self.click_text.assert_called_once_with("Tree", SESSION, roi="sidemenu", delay=4, last=False)
        self.assertEqual(self.click_coords.call_count, 2)
        self.click_coords.assert_any_call(100, 70, SESSION)

    def test_scrolls_and_retries_when_tree_missing(self):
        """A missing Tree entry triggers another scroll and a second search."""
        self.click_text.side_effect = [False, True]
        self.assertTrue(go_island(SESSION))
        self.assertEqual(self.scroll_screen.call_count, 2)
        self.assertEqual(self.click_text.call_count, 2)
        self.assertEqual(self.click_coords.call_count, 2)

    def test_returns_false_when_daily_tab_not_reached(self):
        """Navigation fails when the Daily tab cannot be reached."""
        self.go_sidemenu_daily.return_value = False
        self.assertFalse(go_island(SESSION))
        self.scroll_screen.assert_not_called()
        self.click_text.assert_not_called()
        self.click_coords.assert_not_called()

    def test_returns_false_when_tree_missing(self):
        """Navigation fails when the Tree entry is not found."""
        self.click_text.return_value = False
        self.assertFalse(go_island(SESSION))
        self.assertEqual(self.scroll_screen.call_count, 2)
        self.click_coords.assert_not_called()


class TestClickOnTemplate(unittest.TestCase):
    """Test cases for the generic find and click template helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.interactions.take_screenshot"),
            patch("wosutil.tool.tasks.interactions.get_template_path"),
            patch("wosutil.tool.tasks.interactions.find_template_center_on_screen"),
            patch("wosutil.tool.tasks.interactions.click_on_coordinates"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.take_screenshot, self.get_template_path, self.find_center, self.click_coords = self.mocks
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/template.png"
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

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

    def test_single_click_by_default(self):
        """Omitting clicks preserves the original single-click behavior."""
        self.find_center.return_value = (True, (50, 60))

        self.assertTrue(click_on_template("my_template", SESSION, delay=0.1))

        self.assertEqual(self.click_coords.call_count, 1)


class TestClickIntelTemplate(unittest.TestCase):
    """Test cases for the shared intel claim and template click helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel.is_game_on_screen"),
            patch("wosutil.tool.tasks.tasks.intel.ensure_intel_screen"),
            patch("wosutil.tool.tasks.tasks.intel.click_on_template"),
            patch("wosutil.tool.tasks.tasks.intel.click_first_found_template"),
            patch("wosutil.tool.tasks.tasks.intel.press_android_back_button"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.take_screenshot,
            self.delete_screenshot,
            self.is_game_on_screen,
            self.ensure_intel_screen,
            self.click_on_template,
            self.click_first_found_template,
            self.back_button,
        ) = self.mocks
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.is_game_on_screen.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_claim_all_click_requires_color(self):
        """The claim-all click only happens for a colored (enabled) button."""
        self.click_on_template.return_value = False
        self.click_first_found_template.return_value = "intel_beast"

        result = _click_intel_template(SESSION, [("intel_beast", True)])

        self.assertEqual(result, "intel_beast")
        self.click_on_template.assert_called_once_with(
            "intel_claim_all",
            SESSION,
            roi="intel_buttons",
            screenshot_path="/tmp/shot.png",
            min_saturation=INTEL_CLAIM_ALL_MIN_SATURATION,
        )
        self.back_button.assert_not_called()
        self.click_first_found_template.assert_called_once_with(SESSION, [("intel_beast", True)], roi="intel", screenshot_path="/tmp/shot.png")
        self.delete_screenshot.assert_called_once_with("/tmp/shot.png")

    def test_claim_all_retakes_screenshot_after_claiming(self):
        """A successful claim redraws the list, so a fresh screenshot is taken."""
        self.click_on_template.return_value = True
        self.take_screenshot.side_effect = ["/tmp/shot1.png", "/tmp/shot2.png"]

        _click_intel_template(SESSION, ["intel_survivor"])

        self.back_button.assert_called_once_with(SESSION)
        self.click_first_found_template.assert_called_once_with(SESSION, ["intel_survivor"], roi="intel", screenshot_path="/tmp/shot2.png")
        self.delete_screenshot.assert_any_call("/tmp/shot1.png")
        self.delete_screenshot.assert_any_call("/tmp/shot2.png")


class TestReadExecuteAllButton(unittest.TestCase):
    """Test the OCR parsing of the Execute All button."""

    def test_reads_mission_count_and_center(self):
        """The (N) mission counter and the label center are returned."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 720, 282)),
            patch(
                "wosutil.tool.tasks.tasks.intel.read_text_lines_on_screen",
                return_value=[("Execute All (8)", (100, 100, 120, 20)), ("Claim All (0)", (400, 100, 120, 20))],
            ) as read_lines,
        ):
            missions, center = _read_execute_all_button("/tmp/shot.png")

        self.assertEqual(missions, 8)
        self.assertEqual(center, (160, 110))
        read_lines.assert_called_once_with("/tmp/shot.png", roi=(0, 0, 720, 282))

    def test_reads_zero_missions(self):
        """A disabled button with no missions reports a zero count."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 720, 282)),
            patch(
                "wosutil.tool.tasks.tasks.intel.read_text_lines_on_screen",
                return_value=[("Execute All (0)", (100, 100, 120, 20))],
            ),
        ):
            missions, center = _read_execute_all_button("/tmp/shot.png")

        self.assertEqual(missions, 0)
        self.assertEqual(center, (160, 110))

    def test_falls_back_to_the_label_when_the_count_is_unreadable(self):
        """A recognizable label is clicked even if the counter OCR fails."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 720, 282)),
            patch("wosutil.tool.tasks.tasks.intel.read_text_lines_on_screen", return_value=[("Claim All (0)", (400, 100, 120, 20))]),
            patch("wosutil.tool.tasks.tasks.intel.find_text_on_screen", return_value=(True, (100, 100, 120, 20))) as find_text,
        ):
            missions, center = _read_execute_all_button("/tmp/shot.png")

        self.assertEqual(missions, 1)
        self.assertEqual(center, (160, 110))
        find_text.assert_called_once_with("/tmp/shot.png", "Execute All", roi=(0, 0, 720, 282))

    def test_returns_none_when_the_button_is_missing(self):
        """No label and no counter means the button is not on screen."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 720, 282)),
            patch("wosutil.tool.tasks.tasks.intel.read_text_lines_on_screen", return_value=[]),
            patch("wosutil.tool.tasks.tasks.intel.find_text_on_screen", return_value=(False, None)),
        ):
            self.assertEqual(_read_execute_all_button("/tmp/shot.png"), (None, None))


class TestExecuteAllIntelMissions(unittest.TestCase):
    """Test the Execute All intel flow."""

    def test_executes_and_claims_when_missions_are_available(self):
        """The button is clicked, then the new rewards are claimed."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", side_effect=["/tmp/shot1.png", "/tmp/shot2.png"]) as take_screenshot,
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot") as delete_screenshot,
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", side_effect=["/tmp/shot1.png", "/tmp/shot2.png"]) as claim_rewards,
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button", side_effect=[(8, (100, 200)), (0, (100, 200))]) as read_button,
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates") as click,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertTrue(result)
        self.assertEqual(take_screenshot.call_count, 2)
        self.assertEqual(claim_rewards.call_args_list, [call(SESSION, "/tmp/shot1.png"), call(SESSION, "/tmp/shot2.png")])
        self.assertEqual(read_button.call_args_list, [call("/tmp/shot1.png"), call("/tmp/shot2.png")])
        click.assert_called_once_with(100, 200, SESSION, delay=INTEL_EXECUTE_ALL_WAIT_SECONDS)
        self.assertEqual(delete_screenshot.call_args_list, [call("/tmp/shot1.png"), call("/tmp/shot2.png")])

    def test_repeats_after_claiming_more_missions(self):
        """A claim that reveals more missions triggers another Execute All round."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", side_effect=["/tmp/shot1.png", "/tmp/shot2.png", "/tmp/shot3.png"]) as take_screenshot,
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", side_effect=["/tmp/shot1.png", "/tmp/shot2.png", "/tmp/shot3.png"]) as claim_rewards,
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button", side_effect=[(8, (100, 200)), (5, (300, 400)), (0, (300, 400))]),
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates") as click,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertTrue(result)
        self.assertEqual(take_screenshot.call_count, 3)
        self.assertEqual(claim_rewards.call_count, 3)
        self.assertEqual(click.call_args_list, [call(100, 200, SESSION, delay=INTEL_EXECUTE_ALL_WAIT_SECONDS), call(300, 400, SESSION, delay=INTEL_EXECUTE_ALL_WAIT_SECONDS)])

    def test_stops_after_the_round_cap(self):
        """An always-available button cannot keep the task looping forever."""
        shots = [f"/tmp/shot{i}.png" for i in range(INTEL_EXECUTE_ALL_MAX_ROUNDS + 1)]
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", side_effect=shots),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", side_effect=shots),
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button", return_value=(8, (100, 200))),
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates") as click,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertTrue(result)
        self.assertEqual(click.call_count, INTEL_EXECUTE_ALL_MAX_ROUNDS)

    def test_skips_the_click_when_there_are_no_missions(self):
        """A zero mission count only claims and reschedules."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", return_value="/tmp/shot.png") as claim_rewards,
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button", return_value=(0, (100, 200))),
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates") as click,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertTrue(result)
        claim_rewards.assert_called_once_with(SESSION, "/tmp/shot.png")
        click.assert_not_called()

    def test_skips_the_click_when_the_button_is_missing(self):
        """A missing Execute All button only claims and reschedules."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button", return_value=(None, None)),
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates") as click,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertTrue(result)
        click.assert_not_called()

    def test_returns_false_when_the_intel_screen_cannot_be_reached(self):
        """A failed claim/navigation aborts the flow without reading the button."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel._claim_intel_rewards", return_value=None),
            patch("wosutil.tool.tasks.tasks.intel._read_execute_all_button") as read_button,
        ):
            result = execute_all_intel_missions(SESSION)

        self.assertFalse(result)
        read_button.assert_not_called()


class TestClickFirstFoundTemplate(unittest.TestCase):
    """Test cases for the ordered template fallback helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.interactions.take_screenshot"),
            patch("wosutil.tool.tasks.interactions.click_on_template"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.take_screenshot, self.click_template = self.mocks
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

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
        self.patchers = [
            patch("wosutil.tool.tasks.interactions.take_screenshot"),
            patch("wosutil.tool.tasks.interactions.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.interactions.find_text_center_on_screen"),
            patch("wosutil.tool.tasks.interactions.click_on_coordinates"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.take_screenshot, self.delete_temp_screenshot, self.find_center, self.click_coords = self.mocks
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_clicks_text_center(self):
        """The center of the found text is clicked."""
        self.find_center.return_value = (True, (50, 60))
        self.assertTrue(click_on_text("Tundra Trek", SESSION, delay=1.5))
        self.find_center.assert_called_once_with("/tmp/shot.png", "Tundra Trek", roi=None, session=SESSION, debug_label="click_text_Tundra Trek", last=False)
        self.click_coords.assert_called_once_with(50, 60, SESSION, delay=1.5)

    def test_clicks_lowest_occurrence_when_last(self):
        """The last flag asks for the lowest occurrence of the text."""
        self.find_center.return_value = (True, (10, 20))
        self.assertTrue(click_on_text("Pet Adventure", SESSION, last=True))
        self.find_center.assert_called_once_with("/tmp/shot.png", "Pet Adventure", roi=None, session=SESSION, debug_label="click_text_Pet Adventure", last=True)
        self.click_coords.assert_called_once_with(10, 20, SESSION, delay=CLICK_DELAY)

    def test_returns_false_when_not_found(self):
        """No click happens when the text is not found."""
        self.find_center.return_value = (False, None)
        self.assertFalse(click_on_text("Missing", SESSION))
        self.click_coords.assert_not_called()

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


class TestClickOnSidemenuText(unittest.TestCase):
    """Test cases for the scrolling side menu text helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.click_on_text"),
            patch("wosutil.tool.tasks.navigation.scroll_screen"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.click_text, self.scroll_screen = self.mocks
        self.click_text.return_value = True
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_clicks_without_scrolling_when_visible(self):
        """A visible entry is clicked without scrolling the menu."""
        self.assertTrue(click_on_sidemenu_text(SESSION, "Tundra Trek", delay=1.0))
        self.click_text.assert_called_once_with("Tundra Trek", SESSION, roi="sidemenu", delay=1.0, last=False)
        self.scroll_screen.assert_not_called()

    def test_scrolls_and_searches_again_when_missing(self):
        """A missing entry is searched again after one scroll."""
        self.click_text.side_effect = [False, True]
        self.assertTrue(click_on_sidemenu_text(SESSION, "Tree", delay=4, last=True))
        self.assertEqual(self.click_text.call_count, 2)
        self.click_text.assert_called_with("Tree", SESSION, roi="sidemenu", delay=4, last=True)
        self.scroll_screen.assert_called_once_with(
            SIDEMENU_SCROLL_START[0],
            SIDEMENU_SCROLL_START[1],
            SIDEMENU_SCROLL_END[0],
            SIDEMENU_SCROLL_END[1],
            SIDEMENU_SCROLL_DURATION_MS,
            SESSION,
            hold_end_ms=SIDEMENU_SCROLL_HOLD_END_MS,
            delay=1.0,
        )

    def test_returns_false_after_last_scroll(self):
        """The helper fails when the entry is still missing after the extra scroll."""
        self.click_text.return_value = False
        self.assertFalse(click_on_sidemenu_text(SESSION, "Missing"))
        self.assertEqual(self.click_text.call_count, 2)
        self.assertEqual(self.scroll_screen.call_count, 1)


class TestIsGameOnScreen(unittest.TestCase):
    """Test cases for the generic screen detection helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.navigation.take_screenshot"),
            patch("wosutil.tool.tasks.navigation.get_template_path"),
            patch("wosutil.tool.tasks.navigation.get_roi"),
            patch("wosutil.tool.tasks.navigation.find_template_center_on_screen"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.take_screenshot, self.get_template_path, self.get_roi, self.find_template = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_detects_screen_with_configured_template_and_roi(self):
        """The screen is detected with the given template and ROI."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = "/tmp/intel_screen.png"
        self.get_roi.return_value = (0, 0, 324, 98)
        self.find_template.return_value = (True, (100, 30))
        self.assertTrue(is_game_on_screen(SESSION, "intel_screen", "intel_screen"))
        self.get_template_path.assert_called_once_with("intel_screen")
        self.get_roi.assert_called_once_with("intel_screen")
        self.find_template.assert_called_once_with("/tmp/intel_screen.png", "/tmp/shot.png", threshold=SCREEN_CHECK_THRESHOLD, roi=(0, 0, 324, 98))

    def test_false_when_template_missing(self):
        """The check fails when the template path is not configured."""
        self.take_screenshot.return_value = "/tmp/shot.png"
        self.get_template_path.return_value = None
        self.assertFalse(is_game_on_screen(SESSION, "intel_screen", "intel_screen"))
        self.find_template.assert_not_called()


class TestKillIntelBeast(unittest.TestCase):
    """Test cases for the kill_intel_beast retry loop."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.intel._click_intel_template"),
            patch("wosutil.tool.tasks.tasks.intel.kill_beast"),
            patch("wosutil.tool.tasks.tasks.intel.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.intel.click_on_template"),
            patch("wosutil.tool.tasks.tasks.intel.get_roi"),
            patch("wosutil.tool.tasks.tasks.intel.press_android_back_button"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.click_intel_template,
            self.kill_beast,
            self.click_on_coordinates,
            self.click_on_template,
            self.get_roi,
            self.back_button,
        ) = self.mocks
        self.get_roi.return_value = (589, 673, 129, 431)
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_returns_result_when_beast_found(self):
        """The kill result is returned after returning to the intel screen."""
        self.click_intel_template.return_value = "intel_fcbeast"
        self.kill_beast.return_value = 40

        result = kill_intel_beast(SESSION)

        self.assertEqual(result, 40)
        self.click_intel_template.assert_called_once()
        self.click_on_coordinates.assert_called_with(360, 908, SESSION)
        self.click_on_template.assert_called_once()
        self.back_button.assert_not_called()

    def test_returns_none_when_no_beast_found(self):
        """No beast found returns None without attacking."""
        self.click_intel_template.return_value = None

        result = kill_intel_beast(SESSION)

        self.assertIsNone(result)
        self.kill_beast.assert_not_called()
        self.click_on_template.assert_not_called()

    def test_retries_when_march_screen_not_confirmed(self):
        """A None kill result retries from the intel and returns the next success."""
        self.click_intel_template.return_value = "intel_fcbeast"
        self.kill_beast.side_effect = [None, 60]

        result = kill_intel_beast(SESSION)

        self.assertEqual(result, 60)
        self.assertEqual(self.kill_beast.call_count, 2)
        self.assertEqual(self.click_intel_template.call_count, 2)
        self.back_button.assert_called_once_with(SESSION)

    def test_gives_up_after_max_retries(self):
        """The attack is skipped after INTEL_BEAST_MAX_RETRIES failed confirmations."""
        self.click_intel_template.return_value = "intel_fcbeast"
        self.kill_beast.return_value = None

        result = kill_intel_beast(SESSION)

        self.assertIsNone(result)
        self.assertEqual(self.kill_beast.call_count, INTEL_BEAST_MAX_RETRIES)
        self.assertEqual(self.click_intel_template.call_count, INTEL_BEAST_MAX_RETRIES)
        self.assertEqual(self.back_button.call_count, INTEL_BEAST_MAX_RETRIES)
        self.click_on_template.assert_not_called()


class TestEnsureCityScreenNotInstalled(unittest.TestCase):
    """The city-screen flow aborts early when the game is not installed."""

    def test_aborts_without_launching_when_game_missing(self):
        """Missing game: clear error and no launch/restart of the emulator."""
        with (
            patch("wosutil.tool.tasks.navigation.is_wos_running", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_wos_installed", return_value=False),
            patch("wosutil.tool.tasks.navigation.launch_and_reach_city_screen") as mock_launch,
        ):
            from wosutil.tool.tasks.navigation import ensure_city_screen

            result = ensure_city_screen(SESSION)

        self.assertFalse(result)
        mock_launch.assert_not_called()
        SESSION.backend.stop_instance.assert_not_called()
        SESSION.backend.start_instance.assert_not_called()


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
        """Join button centers are returned top to bottom, matched in color at 0.9."""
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


class TestGoAllianceTab(unittest.TestCase):
    """Test the go_alliance_tab navigation helper."""

    def test_clicks_alliance_when_on_city_screen(self):
        """On the city screen it clicks alliance without ensuring the screen."""
        with (
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=True),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen") as is_world,
            patch("wosutil.tool.tasks.navigation.ensure_city_screen") as ensure_city,
            patch("wosutil.tool.tasks.navigation.click_on") as click_on,
        ):
            result = go_alliance_tab(SESSION)

        self.assertTrue(result)
        click_on.assert_called_once_with("alliance", SESSION, delay=1.5)
        ensure_city.assert_not_called()
        is_world.assert_not_called()

    def test_clicks_alliance_when_on_world_screen(self):
        """On the world screen it clicks alliance without ensuring the city screen."""
        with (
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen", return_value=True),
            patch("wosutil.tool.tasks.navigation.ensure_city_screen") as ensure_city,
            patch("wosutil.tool.tasks.navigation.click_on") as click_on,
        ):
            result = go_alliance_tab(SESSION)

        self.assertTrue(result)
        click_on.assert_called_once_with("alliance", SESSION, delay=1.5)
        ensure_city.assert_not_called()

    def test_ensures_city_screen_when_on_neither_screen(self):
        """When on neither screen it ensures the city screen first."""
        with (
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.ensure_city_screen", return_value=True) as ensure_city,
            patch("wosutil.tool.tasks.navigation.click_on") as click_on,
        ):
            result = go_alliance_tab(SESSION)

        self.assertTrue(result)
        ensure_city.assert_called_once_with(SESSION)
        click_on.assert_called_once_with("alliance", SESSION, delay=1.5)

    def test_returns_false_when_city_screen_unreachable(self):
        """When the city screen cannot be reached it returns False without clicking."""
        with (
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.ensure_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.click_on") as click_on,
        ):
            result = go_alliance_tab(SESSION)

        self.assertFalse(result)
        click_on.assert_not_called()


class TestGoRallyTab(unittest.TestCase):
    """Test the go_rally_tab navigation helper."""

    def test_opens_alliance_then_rally_tabs(self):
        """It opens the alliance tab and clicks twice to reach the rally tab."""
        with patch("wosutil.tool.tasks.navigation.go_alliance_tab", return_value=True) as go_alliance, patch("wosutil.tool.tasks.navigation.click_on_coordinates") as click_coords:
            result = go_rally_tab(SESSION)

        self.assertTrue(result)
        go_alliance.assert_called_once_with(SESSION)
        click_coords.assert_has_calls([call(196, 665, SESSION), call(130, 130, SESSION)])

    def test_returns_false_when_alliance_tab_fails(self):
        """When the alliance tab cannot be reached it returns False without clicking."""
        with patch("wosutil.tool.tasks.navigation.go_alliance_tab", return_value=False), patch("wosutil.tool.tasks.navigation.click_on_coordinates") as click_coords:
            result = go_rally_tab(SESSION)

        self.assertFalse(result)
        click_coords.assert_not_called()


class TestJoinBearRally(unittest.TestCase):
    """Test the join_bear_rally helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.bear_trap.go_rally_tab", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap._read_rally_countdowns"),
            patch("wosutil.tool.tasks.tasks.bear_trap._read_join_rally_buttons"),
            patch("wosutil.tool.tasks.tasks.bear_trap.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.bear_trap.select_march"),
            patch("wosutil.tool.tasks.tasks.bear_trap.send_march", return_value=60),
            patch("wosutil.tool.tasks.tasks.bear_trap.press_android_back_button"),
            patch("wosutil.tool.tasks.tasks.bear_trap.time.sleep"),
        ]
        self.mocks = [p.start() for p in self.patchers]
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
            self.sleep,
        ) = self.mocks
        self.read_countdowns.return_value = [(156, (479, 208, 203, 25))]
        self.read_buttons.return_value = [(642, 392)]
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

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
        self.sleep.assert_not_called()

    def test_retries_when_no_valid_rally(self):
        """Without a valid rally the panel is closed and it retries after the wait."""
        self.read_countdowns.side_effect = [[], [(156, (479, 208, 203, 25))]]
        with patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=1000.0):
            result = join_bear_rally(SESSION, 3)

        self.assertEqual(result, 156 + BEAR_RALLY_MARGIN_SECONDS)
        self.sleep.assert_any_call(BEAR_RALLY_RETRY_SECONDS)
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
        self.sleep.assert_any_call(BEAR_RALLY_RETRY_SECONDS)
        self.assertEqual(self.go_rally_tab.call_count, 2)
        self.assertEqual(self.click_coords.call_count, 2)
        # Two backs to close the panel after the stale join, two more after sending.
        self.assertEqual(self.back_button.call_count, 4)


class TestCallBearRally(unittest.TestCase):
    """Test the call_bear_rally helper."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.click_on_template", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.bear_trap.select_march"),
            patch("wosutil.tool.tasks.tasks.bear_trap.send_march", return_value=60),
            patch("wosutil.tool.tasks.tasks.bear_trap.press_android_back_button"),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_rally_call_march", return_value=4),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.ensure_world,
            self.click_template,
            self.click_coords,
            self.select_march,
            self.send_march,
            self.back_button,
            self.get_march,
        ) = self.mocks

    def tearDown(self):
        """Stop shared mocks."""
        for p in self.patchers:
            p.stop()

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


class TestLaunchAndReachCityScreen(unittest.TestCase):
    """The game launch unifies process checks and city-screen navigation."""

    def setUp(self):
        """Patch the launch flow so no real ADB or sleeps are used."""
        self.patches = [
            patch("wosutil.tool.tasks.navigation.force_stop_game"),
            patch("wosutil.tool.tasks.navigation.launch_game_activity"),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_wos_running", return_value=True),
            patch("wosutil.tool.tasks.navigation.is_game_on_city_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.is_game_on_world_screen", return_value=False),
            patch("wosutil.tool.tasks.navigation.go_cityworld"),
            patch("wosutil.tool.tasks.navigation.press_android_back_button"),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for p in self.patches:
            p.stop()

    def test_reaches_city_screen_and_stops_early(self):
        """The launch ends on the first check the city screen appears."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, launch_and_reach_city_screen, press_android_back_button

        is_game_on_city_screen.side_effect = [False, True]
        result = launch_and_reach_city_screen(SESSION)

        self.assertTrue(result)
        self.assertEqual(is_game_on_city_screen.call_count, 2)
        press_android_back_button.assert_called_once_with(SESSION)

    def test_aborts_when_process_disappears(self):
        """A missing game process fails the launch immediately."""
        from wosutil.tool.tasks.navigation import is_wos_running, launch_and_reach_city_screen

        is_wos_running.return_value = False
        self.assertFalse(launch_and_reach_city_screen(SESSION))

    def test_aborts_during_wait_when_stop_is_requested(self):
        """A long wait checks the runtime's shared stop signal."""
        from wosutil.stop import StopSignal, ToolStopped
        from wosutil.tool.tasks.navigation import launch_and_reach_city_screen

        stop = StopSignal()
        stop.set()
        session = make_session(0, stop_signal=stop)
        with self.assertRaises(ToolStopped):
            launch_and_reach_city_screen(session)

    def test_switches_from_world_screen(self):
        """A world screen is switched back to the city instead of pressing back."""
        from wosutil.tool.tasks.navigation import go_cityworld, is_game_on_world_screen, launch_and_reach_city_screen, press_android_back_button

        is_game_on_world_screen.side_effect = [True] + [False] * 9
        self.assertFalse(launch_and_reach_city_screen(SESSION))
        go_cityworld.assert_called_once_with(SESSION)
        self.assertEqual(press_android_back_button.call_count, 9)

    def test_gives_up_after_ten_checks(self):
        """Without a city screen the launch fails after 10 navigations."""
        from wosutil.tool.tasks.navigation import launch_and_reach_city_screen, press_android_back_button

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        self.assertEqual(press_android_back_button.call_count, 10)

    def test_waits_for_boot_before_navigating(self):
        """No screenshot or back happens until the game process appears."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen, press_android_back_button

        is_wos_running.side_effect = [False, False, True, True]
        is_game_on_city_screen.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))
        self.assertGreaterEqual(is_wos_running.call_count, 3)
        press_android_back_button.assert_not_called()

    def test_aborts_without_navigating_when_process_never_boots(self):
        """A game that never spawns fails before any navigation."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen, press_android_back_button

        is_wos_running.return_value = False

        self.assertFalse(launch_and_reach_city_screen(SESSION))
        is_game_on_city_screen.assert_not_called()
        press_android_back_button.assert_not_called()

    def test_survives_transient_missing_process(self):
        """A single empty pidof is re-checked instead of failing the launch."""
        from wosutil.tool.tasks.navigation import is_game_on_city_screen, is_wos_running, launch_and_reach_city_screen

        is_wos_running.side_effect = [True, False, True, True]
        is_game_on_city_screen.return_value = True

        self.assertTrue(launch_and_reach_city_screen(SESSION))

    def test_aborts_when_process_still_missing_after_recheck(self):
        """Two consecutive empty pidofs still fail the launch."""
        from wosutil.tool.tasks.navigation import is_wos_running, launch_and_reach_city_screen

        is_wos_running.side_effect = [True, False, False]

        self.assertFalse(launch_and_reach_city_screen(SESSION))


if __name__ == "__main__":
    unittest.main()
