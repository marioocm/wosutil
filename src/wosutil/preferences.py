"""User preferences model and store.

Persists user-level settings such as task priorities and the march used to
kill beasts, so they can be changed from the Preferences tab instead of
editing task_definitions.py.
"""

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from wosutil.config import (
    BLUESTACKS_BASE_PATH,
    BLUESTACKS_CONF,
    EMULATOR_BLUESTACKS,
    EMULATOR_LDPLAYER,
    EMULATOR_MUMU,
    EMULATOR_WAYDROID,
    LDPLAYER_BASE_PATH,
    LDPLAYER_INSTANCE_CONFIG_DIR,
    MUMU_BASE_PATH,
    MUMU_INSTANCE_BASE_PATH,
    PREFERENCES_FILE,
    WAYDROID_ADB_PATH,
    WAYDROID_BASE_DIR,
)
from wosutil.utils import load_json_file, safe_int, save_json_file

KILL_BEAST_MARCH_MIN = 1
KILL_BEAST_MARCH_MAX = 12
DEFAULT_KILL_BEAST_MARCH = 8

BEAR_TRAP_MARCH_COUNT = 6
BEAR_TRAP_MARCH_MIN = 1
BEAR_TRAP_MARCH_MAX = 12
DEFAULT_BEAR_TRAP_MARCHES = [2, 3, 4, 5, 6, 7]

BEAR_RALLY_CALL_MARCH_MIN = 1
BEAR_RALLY_CALL_MARCH_MAX = 12
DEFAULT_BEAR_RALLY_CALL_MARCH = 1

MYSTERY_SHOP_LEVEL_FREE = "free"
MYSTERY_SHOP_LEVEL_WIDGETS_50 = "widgets_50"
MYSTERY_SHOP_LEVEL_WIDGETS_20 = "widgets_20"
MYSTERY_SHOP_LEVELS = (MYSTERY_SHOP_LEVEL_FREE, MYSTERY_SHOP_LEVEL_WIDGETS_50, MYSTERY_SHOP_LEVEL_WIDGETS_20)
DEFAULT_MYSTERY_SHOP_LEVEL = MYSTERY_SHOP_LEVEL_FREE

ALLIANCE_SHOP_DISCOUNT_ALL = "all"
ALLIANCE_SHOP_DISCOUNT_GT40 = "gt40"
ALLIANCE_SHOP_DISCOUNT_GT70 = "gt70"
ALLIANCE_SHOP_DISCOUNT_NONE = "none"
ALLIANCE_SHOP_DISCOUNTS = (
    ALLIANCE_SHOP_DISCOUNT_ALL,
    ALLIANCE_SHOP_DISCOUNT_GT40,
    ALLIANCE_SHOP_DISCOUNT_GT70,
    ALLIANCE_SHOP_DISCOUNT_NONE,
)
DEFAULT_ALLIANCE_SHOP_DISCOUNT = ALLIANCE_SHOP_DISCOUNT_ALL

ALLIANCE_SHOP_TEMPLATE_ORDER = (
    "transfer_pass.png",
    "fragment_pack.png",
    "mythic_shard.png",
    "pet_chest.png",
    "pet_food.png",
    "vip_10.png",
    "vip_100.png",
    "tp_advanced.png",
    "tp_alliance.png",
    "tp_random.png",
    "tp_territory.png",
    "speedup_construction_1h.png",
    "speedup_construction_5m.png",
    "speedup_healing_1h.png",
    "speedup_healing_5m.png",
    "speedup_research_1h.png",
    "speedup_research_5m.png",
    "speedup_training_1h.png",
    "speedup_training_5m.png",
    "recall_march.png",
    "chief_rename_card.png",
    "shield_2h.png",
    "shield_8h.png",
    "shield_12h.png",
)

ALLIANCE_SHOP_SIMPLE_DISCOUNTS = (ALLIANCE_SHOP_DISCOUNT_ALL, ALLIANCE_SHOP_DISCOUNT_NONE)
ALLIANCE_SHOP_SIMPLE_TEMPLATES = frozenset(
    {
        "transfer_pass.png",
        "fragment_pack.png",
        "mythic_shard.png",
        "pet_chest.png",
        "pet_food.png",
    }
)
ALLIANCE_SHOP_TEMPLATE_DEFAULTS = {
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
}

