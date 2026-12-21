"""Unit tests for the Endless Trial event task and helpers."""

import unittest
from unittest.mock import call, patch

from tests.helpers import make_session, start_patches
from wosutil.stop import StopSignal
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.endless_trial import (
    ENDLESS_TRIAL_DEPLOY_COORDINATES,
    ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS,
    ENDLESS_TRIAL_GO_COORDINATES,
    ENDLESS_TRIAL_MAX_ATTACKS,
    ENDLESS_TRIAL_RESET_OFFSET_SECONDS,
    ENDLESS_TRIAL_TIMER_MAX_SECONDS,
    _attack_endless_trial_beast,
    _claim_endless_trial_rewards,
    _endless_trial_reschedule,
    _read_endless_trial_progress,
    parse_endless_trial_progress,
    play_endless_trial,
)


class TestParseEndlessTrialProgress(unittest.TestCase):
    """Test cases for parsing the x/3 progress text."""

    def test_valid_progress_values(self):
        """Valid x/3 strings are parsed with optional spaces and separators."""
        cases = [("0/3", (0, 3)), ("1/3", (1, 3)), ("2/3", (2, 3)), ("3/3", (3, 3)), ("2 / 3", (2, 3)), ("3|3", (3, 3))]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_endless_trial_progress(text), expected)

    def test_invalid_progress_values(self):
        """Unreadable, out-of-range or non-x/3 values are rejected."""
        for text in (None, "", "abc", "4/3", "2/2", "13"):
            with self.subTest(text=text):
                self.assertIsNone(parse_endless_trial_progress(text))


class TestReadEndlessTrialProgress(unittest.TestCase):
    """Test cases for reading the progress ROI with OCR."""

    def test_reads_progress_from_its_roi(self):
        """The progress text is read from the configured ROI and parsed."""
        session = make_session(0)
        with (
            patch("wosutil.tool.tasks.tasks.endless_trial.get_roi", return_value=(65, 1192, 54, 24)) as get_roi,
            patch("wosutil.tool.tasks.tasks.endless_trial.read_screen_text_line", return_value="2/3") as read_text,
        ):
            result = _read_endless_trial_progress(session)
        self.assertEqual(result, (2, 3))
        get_roi.assert_called_once_with("endless_trial_progress")
        read_text.assert_called_once_with(session, roi=(65, 1192, 54, 24), debug_label="endless_trial_progress")


class TestAttackEndlessTrialBeast(unittest.TestCase):
    """Test cases for the Go -> Attack -> timer -> Deploy sequence."""

    def setUp(self):
        """Set up shared mocks."""
        self.session = make_session(0, stop_signal=StopSignal())
        (
            self.click_coords,
            self.click_template,
            self.read_time,
            self.get_roi,
            self.time,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.endless_trial.click_on_coordinates",
            "wosutil.tool.tasks.tasks.endless_trial.click_on_template",
            "wosutil.tool.tasks.tasks.endless_trial.read_screen_time",
            "wosutil.tool.tasks.tasks.endless_trial.get_roi",
            "wosutil.tool.tasks.tasks.endless_trial.time.time",
        )
        self.click_template.return_value = True
        self.read_time.return_value = 10
        self.get_roi.return_value = (292, 1134, 142, 36)
        self.time.return_value = 1000.0

    def test_clicks_go_attack_reads_timer_and_clicks_fixed_deploy(self):
        """The attack flow clicks Go, finds the moved Attack button, reads the moved timer and clicks Deploy."""
        result = _attack_endless_trial_beast(self.session)

        self.assertEqual(result, (20, 1000.0))
        self.click_coords.assert_has_calls(
            [
                call(*ENDLESS_TRIAL_GO_COORDINATES, self.session, delay=2.0),
                call(*ENDLESS_TRIAL_DEPLOY_COORDINATES, self.session, delay=1.5),
            ]
        )
        self.click_template.assert_called_once_with("endless_trial_attack", self.session, roi="endless_trial_attack", delay=1.5)
        self.get_roi.assert_called_once_with("endless_trial_timer")
        self.read_time.assert_called_once_with(
            self.session,
            roi=(292, 1134, 142, 36),
            debug_label="endless_trial_timer",
            max_seconds=ENDLESS_TRIAL_TIMER_MAX_SECONDS,
        )

    def test_missing_attack_or_timer_aborts_without_deploy(self):
        """Without the Attack button or a readable timer the march is not deployed."""
        self.click_template.return_value = False
        self.assertIsNone(_attack_endless_trial_beast(self.session))
        self.click_coords.assert_called_once_with(*ENDLESS_TRIAL_GO_COORDINATES, self.session, delay=2.0)
        self.read_time.assert_not_called()

        self.click_coords.reset_mock()
        self.click_template.return_value = True
        self.read_time.return_value = None
        self.assertIsNone(_attack_endless_trial_beast(self.session))
        self.click_coords.assert_called_once_with(*ENDLESS_TRIAL_GO_COORDINATES, self.session, delay=2.0)


