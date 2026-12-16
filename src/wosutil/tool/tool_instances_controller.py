"""Multi-instance tool controller.

Runs the selected profiles across emulator instances. Each instance is a
worker thread; a lightweight scheduler starts the instances whose next task is
close and lets them close the emulator while they wait for a distant one, so
the emulator limit is never exceeded and no manual queue maintenance is
needed.
"""

import threading
import time
from contextlib import suppress
from dataclasses import dataclass, field

from wosutil.config import WHITEOUT_PACKAGE
from wosutil.emulator.emulator_manager import (
    check_emulator_health,
    force_restart_emulator,
    is_wos_installed,
    verify_adb_connected,
)
from wosutil.preferences import get_remember_schedule
from wosutil.runtime import AutomationRuntime, InstanceSession
from wosutil.stop import ToolStopped
from wosutil.tool.tasks.task_model import TaskState
from wosutil.tool.tasks.task_schedule import (
    build_task_state,
    load_saved_tasks,
    load_task_schedule,
    save_task_schedule,
    snapshot_instance_schedule,
)
from wosutil.tool.utc_time import sync_utc_time
from wosutil.utils import instance_log_context, retry_operation, safe_int

# Tasks whose run times are closer than this are considered the same time
# window: when both are due (or become due within the window), the priority
# order wins instead of the task that was read a second earlier.
TASK_GROUPING_WINDOW_SECONDS = 5.0

# Seconds before a scheduled task when its instance is launched so the
# emulator and the game are ready by the time the task runs.
TASK_STARTUP_WINDOW_SECONDS = 60

# A running instance keeps its emulator open when the next task is closer
# than this; otherwise the emulator is closed to free the slot.
INSTANCE_KEEPALIVE_WINDOW_SECONDS = 120

# Seconds an instance waits before being retried after exhausting its
# consecutive launch attempts. The retry is delayed instead of being dropped
# so transient emulator/hypervisor failures recover without a full restart.
RETRY_COOLDOWN_SECONDS = 600

# Default number of emulators opened at the same time.
DEFAULT_MAX_INSTANCES = 2


@dataclass
class InstanceState:
    """Runtime scheduling state of one instance."""

    profile_name: str
    tasks: list[TaskState] = field(default_factory=list)
    current_task_name: str | None = None
    opening: bool = False


@dataclass
class InstanceRuntime:
    """Everything the controller needs to track for one selected instance."""

    state: InstanceState
    thread: threading.Thread | None = None
    launch_attempts: int = 0
    retry_blocked_until: float = 0.0
    aborted: bool = False
    session: InstanceSession | None = None

    @property
    def is_active(self):
        """Return True while a worker owns the instance slot."""
        return self.thread is not None


def pick_scheduled_task(task_state: list[TaskState], now: float):
    """Choose the task to run or wait for, grouping close run times.

    Tasks aimed at the same instant (e.g. several events scheduled for 00:00
    UTC) can end up with run times a second or two apart because of timer
    reading noise. This helper prefers the higher-priority task of the
    window: when a task is already due, the highest-priority task due within
    TASK_GROUPING_WINDOW_SECONDS ahead is returned instead, and the caller
    waits (at most the window) for it. Ties on priority keep the earliest
    time order.

    Args:
        task_state (list): Running task states.
        now (float): Current timestamp.

    Returns:
        tuple: (task, wait_until). When the task must run right now,
        ``wait_until`` is None. When the caller must wait, ``wait_until`` is
        the timestamp the returned task becomes due. (None, None) when no
        task is scheduled.
    """
    due = [t for t in task_state if t.next_run_time <= now]
    if not due:
        future = [t for t in task_state if t.next_run_time > now]
        if not future:
            return None, None
        earliest = min(future, key=lambda t: t.next_run_time)
        return earliest, earliest.next_run_time
    best = min(due, key=lambda t: t.spec.priority)
    higher_future = [t for t in task_state if t.next_run_time > now and t.next_run_time <= now + TASK_GROUPING_WINDOW_SECONDS and t.spec.priority < best.spec.priority]
    if not higher_future:
        return best, None
    target = min(higher_future, key=lambda t: (t.spec.priority, t.next_run_time))
    return target, target.next_run_time