GATHER_RESOURCES = ("meat", "wood", "coal", "iron")
DEFAULT_GATHER_RESOURCE = "meat"

INTEL_MODE_CLASSIC = "classic"
INTEL_MODE_EXECUTE_ALL = "execute_all"
INTEL_MODES = (INTEL_MODE_CLASSIC, INTEL_MODE_EXECUTE_ALL)
DEFAULT_INTEL_MODE = INTEL_MODE_EXECUTE_ALL

DEBUG_MODE_ENV = "WOSUTIL_DEBUG"
EMULATORS = (EMULATOR_MUMU, EMULATOR_BLUESTACKS, EMULATOR_LDPLAYER, EMULATOR_WAYDROID)

DEFAULT_EMULATOR_PATHS = {
    EMULATOR_MUMU: {
        "base_path": MUMU_BASE_PATH,
        "instance_base_path": MUMU_INSTANCE_BASE_PATH,
    },
    EMULATOR_BLUESTACKS: {
        "base_path": BLUESTACKS_BASE_PATH,
        "config_path": BLUESTACKS_CONF,
    },
    EMULATOR_LDPLAYER: {
        "base_path": LDPLAYER_BASE_PATH,
        "instance_config_dir": LDPLAYER_INSTANCE_CONFIG_DIR,
    },
    EMULATOR_WAYDROID: {
        "instances_dir": WAYDROID_BASE_DIR,
        "adb_path": WAYDROID_ADB_PATH,
    },
}

_BEAR_TRAP_MARCH_PADDING = tuple(DEFAULT_BEAR_TRAP_MARCHES) + tuple(march for march in range(BEAR_TRAP_MARCH_MIN, BEAR_TRAP_MARCH_MAX + 1) if march not in DEFAULT_BEAR_TRAP_MARCHES)


def normalize_emulator_paths(configured_paths: object) -> dict[str, dict[str, str]]:
    """Return normalized paths for every emulator, filling missing or invalid values from defaults."""
    if not isinstance(configured_paths, dict):
        configured_paths = {}
    paths: dict[str, dict[str, str]] = {}
    for emulator, defaults in DEFAULT_EMULATOR_PATHS.items():
        emulator_config = configured_paths.get(emulator, {})
        if not isinstance(emulator_config, dict):
            emulator_config = {}
        paths[emulator] = {}
        for key, default in defaults.items():
            value = emulator_config.get(key)
            if isinstance(value, str) and value.strip():
                paths[emulator][key] = os.path.normpath(value.strip())
            else:
                paths[emulator][key] = os.path.normpath(default)
    return paths


def _debug_env_override() -> bool | None:
    """Return the WOSUTIL_DEBUG override, or None when unset or unrecognized."""
    env_value = os.environ.get(DEBUG_MODE_ENV, "").strip().lower()
    if env_value in ("1", "true", "yes", "on"):
        return True
    if env_value in ("0", "false", "no", "off"):
        return False
    return None


def _clamp_march(value: object, default: int, minimum: int, maximum: int) -> int:
    """Parse a march and clamp it into the inclusive range."""
    return max(minimum, min(maximum, safe_int(value, default)))


def _valid_march(value: object, minimum: int, maximum: int) -> int | None:
    """Return the parsed march when it is in range, else None."""
    march = safe_int(value, 0)
    if march < minimum or march > maximum:
        return None
    return march


def _normalize_task_priorities(value: object) -> dict[str, int]:
    """Return valid positive task priorities."""
    if not isinstance(value, dict):
        return {}
    priorities = {}
    for task_id, raw_priority in value.items():
        priority = safe_int(raw_priority, 0)
        if priority > 0:
            priorities[task_id] = priority
    return priorities


def alliance_shop_template_options(template_name: str) -> tuple[str, ...]:
    """Return the discount choices allowed for an Alliance Shop template filename."""
    if template_name.casefold() in ALLIANCE_SHOP_SIMPLE_TEMPLATES:
        return ALLIANCE_SHOP_SIMPLE_DISCOUNTS
    return ALLIANCE_SHOP_DISCOUNTS


