"""Unit tests for pet skill and ally treasure task flows."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.pets import (
    PET_SKILL_RESCHEDULE_SECONDS,
    activate_daily_pet_skills,
    claim_pet_adventure_ally_treasure,
)

SESSION = make_session(0)


class TestActivateDailyPetSkills(unittest.TestCase):
    """Test the active ox gathering branch of the pet skills task."""

    def test_active_ox_gather_reschedules_for_the_march_time(self):
        """A sent ox gathering march reschedules the task for its round trip."""
        with (
            patch("wosutil.tool.tasks.tasks.pets.go_pet_skill", return_value=True) as go_pet_skill,
            patch("wosutil.tool.tasks.tasks.pets.ensure_pet_skill_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.pets.is_game_on_screen", return_value=True) as is_on_screen,
            patch("wosutil.tool.tasks.tasks.pets.click_first_found_template", return_value=None) as click_first_found,
            patch("wosutil.tool.tasks.tasks.pets.click_on_template"),
            patch("wosutil.tool.tasks.tasks.pets.get_roi", return_value=(0, 0, 1, 1)),
            patch("wosutil.tool.tasks.tasks.pets.read_screen_time", return_value=None) as read_screen_time,
            patch("wosutil.tool.tasks.tasks.pets.press_android_back_button") as back_button,
            patch("wosutil.tool.tasks.tasks.pets.gather_tile", return_value=130) as gather,
            patch("wosutil.tool.tasks.tasks.pets.get_gather_resource", return_value="wood"),
        ):
            result = activate_daily_pet_skills(SESSION)

        self.assertEqual(result, TaskResult(True, 130))
        gather.assert_called_once_with(SESSION, "wood")
        self.assertEqual(go_pet_skill.call_count, 1)
        is_on_screen.assert_called_once_with(SESSION, "pet_skill_ox_active", "pet_skill_ox_timer")
        back_button.assert_called_once_with(SESSION)
        click_first_found.assert_not_called()
        read_screen_time.assert_not_called()

    def test_gather_failure_continues_with_remaining_pet_skills(self):
        """A failed ox gathering attempt does not abort the pet skills task."""
        with (
            patch("wosutil.tool.tasks.tasks.pets.go_pet_skill", return_value=True) as go_pet_skill,
            patch("wosutil.tool.tasks.tasks.pets.ensure_pet_skill_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.pets.is_game_on_screen", return_value=True),
            patch(
                "wosutil.tool.tasks.tasks.pets.click_first_found_template",
                side_effect=["pet_skill_wolf", None],
            ) as click_first_found,
            patch("wosutil.tool.tasks.tasks.pets.click_on_template", return_value=True) as click_use,
            patch("wosutil.tool.tasks.tasks.pets.get_roi", return_value=(0, 0, 1, 1)),
            patch("wosutil.tool.tasks.tasks.pets.read_screen_time", return_value=None),
            patch("wosutil.tool.tasks.tasks.pets.press_android_back_button"),
            patch("wosutil.tool.tasks.tasks.pets.gather_tile", return_value=None) as gather,
            patch("wosutil.tool.tasks.tasks.pets.get_gather_resource", return_value="wood"),
        ):
            result = activate_daily_pet_skills(SESSION)

        self.assertEqual(result, TaskResult(True, PET_SKILL_RESCHEDULE_SECONDS))
        gather.assert_called_once_with(SESSION, "wood")
        self.assertEqual(go_pet_skill.call_count, 2)
        self.assertEqual(click_first_found.call_count, 2)
        click_use.assert_called_once()


class TestClaimPetAdventureAllyTreasure(unittest.TestCase):
    """Test the ally treasure sharing step before claiming."""

    def setUp(self):
        """Set up shared mocks."""
        self.patchers = [
            patch("wosutil.tool.tasks.tasks.pets.go_pet_adventure", return_value=True),
            patch("wosutil.tool.tasks.tasks.pets.click_on_coordinates"),
            patch("wosutil.tool.tasks.tasks.pets.take_screenshot", return_value="shot.png"),
            patch("wosutil.tool.tasks.tasks.pets.find_all_text_on_screen", return_value=[]),
            patch("wosutil.tool.tasks.tasks.pets.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.pets.click_on_text", return_value=True),
            patch("wosutil.tool.tasks.tasks.pets.press_android_back_button"),
            patch("wosutil.tool.tasks.tasks.daily.get_seconds_until_utc_midnight", return_value=43200.0),
            patch("wosutil.tool.tasks.tasks.pets.get_roi", return_value=(30, 280, 665, 875)),
        ]
        self.mocks = [p.start() for p in self.patchers]
        (
            self.go_pet_adventure,
            self.click,
            self.take_screenshot,
            self.find_all_text,
            self.delete_screenshot,
            self.click_on_text,
            self.back_button,
            self.get_seconds,
            self.get_roi,
        ) = self.mocks
        self.addCleanup(lambda: [p.stop() for p in self.patchers])

    def test_shares_every_visible_treasure_before_claiming(self):
        """All the Share buttons from one capture are clicked before switching tabs."""
        self.find_all_text.return_value = [(528, 322, 92, 42), (528, 459, 88, 46)]

        result = claim_pet_adventure_ally_treasure(SESSION)

        self.assertEqual(result, TaskResult(True, 43200.0))
        self.take_screenshot.assert_called_once_with(SESSION)
        self.find_all_text.assert_called_once_with("shot.png", "Share", roi=(30, 280, 665, 875))
        self.delete_screenshot.assert_called_once_with("shot.png")
        self.assertEqual(
            self.click.call_args_list,
            [
                call(634, 1201, SESSION, delay=1.0),
                call(574, 343, SESSION, delay=0.7),
                call(572, 482, SESSION, delay=0.7),
                call(363, 1083, SESSION),
                call(359, 1254, SESSION, clicks=3),
            ],
        )
        self.click_on_text.assert_called_once_with("Alliance Shares", SESSION, roi="ally_treasure_tabs", delay=1.0)
        self.back_button.assert_called_once_with(SESSION)

    def test_claims_without_sharing_when_no_share_button_is_visible(self):
        """No Share click happens when the panel has nothing left to share."""
        result = claim_pet_adventure_ally_treasure(SESSION)

        self.assertEqual(result, TaskResult(True, 43200.0))
        self.assertEqual(
            self.click.call_args_list,
            [
                call(634, 1201, SESSION, delay=1.0),
                call(363, 1083, SESSION),
                call(359, 1254, SESSION, clicks=3),
            ],
        )

    def test_falls_back_to_fixed_tab_position_when_text_is_not_found(self):
        """The Alliance Shares tab is still clicked when OCR misses its label."""
        self.click_on_text.return_value = False

        result = claim_pet_adventure_ally_treasure(SESSION)

        self.assertEqual(result, TaskResult(True, 43200.0))
        self.assertEqual(
            self.click.call_args_list,
            [
                call(634, 1201, SESSION, delay=1.0),
                call(521, 235, SESSION, delay=1.0),
                call(363, 1083, SESSION),
                call(359, 1254, SESSION, clicks=3),
            ],
        )



if __name__ == "__main__":
    unittest.main()