class TestClaimEndlessTrialRewards(unittest.TestCase):
    """Test cases for opening the reward window and claiming."""

    def setUp(self):
        """Set up shared mocks."""
        self.session = make_session(0, stop_signal=StopSignal())
        (
            self.click_coords,
            self.click_template,
            self.back,
            self.get_roi,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.endless_trial.click_on_coordinates",
            "wosutil.tool.tasks.tasks.endless_trial.click_on_template",
            "wosutil.tool.tasks.tasks.endless_trial.press_android_back_button",
            "wosutil.tool.tasks.tasks.endless_trial.get_roi",
        )
        self.click_template.return_value = True
        self.get_roi.return_value = (65, 1192, 54, 24)

    def test_clicks_progress_claims_and_presses_back_three_times(self):
        """The 3/3 progress opens the window, the claim icon is clicked and back is pressed 3 times."""
        self.assertTrue(_claim_endless_trial_rewards(self.session))
        self.click_coords.assert_called_once_with(92, 1204, self.session, delay=1.0)
        self.click_template.assert_called_once_with("endless_trial_claim", self.session, roi="endless_trial_claim", delay=1.0)
        self.assertEqual(self.back.call_args_list, [call(self.session)] * 3)

    def test_missing_claim_icon_fails_without_back_presses(self):
        """A missing claim icon aborts the claim without pressing back."""
        self.click_template.return_value = False
        self.assertFalse(_claim_endless_trial_rewards(self.session))
        self.back.assert_not_called()


class TestEndlessTrialReschedule(unittest.TestCase):
    """Test cases for the 00:30 UTC reschedule."""

    def setUp(self):
        """Set up shared mocks."""
        self.session = make_session(0, stop_signal=StopSignal())
        self.seconds_until_midnight, self.cached_utc = start_patches(
            self,
            "wosutil.tool.tasks.tasks.endless_trial.get_seconds_until_utc_midnight",
            "wosutil.tool.tasks.tasks.endless_trial.get_cached_utc_time",
        )

    def test_adds_30_minutes_to_the_next_utc_midnight(self):
        """With a synced clock the reschedule is the wait to 00:00 UTC plus 30 minutes."""
        self.seconds_until_midnight.return_value = 600.0
        self.cached_utc.return_value = (12, 21, 23, 50, 0)
        self.assertEqual(_endless_trial_reschedule(self.session), 600.0 + ENDLESS_TRIAL_RESET_OFFSET_SECONDS)
        self.seconds_until_midnight.assert_called_once_with(self.session, fallback=ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS)

    def test_falls_back_when_utc_clock_was_not_read(self):
        """Without a synced UTC clock the documented 12-hour fallback is used."""
        self.seconds_until_midnight.return_value = float(ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS)
        self.cached_utc.return_value = None
        self.assertEqual(_endless_trial_reschedule(self.session), ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS)


