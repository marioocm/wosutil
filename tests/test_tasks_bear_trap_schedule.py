"""Unit tests for Bear Hunt schedule reconciliation and the bear trap task."""

import calendar
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from tests.helpers import FakeClock, make_session, make_spec, make_task_state, start_patches
from wosutil.tool.tasks.task_model import TaskResult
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
    return make_task_state(make_spec(task_id, priority=0), next_run_time)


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

    def setUp(self):
        """Stub the cached Bear Hunt schedule."""
        self.get_hunts = start_patches(self, "wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times")[0]
        self.get_hunts.return_value = [NEXT_HUNT]

    @staticmethod
    def _tasks(next_run_time):
        return [_task_state("play_bear_trap", next_run_time)]

    def test_stale_future_schedule_moves_to_next_hunt_prep(self):
        """A saved date beyond the next known hunt is brought forward."""
        now = NEXT_HUNT_START - 24 * 60 * 60
        tasks = self._tasks(NEXT_HUNT_START + 30 * 24 * 60 * 60)
        moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertTrue(moved)
        self.assertEqual(tasks[0].next_run_time, NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS)

    def test_saved_time_before_next_hunt_is_kept(self):
        """A retry earlier than the hunt preparation is not postponed."""
        now = NEXT_HUNT_START - 24 * 60 * 60
        saved = now + 3600
        tasks = self._tasks(saved)
        moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertFalse(moved)
        self.assertEqual(tasks[0].next_run_time, saved)

    def test_in_progress_hunt_moves_task_to_now(self):
        """A hunt already in its attack window makes the task run immediately."""
        now = NEXT_HUNT_START + 10 * 60
        tasks = self._tasks(NEXT_HUNT_START + 30 * 24 * 60 * 60)
        moved = reconcile_bear_trap_schedule(SESSION, tasks, now=now)
        self.assertTrue(moved)
        self.assertEqual(tasks[0].next_run_time, now)

    def test_no_hunt_keeps_saved_schedule(self):
        """Without a fresh hunt time the saved schedule is left untouched."""
        self.get_hunts.return_value = []
        saved = NEXT_HUNT_START + 30 * 24 * 60 * 60
        tasks = self._tasks(saved)
        moved = reconcile_bear_trap_schedule(SESSION, tasks, now=NEXT_HUNT_START)
        self.assertFalse(moved)
        self.assertEqual(tasks[0].next_run_time, saved)

    def test_task_not_in_profile_is_ignored(self):
        """Profiles without the bear trap task keep their schedule untouched."""
        moved = reconcile_bear_trap_schedule(SESSION, [_task_state("claim_mail", 0)], now=NEXT_HUNT_START)
        self.assertFalse(moved)


@contextmanager
def _play_env(run_at, hunts, prepare_result=True):
    """Stub the clock, cached hunts, sync and preparation of play_bear_trap."""
    hunt_values = iter(hunts)
    with (
        patch("wosutil.tool.tasks.tasks.bear_trap.time.time", return_value=run_at),
        patch("wosutil.tool.tasks.tasks.bear_trap.get_cached_bear_hunt_times", side_effect=lambda session: next(hunt_values)) as get_hunts,
        patch("wosutil.tool.tasks.tasks.bear_trap.sync_utc_time", return_value=True) as sync,
        patch("wosutil.tool.tasks.tasks.bear_trap._bear_trap_prepare_and_join", return_value=prepare_result) as prepare,
    ):
        yield get_hunts, sync, prepare


class TestPlayBearTrapScheduling(unittest.TestCase):
    """Test the bear trap scheduling around the Bear Hunt."""

    def test_schedules_preparation_before_next_hunt(self):
        """A task run long before the hunt refreshes the schedule and reschedules for T-5 minutes."""
        run_at = NEXT_HUNT_START - 24 * 60 * 60
        with _play_env(run_at, [[NEXT_HUNT], [NEXT_HUNT]], prepare_result=True) as (get_hunts, sync, prepare):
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
        with _play_env(run_at, [[NEXT_HUNT], [next_hunt]]) as (_get_hunts, sync, prepare):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, next_hunt_start - BEAR_TRAP_PREP_SECONDS - run_at))
        prepare.assert_called_once_with(SESSION, end=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)
        sync.assert_called_once_with(SESSION)

    def test_skips_without_schedule(self):
        """Without any hunt seen in the task list the task never attacks, it only retries."""
        with _play_env(NEXT_HUNT_START, [[], []]) as (_get_hunts, sync, prepare):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS))
        prepare.assert_not_called()
        self.assertEqual(sync.call_count, 1)

    def test_retries_when_only_ended_hunts_known(self):
        """Known hunts that all ended reschedule for a later retry instead of running."""
        with _play_env(NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS, [[NEXT_HUNT], [NEXT_HUNT]]) as (_get_hunts, sync, prepare):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS))
        sync.assert_called_once_with(SESSION)
        prepare.assert_not_called()

    def test_failed_preparation_retries_instead_of_default_schedule(self):
        """A failed preparation re-polls the task list instead of falling back to a blind default."""
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        with _play_env(run_at, [[NEXT_HUNT]], prepare_result=False) as (_get_hunts, _sync, prepare):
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
        with _play_env(run_at, [[later_hunt], [NEXT_HUNT], [next_hunt]]) as (get_hunts, sync, prepare):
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
        with _play_env(run_at, [[NEXT_HUNT], [next_hunt]]) as (_get_hunts, sync, prepare):
            result = play_bear_trap(SESSION)

        self.assertEqual(result, TaskResult(True, next_hunt_start - BEAR_TRAP_PREP_SECONDS - run_at))
        sync.assert_called_once_with(SESSION)
        prepare.assert_called_once_with(SESSION, end=NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)


