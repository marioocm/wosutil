"""Generic screen interaction primitives.

Screenshot-based helpers to locate and click templates or OCR text.
"""

from wosutil.config import CLICK_DELAY, SCREEN_CHECK_THRESHOLD
from wosutil.emulator.emulator_manager import click_on_coordinates, delete_temp_screenshot, take_screenshot
from wosutil.emulator.image_utils import (
    find_multiple_templates,
    find_template_center_on_screen,
    find_text_center_on_screen,
)
from wosutil.utils import get_roi, get_template_path, log_message


def click_leftmost_template(session, template_name, delay=CLICK_DELAY):
    """Click the left-most occurrence of a template on the current screen.

    Args:
        session (InstanceSession): Instance session.
        template_name (str): Template name in ``TEMPLATE_PATHS``.
        delay (float): Delay after the click.

    Returns:
        bool: True when at least one template was found and clicked.
    """
    screenshot_path = take_screenshot(session)
    if not screenshot_path:
        return False
    template_path = get_template_path(template_name)
    if not template_path:
        delete_temp_screenshot(screenshot_path)
        return False

    try:
        matches = find_multiple_templates(template_path, screenshot_path)
        if not matches:
            log_message(f"Template '{template_name}' NOT found on screen.", level="warning")
            return False
        x, y, width, height = min(matches, key=lambda box: box[0])
        click_on_coordinates(x + width // 2, y + height // 2, session, delay=delay)
        log_message(f"Template '{template_name}' found, clicking its left-most match.", level="success")
        return True
    finally:
        delete_temp_screenshot(screenshot_path)


def _locate_template_center(template_name, screenshot_path, roi, gray, threshold, min_saturation=None):
    """Find a template on a screenshot and return its center.

    Args:
        template_name (str): Template name in TEMPLATE_PATHS.
        screenshot_path (str): Path to an existing screenshot.
        roi (tuple or None): Region of interest (x, y, w, h).
        gray (bool): Use gray-scale matching when True.
        threshold (float): Minimum confidence threshold for a match.
        min_saturation (float, optional): Minimum mean HSV saturation (0-255)
            of the matched area, used to reject disabled (gray) buttons.

    Returns:
        tuple or None: (cx, cy) center of the match, or None when not found.
    """
    template_path = get_template_path(template_name)
    if not template_path:
        return None
    found, center = find_template_center_on_screen(template_path, screenshot_path, threshold=threshold, roi=roi, grayscale=gray, min_saturation=min_saturation)
    if not found or not center:
        return None
    return center[0], center[1]


def _resolve_roi(roi, action):
    """Resolve an ROI name to its tuple, logging when it is unknown."""
    if not isinstance(roi, str):
        return roi
    resolved = get_roi(roi)
    if resolved is None:
        log_message(f"ROI '{roi}' not found in ROI, cannot {action}.", level="error")
    return resolved


def click_first_found_template(session, templates, roi=None, delay=CLICK_DELAY, screenshot_path=None):
    """Tries to find and click the first template in the list that matches.

    Takes a single screenshot and searches every template against it, clicking
    the first match. This avoids capturing one screenshot per template when the
    screen does not change between checks.

    Each entry can be a template name or a (template_name, gray) tuple when
    the template needs gray-scale matching.

    Args:
        session (InstanceSession): Instance session.
        templates (list): Template names or (template_name, gray) tuples.
        roi (tuple, str or None, optional): Region of interest as an (x, y, w, h)
            tuple, or an ROI name in the ROI dict (resolved via get_roi, fails
            when missing). When omitted the template is searched on the full
            screen.
        delay (float): Delay after the click.
        screenshot_path (str, optional): Reuse an already taken screenshot
            instead of capturing a new one. Only valid when the caller can
            guarantee no screen change has happened since the capture (that is,
            no click between captures).

    Returns:
        str or None: The name of the clicked template, or None if none was found.
    """
    resolved_roi = _resolve_roi(roi, "search the templates")
    if isinstance(roi, str) and resolved_roi is None:
        return None

    owned_screenshot = screenshot_path is None
    if screenshot_path is None:
        screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take a screenshot to search the templates.", level="error")
        return None
    try:
        for entry in templates:
            if isinstance(entry, tuple):
                template_name, gray = entry
            else:
                template_name, gray = entry, False
            if click_on_template(template_name, session, roi=resolved_roi, delay=delay, gray=gray, screenshot_path=screenshot_path):
                return template_name
        return None
    finally:
        if owned_screenshot:
            delete_temp_screenshot(screenshot_path)


def click_on_template(
    template_name,
    session,
    roi=None,
    delay=CLICK_DELAY,
    gray=False,
    screenshot_path=None,
    threshold=SCREEN_CHECK_THRESHOLD,
    clicks=1,
    min_saturation=None,
):
    """Takes a screenshot and clicks the center of the given template if found.

    Generic helper that replaces the repeated "screenshot -> find template ->
    click its center" pattern. The template is located once and its unchanged
    center is clicked ``clicks`` times.

    Args:
        template_name (str): Template name in TEMPLATE_PATHS.
        session (InstanceSession): Instance session.
        roi (tuple, str or None, optional): Region of interest as an (x, y, w, h)
            tuple, or an ROI name in the ROI dict (resolved via get_roi, fails
            when missing). When omitted the template is searched on the full
            screen.
        delay (float): Delay after each click.
        gray (bool): Use gray-scale matching when True.
        screenshot_path (str, optional): Reuse an already taken screenshot
            instead of capturing a new one. Only valid when the caller can
            guarantee no screen change has happened since the capture (that is,
            no click between captures).
        threshold (float): Minimum confidence threshold for a match.
        clicks (int): Number of times to click the found center.
        min_saturation (float, optional): Minimum mean HSV saturation (0-255)
            of the matched area, used to reject disabled (gray) buttons.

    Returns:
        bool: True if the template was found and clicked, False otherwise.
    """
    resolved_roi = _resolve_roi(roi, f"click on '{template_name}'")
    if isinstance(roi, str) and resolved_roi is None:
        return False

    owned_screenshot = screenshot_path is None
    if screenshot_path is None:
        screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take a screenshot to search the templates.", level="error")
        return False

    try:
        center = _locate_template_center(template_name, screenshot_path, roi=resolved_roi, gray=gray, threshold=threshold, min_saturation=min_saturation)
        if center is None:
            return False
        for _ in range(clicks):
            click_on_coordinates(center[0], center[1], session, delay=delay)
        if clicks > 1:
            log_message(f"Template '{template_name}' found; clicked it {clicks} times.", level="success")
        else:
            log_message(f"Template '{template_name}' found, clicking at ({center[0]}, {center[1]}).", level="success")
        return True
    finally:
        if owned_screenshot:
            delete_temp_screenshot(screenshot_path)


def click_on_text(text, session, roi=None, delay=CLICK_DELAY, screenshot_path=None, last=False, save_debug=True):
    """Takes a screenshot and clicks the center of the given text if found.

    Text-based counterpart of :func:`click_on_template` for menus whose
    entries kept their labels but moved around, e.g. the side menu.

    Args:
        text (str): Text to search for and click, e.g. 'Tundra Trek'.
        session (InstanceSession): Instance session.
        roi (tuple, str or None, optional): Region of interest as an (x, y, w, h)
            tuple, or an ROI name in the ROI dict (resolved via get_roi, fails
            when missing). When omitted the text is searched on the full screen.
        delay (float): Delay after the click.
        screenshot_path (str, optional): Reuse an already taken screenshot
            instead of capturing a new one. Only valid when the caller can
            guarantee no screen change has happened since the capture (that is,
            no click between captures).
        last (bool): When True click the lowest occurrence of the text instead
            of the first one.
        save_debug (bool): When False, skip saving OCR debug captures if the
            text is not found. Retrying callers use this on intermediate
            attempts so only a definitive failure is reported.

    Returns:
        bool: True if the text was found and clicked, False otherwise.
    """
    resolved_roi = _resolve_roi(roi, f"click on '{text}'")
    if isinstance(roi, str) and resolved_roi is None:
        return False

    owned_screenshot = screenshot_path is None
    if screenshot_path is None:
        screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message(f"Could not get a screenshot to click on '{text}'.", level="error")
        return False

    try:
        found, center = find_text_center_on_screen(
            screenshot_path,
            text,
            roi=resolved_roi,
            session=session,
            debug_label=f"click_text_{text}" if save_debug else None,
            last=last,
        )
        if not found or not center:
            return False

        cx, cy = center
        click_on_coordinates(cx, cy, session, delay=delay)
        log_message(f"Text '{text}' found, clicking at ({cx}, {cy}).", level="success")
        return True
    finally:
        if owned_screenshot:
            delete_temp_screenshot(screenshot_path)