class MultiInstanceToolController:
    """Run the selected profiles across emulator instances."""

    def __init__(self, log_message, task_definitions, runtime: AutomationRuntime, profiles, dialog_queue=None):
        """Initialize the controller.

        Args:
            log_message: Logging function.
            task_definitions (dict): Task definitions.
            runtime (AutomationRuntime): Shared automation runtime that owns
                the active emulator backend and its ADB state.
            profiles (dict): Task profiles (name -> task ids).
            dialog_queue (queue.Queue, optional): Queue where worker threads
                push (title, text) pairs the GUI must show as dialogs.
        """
        self.log_message = log_message
        self.task_definitions = task_definitions
        self.runtime = runtime
        self.profiles = profiles
        self.dialog_queue = dialog_queue

        self.max_launch_attempts = 3
        # Seconds between emulator health probes while tasks run.
        self.health_check_interval = 60
        self.tool_running = False
        self.tool_should_stop = runtime.stop_signal

        self._state_lock = threading.RLock()
        self._schedule_lock = threading.Lock()

        self.instances: dict[int, InstanceRuntime] = {}
        self._max_instances = DEFAULT_MAX_INSTANCES
        self._task_schedule = None

    # --- Public state used by the GUI ---

    def set_backend(self, backend):
        """Replace the emulator backend and discard per-instance session state.

        Sessions created for the previous backend must not be reused with the
        new emulator: their cached clock/Bear Hunt state is cleared and they are
        dropped so the next worker creates a fresh session.
        """
        with self._state_lock:
            for instance_runtime in self.instances.values():
                if instance_runtime.session is not None:
                    instance_runtime.session.clear_cached_times()
                instance_runtime.session = None
        self.runtime.set_backend(backend)

    def set_max_instances(self, value):
        """Set the maximum number of simultaneously open emulators."""
        with self._state_lock:
            self._max_instances = max(1, safe_int(value, DEFAULT_MAX_INSTANCES))

    def state_for(self, index):
        """Return the scheduling state of an instance (None when not selected)."""
        with self._state_lock:
            runtime = self.instances.get(index)
            return runtime.state if runtime else None

    def is_active(self, index):
        """Return True when the instance has a running worker."""
        with self._state_lock:
            runtime = self.instances.get(index)
            return runtime.is_active if runtime else False

    def is_aborted(self, index):
        """Return True when the instance was permanently aborted (game missing)."""
        with self._state_lock:
            runtime = self.instances.get(index)
            return runtime.aborted if runtime else False

    def retry_seconds_remaining(self, index, now=None):
        """Return the seconds the instance is paused before its next retry."""
        now = time.time() if now is None else now
        with self._state_lock:
            runtime = self.instances.get(index)
            return max(0.0, runtime.retry_blocked_until - now) if runtime else 0.0

    def pending_position(self, index):
        """Return the 1-based start order of a waiting instance (None if absent)."""
        with self._state_lock:
            pending = [(next_run, idx) for idx, next_run in self._pending_instances_locked() if next_run is not None]
        pending.sort()
        for position, (_next_run, idx) in enumerate(pending, start=1):
            if idx == index:
                return position
        return None

    # --- Tool lifecycle ---

    def start_tool(self, selection, adb_checked=False):
        """Start the automation tool.

        Args:
            selection: Iterable of ``(instance_index, profile_name)`` pairs the
                caller wants to run. The GUI builds it from its checkboxes; a
                CLI can pass plain data.
            adb_checked: True when the caller already ran
                ``backend.check_adb_access()`` so it is not queried twice.

        Returns:
            bool: True if the tool started, False if it was rejected (already
            running, previous session still stopping, or ADB blocked).
        """
        with self._state_lock:
            if self.tool_running:
                self.log_message("The tool is already running.", level="warning")
                return False
            self._forget_dead_threads_locked()
            if any(runtime.thread is not None for runtime in self.instances.values()):
                self.log_message("The previous tool session is still stopping. Try again in a moment.", level="warning")
                return False
            self.tool_running = True
            self.instances.clear()

        self.tool_should_stop.clear()

        if not adb_checked:
            adb_warnings = self.runtime.backend.check_adb_access()
            if adb_warnings:
                for warning in adb_warnings:
                    self.log_message(warning, level="error")
                self.log_message("Tool start aborted: ADB access to the emulator is blocked. Fix the error above and press Start again.", level="error")
                with self._state_lock:
                    self.tool_running = False
                return False

        # The schedule memory keeps pending tasks between sessions; without it
        # every task starts due right away.
        self._task_schedule = load_task_schedule() if get_remember_schedule() else None
        now = time.time()
        with self._state_lock:
            for index, profile_name in selection:
                saved_tasks = load_saved_tasks(self._task_schedule, index) if self._task_schedule is not None else {}
                tasks = self._build_tasks(profile_name, saved_tasks, now)
                self.instances[index] = InstanceRuntime(state=InstanceState(profile_name=profile_name, tasks=tasks))

        if self._task_schedule is not None and self.instances:
            self._persist_schedules()
        self.launch_due_instances()
        return True

    def stop_tool(self):
        """Stop the tool, close the emulators and wait for the workers."""
        with self._state_lock:
            self.tool_running = False
            self.tool_should_stop.set()
            runtimes = list(self.instances.items())

        for idx, runtime in runtimes:
            if runtime.thread is not None:
                self.log_message(f"Closing emulator of instance {idx} while stopping the tool...", "info")
                self._close_instance(idx)

        for _idx, runtime in runtimes:
            if runtime.thread is not None and runtime.thread.is_alive():
                runtime.thread.join(timeout=5.0)

        with self._state_lock:
            live = {idx: runtime for idx, runtime in self.instances.items() if runtime.thread is not None and runtime.thread.is_alive()}
            self.instances = live

        if live:
            self.log_message(f"Tool stop requested, but {len(live)} worker thread(s) are still finishing.", level="warning")
        self.log_message("Tool stopped and resources cleaned up", level="info")

    # --- Scheduler ---

    def launch_due_instances(self):
        """Start the selected instances whose next task is close, up to the limit.

        The emulator limit is honored by only starting as many workers as free
        slots exist. Callers invoke this periodically (the GUI calls it once per
        second); it does not block and returns immediately when nothing is due.
        """
        if not self.tool_running:
            return
        if self.tool_should_stop.is_set():
            return
        to_start = []
        with self._state_lock:
            self._forget_dead_threads_locked()
            free_slots = self._max_instances - sum(1 for runtime in self.instances.values() if runtime.is_active)
            if free_slots <= 0:
                return
            now = time.time()
            due = []
            for idx, runtime in self.instances.items():
                if runtime.is_active or runtime.aborted:
                    continue
                if now < runtime.retry_blocked_until:
                    continue
                next_run = self._next_run_time(runtime)
                if next_run is None or next_run - now > TASK_STARTUP_WINDOW_SECONDS:
                    continue
                due.append((next_run, idx))
            due.sort()
            for _next_run, idx in due[:free_slots]:
                thread = threading.Thread(target=self._run_instance, args=(idx,), daemon=True, name=f"Instance-{idx}")
                self.instances[idx].thread = thread
                to_start.append(thread)
        for thread in to_start:
            thread.start()

    def _forget_dead_threads_locked(self):
        """Clear thread references left by workers that already exited."""
        for runtime in self.instances.values():
            if runtime.thread is not None and not runtime.thread.is_alive():
                runtime.thread = None

    def _pending_instances_locked(self):
        """Yield ``(index, next_run_time)`` of instances that can be started.

        The caller must hold ``_state_lock``.
        """
        now = time.time()
        for idx, runtime in self.instances.items():
            if runtime.is_active or runtime.aborted:
                continue
            if now < runtime.retry_blocked_until:
                continue
            yield idx, self._next_run_time(runtime)

    def _next_run_time(self, runtime):
        """Return the earliest scheduled time of an instance (None without tasks).

        The caller must hold ``_state_lock``.
        """
        return min((task.next_run_time for task in runtime.state.tasks), default=None)

    def _build_tasks(self, profile_name, saved_tasks, now):
        """Build the runtime task list of a profile, applying a saved schedule."""
        task_names = self.profiles.get(profile_name, [])
        task_specs = sorted((self.task_definitions[name] for name in task_names if name in self.task_definitions), key=lambda task: task.priority)
        return build_task_state(task_specs, saved_tasks or {}, now)

    # --- Worker ---

    def _session_for(self, index):
        """Return the per-instance session, creating it on first use."""
        with self._state_lock:
            runtime = self.instances.get(index)
            if runtime is None:
                return None
            if runtime.session is None:
                runtime.session = InstanceSession(index, self.runtime)
            return runtime.session

    def _run_instance(self, index):
        """Run one instance worker, always releasing its slot afterwards."""
        with instance_log_context(index):
            try:
                session = self._session_for(index)
                if session is not None:
                    self._instance_worker(session)
            except ToolStopped:
                self.log_message(f"Tool stopped while working on instance {index}.", "info")
            except Exception as e:
                self.log_message(f"Error in instance {index}: {e}", "error")
                self._record_launch_failure(index)
            finally:
                with self._state_lock:
                    runtime = self.instances.get(index)
                    if runtime is not None:
                        runtime.state.opening = False
                        runtime.state.current_task_name = None
                # Close the emulator before releasing the slot: the scheduler
                # must never start a new worker on the same instance while the
                # previous one is still shutting it down. A stop request is
                # handled by stop_tool().
                if not self.tool_should_stop.is_set():
                    self._close_instance(index)
                self._release_slot(index, threading.current_thread())

    def _instance_worker(self, session):
        """Open the instance, prepare the game and run its task loop."""
        with self._state_lock:
            runtime = self.instances.get(session.index)
        if runtime is None:
            return
        state = runtime.state
        state.opening = True
        state.current_task_name = None

        if not self._open_instance(session):
            return
        if not self._prepare_game(session, state):
            return
        self._run_task_loop(session, state)

    def _open_instance(self, session):
        """Start the emulator and make sure ADB and the game are reachable."""
        index = session.index
        if self.tool_should_stop.is_set():
            return False
        self._forget_adb_verification(index)
        if not session.backend.start_instance(index):
            self._record_launch_failure(index)
            return False
        if self.tool_should_stop.is_set():
            return False

        if not verify_adb_connected(session):
            self.log_message(f"Could not connect ADB to instance {index}. Restarting the emulator...", "error")
            if not force_restart_emulator(session) or not verify_adb_connected(session):
                self.log_message(f"ADB connection still failed after restart for instance {index}.", "error")
                self._record_launch_failure(index)
                return False

        # The game missing is a permanent condition: closing/restarting the
        # emulator can never fix it, so abort this instance instead of looping.
        if not is_wos_installed(session):
            self._abort_instance(index)
            return False
        return True

    def _prepare_game(self, session, state):
        """Launch the game, sync its clock and reconcile the task schedule."""
        index = session.index
        from wosutil.tool.tasks.navigation import launch_and_reach_city_screen

        if not retry_operation(lambda: launch_and_reach_city_screen(session), max_attempts=3, delay=5.0, retry_on_false=True):
            self.log_message(f"Could not launch the game on instance {index}.", "error")
            self._record_launch_failure(index)
            return False

        with self._state_lock:
            runtime = self.instances.get(index)
            if runtime is not None:
                runtime.launch_attempts = 0
        state.opening = False

        if self.tool_should_stop.is_set():
            return False

        # The game clock is the first thing to sync every time an instance is
        # opened: several tasks reschedule to 00:00 UTC.
        try:
            sync_utc_time(session)
        except Exception as e:
            self.log_message(f"Error syncing the game UTC clock on instance {index}: {e}", "error")

        from wosutil.tool.tasks.tasks.bear_trap import reconcile_bear_trap_schedule

        if state.tasks and reconcile_bear_trap_schedule(session, state.tasks):
            self._persist_schedules()
        return True

    def _run_task_loop(self, session, state):
        """Run the scheduled tasks of one instance until it is idle or stopped."""
        index = session.index
        last_health_check = time.time()
        while not self.tool_should_stop.is_set():
            now = time.time()

            if now - last_health_check > self.health_check_interval:
                if not check_emulator_health(session):
                    self.log_message(f"Emulator instance {index} appears to be hanging. Attempting restart...", "warning")
                    if force_restart_emulator(session) and retry_operation(lambda: verify_adb_connected(session), max_attempts=3, delay=2.0, retry_on_false=True):
                        self.log_message(f"Emulator instance {index} restarted successfully during operation.", "success")
                    else:
                        self.log_message(f"Could not recover emulator instance {index}.", "error")
                        self._record_launch_failure(index)
                        return
                last_health_check = now

            next_task, wait_until = pick_scheduled_task(state.tasks, now)
            if next_task is None:
                self.log_message(f"No tasks scheduled for profile '{state.profile_name}' on instance {index}.", "info")
                return
            if wait_until is not None:
                if wait_until - now > INSTANCE_KEEPALIVE_WINDOW_SECONDS:
                    self.log_message(
                        f"The next task for instance {index} is more than {INSTANCE_KEEPALIVE_WINDOW_SECONDS} seconds away. Closing the emulator and freeing the slot.",
                        "info",
                    )
                    return
                state.current_task_name = None
                self.tool_should_stop.wait(timeout=min(max(1, int(wait_until - now)), 10))
                continue

            task = next_task
            state.current_task_name = task.spec.name
            self.log_message(f"Executing task '{state.current_task_name}' on instance {index}...", "info")
            try:
                result = task.spec.function(session)
                if result.reschedule_seconds is not None and result.reschedule_seconds > 0:
                    task.reschedule_seconds = result.reschedule_seconds
                if result.ok:
                    self.log_message(f"Task '{state.current_task_name}' completed successfully on instance {index}.", "success")
                else:
                    self.log_message(f"Task '{state.current_task_name}' failed on instance {index}.", "warning")
            except ToolStopped:
                raise
            except Exception as e:
                self.log_message(f"Exception while running task '{state.current_task_name}' on instance {index}: {e}", "error")
            task.next_run_time = time.time() + task.reschedule_seconds
            # Tasks configured to run right after this one are due immediately
            # (the loop is serial per instance).
            for other in state.tasks:
                if other.spec.run_after == task.spec.id:
                    other.next_run_time = time.time()
            state.current_task_name = None
            self._persist_schedules()
            self.tool_should_stop.wait(timeout=2)

        self.log_message(f"Task cycle finished for instance {index}.", "info")

    def _abort_instance(self, index):
        """Permanently abort an instance whose game is not installed."""
        with self._state_lock:
            runtime = self.instances.get(index)
            if runtime is not None:
                runtime.aborted = True
        message = (
            f"Whiteout Survival ({WHITEOUT_PACKAGE}) is not installed on instance {index}. "
            "Install the game on this instance (e.g. from the emulator's app store or Google Play) "
            "and press Start again. The instance will not be retried automatically."
        )
        self.log_message(message, "error")
        if self.dialog_queue is not None:
            self.dialog_queue.put(("Game not installed", message))

    def _record_launch_failure(self, index):
        """Count a launch failure and pause the instance after repeated ones."""
        paused = False
        with self._state_lock:
            runtime = self.instances.get(index)
            if runtime is None:
                return
            runtime.launch_attempts += 1
            if runtime.launch_attempts >= self.max_launch_attempts:
                runtime.retry_blocked_until = time.time() + RETRY_COOLDOWN_SECONDS
                runtime.launch_attempts = 0
                paused = True
        if paused:
            self.log_message(
                f"Instance {index} has failed {self.max_launch_attempts} consecutive startup attempts. Pausing it for {RETRY_COOLDOWN_SECONDS // 60} minutes before retrying.",
                level="error",
            )

    def _forget_adb_verification(self, index):
        """Discard the cached ADB verification of an instance, if resolvable."""
        with suppress(Exception):
            self.runtime.invalidate_adb_verification(self.runtime.get_serial(index))

    def _close_instance(self, index):
        """Close an emulator instance, logging (but not raising) failures."""
        self._forget_adb_verification(index)
        try:
            self.runtime.backend.stop_instance(index)
        except Exception as e:
            self.log_message(f"Error closing emulator instance {index}: {e}", "error")

    def _release_slot(self, index, thread):
        """Release the instance slot only when it still belongs to this worker."""
        with self._state_lock:
            runtime = self.instances.get(index)
            if runtime is not None and runtime.thread is thread:
                runtime.thread = None

    # --- Schedule persistence ---

    def _persist_schedules(self):
        """Persist the running task schedule of every selected instance.

        Only active when the schedule memory is enabled and at least one
        instance is selected (an empty selection must never wipe the saved
        schedule). Only the tasks of the selected instances are updated;
        entries of tasks that are not in the current profile are kept so they
        can be resumed later.
        """
        if self._task_schedule is None:
            return
        with self._state_lock:
            selected = [(idx, runtime.state.tasks) for idx, runtime in self.instances.items()]
        if not selected:
            return
        with self._schedule_lock:
            for idx, tasks in selected:
                instance_entry = self._task_schedule.setdefault(str(idx), {})
                instance_entry.update(snapshot_instance_schedule(tasks))
            if not save_task_schedule(self._task_schedule):
                self.log_message("Error saving the task schedule.", level="error")
