"""Tests for the headless application service."""

import unittest
from unittest.mock import patch

from wosutil.app.service import WosUtilService
from wosutil.emulator.emulator_manager import set_active_backend
from wosutil.stop import stop_signal
from wosutil.tool.tasks.task_model import TaskResult, TaskSpec

TASKS = {
    "a": TaskSpec(
        id="a",
        name="Task A",
        description="",
        function=lambda instance_index: TaskResult(True),
        priority=1,
        reschedule_seconds=60,
        category="test",
    ),
    "b": TaskSpec(
        id="b",
        name="Task B",
        description="",
        function=lambda instance_index: TaskResult(True),
        priority=0,
        reschedule_seconds=60,
        category="test",
    ),
}


class FakeBackend:
    """Minimal emulator backend stub."""

    def __init__(self, warnings=None):
        """Initialize the stub."""
        self.warnings = list(warnings or [])
        self.started = 0
        self.adb_checks = 0

    def check_adb_access(self):
        """Return the configured ADB warnings."""
        self.adb_checks += 1
        return list(self.warnings)

    def get_instances(self):
        """Return one fake instance."""
        return [{"index": 0, "name": "MuMu-0"}]

    def start_instance(self, index):
        """Record a start."""
        self.started += 1
        return True

    def stop_instance(self, index):
        """Record a stop."""
        return True

    def get_serial(self, index):
        """Return a stable serial."""
        return f"serial-{index}"


class FakeProfileManager:
    """Minimal profile manager stub."""

    def __init__(self):
        """Create the default profile."""
        self.profiles = {"All": ["a"]}

    def save_profiles(self):
        """Pretend the profiles were persisted."""
        return True


class ServiceTestCase(unittest.TestCase):
    """Base case building a service with an in-memory state."""

    def setUp(self):
        """Clear the global backend between tests."""
        set_active_backend(None)
        self.service = None

    def tearDown(self):
        """Release the service observers and reset the shared stop signal."""
        if self.service is not None:
            self.service.close()
        stop_signal.clear()
        set_active_backend(None)

    def _make_service(self, backend=None, cached_instances=None):
        """Build a service with persisted selection and one cached instance."""
        instances = [{"index": 0, "name": "MuMu-0"}] if cached_instances is None else cached_instances
        for target, value in (
            ("wosutil.app.service.load_instance_selection", {"0": {"checked": True, "profile": "All"}, "max_emulators": 3}),
            ("wosutil.app.service.load_instance_cache", instances),
            ("wosutil.app.service.detect_installed_emulators", ["mumu"]),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = WosUtilService(
            profile_manager=FakeProfileManager(),
            task_definitions=dict(TASKS),
            backend=backend or FakeBackend(),
            emulator="mumu",
            log_message=lambda message, level="info": None,
        )
        return self.service

    def test_snapshot_exposes_selection_and_limit(self):
        """The snapshot carries everything a view needs to paint the rows."""
        snapshot = self._make_service().snapshot()
        self.assertEqual(snapshot["max_instances"], 3)
        self.assertEqual(snapshot["instances"][0]["profile"], "All")
        self.assertTrue(snapshot["instances"][0]["checked"])
        self.assertFalse(snapshot["tool_running"])

    def test_task_catalog_keeps_the_json_shape_in_priority_order(self):
        """The UI receives the same task catalog fields sorted by priority."""
        service = self._make_service()
        self.assertEqual(
            service.task_catalog(),
            [
                {"id": "b", "name": "Task B", "description": "", "priority": 0},
                {"id": "a", "name": "Task A", "description": "", "priority": 1},
            ],
        )

    def test_snapshot_hides_emulators_from_other_platforms(self):
        """Windows must not offer Waydroid, and Linux must not offer Windows emulators."""
        service = self._make_service()
        with patch("wosutil.app.service.platform_emulator_codes", return_value=("waydroid",)):
            options = service.snapshot()["emulator_options"]
        self.assertEqual([option["code"] for option in options], ["waydroid"])
        self.assertFalse(options[0]["installed"])

    def test_start_discovers_instances_when_the_cache_is_empty(self):
        """A fresh install gets the instance list without pressing Refresh."""
        service = self._make_service(cached_instances=[])
        with patch("wosutil.app.service.save_instance_cache") as save:
            service.start()
            service.close()
        self.assertEqual([instance["name"] for instance in service.snapshot()["instances"]], ["MuMu-0"])
        save.assert_called_once()

    def test_start_tool_returns_the_adb_error_without_starting(self):
        """A blocked ADB connection is reported to the view."""
        service = self._make_service(FakeBackend(warnings=["ADB blocked"]))
        result = service.start_tool()
        self.assertFalse(result.ok)
        self.assertIn("ADB blocked", result.error or "")
        self.assertFalse(service.snapshot()["tool_running"])

    def test_selection_update_keeps_the_emulator_limit(self):
        """Saving a row must not wipe the configured emulator limit."""
        service = self._make_service()
        with patch("wosutil.app.service.save_instance_selection", return_value=True) as save:
            service.update_instance_selection(0, False, "All")
        saved = save.call_args.args[0]
        self.assertEqual(saved["max_emulators"], 3)
        self.assertEqual(saved["0"], {"checked": False, "profile": "All"})

    def test_deleted_profiles_fall_back_to_the_first_one(self):
        """A removed profile must not leave a dangling name in the rows or the run."""
        service = self._make_service()
        service._selection["0"]["profile"] = "Missing"
        self.assertEqual(service.snapshot()["instances"][0]["profile"], "All")
        self.assertEqual(service.selected_instances(), [(0, "All")])

    def test_start_tool_checks_adb_access_once(self):
        """Starting through the service does not query the backend twice."""
        backend = FakeBackend()
        service = self._make_service(backend)
        with (
            patch.object(service._controller, "launch_due_instances"),
            patch("wosutil.tool.tool_instances_controller.get_remember_schedule", return_value=False),
        ):
            result = service.start_tool()
            service.stop_tool()
        self.assertTrue(result.ok)
        self.assertEqual(backend.adb_checks, 1)

    def test_emulator_change_is_refused_while_running(self):
        """Swapping the backend during a run would break the old workers."""
        service = self._make_service()
        service._controller.tool_running = True
        with patch("wosutil.app.service.create_backend") as create_backend:
            result = service.set_emulator("ldplayer")
        self.assertFalse(result.ok)
        create_backend.assert_not_called()
