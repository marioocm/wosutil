"""Execution runtime and per-instance session state.

``AutomationRuntime`` owns the mutable state shared by every instance in one
automation run: the active emulator backend, its ADB verification cache and
the ADB server restart lock/rate-limit. ``InstanceSession`` is the lightweight
per-instance context passed through navigation and tasks; it holds the game
clock and Bear Hunt caches that used to live in module globals.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from wosutil.stop import StopSignal, stop_signal

if TYPE_CHECKING:
    from wosutil.emulator.backends import EmulatorBackend

UtcClock = tuple[int, int, int, int, int]


class AutomationRuntime:
    """Mutable state shared by the instances of one automation run."""

    def __init__(self, backend: EmulatorBackend | None = None, stop_signal: StopSignal = stop_signal):
        """Create a runtime for a backend and shared stop signal.

        Args:
            backend: Active emulator backend. When omitted, the MuMu backend is
                created lazily on first use.
            stop_signal: Shared cooperative cancellation signal for the run.
        """
        self._backend = backend
        self.stop_signal = stop_signal
        if backend is not None and hasattr(backend, "stop_signal"):
            backend.stop_signal = self.stop_signal
        self.adb_verified_cache: dict[str, float] = {}
        self.adb_restart_lock = threading.Lock()
        self.last_adb_restart_time = 0.0

    @property
    def backend(self) -> EmulatorBackend:
        """Return the active backend, defaulting to MuMu when none was given."""
        if self._backend is None:
            from wosutil.emulator.backends import MuMuBackend

            backend = MuMuBackend()
            backend.stop_signal = self.stop_signal
            self._backend = backend
        return self._backend

    def set_backend(self, backend: EmulatorBackend | None) -> None:
        """Switch the active backend and discard state tied to the old emulator.

        The cached ADB verifications and the last restart timestamp belong to
        the previous emulator/server and must not skip the first verification
        of the new one.
        """
        if backend is not None and hasattr(backend, "stop_signal"):
            backend.stop_signal = self.stop_signal
        self._backend = backend
        self.adb_verified_cache.clear()
        self.last_adb_restart_time = 0.0

    def get_serial(self, instance_index: int) -> str:
        """Return the ADB serial of an instance on the active backend."""
        return self.backend.get_serial(instance_index)

    def invalidate_adb_verification(self, serial: str) -> None:
        """Forget the cached successful ADB verification of one serial."""
        self.adb_verified_cache.pop(serial, None)


class InstanceSession:
    """Per-instance execution context passed through the automation layer."""

    def __init__(self, index: int, runtime: AutomationRuntime):
        """Bind an instance index to the shared runtime.

        Args:
            index: Emulator instance index.
            runtime: Shared automation runtime.
        """
        self.index = index
        self.runtime = runtime
        self.utc_cache: tuple[UtcClock, float] | None = None
        self.bear_hunt_cache: list[UtcClock] = []

    @property
    def backend(self) -> EmulatorBackend:
        """Return the emulator backend of the runtime this session belongs to."""
        return self.runtime.backend

    def clear_cached_times(self) -> None:
        """Clear the cached game clock and Bear Hunt schedule of this instance."""
        self.utc_cache = None
        self.bear_hunt_cache.clear()
