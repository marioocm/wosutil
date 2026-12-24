"""Unit tests for the preferences module."""

import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from wosutil.preferences import (
    ALLIANCE_SHOP_DISCOUNT_ALL,
    ALLIANCE_SHOP_DISCOUNT_GT40,
    ALLIANCE_SHOP_DISCOUNT_GT70,
    ALLIANCE_SHOP_DISCOUNT_NONE,
    ALLIANCE_SHOP_DISCOUNTS,
    ALLIANCE_SHOP_SIMPLE_DISCOUNTS,
    BEAR_TRAP_MARCH_COUNT,
    BEAR_TRAP_MARCH_MAX,
    BEAR_TRAP_MARCH_MIN,
    DEFAULT_EMULATOR_PATHS,
    DEFAULT_INTEL_MODE,
    GATHER_RESOURCES,
    INTEL_MODE_CLASSIC,
    INTEL_MODE_EXECUTE_ALL,
    MYSTERY_SHOP_LEVEL_FREE,
    MYSTERY_SHOP_LEVELS,
    Preferences,
    PreferencesStore,
    alliance_shop_template_options,
    default_alliance_shop_discount,
    get_alliance_shop_discount,
    get_alliance_shop_discounts,
    get_bear_rally_call_march,
    get_bear_trap_marches,
    get_debug_mode,
    get_emulator,
    get_emulator_paths,
    get_gather_resource,
    get_intel_mode,
    get_kill_beast_march,
    get_kill_beast_march_assignment,
    get_mystery_shop_level,
    get_remember_schedule,
    get_requirements_reminder_seen,
    get_start_minimized,
    get_task_priorities,
    load_preferences,
    mark_requirements_reminder_seen,
    normalize_alliance_shop_discounts,
    save_preferences,
)
from wosutil.tool.tasks.task_definitions import get_task_definitions


