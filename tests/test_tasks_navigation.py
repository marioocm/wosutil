"""Unit tests for game navigation and screen detection helpers."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session
from wosutil.config import (
    SCREEN_CHECK_THRESHOLD,
)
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

SESSION = make_session(0)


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



if __name__ == "__main__":
    unittest.main()
