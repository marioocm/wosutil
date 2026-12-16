"""Task schedule persistence module.

Persists the per-instance task schedule (next run time and last measured
reschedule) so pending tasks can be resumed after the tool or the computer
restarts, instead of re-scheduling every task to run at startup.

The schedule is keyed by instance and task id (not by profile): when the user
switches the profile of an instance, the tasks that exist in both profiles
keep their remembered schedule and only the new ones start from scratch.
"""

import math
import time

from wosutil.config import TASK_SCHEDULE_FILE
from wosutil.tool.tasks.task_model import TaskSpec, TaskState
from wosutil.utils import load_json_file, save_json_file


def _is_finite_number(value):
    """Return whether a value is a real, finite schedule number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_task_schedule():
    """Load the persisted per-instance task schedule.

    Returns:
        dict: Schedule keyed by instance index -> task id.
    """
    schedule = load_json_file(TASK_SCHEDULE_FILE, default_value={})
    if not isinstance(schedule, dict):
        return {}
    return schedule


def save_task_schedule(schedule):
    """Persist the task schedule to the JSON file.

    Args:
        schedule (dict): Schedule keyed by instance index -> task id.

    Returns:
        bool: True if saved successfully.
    """
    return save_json_file(TASK_SCHEDULE_FILE, schedule)


def load_saved_tasks(schedule, instance_index):
    """Return the saved tasks of one instance.

    Entries without a valid ``next_run_time`` are ignored so corrupted or
    outdated data never produces an unexpected schedule.

    Args:
        schedule (dict): The full task schedule.
        instance_index (int): Emulator instance index.

    Returns:
        dict: Mapping of task id -> {"next_run_time", "reschedule_seconds"}.
    """
    instance_entry = schedule.get(str(instance_index))
    if not isinstance(instance_entry, dict):
        return {}
    return {task_id: entry for task_id, entry in instance_entry.items() if isinstance(entry, dict) and _is_finite_number(entry.get("next_run_time"))}


def build_task_state(sorted_task_defs: list[TaskSpec], saved_tasks, now=None) -> list[TaskState]:
    """Build the running task state applying the saved schedule.

    Tasks with a saved ``next_run_time`` keep it: a past time means the task
    is due immediately at startup, a future time keeps the remaining wait.
    Tasks without a saved entry fall back to the fresh-start behavior and run
    at startup.

    Args:
        sorted_task_defs (list): Task specs sorted by priority.
        saved_tasks (dict): Saved state from load_saved_tasks.
        now (float, optional): Current timestamp. If None, uses time.time().

    Returns:
        list: Task states with their next run time and active reschedule.
    """
    now = now if _is_finite_number(now) else time.time()
    tasks = []
    for task_spec in sorted_task_defs:
        reschedule_seconds = task_spec.reschedule_seconds
        saved = saved_tasks.get(task_spec.id)
        if saved and _is_finite_number(saved.get("next_run_time")):
            next_run_time = float(saved["next_run_time"])
            saved_reschedule = saved.get("reschedule_seconds")
            if _is_finite_number(saved_reschedule) and saved_reschedule > 0:
                reschedule_seconds = float(saved_reschedule)
        else:
            next_run_time = now
        tasks.append(TaskState(spec=task_spec, next_run_time=next_run_time, reschedule_seconds=reschedule_seconds))
    return tasks


def snapshot_instance_schedule(tasks: list[TaskState]):
    """Serialize the running task state to the persisted format.

    Args:
        tasks (list): Running task states.

    Returns:
        dict: Mapping of task id -> {"next_run_time", "reschedule_seconds"}.
    """
    snapshot = {}
    for task in tasks:
        task_id = task.spec.id
        if not isinstance(task_id, str) or not task_id:
            continue
        next_run_time = task.next_run_time
        if not _is_finite_number(next_run_time):
            next_run_time = time.time()
        reschedule_seconds = task.reschedule_seconds
        if not _is_finite_number(reschedule_seconds) or reschedule_seconds <= 0:
            reschedule_seconds = 3600
        snapshot[task_id] = {
            "next_run_time": next_run_time,
            "reschedule_seconds": reschedule_seconds,
        }
    return snapshot