def default_alliance_shop_discount(template_name: str) -> str:
    """Return the default discount choice for an Alliance Shop template filename."""
    folded = template_name.casefold()
    if folded in ALLIANCE_SHOP_TEMPLATE_DEFAULTS:
        return ALLIANCE_SHOP_TEMPLATE_DEFAULTS[folded]
    if folded.startswith("speedup_") or folded.startswith("tp_"):
        return ALLIANCE_SHOP_DISCOUNT_GT70
    if folded.startswith("shield_"):
        return ALLIANCE_SHOP_DISCOUNT_NONE
    return DEFAULT_ALLIANCE_SHOP_DISCOUNT


def normalize_alliance_shop_discounts(value: object) -> dict[str, str]:
    """Return valid template filename to Alliance Shop discount choice pairs."""
    if not isinstance(value, dict):
        return {}
    discounts: dict[str, str] = {}
    for template_name, choice in value.items():
        if not isinstance(template_name, str) or not template_name.strip():
            continue
        if not isinstance(choice, str) or choice not in ALLIANCE_SHOP_DISCOUNTS:
            continue
        if choice not in alliance_shop_template_options(template_name):
            continue
        discounts[template_name] = choice
    return discounts


def _normalize_bear_trap_marches(value: object) -> list[int]:
    """Return six valid bear trap marches, keeping valid entries and padding from defaults."""
    if not isinstance(value, list):
        return list(DEFAULT_BEAR_TRAP_MARCHES)
    cleaned = []
    for raw_march in value[:BEAR_TRAP_MARCH_COUNT]:
        march = _valid_march(raw_march, BEAR_TRAP_MARCH_MIN, BEAR_TRAP_MARCH_MAX)
        if march is not None:
            cleaned.append(march)
    for candidate in _BEAR_TRAP_MARCH_PADDING:
        if len(cleaned) >= BEAR_TRAP_MARCH_COUNT:
            break
        if candidate not in cleaned:
            cleaned.append(candidate)
    return cleaned


