"""Unit tests for intel mission helpers and task flows."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session
from wosutil.config import (
    INTEL_BEAST_MAX_RETRIES,
    INTEL_CLAIM_ALL_MIN_SATURATION,
    INTEL_EXECUTE_ALL_MAX_ROUNDS,
    INTEL_EXECUTE_ALL_WAIT_SECONDS,
)
from wosutil.preferences import INTEL_MODE_CLASSIC, INTEL_MODE_EXECUTE_ALL
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.intel import (
    _click_intel_template,
    _read_execute_all_button,
    _read_intel_reschedule,
    do_intel_missions,
    execute_all_intel_missions,
    kill_intel_beast,
)

SESSION = make_session(0)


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


class TestDoIntelMissionsMode(unittest.TestCase):
    """Test the intel mission mode dispatch."""

    def test_execute_all_mode_runs_the_execute_all_flow(self):
        """The default Execute All mode uses the new instant flow."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_intel_mode", return_value=INTEL_MODE_EXECUTE_ALL),
            patch("wosutil.tool.tasks.tasks.intel.execute_all_intel_missions", return_value=True) as execute,
            patch("wosutil.tool.tasks.tasks.intel._read_intel_reschedule", return_value=1234) as read_reschedule,
        ):
            result = do_intel_missions(SESSION)

        self.assertEqual(result, TaskResult(True, 1234))
        execute.assert_called_once_with(SESSION)
        read_reschedule.assert_called_once_with(SESSION)

    def test_execute_all_mode_reports_failure(self):
        """A failed Execute All flow is reported while still rescheduling."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_intel_mode", return_value=INTEL_MODE_EXECUTE_ALL),
            patch("wosutil.tool.tasks.tasks.intel.execute_all_intel_missions", return_value=False),
            patch("wosutil.tool.tasks.tasks.intel._read_intel_reschedule", return_value=1234),
        ):
            result = do_intel_missions(SESSION)

        self.assertEqual(result, TaskResult(False, 1234))

    def test_classic_mode_keeps_the_original_flow(self):
        """Classic mode still uses the individual mission helpers."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.get_intel_mode", return_value=INTEL_MODE_CLASSIC),
            patch("wosutil.tool.tasks.tasks.intel.kill_intel_beast", return_value=False) as kill_beast,
            patch("wosutil.tool.tasks.tasks.intel.rescue_intel_survivor", return_value=False) as rescue,
            patch("wosutil.tool.tasks.tasks.intel.do_intel_exploration", return_value=False) as exploration,
            patch("wosutil.tool.tasks.tasks.intel._read_intel_reschedule", return_value=999) as read_reschedule,
            patch("wosutil.tool.tasks.tasks.intel.execute_all_intel_missions") as execute,
        ):
            result = do_intel_missions(SESSION)

        self.assertEqual(result, TaskResult(True, 999))
        kill_beast.assert_called_once_with(SESSION)
        rescue.assert_called_once_with(SESSION)
        exploration.assert_called_once_with(SESSION)
        execute.assert_not_called()
        read_reschedule.assert_called_once_with(SESSION)


class TestReadIntelReschedule(unittest.TestCase):
    """Test the dual-ROI intel timer read."""

    def test_reads_both_rois_from_one_screenshot(self):
        """Both timer locations are tried and the valid value is returned."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.is_game_on_intel_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", return_value="/tmp/intel.png") as take_shot,
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot") as delete_shot,
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 1, 1)),
            patch("wosutil.tool.tasks.tasks.intel.read_screen_time", side_effect=[None, 7200]) as read_time,
        ):
            result = _read_intel_reschedule(SESSION)

        self.assertEqual(result, 7200)
        take_shot.assert_called_once_with(SESSION)
        delete_shot.assert_called_once_with("/tmp/intel.png")
        self.assertEqual(read_time.call_count, 2)
        for read_call in read_time.call_args_list:
            self.assertEqual(read_call.kwargs["screenshot_path"], "/tmp/intel.png")
            self.assertTrue(read_call.kwargs["quiet"])

    def test_returns_default_when_both_rois_miss(self):
        """A miss in both locations falls back to the four-hour delay."""
        with (
            patch("wosutil.tool.tasks.tasks.intel.is_game_on_intel_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.intel.take_screenshot", return_value="/tmp/intel.png"),
            patch("wosutil.tool.tasks.tasks.intel.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.intel.get_roi", return_value=(0, 0, 1, 1)),
            patch("wosutil.tool.tasks.tasks.intel.read_screen_time", return_value=None) as read_time,
        ):
            result = _read_intel_reschedule(SESSION)

        self.assertEqual(result, 4 * 60 * 60)
        self.assertEqual(read_time.call_count, 2)



if __name__ == "__main__":
    unittest.main()
