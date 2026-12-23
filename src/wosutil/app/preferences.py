"""Preferences validation and persistence shared by every view."""

from dataclasses import dataclass

from wosutil.config import EMULATOR_BLUESTACKS, EMULATOR_LDPLAYER, EMULATOR_MUMU, EMULATOR_WAYDROID
from wosutil.preferences import (
    ALLIANCE_SHOP_DISCOUNT_ALL,
    ALLIANCE_SHOP_DISCOUNT_GT40,
    ALLIANCE_SHOP_DISCOUNT_GT70,
    ALLIANCE_SHOP_DISCOUNT_NONE,
    BEAR_RALLY_CALL_MARCH_MAX,
    BEAR_RALLY_CALL_MARCH_MIN,
    BEAR_TRAP_MARCH_MAX,
    BEAR_TRAP_MARCH_MIN,
    GATHER_RESOURCES,
    INTEL_MODE_CLASSIC,
    INTEL_MODE_EXECUTE_ALL,
    INTEL_MODES,
    KILL_BEAST_MARCH_MAX,
    KILL_BEAST_MARCH_MIN,
    MYSTERY_SHOP_LEVEL_FREE,
    MYSTERY_SHOP_LEVEL_WIDGETS_20,
    MYSTERY_SHOP_LEVEL_WIDGETS_50,
    MYSTERY_SHOP_LEVELS,
    Preferences,
    load_preferences,
    normalize_alliance_shop_discounts,
    save_preferences,
)
from wosutil.tool.tasks.task_model import TaskSpec

EMULATOR_LABELS = {EMULATOR_MUMU: "MuMu Player", EMULATOR_BLUESTACKS: "BlueStacks", EMULATOR_LDPLAYER: "LDPlayer", EMULATOR_WAYDROID: "Waydroid (Linux)"}

EMULATOR_PATH_FIELDS = {
    EMULATOR_MUMU: (
        ("base_path", "Program folder (MuMuManager.exe)", "directory"),
        ("instance_base_path", "Instances folder (vms)", "directory"),
    ),
    EMULATOR_BLUESTACKS: (
        ("base_path", "Installation folder", "directory"),
        ("config_path", "Configuration file (bluestacks.conf)", "file"),
    ),
    EMULATOR_LDPLAYER: (
        ("base_path", "Installation folder", "directory"),
        ("instance_config_dir", "Instances config folder (vms\\config)", "directory"),
    ),
    EMULATOR_WAYDROID: (
        ("instances_dir", "Waydroid data folder (/var/lib)", "directory"),
        ("adb_path", "ADB binary (adb on PATH)", "file"),
    ),
}

MYSTERY_SHOP_LEVEL_LABELS = {
    MYSTERY_SHOP_LEVEL_FREE: "Free items only",
    MYSTERY_SHOP_LEVEL_WIDGETS_50: "Free items + widgets 50%",
    MYSTERY_SHOP_LEVEL_WIDGETS_20: "Free items + widgets 50% + widgets 20%",
}

GATHER_RESOURCE_LABELS = {resource: resource.title() for resource in GATHER_RESOURCES}

INTEL_MODE_LABELS = {
    INTEL_MODE_CLASSIC: "Intel Classic (use Gina for beast)",
    INTEL_MODE_EXECUTE_ALL: "Intel Execute All",
}

ALLIANCE_SHOP_DISCOUNT_LABELS = {
    ALLIANCE_SHOP_DISCOUNT_ALL: "All",
    ALLIANCE_SHOP_DISCOUNT_GT40: ">40% discount",
    ALLIANCE_SHOP_DISCOUNT_GT70: ">70% discount",
    ALLIANCE_SHOP_DISCOUNT_NONE: "None",
}


@dataclass
class PreferencesResult:
    """Outcome of saving the preferences form.

    Attributes:
        ok: True when the preferences were persisted.
        error: User-facing error text when ``ok`` is False.
        emulator: Emulator code stored by the form.
        emulator_paths: Normalized paths stored by the form.
        emulator_changed: True when the emulator or its paths changed and the
            active backend must be replaced.
    """

    ok: bool
    error: str | None = None
    emulator: str | None = None
    emulator_paths: dict | None = None
    emulator_changed: bool = False


