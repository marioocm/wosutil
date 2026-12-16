"""Unit tests for Bear Hunt schedule reconciliation and the bear trap task."""

import calendar
import unittest
from unittest.mock import patch

from tests.helpers import make_session
from wosutil.tool.tasks.task_model import TaskResult, TaskSpec, TaskState
from wosutil.tool.tasks.tasks.bear_trap import (
    BEAR_TRAP_DURATION_SECONDS,
    BEAR_TRAP_PREP_SECONDS,
    BEAR_TRAP_SCHEDULE_RETRY_SECONDS,
    _bear_trap_prepare_and_join,
    _next_bear_hunt_start,
    play_bear_trap,
    reconcile_bear_trap_schedule,
)

NEXT_HUNT = (2026, 8, 26, 12, 0)  # 2026-08-26 12:00 UTC
NEXT_HUNT_START = calendar.timegm((2026, 8, 26, 12, 0, 0, 0, 0))
SESSION = make_session(0)


def _task_state(task_id, next_run_time):
    """Build a running task state."""
    spec = TaskSpec(
        id=task_id,
        name=task_id,
        description="",
        function=lambda session: TaskResult(True),
        priority=0,
        reschedule_seconds=60,
        category="test",
    )
    return TaskState(spec=spec, next_run_time=next_run_time, reschedule_seconds=60)


class TestNextBearHuntStart(unittest.TestCase):
    """Test selecting the next joinable bear hunt from the cached schedule."""

    def test_no_schedule_returns_none(self):
        """An empty schedule yields no hunt to join."""
        self.assertIsNone(_next_bear_hunt_start([], NEXT_HUNT_START))

    def test_picks_earliest_upcoming(self):
        """The earliest hunt that has not fully ended is selected."""
        hunts = [
            (2026, 8, 26, 8, 0),  # early morning, already ended
            (2026, 8, 26, 12, 0),
            (2026, 8, 27, 12, 0),
        ]
        self.assertEqual(_next_bear_hunt_start(hunts, calendar.timegm((2026, 8, 26, 9, 0, 0, 0, 0))), NEXT_HUNT_START)

    def test_in_progress_hunt_still_joinable(self):
        """A hunt that already started is returned while its window is open."""
        now = NEXT_HUNT_START + 15 * 60  # half-way into the attack window
        self.assertEqual(_next_bear_hunt_start([NEXT_HUNT], now), NEXT_HUNT_START)

    def test_ended_hunt_is_ignored(self):
        """A hunt whose window fully ended is not returned."""
        now = NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS
        self.assertIsNone(_next_bear_hunt_start([NEXT_HUNT], now))

    def test_invalid_hunt_date_is_ignored(self):
        """A corrupted hunt date is skipped instead of crashing the task."""
        hunts = [(2026, 13, 26, 12, 0), NEXT_HUNT]
        self.assertEqual(_next_bear_hunt_start(hunts, NEXT_HUNT_START - 3600), NEXT_HUNT_START)


