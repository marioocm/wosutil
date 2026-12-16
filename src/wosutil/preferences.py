"""User preferences module.

Persists user-level settings such as task priorities and the march used to
kill beasts, so they can be changed from the Preferences tab instead of
editing task_definitions.py.
"""

import os
import threading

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

GATHER_RESOURCES = ("meat", "wood", "coal", "iron")
DEFAULT_GATHER_RESOURCE = "meat"

INTEL_MODE_CLASSIC = "classic"
INTEL_MODE_EXECUTE_ALL = "execute_all"
INTEL_MODES = (INTEL_MODE_CLASSIC, INTEL_MODE_EXECUTE_ALL)
DEFAULT_INTEL_MODE = INTEL_MODE_EXECUTE_ALL

DEBUG_MODE_ENV = "WOSUTIL_DEBUG"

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


def get_remember_schedule(preferences=None):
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
    if preferences is None:
        preferences = load_preferences()
    return preferences.get("remember_schedule", True) is not False


_debug_mode_cache_key = None
_debug_mode_cache_value = False
_debug_mode_cache_lock = threading.Lock()


def _file_debug_mode() -> bool:
    """Read debug mode from disk, caching it until the file changes."""
    global _debug_mode_cache_key, _debug_mode_cache_value
    try:
        stat = os.stat(PREFERENCES_FILE)
        key = (PREFERENCES_FILE, stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = (PREFERENCES_FILE, None, None)
    with _debug_mode_cache_lock:
        if _debug_mode_cache_key == key:
            return _debug_mode_cache_value
    value = load_preferences().get("debug_mode", False) is True
    with _debug_mode_cache_lock:
        _debug_mode_cache_key = key
        _debug_mode_cache_value = value
    return value


def get_debug_mode(preferences=None):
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
    env_value = os.environ.get(DEBUG_MODE_ENV, "").strip().lower()
    if env_value:
        if env_value in ("1", "true", "yes", "on"):
            return True
        if env_value in ("0", "false", "no", "off"):
            return False
    if preferences is None:
        return _file_debug_mode()
    return preferences.get("debug_mode", False) is True


def load_preferences():
    """Load preferences from the JSON file.

    Returns:
        dict: Preferences data or an empty dict if missing/invalid.
    """
    preferences = load_json_file(PREFERENCES_FILE, default_value={})
    if not isinstance(preferences, dict):
        return {}
    return preferences


def save_preferences(preferences):
    """Save preferences to the JSON file.

    Args:
        preferences (dict): Preferences data to save.

    Returns:
        bool: True if saved successfully.
    """
    global _debug_mode_cache_key
    saved = save_json_file(PREFERENCES_FILE, preferences)
    if saved:
        with _debug_mode_cache_lock:
            _debug_mode_cache_key = None
    return saved


def get_task_priorities(preferences=None):
    """Get the user-defined task priorities.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        dict: Mapping of task_id to integer priority (lower = higher priority).
    """
    if preferences is None:
        preferences = load_preferences()
    priorities = preferences.get("task_priorities", {})
    if not isinstance(priorities, dict):
        return {}
    clean_priorities = {}
    for task_id, value in priorities.items():
        priority = safe_int(value, 0)
        if priority > 0:
            clean_priorities[task_id] = priority
    return clean_priorities


def get_kill_beast_march(preferences=None):
    """Get the user-selected march used to kill beasts (1-12).

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        int: March number between KILL_BEAST_MARCH_MIN and KILL_BEAST_MARCH_MAX.
    """
    if preferences is None:
        preferences = load_preferences()
    march = safe_int(preferences.get("kill_beast_march"), DEFAULT_KILL_BEAST_MARCH)
    return max(KILL_BEAST_MARCH_MIN, min(KILL_BEAST_MARCH_MAX, march))


def get_kill_beast_march_assignment(preferences=None):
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
    if preferences is None:
        preferences = load_preferences()
    march = safe_int(preferences.get("kill_beast_march"), 0)
    if march < KILL_BEAST_MARCH_MIN or march > KILL_BEAST_MARCH_MAX:
        return None
    return march


def get_bear_trap_marches(preferences=None):
    """Get the marches used to join ally rallies during the bear trap (6 numbers 1-12).

    Each of the six slots keeps its own march number, so a slot always deploys
    with the same formation.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        list: Exactly BEAR_TRAP_MARCH_COUNT march numbers, each between
            BEAR_TRAP_MARCH_MIN and BEAR_TRAP_MARCH_MAX.
    """
    if preferences is None:
        preferences = load_preferences()
    marches = preferences.get("bear_trap_marches")
    if not isinstance(marches, list):
        return list(DEFAULT_BEAR_TRAP_MARCHES)
    cleaned = []
    for value in marches[:BEAR_TRAP_MARCH_COUNT]:
        march = safe_int(value, 0)
        if BEAR_TRAP_MARCH_MIN <= march <= BEAR_TRAP_MARCH_MAX:
            cleaned.append(march)
    # Fill missing slots with the default marches first, so a short or corrupt
    # list does not reuse march 1 (kept for calling our own rally).
    padding = DEFAULT_BEAR_TRAP_MARCHES + [march for march in range(BEAR_TRAP_MARCH_MIN, BEAR_TRAP_MARCH_MAX + 1) if march not in DEFAULT_BEAR_TRAP_MARCHES]
    while len(cleaned) < BEAR_TRAP_MARCH_COUNT:
        for candidate in padding:
            if candidate not in cleaned:
                cleaned.append(candidate)
                break
    return cleaned


def get_bear_rally_call_march(preferences=None):
    """Get the march used to call rallies during the bear trap (1-12).

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        int: March number between BEAR_RALLY_CALL_MARCH_MIN and
            BEAR_RALLY_CALL_MARCH_MAX.
    """
    if preferences is None:
        preferences = load_preferences()
    march = safe_int(preferences.get("bear_rally_call_march"), DEFAULT_BEAR_RALLY_CALL_MARCH)
    return max(BEAR_RALLY_CALL_MARCH_MIN, min(BEAR_RALLY_CALL_MARCH_MAX, march))


def get_emulator(preferences=None):
    """Get the stored emulator mode ("mumu", "bluestacks", "ldplayer" or "waydroid").

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str or None: The emulator mode, or None if unset or unknown.
    """
    if preferences is None:
        preferences = load_preferences()
    emulator = preferences.get("emulator")
    if emulator not in (EMULATOR_MUMU, EMULATOR_BLUESTACKS, EMULATOR_LDPLAYER, EMULATOR_WAYDROID):
        return None
    return emulator


def get_emulator_paths(preferences=None):
    """Return normalized executable and instance paths for every emulator.

    Missing or malformed persisted values fall back to the standard
    installation paths, so older preference files remain fully compatible.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        dict: Mapping of emulator identifiers to their configured paths.
    """
    if preferences is None:
        preferences = load_preferences()
    configured_paths = preferences.get("emulator_paths", {})
    if not isinstance(configured_paths, dict):
        configured_paths = {}

    def normalized_path(emulator_config, key, default):
        value = emulator_config.get(key)
        if isinstance(value, str) and value.strip():
            return os.path.normpath(value.strip())
        return os.path.normpath(default)

    paths = {}
    for emulator, defaults in DEFAULT_EMULATOR_PATHS.items():
        emulator_config = configured_paths.get(emulator, {})
        if not isinstance(emulator_config, dict):
            emulator_config = {}
        paths[emulator] = {key: normalized_path(emulator_config, key, default) for key, default in defaults.items()}
    return paths


def get_mystery_shop_level(preferences=None):
    """Get the user-selected mystery shop redemption level.

    Level "free" redeems only free items, "widgets_50" also redeems 50% off
    widgets and "widgets_20" additionally redeems 20% off widgets.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: One of MYSTERY_SHOP_LEVELS.
    """
    if preferences is None:
        preferences = load_preferences()
    level = preferences.get("mystery_shop_level", DEFAULT_MYSTERY_SHOP_LEVEL)
    if level not in MYSTERY_SHOP_LEVELS:
        return DEFAULT_MYSTERY_SHOP_LEVEL
    return level


def get_gather_resource(preferences=None):
    """Get the resource selected for the ox gathering skill.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        str: One of ``GATHER_RESOURCES``.
    """
    if preferences is None:
        preferences = load_preferences()
    resource = preferences.get("gather_resource", DEFAULT_GATHER_RESOURCE)
    if resource not in GATHER_RESOURCES:
        return DEFAULT_GATHER_RESOURCE
    return resource


def get_intel_mode(preferences=None):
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
    if preferences is None:
        preferences = load_preferences()
    mode = preferences.get("intel_mode", DEFAULT_INTEL_MODE)
    if mode not in INTEL_MODES:
        return DEFAULT_INTEL_MODE
    return mode


def save_emulator(emulator):
    """Persist the selected emulator mode.

    Args:
        emulator (str): Emulator mode, "mumu", "bluestacks", "ldplayer" or
            "waydroid".

    Returns:
        bool: True if saved successfully.
    """
    preferences = load_preferences() or {}
    preferences["emulator"] = emulator
    return save_preferences(preferences)


def get_start_minimized(preferences=None):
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
    if preferences is None:
        preferences = load_preferences()
    return preferences.get("start_minimized", True) is not False


def get_requirements_reminder_seen(preferences=None):
    """Return True when the first-run setup requirements reminder was shown.

    Args:
        preferences (dict, optional): Preferences data. If None, loads from disk.

    Returns:
        bool: True if the reminder has already been shown.
    """
    if preferences is None:
        preferences = load_preferences()
    return preferences.get("requirements_reminder_seen", False) is True


def mark_requirements_reminder_seen():
    """Persist that the first-run setup requirements reminder was shown.

    Returns:
        bool: True if saved successfully.
    """
    preferences = load_preferences() or {}
    preferences["requirements_reminder_seen"] = True
    return save_preferences(preferences)