@dataclass
class Preferences:
    """Normalized user preferences."""

    emulator: str | None = None
    emulator_paths: dict[str, dict[str, str]] = field(default_factory=lambda: normalize_emulator_paths({}))
    task_priorities: dict[str, int] = field(default_factory=dict)
    kill_beast_march: int = DEFAULT_KILL_BEAST_MARCH
    kill_beast_march_set: bool = False
    bear_trap_marches: list[int] = field(default_factory=lambda: list(DEFAULT_BEAR_TRAP_MARCHES))
    bear_rally_call_march: int = DEFAULT_BEAR_RALLY_CALL_MARCH
    bear_rally_call_march_set: bool = False
    gather_resource: str = DEFAULT_GATHER_RESOURCE
    intel_mode: str = DEFAULT_INTEL_MODE
    mystery_shop_level: str = DEFAULT_MYSTERY_SHOP_LEVEL
    alliance_shop_discounts: dict[str, str] = field(default_factory=dict)
    debug_mode: bool = False
    remember_schedule: bool = True
    start_minimized: bool = True
    requirements_reminder_seen: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Preferences":
        """Validate, clamp and normalize a persisted raw preferences mapping."""
        raw = data if isinstance(data, dict) else {}
        kill_beast_raw = raw.get("kill_beast_march")
        return cls(
            emulator=cls.select_emulator(raw.get("emulator")),
            emulator_paths=normalize_emulator_paths(raw.get("emulator_paths")),
            task_priorities=_normalize_task_priorities(raw.get("task_priorities")),
            kill_beast_march=_clamp_march(kill_beast_raw, DEFAULT_KILL_BEAST_MARCH, KILL_BEAST_MARCH_MIN, KILL_BEAST_MARCH_MAX),
            kill_beast_march_set=_valid_march(kill_beast_raw, KILL_BEAST_MARCH_MIN, KILL_BEAST_MARCH_MAX) is not None,
            bear_trap_marches=_normalize_bear_trap_marches(raw.get("bear_trap_marches")),
            bear_rally_call_march=_clamp_march(
                raw.get("bear_rally_call_march"),
                DEFAULT_BEAR_RALLY_CALL_MARCH,
                BEAR_RALLY_CALL_MARCH_MIN,
                BEAR_RALLY_CALL_MARCH_MAX,
            ),
            bear_rally_call_march_set="bear_rally_call_march" in raw,
            gather_resource=cls.select_choice(raw.get("gather_resource"), GATHER_RESOURCES, DEFAULT_GATHER_RESOURCE),
            intel_mode=cls.select_choice(raw.get("intel_mode"), INTEL_MODES, DEFAULT_INTEL_MODE),
            mystery_shop_level=cls.select_choice(raw.get("mystery_shop_level"), MYSTERY_SHOP_LEVELS, DEFAULT_MYSTERY_SHOP_LEVEL),
            alliance_shop_discounts=normalize_alliance_shop_discounts(raw.get("alliance_shop_discounts")),
            debug_mode=raw.get("debug_mode", False) is True,
            remember_schedule=raw.get("remember_schedule", True) is not False,
            start_minimized=raw.get("start_minimized", True) is not False,
            requirements_reminder_seen=raw.get("requirements_reminder_seen", False) is True,
        )

    @staticmethod
    def select_emulator(value: object) -> str | None:
        """Return value when it is a supported emulator code, else None."""
        return value if isinstance(value, str) and value in EMULATORS else None

    @staticmethod
    def select_choice(value: object, allowed: tuple[str, ...], default: str) -> str:
        """Return value when it is one of allowed, else default."""
        return value if isinstance(value, str) and value in allowed else default

    @staticmethod
    def validate_march_input(
        value: object,
        default: int,
        minimum: int,
        maximum: int,
        label: str,
        log_message: Callable[..., Any],
    ) -> int:
        """Validate a submitted march, keeping default and logging when out of range."""
        march = safe_int(value, default)
        if march < minimum or march > maximum:
            log_message(f"{label} must be between {minimum} and {maximum}, keeping {default}.", "warning")
            return default
        return march

    @staticmethod
    def validate_march_list(values: object, minimum: int, maximum: int) -> list[int] | None:
        """Return submitted marches, or None when the list is empty or any value is invalid."""
        if not isinstance(values, list) or not values:
            return None
        marches = []
        for value in values:
            march = _valid_march(value, minimum, maximum)
            if march is None:
                return None
            marches.append(march)
        return marches

    @staticmethod
    def merge_emulator_paths(existing_paths: dict[str, dict[str, str]], raw_paths: object) -> dict[str, dict[str, str]]:
        """Merge submitted paths over existing ones, preserving omitted emulator paths and normalizing."""
        submitted = raw_paths if isinstance(raw_paths, dict) else {}
        merged: dict[str, dict[str, str]] = {}
        for emulator, defaults in DEFAULT_EMULATOR_PATHS.items():
            source = submitted.get(emulator)
            if not isinstance(source, dict):
                source = {}
            existing = existing_paths.get(emulator, {})
            merged[emulator] = {}
            for key in defaults:
                value = source.get(key)
                if isinstance(value, str):
                    merged[emulator][key] = value.strip()
                else:
                    merged[emulator][key] = existing.get(key, "")
        return normalize_emulator_paths(merged)

    def effective_debug_mode(self) -> bool:
        """Return debug_mode after applying the WOSUTIL_DEBUG environment override."""
        override = _debug_env_override()
        return self.debug_mode if override is None else override