class TestReconcileBearTrapSchedule(unittest.TestCase):
    """Test aligning a saved bear trap schedule with the fresh hunt times."""

    @staticmethod
    def _tasks(next_run_time):
        return [_task_state("play_bear_trap", next_run_time)]

    def test_stale_future_schedule_moves_to_next_hunt_prep(self):
        """A saved date beyond the next known hunt is brought forward."""
        now = NEXT_HUNT_START - 24 * 60 * 60
        tasks = self._tasks(NEXT_HUNT_START + 30 * 24 * 60 * 60)
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]):
            moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertTrue(moved)
        self.assertEqual(tasks[0].next_run_time, NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS)

    def test_saved_time_before_next_hunt_is_kept(self):
        """A retry earlier than the hunt preparation is not postponed."""
        now = NEXT_HUNT_START - 24 * 60 * 60
        saved = now + 3600
        tasks = self._tasks(saved)
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]):
            moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertFalse(moved)
        self.assertEqual(tasks[0].next_run_time, saved)

    def test_in_progress_hunt_moves_task_to_now(self):
        """A hunt already in its attack window makes the task run immediately."""
        now = NEXT_HUNT_START + 10 * 60
        tasks = self._tasks(NEXT_HUNT_START + 30 * 24 * 60 * 60)
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]):
            moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertTrue(moved)
        self.assertEqual(tasks[0].next_run_time, now)

    def test_no_hunt_keeps_saved_schedule(self):
        """Without a fresh hunt time the saved schedule is left untouched."""
        saved = NEXT_HUNT_START + 30 * 24 * 60 * 60
        tasks = self._tasks(saved)
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[]):
            moved = reconcile_bear_trap_schedule(SESSION, tasks, now=NEXT_HUNT_START)
        self.assertFalse(moved)
        self.assertEqual(tasks[0].next_run_time, saved)

    def test_task_not_in_profile_is_ignored(self):
        """Profiles without the bear trap task keep their schedule untouched."""
        with patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]):
            moved = reconcile_bear_trap_schedule(SESSION, [_task_state("claim_mail", 0)], now=NEXT_HUNT_START)
        self.assertFalse(moved)


class TestPlayBearTrapScheduling(unittest.TestCase):
    """Test the bear trap scheduling around the Bear Hunt."""

    def test_schedules_preparation_before_next_hunt(self):
        """A task run long before the hunt refreshes the schedule and reschedules for T-5 minutes."""
        run_at = NEXT_HUNT_START - 24 * 60 * 60
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]) as get_hunts,
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join") as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, (NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS) - run_at))
        sync.assert_called_once_with(SESSION)
        prepare.assert_not_called()
        self.assertEqual(get_hunts.call_count, 2)

    def test_runs_preparation_window(self):
        """Within T-5 min and the hunt end the task prepares and joins."""
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        next_hunt = (2026, 8, 27, 12, 0)
        next_hunt_start = calendar.timegm((2026, 8, 27, 12, 0, 0, 0, 0))
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", side_effect=iter([[NEXT_HUNT], [next_hunt]])),
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=True) as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, next_hunt_start - BEAR_TRAP_PREP_SECONDS - run_at))
        prepare.assert_called_once_with(SESSION, end=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)
        sync.assert_called_once_with(SESSION)

    def test_skips_without_schedule(self):
        """Without any hunt seen in the task list the task never attacks, it only retries."""
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=NEXT_HUNT_START),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[]),
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=True) as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS))
        prepare.assert_not_called()
        self.assertEqual(sync.call_count, 1)

    def test_retries_when_only_ended_hunts_known(self):
        """Known hunts that all ended reschedule for a later retry instead of running."""
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]),
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join") as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS))
        sync.assert_called_once_with(SESSION)
        prepare.assert_not_called()

    def test_failed_preparation_retries_instead_of_default_schedule(self):
        """A failed preparation re-polls the task list instead of falling back to a blind default."""
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", return_value=[NEXT_HUNT]),
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=False) as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(False, BEAR_TRAP_SCHEDULE_RETRY_SECONDS))
        prepare.assert_called_once()

    def test_refreshes_stale_schedule_before_playing(self):
        """A cache that lost the imminent hunt is refreshed before the task decides.

        A partial read that dropped a hunt about to start must not make the
        task skip it: the fire-time re-read recovers the imminent hunt.
        """
        later_hunt = (2026, 8, 26, 18, 0)  # 6 hours after the imminent hunt
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS
        next_hunt = (2026, 8, 27, 12, 0)
        next_hunt_start = calendar.timegm((2026, 8, 27, 12, 0, 0, 0, 0))
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", side_effect=iter([[later_hunt], [NEXT_HUNT], [next_hunt]])) as get_hunts,
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=True) as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, next_hunt_start - BEAR_TRAP_PREP_SECONDS - run_at))
        prepare.assert_called_once_with(SESSION, end=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(get_hunts.call_count, 3)

    def test_reschedules_for_next_hunt_after_playing(self):
        """After a hunt the task list is re-read and the next hunt scheduled."""
        next_hunt = (2026, 8, 27, 12, 0)
        next_hunt_start = calendar.timegm((2026, 8, 27, 12, 0, 0, 0, 0))
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", side_effect=iter([[NEXT_HUNT], [next_hunt]])),
            patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
            patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=True) as prepare,
        ):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, next_hunt_start - BEAR_TRAP_PREP_SECONDS - run_at))
        sync.assert_called_once_with(SESSION)
        prepare.assert_called_once_with(SESSION, end=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)


