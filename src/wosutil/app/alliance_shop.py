"""Alliance Shop template discovery and image loading for the desktop shell."""

import os

from wosutil.config import ALLIANCE_SHOP_TEMPLATES_DIR


def list_alliance_shop_templates(directory: str | None = None) -> list[dict[str, str]]:
    """Return the PNG templates in the Alliance Shop folder sorted by filename.

    Args:
        directory (str, optional): Templates folder. Uses the configured
            Alliance Shop folder when omitted.

    Returns:
        list: Dictionaries with ``name`` (filename) and ``label`` (stem).
    """
    folder = directory if directory is not None else ALLIANCE_SHOP_TEMPLATES_DIR
    try:
        names = sorted(os.listdir(folder), key=str.casefold)
    except OSError:
        return []
    templates = []
    for name in names:
        if not name.lower().endswith(".png"):
            continue
        if os.path.isfile(os.path.join(folder, name)):
            templates.append({"name": name, "label": os.path.splitext(name)[0]})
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