class PreferencesStore:
    """Load, normalize and persist the preferences JSON file."""

    def __init__(self, path: str | None = None):
        """Store an optional explicit path (the configured file is used when omitted)."""
        self._path = path
        self._cache_lock = threading.Lock()
        self._cache_key: tuple[str, int | None, int | None] | None = None
        self._cache_value: Preferences | None = None

    @property
    def path(self) -> str:
        """Return the preferences file path used by this store."""
        return self._path if self._path is not None else PREFERENCES_FILE

    def load_raw(self) -> dict[str, Any]:
        """Load the persisted JSON object or an empty dict when missing or malformed."""
        data = load_json_file(self.path, default_value={})
        if not isinstance(data, dict):
            return {}
        return data

    def save_raw(self, data: dict[str, Any]) -> bool:
        """Persist a raw JSON object and invalidate the cached model."""
        saved = save_json_file(self.path, data)
        if saved:
            with self._cache_lock:
                self._cache_key = None
                self._cache_value = None
        return saved

    def load(self) -> Preferences:
        """Load and normalize the persisted preferences, caching until the file changes."""
        path = self.path
        try:
            stat = os.stat(path)
            key: tuple[str, int | None, int | None] = (path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = (path, None, None)
        with self._cache_lock:
            if self._cache_key == key and self._cache_value is not None:
                return self._cache_value
        value = Preferences.from_dict(self.load_raw())
        with self._cache_lock:
            self._cache_key = key
            self._cache_value = value
        return value

    def cached_debug_mode(self) -> bool:
        """Return the persisted debug flag, cached with the normalized model."""
        return self.load().debug_mode


_default_store = PreferencesStore()


def _load_model(preferences: dict[str, Any] | None = None) -> Preferences:
    """Return the normalized model for explicit data or the persisted file."""
    if preferences is None:
        return _default_store.load()
    return Preferences.from_dict(preferences)


def get_remember_schedule(preferences: dict[str, Any] | None = None) -> bool:
    """Return whether the task schedule is remembered between sessions.

    When enabled (default) the scheduler restores the pending tasks of every
    instance when the tool starts again: tasks keep their remaining wait and
    overdue tasks run immediately. When disabled the tool behaves like before:
    every task is scheduled to run at startup.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        bool: True when the schedule should be remembered.
    """
    return _load_model(preferences).remember_schedule


def get_debug_mode(preferences: dict[str, Any] | None = None) -> bool:
    """Return whether debug (verbose) mode is enabled.

    When enabled, debug-level log messages are written to the log file and
    shown in the GUI, and OCR debug captures are saved on failures.

    Priority: the ``WOSUTIL_DEBUG`` environment variable (``1``/``true``/
    ``yes``/``on`` enables it, ``0``/``false``/``no``/``off`` disables it),
    then the persisted preference.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        bool: True when debug mode is enabled.
    """
    override = _debug_env_override()
    if override is not None:
        return override
    if preferences is None:
        return _default_store.cached_debug_mode()
    return _load_model(preferences).debug_mode


def load_preferences() -> dict[str, Any]:
    """Load preferences from the JSON file.

    Returns:
        dict: Preferences data or an empty dict if missing/invalid.
    """
    return _default_store.load_raw()


def save_preferences(preferences: dict[str, Any]) -> bool:
    """Save preferences to the JSON file.

    Args:
        preferences (dict): Preferences data to save.

    Returns:
        bool: True if saved successfully.
    """
    return _default_store.save_raw(preferences)


def get_task_priorities(preferences: dict[str, Any] | None = None) -> dict[str, int]:
    """Get the user-defined task priorities.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        dict: Mapping of task_id to integer priority (lower = higher priority).
    """
    return dict(_load_model(preferences).task_priorities)


def get_kill_beast_march(preferences: dict[str, Any] | None = None) -> int:
    """Get the user-selected march used to kill beasts (1-12).

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        int: March number between KILL_BEAST_MARCH_MIN and KILL_BEAST_MARCH_MAX.
    """
    return _load_model(preferences).kill_beast_march


def get_kill_beast_march_assignment(preferences: dict[str, Any] | None = None) -> int | None:
    """Get the march explicitly assigned to kill beasts, if any.

    Unlike get_kill_beast_march, which always returns the effective march
    (the default when unset), this returns None unless the user picked one.
    Views use it to tell whether the value must be persisted.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        int or None: March number between KILL_BEAST_MARCH_MIN and
            KILL_BEAST_MARCH_MAX if assigned and valid, None otherwise.
    """
    model = _load_model(preferences)
    if not model.kill_beast_march_set:
        return None
    return model.kill_beast_march


def get_bear_trap_marches(preferences: dict[str, Any] | None = None) -> list[int]:
    """Get the marches used to join ally rallies during the bear trap (6 numbers 1-12).

    Each of the six slots keeps its own march number, so a slot always deploys
    with the same formation.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        list: Exactly BEAR_TRAP_MARCH_COUNT march numbers, each between
            BEAR_TRAP_MARCH_MIN and BEAR_TRAP_MARCH_MAX.
    """
    return list(_load_model(preferences).bear_trap_marches)


def get_bear_rally_call_march(preferences: dict[str, Any] | None = None) -> int:
    """Get the march used to call rallies during the bear trap (1-12).

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        int: March number between BEAR_RALLY_CALL_MARCH_MIN and
            BEAR_RALLY_CALL_MARCH_MAX.
    """
    return _load_model(preferences).bear_rally_call_march


def get_emulator(preferences: dict[str, Any] | None = None) -> str | None:
    """Get the stored emulator mode ("mumu", "bluestacks", "ldplayer" or "waydroid").

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str or None: The emulator mode, or None if unset or unknown.
    """
    return _load_model(preferences).emulator


def get_emulator_paths(preferences: dict[str, Any] | None = None) -> dict[str, dict[str, str]]:
    """Return normalized executable and instance paths for every emulator.

    Missing or malformed persisted values fall back to the standard
    installation paths, so older preference files remain fully compatible.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        dict: Mapping of emulator identifiers to their configured paths.
    """
    return {emulator: dict(paths) for emulator, paths in _load_model(preferences).emulator_paths.items()}


def get_mystery_shop_level(preferences: dict[str, Any] | None = None) -> str:
    """Get the user-selected mystery shop redemption level.

    Level "free" redeems only free items, "widgets_50" also redeems 50% off
    widgets and "widgets_20" additionally redeems 20% off widgets.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: One of MYSTERY_SHOP_LEVELS.
    """
    return _load_model(preferences).mystery_shop_level


def get_alliance_shop_discounts(preferences: dict[str, Any] | None = None) -> dict[str, str]:
    """Get the per-template discount filter choices for the Alliance Shop.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        dict: Mapping of template filename to one of ``ALLIANCE_SHOP_DISCOUNTS``.
            Templates without an entry default to ``all``.
    """
    return dict(_load_model(preferences).alliance_shop_discounts)


def get_alliance_shop_discount(template_name: str, preferences: dict[str, Any] | None = None) -> str:
    """Get the effective discount choice for one Alliance Shop template.

    Args:
        template_name (str): Template filename, e.g. ``pet_food.png``.
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: Stored choice when valid for the template, otherwise its default.
    """
    stored = _load_model(preferences).alliance_shop_discounts.get(template_name)
    options = alliance_shop_template_options(template_name)
    if stored in options:
        return stored
    return default_alliance_shop_discount(template_name)


def get_gather_resource(preferences: dict[str, Any] | None = None) -> str:
    """Get the resource selected for the ox gathering skill.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: One of ``GATHER_RESOURCES``.
    """
    return _load_model(preferences).gather_resource


def get_intel_mode(preferences: dict[str, Any] | None = None) -> str:
    """Get the selected intel mission mode.

    ``classic`` sends marches for the individual missions (beasts, survivors
    and exploration), while ``execute_all`` uses the game's Execute All button
    to complete every available mission instantly.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: One of ``INTEL_MODES``. Defaults to ``DEFAULT_INTEL_MODE`` when
            unset or invalid.
    """
    return _load_model(preferences).intel_mode


def save_emulator(emulator: str) -> bool:
    """Persist the selected emulator mode.

    Args:
        emulator (str): Emulator mode, "mumu", "bluestacks", "ldplayer" or
            "waydroid".

    Returns:
        bool: True if saved successfully.
    """
    preferences = load_preferences()
    preferences["emulator"] = emulator
    return save_preferences(preferences)


def get_start_minimized(preferences: dict[str, Any] | None = None) -> bool:
    """Return whether emulator windows are minimized when the tool starts/stops them.

    When enabled (default) every instance window is minimized right after the
    emulator is launched, so it never steals the foreground focus while the
    tool runs in the background. Windows returns the focus to whatever the
    user was doing before, and the emulator keeps rendering while minimized.
    Emulator windows left behind by MuMu on close are minimized as well.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        bool: True when emulator windows should be minimized.
    """
    return _load_model(preferences).start_minimized


def get_requirements_reminder_seen(preferences: dict[str, Any] | None = None) -> bool:
    """Return True when the first-run setup requirements reminder was shown.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        bool: True if the reminder has already been shown.
    """
    return _load_model(preferences).requirements_reminder_seen


def mark_requirements_reminder_seen() -> bool:
    """Persist that the first-run setup requirements reminder was shown.

    Returns:
        bool: True if saved successfully.
    """
    preferences = load_preferences()
    preferences["requirements_reminder_seen"] = True
    return save_preferences(preferences)
