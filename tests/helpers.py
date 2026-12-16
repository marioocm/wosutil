"""Shared helpers for building runtime/session objects in tests."""

from unittest.mock import MagicMock

from wosutil.runtime import AutomationRuntime, InstanceSession


def make_session(index=0, backend=None, stop_signal=None):
    """Build an instance session with a lightweight stub backend by default."""
    if backend is None:
        backend = MagicMock()
        backend.get_serial.side_effect = lambda instance_index: f"serial-{instance_index}"
    runtime = AutomationRuntime(backend) if stop_signal is None else AutomationRuntime(backend, stop_signal=stop_signal)
    return InstanceSession(index, runtime)