class TestPreferences(unittest.TestCase):
    """Test cases for the preferences module."""

    def setUp(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.prefs_file = os.path.join(self.temp_dir, "preferences.json")

    def tearDown(self):
        """Clean up test fixtures."""
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_defaults(self):
        """Missing settings fall back to the safe defaults."""
        self.assertEqual(get_task_priorities({}), {})
        self.assertTrue(get_start_minimized({}))
        self.assertEqual(get_kill_beast_march({}), 8)
        self.assertIsNone(get_kill_beast_march_assignment({}))
        self.assertEqual(get_gather_resource({}), "meat")
        self.assertEqual(get_intel_mode({}), INTEL_MODE_EXECUTE_ALL)
        self.assertEqual(get_bear_trap_marches({}), [2, 3, 4, 5, 6, 7])
        self.assertEqual(get_bear_rally_call_march({}), 1)
        self.assertEqual(get_mystery_shop_level({}), MYSTERY_SHOP_LEVEL_FREE)
        self.assertEqual(get_alliance_shop_discounts({}), {})
        self.assertFalse(get_requirements_reminder_seen({}))
        self.assertTrue(get_remember_schedule({}))

    def test_emulator_paths_default_to_standard_locations(self):
        """Missing emulator path settings use the standard locations."""
        expected = {emulator: {key: os.path.normpath(value) for key, value in fields.items()} for emulator, fields in DEFAULT_EMULATOR_PATHS.items()}
        self.assertEqual(get_emulator_paths({}), expected)

    def test_waydroid_is_a_known_emulator_with_linux_defaults(self):
        """Waydroid preferences resolve to the Linux paths and adb on PATH."""
        paths = get_emulator_paths({})
        self.assertEqual(paths["waydroid"]["instances_dir"], os.path.normpath("/var/lib"))
        self.assertEqual(paths["waydroid"]["adb_path"], os.path.normpath("adb"))
        self.assertEqual(get_emulator({"emulator": "waydroid"}), "waydroid")
        self.assertIsNone(get_emulator({"emulator": "unknown"}))

    def test_emulator_paths_normalize_valid_values_and_ignore_invalid_values(self):
        """Custom paths are normalized while malformed values use defaults."""
        preferences = {
            "emulator_paths": {
                "mumu": {"base_path": "D:/MuMu/../MuMuPlayer", "instance_base_path": 123},
                "bluestacks": {"base_path": "  E:/BlueStacks  ", "config_path": ""},
            }
        }
        paths = get_emulator_paths(preferences)
        self.assertEqual(paths["mumu"]["base_path"], os.path.normpath("D:/MuMuPlayer"))
        self.assertEqual(paths["mumu"]["instance_base_path"], DEFAULT_EMULATOR_PATHS["mumu"]["instance_base_path"])
        self.assertEqual(paths["bluestacks"]["base_path"], os.path.normpath("E:/BlueStacks"))
        self.assertEqual(paths["bluestacks"]["config_path"], DEFAULT_EMULATOR_PATHS["bluestacks"]["config_path"])

    def test_start_minimized_honors_the_saved_value(self):
        """The saved preference wins over the default."""
        self.assertFalse(get_start_minimized({"start_minimized": False}))
        self.assertTrue(get_start_minimized({"start_minimized": True}))

    def test_start_minimized_persists_across_sessions(self):
        """Disabling the preference is saved and reloaded."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            preferences = load_preferences() or {}
            preferences["start_minimized"] = False
            self.assertTrue(save_preferences(preferences))
            self.assertFalse(get_start_minimized(None))

    def test_task_priorities_valid(self):
        """Valid priorities are returned as integers."""
        preferences = {"task_priorities": {"claim_idle": 3, "donate_tech": 7}}
        self.assertEqual(get_task_priorities(preferences), {"claim_idle": 3, "donate_tech": 7})

    def test_task_priorities_invalid_values_skipped(self):
        """Non-positive or unparsable priorities are skipped."""
        preferences = {"task_priorities": {"claim_idle": 0, "donate_tech": -5, "autojoin": "invalid", "claim_mail": 4}}
        self.assertEqual(get_task_priorities(preferences), {"claim_mail": 4})

    def test_task_priorities_non_dict(self):
        """A non-dict task_priorities value yields no overrides."""
        self.assertEqual(get_task_priorities({"task_priorities": ["claim_idle"]}), {})

    def test_kill_beast_march_valid_and_clamped(self):
        """Valid marches are returned and out-of-range values are clamped to 1-12."""
        self.assertEqual(get_kill_beast_march({"kill_beast_march": 8}), 8)
        self.assertEqual(get_kill_beast_march({"kill_beast_march": 0}), 1)
        self.assertEqual(get_kill_beast_march({"kill_beast_march": -3}), 1)
        self.assertEqual(get_kill_beast_march({"kill_beast_march": 20}), 12)
        self.assertEqual(get_kill_beast_march({"kill_beast_march": "invalid"}), 8)

    def test_kill_beast_march_assignment_valid_and_invalid(self):
        """An explicit assignment is honored, invalid values yield None."""
        self.assertEqual(get_kill_beast_march_assignment({"kill_beast_march": 8}), 8)
        self.assertIsNone(get_kill_beast_march_assignment({"kill_beast_march": 0}))
        self.assertIsNone(get_kill_beast_march_assignment({"kill_beast_march": 13}))
        self.assertIsNone(get_kill_beast_march_assignment({"kill_beast_march": -2}))
        self.assertIsNone(get_kill_beast_march_assignment({"kill_beast_march": "invalid"}))

    def test_gather_resource_accepts_all_resources(self):
        """Each supported gathering resource can be selected."""
        for resource in GATHER_RESOURCES:
            self.assertEqual(get_gather_resource({"gather_resource": resource}), resource)

    def test_gather_resource_invalid_falls_back(self):
        """Invalid resource preferences fall back to meat."""
        self.assertEqual(get_gather_resource({"gather_resource": "gold"}), "meat")
        self.assertEqual(get_gather_resource({"gather_resource": None}), "meat")

    def test_intel_mode_accepts_known_modes(self):
        """Both supported intel modes are returned unchanged."""
        self.assertEqual(DEFAULT_INTEL_MODE, INTEL_MODE_EXECUTE_ALL)
        for mode in (INTEL_MODE_CLASSIC, INTEL_MODE_EXECUTE_ALL):
            self.assertEqual(get_intel_mode({"intel_mode": mode}), mode)

    def test_intel_mode_invalid_falls_back(self):
        """Unknown intel modes fall back to the default."""
        self.assertEqual(get_intel_mode({"intel_mode": "unknown"}), DEFAULT_INTEL_MODE)
        self.assertEqual(get_intel_mode({"intel_mode": None}), DEFAULT_INTEL_MODE)

    def test_intel_mode_persists_across_sessions(self):
        """The selected intel mode is saved and reloaded."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            preferences = load_preferences() or {}
            preferences["intel_mode"] = INTEL_MODE_CLASSIC
            self.assertTrue(save_preferences(preferences))
            self.assertEqual(get_intel_mode(None), INTEL_MODE_CLASSIC)

    def test_bear_trap_marches_valid(self):
        """Valid marches are returned unchanged."""
        self.assertEqual(get_bear_trap_marches({"bear_trap_marches": [3, 9, 12, 1, 5, 7]}), [3, 9, 12, 1, 5, 7])

    def test_bear_trap_marches_invalid_values_skipped(self):
        """Out-of-range or unparsable marches are replaced."""
        marches = get_bear_trap_marches({"bear_trap_marches": [0, 13, "x", 4, 6, 8]})
        self.assertEqual(len(marches), BEAR_TRAP_MARCH_COUNT)
        self.assertIn(4, marches)
        self.assertIn(6, marches)
        self.assertIn(8, marches)
        for march in marches:
            self.assertTrue(BEAR_TRAP_MARCH_MIN <= march <= BEAR_TRAP_MARCH_MAX)

    def test_bear_trap_marches_padded_when_short(self):
        """Fewer than six marches are padded from the defaults, not with march 1."""
        marches = get_bear_trap_marches({"bear_trap_marches": [12]})
        self.assertEqual(len(marches), BEAR_TRAP_MARCH_COUNT)
        self.assertEqual(marches[0], 12)
        self.assertEqual(len(set(marches)), BEAR_TRAP_MARCH_COUNT)
        self.assertNotIn(1, marches)

    def test_bear_trap_marches_truncated_when_long(self):
        """More than six marches are truncated to six."""
        marches = get_bear_trap_marches({"bear_trap_marches": [1, 2, 3, 4, 5, 6, 7, 8]})
        self.assertEqual(marches, [1, 2, 3, 4, 5, 6])

    def test_bear_rally_call_march_valid_and_clamped(self):
        """A valid march is returned and out-of-range values are clamped."""
        self.assertEqual(get_bear_rally_call_march({"bear_rally_call_march": 5}), 5)
        self.assertEqual(get_bear_rally_call_march({"bear_rally_call_march": 0}), 1)
        self.assertEqual(get_bear_rally_call_march({"bear_rally_call_march": 15}), 12)

    def test_mystery_shop_level_valid(self):
        """A valid mystery shop level is returned unchanged."""
        for level in MYSTERY_SHOP_LEVELS:
            self.assertEqual(get_mystery_shop_level({"mystery_shop_level": level}), level)

    def test_mystery_shop_level_invalid_falls_back(self):
        """Invalid levels fall back to the default."""
        self.assertEqual(get_mystery_shop_level({"mystery_shop_level": "widgets_99"}), MYSTERY_SHOP_LEVEL_FREE)
        self.assertEqual(get_mystery_shop_level({"mystery_shop_level": 50}), MYSTERY_SHOP_LEVEL_FREE)
        self.assertEqual(get_mystery_shop_level({"mystery_shop_level": None}), MYSTERY_SHOP_LEVEL_FREE)

    def test_alliance_shop_discounts_keep_valid_entries_and_skip_invalid_ones(self):
        """Per-template discount choices allow the four modes and two options for simple items."""
        self.assertEqual(ALLIANCE_SHOP_DISCOUNTS, (ALLIANCE_SHOP_DISCOUNT_ALL, ALLIANCE_SHOP_DISCOUNT_GT40, ALLIANCE_SHOP_DISCOUNT_GT70, ALLIANCE_SHOP_DISCOUNT_NONE))
        self.assertEqual(alliance_shop_template_options("pet_food.png"), ALLIANCE_SHOP_SIMPLE_DISCOUNTS)
        self.assertEqual(alliance_shop_template_options("speedup_training_1h.png"), ALLIANCE_SHOP_DISCOUNTS)
        raw = {
            "speedup_training_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "pet_food.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "pet_chest.png": ALLIANCE_SHOP_DISCOUNT_GT40,
            "vip_10.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "vip_100.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "bad.png": "unknown",
            "": ALLIANCE_SHOP_DISCOUNT_ALL,
            123: ALLIANCE_SHOP_DISCOUNTS[0],
        }
        expected = {
            "speedup_training_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "pet_food.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "vip_10.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "vip_100.png": ALLIANCE_SHOP_DISCOUNT_NONE,
        }
        self.assertEqual(normalize_alliance_shop_discounts(raw), expected)
        self.assertEqual(get_alliance_shop_discounts({"alliance_shop_discounts": raw}), expected)
        self.assertEqual(normalize_alliance_shop_discounts(["speedup_training_1h.png"]), {})

    def test_alliance_shop_defaults_match_per_template_rules(self):
        """Templates default to the requested choices and invalid saved choices fall back."""
        expected = {
            "transfer_pass.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "fragment_pack.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "mythic_shard.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "pet_chest.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "pet_food.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "vip_10.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "vip_100.png": ALLIANCE_SHOP_DISCOUNT_ALL,
            "tp_advanced.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "tp_alliance.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "tp_random.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "tp_territory.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_construction_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_construction_5m.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_healing_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_healing_5m.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_research_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_research_5m.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_training_1h.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "speedup_training_5m.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "recall_march.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "chief_rename_card.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "shield_2h.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "shield_8h.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "shield_12h.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "shield_future.png": ALLIANCE_SHOP_DISCOUNT_NONE,
            "tp_future.png": ALLIANCE_SHOP_DISCOUNT_GT70,
            "new_item.png": ALLIANCE_SHOP_DISCOUNT_ALL,
        }
        for name, choice in expected.items():
            with self.subTest(template=name):
                self.assertEqual(default_alliance_shop_discount(name), choice)
        self.assertEqual(get_alliance_shop_discount("pet_food.png", {}), ALLIANCE_SHOP_DISCOUNT_NONE)
        self.assertEqual(get_alliance_shop_discount("pet_food.png", {"alliance_shop_discounts": {"pet_food.png": "all"}}), ALLIANCE_SHOP_DISCOUNT_ALL)
        # gt40 is not a valid choice for simple templates and falls back to its default.
        self.assertEqual(get_alliance_shop_discount("pet_food.png", {"alliance_shop_discounts": {"pet_food.png": "gt40"}}), ALLIANCE_SHOP_DISCOUNT_NONE)
        self.assertEqual(get_alliance_shop_discount("speedup_training_1h.png", {"alliance_shop_discounts": {"speedup_training_1h.png": "none"}}), ALLIANCE_SHOP_DISCOUNT_NONE)

    def test_save_and_load_roundtrip(self):
        """Saving preferences keeps the JSON content intact."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            preferences = {"task_priorities": {"claim_idle": 2}, "kill_beast_march": 5}
            self.assertTrue(save_preferences(preferences))
            self.assertEqual(load_preferences(), preferences)

        with open(self.prefs_file, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw, preferences)

    def test_debug_mode_cache_tracks_preference_changes(self):
        """The cached debug flag is refreshed when preferences are saved."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file), patch.dict(os.environ, {"WOSUTIL_DEBUG": ""}):
            self.assertFalse(get_debug_mode())
            self.assertTrue(save_preferences({"debug_mode": True}))
            self.assertTrue(get_debug_mode())
            self.assertTrue(save_preferences({"debug_mode": False}))
            self.assertFalse(get_debug_mode())

    def test_requirements_reminder_seen(self):
        """The reminder flag is honored when set."""
        self.assertTrue(get_requirements_reminder_seen({"requirements_reminder_seen": True}))

    def test_cached_model_tracks_external_file_changes(self):
        """Editing the preferences file refreshes the cached normalized model."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file), patch.dict(os.environ, {"WOSUTIL_DEBUG": ""}):
            self.assertTrue(get_start_minimized())
            with open(self.prefs_file, "w", encoding="utf-8") as f:
                json.dump({"start_minimized": False}, f)
            stat = os.stat(self.prefs_file)
            os.utime(self.prefs_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
            self.assertFalse(get_start_minimized())

    def test_requirements_reminder_mark_persists(self):
        """Marking the reminder seen persists and is reloaded."""
        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            self.assertTrue(mark_requirements_reminder_seen())
            self.assertTrue(get_requirements_reminder_seen(None))

    def test_remember_schedule_disabled_or_garbage(self):
        """Only an explicit False disables the schedule memory."""
        self.assertFalse(get_remember_schedule({"remember_schedule": False}))
        self.assertTrue(get_remember_schedule({"remember_schedule": "no"}))
        self.assertTrue(get_remember_schedule({"remember_schedule": 0}))
        self.assertTrue(get_remember_schedule({"remember_schedule": None}))

    def test_preferences_model_defaults(self):
        """An empty mapping normalizes to every documented default."""
        model = Preferences.from_dict({})
        expected_paths = {emulator: {key: os.path.normpath(value) for key, value in fields.items()} for emulator, fields in DEFAULT_EMULATOR_PATHS.items()}
        self.assertIsNone(model.emulator)
        self.assertEqual(model.emulator_paths, expected_paths)
        self.assertEqual(model.task_priorities, {})
        self.assertEqual(model.kill_beast_march, 8)
        self.assertFalse(model.kill_beast_march_set)
        self.assertEqual(model.bear_trap_marches, [2, 3, 4, 5, 6, 7])
        self.assertEqual(model.bear_rally_call_march, 1)
        self.assertFalse(model.bear_rally_call_march_set)
        self.assertEqual(model.gather_resource, "meat")
        self.assertEqual(model.intel_mode, INTEL_MODE_EXECUTE_ALL)
        self.assertEqual(model.mystery_shop_level, MYSTERY_SHOP_LEVEL_FREE)
        self.assertFalse(model.debug_mode)
        self.assertTrue(model.remember_schedule)
        self.assertTrue(model.start_minimized)
        self.assertFalse(model.requirements_reminder_seen)

    def test_preferences_model_normalizes_corrupt_values(self):
        """Invalid fields fall back or clamp while valid paths are normalized."""
        model = Preferences.from_dict(
            {
                "emulator": "unknown",
                "emulator_paths": {"mumu": {"base_path": "  D:/MuMu/../MuMuPlayer  ", "instance_base_path": 7}},
                "task_priorities": {"a": 0, "b": -2, "c": "x", "d": 3},
                "kill_beast_march": 99,
                "bear_trap_marches": [0, 4, "x", 12],
                "bear_rally_call_march": 99,
                "gather_resource": "gold",
                "intel_mode": "bogus",
                "mystery_shop_level": 50,
                "debug_mode": "yes",
                "remember_schedule": "no",
                "start_minimized": 0,
                "requirements_reminder_seen": 1,
            }
        )
        self.assertIsNone(model.emulator)
        self.assertEqual(model.emulator_paths["mumu"]["base_path"], os.path.normpath("D:/MuMuPlayer"))
        self.assertEqual(model.emulator_paths["mumu"]["instance_base_path"], os.path.normpath(DEFAULT_EMULATOR_PATHS["mumu"]["instance_base_path"]))
        self.assertEqual(model.task_priorities, {"d": 3})
        self.assertEqual(model.kill_beast_march, 12)
        self.assertFalse(model.kill_beast_march_set)
        self.assertEqual(model.bear_trap_marches, [4, 12, 2, 3, 5, 6])
        self.assertEqual(model.bear_rally_call_march, 12)
        self.assertTrue(model.bear_rally_call_march_set)
        self.assertEqual(model.gather_resource, "meat")
        self.assertEqual(model.intel_mode, INTEL_MODE_EXECUTE_ALL)
        self.assertEqual(model.mystery_shop_level, MYSTERY_SHOP_LEVEL_FREE)
        self.assertFalse(model.debug_mode)
        self.assertTrue(model.remember_schedule)
        self.assertTrue(model.start_minimized)
        self.assertFalse(model.requirements_reminder_seen)

    def test_preferences_store_roundtrip_preserves_raw_json(self):
        """Saving raw preferences keeps unknown keys and reloads the same JSON."""
        store = PreferencesStore(self.prefs_file)
        raw = {"task_priorities": {"claim_idle": 2}, "kill_beast_march": 5, "unknown_setting": {"keep": True}}
        self.assertTrue(store.save_raw(raw))
        self.assertEqual(store.load_raw(), raw)
        model = store.load()
        self.assertEqual(model.task_priorities, {"claim_idle": 2})
        self.assertEqual(model.kill_beast_march, 5)
        self.assertTrue(model.kill_beast_march_set)

        with open(self.prefs_file, "w", encoding="utf-8") as f:
            json.dump([], f)
        self.assertEqual(store.load_raw(), {})

    def test_debug_mode_environment_overrides_saved_preference(self):
        """WOSUTIL_DEBUG wins over the persisted flag and ignores unknown values."""
        for env_value in ("1", "TRUE", "yes", "on"):
            with self.subTest(env_value=env_value), patch.dict(os.environ, {"WOSUTIL_DEBUG": env_value}):
                self.assertTrue(get_debug_mode({"debug_mode": False}))
        for env_value in ("0", "FALSE", "no", "off"):
            with self.subTest(env_value=env_value), patch.dict(os.environ, {"WOSUTIL_DEBUG": env_value}):
                self.assertFalse(get_debug_mode({"debug_mode": True}))
        with patch.dict(os.environ, {"WOSUTIL_DEBUG": "maybe"}):
            self.assertTrue(get_debug_mode({"debug_mode": True}))
            self.assertFalse(get_debug_mode({"debug_mode": False}))


class TestTaskDefinitionsPriorities(unittest.TestCase):
    """Test cases for user priorities applied to task definitions."""

    def setUp(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.prefs_file = os.path.join(self.temp_dir, "preferences.json")

    def tearDown(self):
        """Clean up test fixtures."""
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_preferences(self, preferences):
        with open(self.prefs_file, "w", encoding="utf-8") as f:
            json.dump(preferences, f)

    def test_user_priorities_override_defaults(self):
        """User-defined priorities override the defaults."""
        preferences = {"task_priorities": {"claim_triumph": 1, "claim_idle": 15}, "kill_beast_march": 4}
        self._write_preferences(preferences)

        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            task_defs = get_task_definitions()
        self.assertEqual(task_defs["claim_triumph"].priority, 1)
        self.assertEqual(task_defs["claim_idle"].priority, 15)

    def test_defaults_when_no_preferences(self):
        """Default priorities remain when no preferences exist."""
        self.assertFalse(os.path.exists(self.prefs_file))

        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            task_defs = get_task_definitions()
        self.assertEqual(task_defs["claim_idle"].priority, 4)
        self.assertEqual(task_defs["play_endless_trial"].priority, 16)
        self.assertEqual(task_defs["claim_alliance_chests"].priority, 17)
        self.assertEqual(task_defs["claim_triumph"].priority, 18)
        self.assertEqual(task_defs["claim_nomadic_shop_rss_and_vip"].priority, 19)
        self.assertEqual(task_defs["claim_mystery_shop"].priority, 20)
        self.assertEqual(task_defs["capture_alliance_shop_items"].priority, 21)

    def test_stale_priority_ids_ignored(self):
        """Priorities for unknown task IDs are ignored."""
        self._write_preferences({"task_priorities": {"nonexistent_task": 1}})

        with patch("wosutil.preferences.PREFERENCES_FILE", self.prefs_file):
            task_defs = get_task_definitions()
        self.assertEqual(task_defs["claim_idle"].priority, 4)


if __name__ == "__main__":
    unittest.main()
