"""Shared helpers and lightweight boundary doubles for the test suite."""

import subprocess
from unittest.mock import MagicMock, patch

from wosutil.runtime import AutomationRuntime, InstanceSession
from wosutil.tool.tasks.task_model import TaskResult, TaskSpec, TaskState


def make_session(index=0, backend=None, stop_signal=None):
    """Build an instance session with a lightweight stub backend by default."""
    if backend is None:
        backend = MagicMock()
        backend.get_serial.side_effect = lambda instance_index: f"serial-{instance_index}"
    runtime = AutomationRuntime(backend) if stop_signal is None else AutomationRuntime(backend, stop_signal=stop_signal)
    return InstanceSession(index, runtime)


class FakeBackend:
    """Lightweight emulator backend double for controller, service and runtime tests."""

    def __init__(self, warnings=None, start_result=True, instances=None, serial=None):
        """Configure the stub's ADB warnings, launch outcome and instance list."""
        self.warnings = list(warnings or [])
        self.start_result = start_result
        self.instances = list(instances) if instances is not None else [{"index": 0, "name": "MuMu-0"}]
        self.serial = serial
        self.start_calls = 0
        self.stop_calls = 0
        self.adb_checks = 0
        self.started = []
        self.stopped = []
        self.adb = MagicMock()

    def check_adb_access(self):
        """Count the check and return the configured warnings."""
        self.adb_checks += 1
        return list(self.warnings)

    def get_instances(self):
        """Return the configured instance list."""
        return list(self.instances)

    def start_instance(self, index):
        """Record a start and return the configured result."""
        self.start_calls += 1
        self.started.append(index)
        return self.start_result

    def stop_instance(self, index):
        """Record a stop."""
        self.stop_calls += 1
        self.stopped.append(index)
        return True

    def get_serial(self, index):
        """Return the configured serial, or a stable per-instance default."""
        return self.serial if self.serial is not None else f"serial-{index}"


def make_spec(task_id, name=None, priority=1, reschedule_seconds=60, function=None, run_after=None):
    """Build a TaskSpec for tests."""
    return TaskSpec(
        id=task_id,
        name=task_id if name is None else name,
        description="",
        function=function or (lambda session: TaskResult(True)),
        priority=priority,
        reschedule_seconds=reschedule_seconds,
        category="test",
        run_after=run_after,
    )


def make_task_state(spec, next_run_time=0.0, reschedule_seconds=None):
    """Build a TaskState for the given spec."""
    return TaskState(
        spec=spec,
        next_run_time=next_run_time,
        reschedule_seconds=spec.reschedule_seconds if reschedule_seconds is None else reschedule_seconds,
    )


def start_patches(case, *patch_targets):
    """Patch the given unittest targets and stop them when the test finishes.

    Targets may be dotted strings or already-built patch objects. The started
    mocks are returned in the same order.
    """
    patchers = [patch(target) if isinstance(target, str) else target for target in patch_targets]
    mocks = [patcher.start() for patcher in patchers]
    case.addCleanup(lambda: [patcher.stop() for patcher in reversed(patchers)])
    return mocks


class FakeClock:
    """Deterministic time.time replacement backed by queued values.

    Once the queue is exhausted it jumps far forward so polling loops end
    immediately instead of spinning.
    """

    def __init__(self, *values, fallback_jump=999999):
        """Store the queued timestamps and the final jump offset."""
        self._values = list(values)
        self._index = 0
        self._fallback_jump = fallback_jump

    def __call__(self):
        """Return the next queued timestamp, then the far-future value."""
        if self._index < len(self._values):
            value = self._values[self._index]
            self._index += 1
            return value
        if self._values:
            return self._values[-1] + self._fallback_jump
        return float(self._fallback_jump)


def completed_process(returncode=0, stdout="", stderr=""):
    """Build a subprocess.CompletedProcess for ADB doubles."""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)
