"""Tests for the preference validation shared by every view."""

import os
import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.helpers import make_spec
from wosutil.app.preferences import apply_preferences, preferences_view

TASKS = {
    "a": make_spec("a", "Task A", priority=2),
    "b": make_spec("b", "Task B", priority=1),
}


class ApplyPreferencesTests(unittest.TestCase):
    """Cover the rules a view cannot enforce on its own."""

    def _apply(self, values, saved=None):
        """Run apply_preferences with an in-memory preferences file."""
        stored = {} if saved is None else dict(saved)
        captured = {}
        logs = []

        def fake_save(preferences):
            captured.update(preferences)
            return True

        with (
            patch("wosutil.app.preferences.load_preferences", return_value=stored),
            patch("wosutil.app.preferences.save_preferences", side_effect=fake_save),
        ):
            result = apply_preferences(values, {key: replace(value) for key, value in TASKS.items()}, lambda message, level="info": logs.append((message, level)))
        return result, captured, logs

    def test_marches_stay_unassigned_until_set(self):
        """An untouched march must not be persisted as an explicit value."""
        result, saved, _logs = self._apply({"emulator": "mumu"})
        self.assertTrue(result.ok)
        self.assertNotIn("kill_beast_march", saved)
        self.assertNotIn("bear_rally_call_march", saved)

    def test_invalid_marches_keep_the_saved_values(self):
        """Out-of-range input falls back instead of dropping the stored value."""
        result, saved, logs = self._apply(
            {"kill_beast_march": 99, "kill_beast_march_set": True, "bear_trap_marches": [0, 1, 2, 3, 4, 5]},
            saved={"bear_trap_marches": [1, 2, 3, 4, 5, 6]},
        )
        self.assertTrue(result.ok)
        self.assertEqual(saved["kill_beast_march"], 8)
        self.assertEqual(saved["bear_trap_marches"], [1, 2, 3, 4, 5, 6])
        self.assertTrue(any("between" in message for message, _level in logs))

    def test_task_order_updates_the_definitions(self):
        """Saving the order rewrites both the definitions and the preferences."""
        tasks = {key: replace(value) for key, value in TASKS.items()}
        captured = {}
        with (
            patch("wosutil.app.preferences.load_preferences", return_value={}),
            patch("wosutil.app.preferences.save_preferences", side_effect=lambda preferences: captured.update(preferences) or True),
        ):
            result = apply_preferences({"task_order": ["b", "a"]}, tasks, lambda *_: None)
        self.assertTrue(result.ok)
        self.assertEqual(tasks["b"].priority, 1)
        self.assertEqual(tasks["a"].priority, 2)
        self.assertEqual(captured["task_priorities"], {"b": 1, "a": 2})

    def test_emulator_paths_omitted_from_the_payload_are_preserved(self):
        """Editing one emulator must not reset the others to their defaults."""
        result, saved, _logs = self._apply(
            {"emulator": "mumu", "emulator_paths": {"mumu": {"base_path": r"D:\MuMu"}}},
            saved={"emulator_paths": {"bluestacks": {"base_path": r"D:\BlueStacks", "config_path": r"D:\BlueStacks\bluestacks.conf"}}},
        )
        self.assertTrue(result.ok)
        self.assertEqual(saved["emulator_paths"]["bluestacks"]["base_path"], r"D:\BlueStacks")
        self.assertEqual(saved["emulator_paths"]["bluestacks"]["config_path"], r"D:\BlueStacks\bluestacks.conf")

    def test_emulator_change_is_reported(self):
        """A different emulator marks the backend for replacement."""
        result, saved, _logs = self._apply({"emulator": "ldplayer"}, saved={"emulator": "mumu"})
        self.assertTrue(result.ok)
        self.assertTrue(result.emulator_changed)
        self.assertEqual(result.emulator, "ldplayer")
        self.assertIn("ldplayer", saved["emulator_paths"])

    def test_omitted_task_order_preserves_saved_priorities(self):
        """A partial payload that omits task_order must not wipe saved priorities."""
        result, saved, _logs = self._apply({"emulator": "mumu"}, saved={"task_priorities": {"a": 2, "b": 1}})
        self.assertTrue(result.ok)
        self.assertEqual(saved["task_priorities"], {"a": 2, "b": 1})

    def test_failed_save_restores_task_priorities(self):
        """Task priorities stay unchanged when persisting preferences fails."""
        tasks = {key: replace(value) for key, value in TASKS.items()}
        with (
            patch("wosutil.app.preferences.load_preferences", return_value={}),
            patch("wosutil.app.preferences.save_preferences", return_value=False),
        ):
            result = apply_preferences({"task_order": ["a", "b"]}, tasks, lambda *_: None)
        self.assertFalse(result.ok)
        self.assertEqual(tasks["a"].priority, 2)
        self.assertEqual(tasks["b"].priority, 1)

    def test_view_exposes_alliance_shop_discounts(self):
        """The preferences view includes the per-template discount choices."""
        with (
            patch("wosutil.app.preferences.load_preferences", return_value={"alliance_shop_discounts": {"pet_food.png": "none"}}),
            patch("wosutil.preferences.PREFERENCES_FILE", "missing-preferences.json"),
        ):
            view = preferences_view(TASKS)
        self.assertEqual(view["alliance_shop_discounts"], {"pet_food.png": "none"})

    def test_alliance_shop_discounts_are_saved_and_preserved_when_omitted(self):
        """Discount choices are normalized on save and kept when a partial payload omits them."""
        result, saved, _logs = self._apply(
            {"alliance_shop_discounts": {"a.png": "gt70", "b.png": "invalid", "c.png": "all"}},
            saved={"alliance_shop_discounts": {"old.png": "gt40"}},
        )
        self.assertTrue(result.ok)
        self.assertEqual(saved["alliance_shop_discounts"], {"a.png": "gt70", "c.png": "all"})

        result, saved, _logs = self._apply({}, saved={"alliance_shop_discounts": {"a.png": "gt40"}})
        self.assertTrue(result.ok)
        self.assertEqual(saved["alliance_shop_discounts"], {"a.png": "gt40"})

    def test_environment_debug_override_is_not_persisted_when_omitted(self):
        """A WOSUTIL_DEBUG override must not flip the saved debug preference."""
        with patch.dict(os.environ, {"WOSUTIL_DEBUG": "1"}):
            result, saved, _logs = self._apply({"emulator": "mumu"}, saved={"debug_mode": False})
        self.assertTrue(result.ok)
        self.assertIs(saved["debug_mode"], False)