class TestBearTrapPrepareAndJoin(unittest.TestCase):
    """Test the preparation + join window of the bear trap task."""

    def _clock(self, *values):
        """Return a time.time side effect: queued values, then a huge jump.

        The final default is beyond every test window, so the main loop exits
        as soon as the queued sequence is consumed. Each test sizes its
        sequence so the default lands exactly on a loop check.
        """
        clock = iter(values)
        return lambda: next(clock, values[-1] + 999999)

    def test_waits_inside_until_window_start(self):
        """Firing during preparation waits until the hunt starts before joining."""
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        seq = [run_at, NEXT_HUNT_START] + [NEXT_HUNT_START + 1 + i for i in range(11)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=self._clock(*seq)),
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
            patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True) as activate,
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False) as stop_wait,
            patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", return_value=None) as call_rally,
            patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=None) as join,
        ):
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        activate.assert_called_once_with(SESSION)
        call_rally.assert_called_once_with(SESSION)
        join.assert_called_once_with(SESSION, 1)
        stop_wait.assert_called()

    def test_joins_immediately_after_window_start(self):
        """Firing when the window already started skips the wait and joins."""
        now = NEXT_HUNT_START + 60
        seq = [now + i for i in range(7)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=self._clock(*seq)),
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
            patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", return_value=420) as call_rally,
            patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=None) as join,
        ):
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        call_rally.assert_called_once_with(SESSION)
        join.assert_called_once_with(SESSION, 1)

    def test_own_rally_has_priority_and_sets_cooldown(self):
        """A successful own rally blocks further rallies until its cooldown."""
        now = NEXT_HUNT_START + 60
        seq = [now + i for i in range(7)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=self._clock(*seq)),
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
            patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", return_value=420) as call_rally,
            patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=None) as join,
        ):
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        call_rally.assert_called_once_with(SESSION)
        join.assert_called_once_with(SESSION, 1)

    def test_own_rally_retried_after_failure(self):
        """A failed own rally is retried after a short wait."""
        now = NEXT_HUNT_START + 60
        seq = [now + i for i in range(31)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=self._clock(*seq)),
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
            patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", side_effect=[None, 420]) as call_rally,
            patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=None) as join,
        ):
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        self.assertEqual(call_rally.call_count, 2)
        join.assert_called_once_with(SESSION, 1)

    def test_own_rally_skipped_when_window_almost_over(self):
        """An own rally is not called when the hunt would end before it prepares."""
        now = NEXT_HUNT_START + 60
        seq = [now + i for i in range(9)]
        with (
            patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=self._clock(*seq)),
            patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
            patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
            patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
            patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True),
            patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
            patch.object(SESSION.runtime.stop_signal, "wait", return_value=False),
            patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", return_value=420) as call_rally,
            patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=None) as join,
        ):
            end = NEXT_HUNT_START + 6 * 60  # window ends 6 minutes after the start
            result = _bear_trap_prepare_and_join(SESSION, end)

        self.assertTrue(result)
        call_rally.assert_not_called()
        join.assert_called_once_with(SESSION, 1)



if __name__ == "__main__":
    unittest.main()
