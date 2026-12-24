"""Alliance Shop template discovery and image loading for the desktop shell."""

import os
import shutil

from wosutil.config import ALLIANCE_SHOP_BUNDLED_TEMPLATES_DIR, ALLIANCE_SHOP_TEMPLATES_DIR
from wosutil.preferences import (
    ALLIANCE_SHOP_TEMPLATE_ORDER,
    alliance_shop_template_options,
    default_alliance_shop_discount,
)
from wosutil.utils import log_message

_TEMPLATE_ORDER_INDEX = {name.casefold(): index for index, name in enumerate(ALLIANCE_SHOP_TEMPLATE_ORDER)}


def ensure_alliance_shop_templates() -> int:
    """Copy bundled default templates into the writable folder when missing.

    In a frozen build the bundled templates live in the read-only PyInstaller
    folder while captured templates must be writable, so missing PNGs are
    copied once to the user templates folder without overwriting existing
    renamed or captured files.

    Returns:
        int: Number of templates copied.
    """
    source_dir = ALLIANCE_SHOP_BUNDLED_TEMPLATES_DIR
    target_dir = ALLIANCE_SHOP_TEMPLATES_DIR
    if os.path.normcase(os.path.abspath(source_dir)) == os.path.normcase(os.path.abspath(target_dir)):
        return 0
    if not os.path.isdir(source_dir):
        return 0
    try:
        os.makedirs(target_dir, exist_ok=True)
        names = os.listdir(source_dir)
    except OSError as exc:
        log_message(f"Could not seed Alliance Shop templates: {exc}", level="warning")
        return 0
    copied = 0
    for name in names:
        if not name.lower().endswith(".png"):
            continue
        source = os.path.join(source_dir, name)
        target = os.path.join(target_dir, name)
        if not os.path.isfile(source) or os.path.exists(target):
            continue
        try:
            shutil.copy2(source, target)
            copied += 1
        except OSError as exc:
            log_message(f"Could not copy Alliance Shop template '{name}': {exc}", level="warning")
    return copied


def _template_sort_key(name: str) -> tuple[int, int, str]:
    """Sort known templates in the configured UI order and unknown ones after."""
    folded = name.casefold()
    if folded in _TEMPLATE_ORDER_INDEX:
        return (0, _TEMPLATE_ORDER_INDEX[folded], folded)
    return (1, 0, folded)


def list_alliance_shop_templates(directory: str | None = None) -> list[dict]:
    """Return the PNG templates in the Alliance Shop folder in display order.

    Args:
        directory (str, optional): Templates folder. Uses the configured
            Alliance Shop folder when omitted.

    Returns:
        list: Dictionaries with ``name``, ``label``, allowed ``options`` and
            the template's ``default`` discount choice.
    """
    ensure_alliance_shop_templates()
    folder = directory if directory is not None else ALLIANCE_SHOP_TEMPLATES_DIR
    try:
        names = sorted(os.listdir(folder), key=_template_sort_key)
    except OSError:
        return []
    templates = []
    for name in names:
        if not name.lower().endswith(".png"):
            continue
        if os.path.isfile(os.path.join(folder, name)):
            templates.append(
                {
                    "name": name,
                    "label": os.path.splitext(name)[0],
                    "options": list(alliance_shop_template_options(name)),
                    "default": default_alliance_shop_discount(name),
                }
            )
    return templates


def alliance_shop_template_path(name: str, directory: str | None = None) -> str | None:
    """Return the path of an Alliance Shop template filename, or None.

    Only plain ``.png`` filenames inside the templates folder are accepted.

    Args:
        name (str): Template filename, e.g. ``speedup_training_1h.png``.
        directory (str, optional): Templates folder. Uses the configured
            Alliance Shop folder when omitted.

    Returns:
        str or None: Absolute or joined path to the existing template, or None
            when the name is unsafe or the file does not exist.
    """
    if not isinstance(name, str) or not name or not name.lower().endswith(".png"):
        return None
    if "/" in name or "\\" in name or "\x00" in name or name in {".", ".."}:
        return None
    ensure_alliance_shop_templates()
    folder = directory if directory is not None else ALLIANCE_SHOP_TEMPLATES_DIR
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        return None
    return path


def read_alliance_shop_template(name: str, directory: str | None = None) -> bytes | None:
    """Read a template PNG from the Alliance Shop folder, or None when missing.

    Args:
        name (str): Template filename.
        directory (str, optional): Templates folder override.

    Returns:
        bytes or None: PNG bytes, or None when the name is invalid or unreadable.
    """
    path = alliance_shop_template_path(name, directory)
    if path is None:
        return None
    try:
        with open(path, "rb") as template_file:
            return template_file.read()
    except OSError:
        return None