def preferences_view(task_definitions: dict[str, TaskSpec]) -> dict:
    """Return the current preference values in a view-friendly shape.

    Args:
        task_definitions: Task definitions used to order the priority list.
    """
    preferences = Preferences.from_dict(load_preferences())
    ordered_tasks = sorted(task_definitions.values(), key=lambda task: task.priority)
    return {
        "emulator": preferences.emulator,
        "emulator_paths": preferences.emulator_paths,
        "task_order": [task.id for task in ordered_tasks],
        "kill_beast_march": preferences.kill_beast_march,
        "kill_beast_march_set": preferences.kill_beast_march_set,
        "bear_trap_marches": preferences.bear_trap_marches,
        "bear_rally_call_march": preferences.bear_rally_call_march,
        "bear_rally_call_march_set": preferences.bear_rally_call_march_set,
        "gather_resource": preferences.gather_resource,
        "intel_mode": preferences.intel_mode,
        "mystery_shop_level": preferences.mystery_shop_level,
        "alliance_shop_discounts": dict(preferences.alliance_shop_discounts),
        "debug_mode": preferences.effective_debug_mode(),
        "remember_schedule": preferences.remember_schedule,
        "start_minimized": preferences.start_minimized,
    }


def apply_preferences(values: dict, task_definitions: dict[str, TaskSpec], log_message) -> PreferencesResult:
    """Validate and persist the preferences form.

    The expected keys are the ones returned by :func:`preferences_view`, except
    ``task_order`` (a list of task ids) and the ``*_set`` flags, which let a
    view keep a march unassigned instead of writing the effective default.

    Args:
        values: Raw values collected by a view.
        task_definitions: Task definitions whose priorities are updated.
        log_message: Logging function.

    Returns:
        PreferencesResult: Persisted values and whether the backend changed.
    """
    preferences = load_preferences()
    current = Preferences.from_dict(preferences)
    previous_emulator = current.emulator
    previous_emulator_paths = current.emulator_paths
    previous_priorities = {task_id: task.priority for task_id, task in task_definitions.items()}

    emulator = Preferences.select_emulator(values.get("emulator")) or EMULATOR_MUMU
    preferences["emulator"] = emulator

    emulator_paths = Preferences.merge_emulator_paths(current.emulator_paths, values.get("emulator_paths"))
    preferences["emulator_paths"] = emulator_paths

    task_order = values.get("task_order")
    if isinstance(task_order, list):
        preferences["task_priorities"] = {}
        position = 0
        for task_id in task_order:
            task = task_definitions.get(task_id)
            if task is None:
                continue
            position += 1
            task.priority = position
            preferences["task_priorities"][task_id] = position

    kill_beast_default = current.kill_beast_march
    if values.get("kill_beast_march_set", "kill_beast_march" in preferences):
        preferences["kill_beast_march"] = Preferences.validate_march_input(
            values.get("kill_beast_march"),
            kill_beast_default,
            KILL_BEAST_MARCH_MIN,
            KILL_BEAST_MARCH_MAX,
            "Killing beasts march",
            log_message,
        )

    bear_trap_marches = Preferences.validate_march_list(values.get("bear_trap_marches"), BEAR_TRAP_MARCH_MIN, BEAR_TRAP_MARCH_MAX)
    if bear_trap_marches is None:
        log_message(
            f"Bear trap marches must be between {BEAR_TRAP_MARCH_MIN} and {BEAR_TRAP_MARCH_MAX}, keeping the saved values.",
            "warning",
        )
    else:
        preferences["bear_trap_marches"] = bear_trap_marches

    bear_call_default = current.bear_rally_call_march
    if values.get("bear_rally_call_march_set", current.bear_rally_call_march_set):
        preferences["bear_rally_call_march"] = Preferences.validate_march_input(
            values.get("bear_rally_call_march"),
            bear_call_default,
            BEAR_RALLY_CALL_MARCH_MIN,
            BEAR_RALLY_CALL_MARCH_MAX,
            "Bear rally call march",
            log_message,
        )

    preferences["gather_resource"] = Preferences.select_choice(values.get("gather_resource"), GATHER_RESOURCES, current.gather_resource)
    preferences["intel_mode"] = Preferences.select_choice(values.get("intel_mode"), INTEL_MODES, current.intel_mode)
    preferences["mystery_shop_level"] = Preferences.select_choice(values.get("mystery_shop_level"), MYSTERY_SHOP_LEVELS, current.mystery_shop_level)
    raw_alliance_discounts = values.get("alliance_shop_discounts")
    if isinstance(raw_alliance_discounts, dict):
        preferences["alliance_shop_discounts"] = normalize_alliance_shop_discounts(raw_alliance_discounts)
    preferences["debug_mode"] = bool(values.get("debug_mode", current.debug_mode))
    preferences["remember_schedule"] = bool(values.get("remember_schedule", current.remember_schedule))
    preferences["start_minimized"] = bool(values.get("start_minimized", current.start_minimized))

    if not save_preferences(preferences):
        for task_id, priority in previous_priorities.items():
            task_definitions[task_id].priority = priority
        log_message("Error saving preferences.", "error")
        return PreferencesResult(False, "Error saving preferences.")

    log_message("Preferences saved successfully.", "success")
    return PreferencesResult(
        True,
        None,
        emulator,
        emulator_paths,
        emulator != previous_emulator or emulator_paths != previous_emulator_paths,
    )