@contextmanager
def _prepare_env(clock_values, *, call_result=420, call_side_effect=None, join_result=None):
    """Stub the world, pet skills, clock and rally actions of the preparation window."""
    with (
        patch("wosutil.tool.tasks.tasks.bear_trap.time.time", side_effect=FakeClock(*clock_values)),
        patch("wosutil.tool.tasks.tasks.bear_trap.ensure_world_screen", return_value=True),
        patch("wosutil.tool.tasks.tasks.bear_trap.take_screenshot", return_value="/tmp/shot.png"),
        patch("wosutil.tool.tasks.tasks.bear_trap.delete_temp_screenshot"),
        patch("wosutil.tool.tasks.tasks.bear_trap.find_text_center_on_screen", return_value=(False, None)),
        patch("wosutil.tool.tasks.tasks.bear_trap.activate_battle_pet_skills", return_value=True) as activate,
        patch("wosutil.tool.tasks.tasks.bear_trap.get_bear_trap_marches", return_value=[1]),
        patch.object(SESSION.runtime.stop_signal, "wait", return_value=False) as stop_wait,
        patch("wosutil.tool.tasks.tasks.bear_trap.call_bear_rally", return_value=call_result, side_effect=call_side_effect) as call_rally,
        patch("wosutil.tool.tasks.tasks.bear_trap.join_bear_rally", return_value=join_result) as join,
    ):
        yield SimpleNamespace(activate=activate, stop_wait=stop_wait, call_rally=call_rally, join=join)


class TestBearTrapPrepareAndJoin(unittest.TestCase):
    """Test the preparation + join window of the bear trap task."""

    def test_waits_inside_until_window_start(self):
        """Firing during preparation waits until the hunt starts before joining."""
        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        seq = [run_at, NEXT_HUNT_START] + [NEXT_HUNT_START + 1 + i for i in range(11)]
        with _prepare_env(seq, call_result=None) as mocks:
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        mocks.activate.assert_called_once_with(SESSION)
        mocks.call_rally.assert_called_once_with(SESSION)
        mocks.join.assert_called_once_with(SESSION, 1)
        mocks.stop_wait.assert_called()

    def test_own_rally_has_priority_and_joins_after_window_start(self):
        """A successful own rally sets the cooldown and the march joins an ally rally."""
        now = NEXT_HUNT_START + 60
        with _prepare_env([now + i for i in range(7)], call_result=420) as mocks:
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        mocks.call_rally.assert_called_once_with(SESSION)
        mocks.join.assert_called_once_with(SESSION, 1)

    def test_own_rally_retried_after_failure(self):
        """A failed own rally is retried after a short wait."""
        now = NEXT_HUNT_START + 60
        with _prepare_env([now + i for i in range(31)], call_side_effect=[None, 420]) as mocks:
            result = _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)

        self.assertTrue(result)
        self.assertEqual(mocks.call_rally.call_count, 2)
        mocks.join.assert_called_once_with(SESSION, 1)

    def test_own_rally_skipped_when_window_almost_over(self):
        """An own rally is not called when the hunt would end before it prepares."""
        now = NEXT_HUNT_START + 60
        with _prepare_env([now + i for i in range(9)], call_result=420) as mocks:
            end = NEXT_HUNT_START + 6 * 60  # window ends 6 minutes after the start
            result = _bear_trap_prepare_and_join(SESSION, end)

        self.assertTrue(result)
        mocks.call_rally.assert_not_called()
        mocks.join.assert_called_once_with(SESSION, 1)

    def test_stop_during_the_window_wait_aborts_the_task(self):
        """Stopping while waiting for the hunt raises instead of reporting failure."""
        from wosutil.stop import ToolStopped

        run_at = NEXT_HUNT_START - BEAR_TRAP_PREP_SECONDS + 60
        with _prepare_env([run_at, NEXT_HUNT_START]) as mocks:
            mocks.stop_wait.return_value = True
            with self.assertRaises(ToolStopped):
                _bear_trap_prepare_and_join(SESSION, NEXT_HUNT_START + BEAR_TRAP_DURATION_SECONDS)


if __name__ == "__main__":
    unittest.main()
