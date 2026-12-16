"""Typed task model shared by task definitions, scheduling and automation."""

from collections.abc import Callable
from dataclasses import dataclass

from wosutil.runtime import InstanceSession


@dataclass(frozen=True)
class TaskResult:
    """Outcome of executing a task."""

    ok: bool
    reschedule_seconds: float | None = None


@dataclass
class TaskSpec:
    """Static catalog entry of an automation task."""

    id: str
    name: str
    description: str
    function: Callable[[InstanceSession], TaskResult]
    priority: int
    reschedule_seconds: float
    category: str
    run_after: str | None = None


@dataclass
class TaskState:
    """Runtime scheduling state of a task."""

    spec: TaskSpec
    next_run_time: float
    reschedule_seconds: float