class TestPlayEndlessTrial(unittest.TestCase):
    """Test cases for the full Endless Trial task flow."""

    def setUp(self):
        """Set up shared mocks."""
        self.session = make_session(0, stop_signal=StopSignal())
        (
            self.go_tab,
            self.read_progress,
            self.attack,
            self.claim,
            self.reschedule,
            self.time,
            self.wait,
        ) = start_patches(
            self,
            "wosutil.tool.tasks.tasks.endless_trial.go_endless_trial_tab",
            "wosutil.tool.tasks.tasks.endless_trial._read_endless_trial_progress",
            "wosutil.tool.tasks.tasks.endless_trial._attack_endless_trial_beast",
            "wosutil.tool.tasks.tasks.endless_trial._claim_endless_trial_rewards",
            "wosutil.tool.tasks.tasks.endless_trial._endless_trial_reschedule",
            "wosutil.tool.tasks.tasks.endless_trial.time.time",
            patch.object(self.session.runtime.stop_signal, "wait", return_value=False),
        )
        self.go_tab.return_value = True
        self.attack.return_value = (20, 100.0)
        self.claim.return_value = True
        self.reschedule.return_value = 1800.0
        self.time.return_value = 105.0

    def test_attacks_until_3_of_3_then_claims_and_reschedules(self):
        """Starting at 0/3 it attacks 3 times, waits the remaining timer x2 on the tab, claims and returns the reschedule."""
        self.read_progress.side_effect = [(0, 3), (1, 3), (2, 3), (3, 3)]

        result = play_endless_trial(self.session)

        self.assertEqual(result, TaskResult(True, 1800.0))
        self.assertEqual(self.go_tab.call_count, 1 + ENDLESS_TRIAL_MAX_ATTACKS)  # initial + after every attack
        self.assertEqual(self.attack.call_count, ENDLESS_TRIAL_MAX_ATTACKS)
        # 5 seconds elapsed navigating back to the tab are subtracted from the 20 second wait.
        self.assertEqual(self.wait.call_args_list, [call(timeout=15.0)] * ENDLESS_TRIAL_MAX_ATTACKS)
        self.claim.assert_called_once_with(self.session)
        self.reschedule.assert_called_once_with(self.session)

    def test_navigation_time_counts_against_the_deploy_wait(self):
        """The wait starts at the Deploy click, so returning to the tab consumes part of it."""
        self.time.return_value = 125.0
        self.read_progress.side_effect = [(0, 3), (3, 3)]

        result = play_endless_trial(self.session)

        self.assertEqual(result, TaskResult(True, 1800.0))
        self.assertEqual(self.attack.call_count, 1)
        self.assertEqual(self.go_tab.call_count, 2)
        self.wait.assert_not_called()
        self.claim.assert_called_once_with(self.session)

    def test_claims_directly_when_already_completed(self):
        """When the event already shows 3/3 no attack or wait is needed."""
        self.read_progress.return_value = (3, 3)

        result = play_endless_trial(self.session)

        self.assertEqual(result, TaskResult(True, 1800.0))
        self.go_tab.assert_called_once_with(self.session)
        self.attack.assert_not_called()
        self.wait.assert_not_called()
        self.claim.assert_called_once_with(self.session)

    def test_fails_when_progress_does_not_reach_3_of_3_after_3_attacks(self):
        """A stuck progress below 3/3 after 3 attacks is reported as an error."""
        self.read_progress.return_value = (0, 3)

        result = play_endless_trial(self.session)

        self.assertEqual(result, TaskResult(False, ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS))
        self.assertEqual(self.attack.call_count, ENDLESS_TRIAL_MAX_ATTACKS)
        self.assertEqual(self.wait.call_count, ENDLESS_TRIAL_MAX_ATTACKS)
        self.claim.assert_not_called()

    def test_fails_when_tab_progress_or_attack_fails(self):
        """Navigation, OCR or attack failures abort the task as an error."""
        self.go_tab.return_value = False
        self.assertEqual(play_endless_trial(self.session), TaskResult(False, ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS))
        self.read_progress.assert_not_called()

        self.go_tab.return_value = True
        self.read_progress.return_value = None
        self.assertEqual(play_endless_trial(self.session), TaskResult(False, ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS))
        self.attack.assert_not_called()

        self.read_progress.return_value = (0, 3)
        self.attack.return_value = None
        self.assertEqual(play_endless_trial(self.session), TaskResult(False, ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS))
        self.wait.assert_not_called()
        self.claim.assert_not_called()


if __name__ == "__main__":
    unittest.main()
