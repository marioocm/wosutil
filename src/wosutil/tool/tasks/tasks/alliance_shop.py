"""Alliance Shop automation task: buy selected offers and capture missing templates."""

import os
import re

import cv2

from wosutil.app.alliance_shop import ensure_alliance_shop_templates
from wosutil.config import ALLIANCE_SHOP_TEMPLATES_DIR
from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    scroll_screen,
    take_screenshot,
)
from wosutil.emulator.image_utils import find_all_text_on_screen, read_text_lines_on_screen
from wosutil.preferences import (
    ALLIANCE_SHOP_DISCOUNT_ALL,
    ALLIANCE_SHOP_DISCOUNT_GT40,
    ALLIANCE_SHOP_DISCOUNT_GT70,
    ALLIANCE_SHOP_DISCOUNT_NONE,
    get_alliance_shop_discount,
    load_preferences,
)
from wosutil.tool.tasks.interactions import click_on_text
from wosutil.tool.tasks.navigation import go_alliance_shop
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import midnight_reschedule
from wosutil.utils import ensure_directory_exists, get_roi, log_message

ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS = 12 * 60 * 60
ALLIANCE_SHOP_TABS = ("Today", "Week")

# Item grid geometry at 720x1280: three columns whose icon box centers sit at
# x=139/360/580. Each template is an 88x88 square centered inside the rounded
# icon frame (no border or discount badge): left = center - 44, top = icon row
# top + 9. That keeps every icon glyph and the quantity text inside the square
# while leaving the frame and badge out, which also makes the image suitable
# for the UI item picker.
ALLIANCE_SHOP_ITEM_COLUMNS = (139, 360, 580)
ALLIANCE_SHOP_ITEM_CROP_SIZE = 88
ALLIANCE_SHOP_ITEM_CROP_TOP_OFFSET = 9
# The price button sits ~182 px below the detected icon row top (the gap
# between the icon and Limit is not clickable and the icon opens item info).
ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET = 182
ALLIANCE_SHOP_PURCHASE_SELECT_COORDINATES = (612, 700)
ALLIANCE_SHOP_PURCHASE_CONFIRM_COORDINATES = (360, 828)
ALLIANCE_SHOP_PURCHASE_DELAY = 1.0
ALLIANCE_SHOP_COLUMN_BAND_RADIUS = 35
ALLIANCE_SHOP_FOREGROUND_FRACTION = 0.85
ALLIANCE_SHOP_ICON_MIN_RUN = 104
ALLIANCE_SHOP_ICON_MAX_RUN = 116
ALLIANCE_SHOP_ROW_ALIGN_TOLERANCE = 2

# Today shows 3 rows and has a hidden 4th row at the bottom; one long swipe
# reaches it. Week shows all 9 items at once and never scrolls.
ALLIANCE_SHOP_TAB_SCROLL_COUNTS = {"Today": 1, "Week": 0}
ALLIANCE_SHOP_SCROLL_START = (360, 900)
ALLIANCE_SHOP_SCROLL_END = (360, 450)
ALLIANCE_SHOP_SCROLL_DURATION_MS = 400
ALLIANCE_SHOP_SCROLL_HOLD_END_MS = 400
ALLIANCE_SHOP_SCROLL_DELAY = 1.0

# Same-item crops from different scroll positions can differ slightly from
# subpixel rendering, so the comparison blurs both images 3x3 before matching.
# Same-item crops correlate above 0.97 after blurring; different gold
# quantities (10 vs 100) correlate up to ~0.95, so 0.96 separates them while
# tolerating the ±2 px alignment allowed here.
ALLIANCE_SHOP_DUPLICATE_THRESHOLD = 0.96
ALLIANCE_SHOP_MATCH_PADDING = 2

# Templates saved before the square crop fix were 88x110 rectangles that cut
# 16 px from the icon's left side. They are compared on their overlapping core
# (new crop columns 10..87 against the legacy image) with a slightly lower
# threshold so renamed legacy files are recognized and upgraded in place
# without losing their names.
ALLIANCE_SHOP_LEGACY_TEMPLATE_SHAPE = (110, 88, 3)
ALLIANCE_SHOP_LEGACY_CORE_LEFT = 10
ALLIANCE_SHOP_LEGACY_DUPLICATE_THRESHOLD = 0.94

# Discount badge text box geometry relative to the item icon (center x and
# top y), and tolerances to assign each OCR badge to its card.
ALLIANCE_SHOP_BADGE_X_OFFSET = 73
ALLIANCE_SHOP_BADGE_Y_OFFSET = 47
ALLIANCE_SHOP_BADGE_X_TOLERANCE = 25
ALLIANCE_SHOP_BADGE_Y_TOLERANCE = 20

ALLIANCE_SHOP_TEMPLATE_PREFIX = "alliance_shop_item_"
_ALLIANCE_SHOP_TEMPLATE_RE = re.compile(r"^alliance_shop_item_(\d+)\.png$")
_ALLIANCE_SHOP_DISCOUNT_RE = re.compile(r"^-\s*(\d{1,3})%$")


def detect_alliance_shop_item_rows(image_bgr):
    """Detect the top y coordinate of every fully visible item icon row.

    The card background is cyan while each icon square (with its border and
    artwork) is not. For each of the three fixed columns, rows where most of
    the central band differs from the card background form contiguous runs;
    only runs matching the ~110 px icon height count (the shorter runs are
    Limit labels and price bars). A row is kept when all three columns agree
    on it, and runs clipped by the content viewport are ignored.

    Args:
        image_bgr (np.ndarray): Screenshot in BGR format.

    Returns:
        list: Sorted top y coordinates of the visible item icon rows.
    """
    if image_bgr is None or image_bgr.ndim != 3 or image_bgr.size == 0:
        return []
    roi = get_roi("alliance_shop_content")
    if not roi:
        return []

    roi_x, roi_y, roi_width, roi_height = roi
    height, width = image_bgr.shape[:2]
    y_start = max(0, roi_y)
    y_end = min(height, roi_y + roi_height)
    x_end = min(width, roi_x + roi_width)
    if y_start >= y_end:
        return []

    blue = image_bgr[:, :, 0]
    green = image_bgr[:, :, 1]
    red = image_bgr[:, :, 2]
    card_background = (red < 30) & (green >= 140) & (green <= 250) & (blue >= 190)

    rows_per_column = []
    for center_x in ALLIANCE_SHOP_ITEM_COLUMNS:
        x_start = max(roi_x, center_x - ALLIANCE_SHOP_COLUMN_BAND_RADIUS)
        x_stop = min(x_end, center_x + ALLIANCE_SHOP_COLUMN_BAND_RADIUS + 1)
        if x_start >= x_stop:
            rows_per_column.append([])
            continue
        foreground_fraction = (~card_background[y_start:y_end, x_start:x_stop]).mean(axis=1)
        column_rows = []
        run_start = None
        for offset, fraction in enumerate(foreground_fraction):
            if fraction > ALLIANCE_SHOP_FOREGROUND_FRACTION:
                if run_start is None:
                    run_start = offset
            elif run_start is not None:
                run_length = offset - run_start
                if ALLIANCE_SHOP_ICON_MIN_RUN <= run_length <= ALLIANCE_SHOP_ICON_MAX_RUN and run_start > 0:
                    column_rows.append(y_start + run_start)
                run_start = None
        # Runs touching the viewport edges are clipped partial icons and are
        # intentionally skipped, so only runs closed by a foreground gap count.
        rows_per_column.append(column_rows)

    detected_rows = []
    for candidate_y in rows_per_column[0]:
        aligned = True
        for column_rows in rows_per_column[1:]:
            if not any(abs(candidate_y - other_y) <= ALLIANCE_SHOP_ROW_ALIGN_TOLERANCE for other_y in column_rows):
                aligned = False
                break
        if aligned:
            detected_rows.append(candidate_y)
    return sorted(detected_rows)


def crop_alliance_shop_item(image_bgr, row_y, column_center):
    """Crop one item icon as a centered square without border or badge.

    Args:
        image_bgr (np.ndarray): Screenshot in BGR format.
        row_y (int): Icon row top coordinate returned by detection.
        column_center (int): Icon column center x coordinate.

    Returns:
        np.ndarray: Centered 88x88 px icon image (BGR).
    """
    size = ALLIANCE_SHOP_ITEM_CROP_SIZE
    left = column_center - size // 2
    top = row_y + ALLIANCE_SHOP_ITEM_CROP_TOP_OFFSET
    return image_bgr[top : top + size, left : left + size].copy()


def _padded_match_score(item_bgr, template_bgr):
    """Return the best blurred normalized correlation allowing a ±2 px shift."""
    item_blurred = cv2.GaussianBlur(item_bgr, (3, 3), 0)
    template_blurred = cv2.GaussianBlur(template_bgr, (3, 3), 0)
    padding = ALLIANCE_SHOP_MATCH_PADDING
    padded = cv2.copyMakeBorder(item_blurred, padding, padding, padding, padding, cv2.BORDER_REPLICATE)
    return float(cv2.matchTemplate(padded, template_blurred, cv2.TM_CCOEFF_NORMED).max())


def _legacy_match_score(item_bgr, legacy_bgr):
    """Return the correlation of a new crop's core inside a legacy 88x110 crop."""
    core = item_bgr[:, ALLIANCE_SHOP_LEGACY_CORE_LEFT:]
    if core.size == 0 or core.shape[0] > legacy_bgr.shape[0] or core.shape[1] > legacy_bgr.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(legacy_bgr, core, cv2.TM_CCOEFF_NORMED).max())


def find_matching_alliance_shop_item(item_bgr, existing_templates):
    """Find the best matching stored template for a captured item crop.

    New-format square templates are compared with a padded match. Legacy
    88x110 templates are compared on the core region both crops share.

    Args:
        item_bgr (np.ndarray): New 88x88 item crop in BGR format.
        existing_templates (list): (path, image) pairs loaded from the
            Alliance Shop templates folder.

    Returns:
        tuple or None: (index, path, image, score) for the best template above
            its format's threshold, or None when nothing matches.
    """
    if item_bgr is None or item_bgr.size == 0:
        return None
    expected_square = (ALLIANCE_SHOP_ITEM_CROP_SIZE, ALLIANCE_SHOP_ITEM_CROP_SIZE, 3)
    best = None
    for index, (path, image) in enumerate(existing_templates):
        if image is None:
            continue
        if image.shape == item_bgr.shape:
            score = _padded_match_score(item_bgr, image)
            threshold = ALLIANCE_SHOP_DUPLICATE_THRESHOLD
        elif image.shape == ALLIANCE_SHOP_LEGACY_TEMPLATE_SHAPE and item_bgr.shape == expected_square:
            score = _legacy_match_score(item_bgr, image)
            threshold = ALLIANCE_SHOP_LEGACY_DUPLICATE_THRESHOLD
        else:
            continue
        if score >= threshold and (best is None or score > best[3]):
            best = (index, path, image, score)
    return best


def is_alliance_shop_item_duplicate(item_bgr, existing_templates):
    """Return True when an item crop matches any already stored template.

    Args:
        item_bgr (np.ndarray): Cropped item icon in BGR format.
        existing_templates (list): (path, image) pairs loaded from the folder.

    Returns:
        bool: True when a matching template already exists.
    """
    return find_matching_alliance_shop_item(item_bgr, existing_templates) is not None


def load_alliance_shop_item_templates(directory=None):
    """Load every PNG template in the folder along with its path.

    Loading all PNG files (not only generated numeric names) means renamed
    templates still take part in deduplication and keep their names. The path
    is returned so legacy crops can be upgraded in place.

    Args:
        directory (str, optional): Templates directory. Uses the configured
            Alliance Shop folder when omitted.

    Returns:
        list: (path, image) pairs sorted by filename.
    """
    if directory is None:
        directory = ALLIANCE_SHOP_TEMPLATES_DIR
    templates = []
    if not os.path.isdir(directory):
        return templates
    try:
        names = sorted(os.listdir(directory))
    except OSError as exc:
        log_message(f"Could not list alliance shop templates directory '{directory}': {exc}", level="warning")
        return templates
    for name in names:
        if not name.lower().endswith(".png"):
            continue
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        image = cv2.imread(path)
        if image is not None:
            templates.append((path, image))
    return templates


def _write_template_image(path, item_bgr):
    """Write a template PNG and log an error when it cannot be written."""
    if cv2.imwrite(path, item_bgr):
        return True
    log_message(f"Could not write alliance shop template: {path}", level="error")
    return False


def _upgrade_legacy_alliance_shop_template(item_bgr, path):
    """Replace a legacy rectangular template with the new square crop, keeping its filename."""
    if not _write_template_image(path, item_bgr):
        return False
    log_message(f"Updated legacy alliance shop template to the new square crop: {os.path.basename(path)}", level="success")
    return True


def save_alliance_shop_item(item_bgr, directory=None):
    """Save a new item crop with the next sequential template filename.

    Args:
        item_bgr (np.ndarray): Cropped item icon in BGR format.
        directory (str, optional): Templates directory. Uses the configured
            Alliance Shop folder when omitted.

    Returns:
        str or None: Path of the saved PNG, or None when it could not be written.
    """
    if directory is None:
        directory = ALLIANCE_SHOP_TEMPLATES_DIR
    if not ensure_directory_exists(directory):
        return None
    try:
        names = os.listdir(directory)
    except OSError as exc:
        log_message(f"Could not list alliance shop templates directory '{directory}': {exc}", level="error")
        return None
    indexes = []
    for name in names:
        match = _ALLIANCE_SHOP_TEMPLATE_RE.match(name)
        if match:
            indexes.append(int(match.group(1)))
    next_index = max(indexes, default=0) + 1
    path = os.path.join(directory, f"{ALLIANCE_SHOP_TEMPLATE_PREFIX}{next_index:03d}.png")
    while os.path.exists(path):
        next_index += 1
        path = os.path.join(directory, f"{ALLIANCE_SHOP_TEMPLATE_PREFIX}{next_index:03d}.png")
    if not _write_template_image(path, item_bgr):
        return None
    return path


def parse_alliance_shop_discounts(lines):
    """Extract discount badge readings from OCR text lines.

    Args:
        lines (list): (text, (x, y, w, h)) OCR lines.

    Returns:
        list: (discount_percent, (x, y, w, h)) pairs for badges shaped like '-50%'.
    """
    discounts = []
    for text, box in lines:
        match = _ALLIANCE_SHOP_DISCOUNT_RE.match(text.strip())
        if match:
            discounts.append((int(match.group(1)), box))
    return discounts


def _discount_for_cell(discounts, row_y, column_center):
    """Return the discount percent shown on one item card, or None."""
    expected_center_x = column_center - ALLIANCE_SHOP_BADGE_X_OFFSET
    expected_y = row_y - ALLIANCE_SHOP_BADGE_Y_OFFSET
    best = None
    for percent, (x, y, width, _height) in discounts:
        center_x = x + width / 2
        dx = abs(center_x - expected_center_x)
        dy = abs(y - expected_y)
        if dx <= ALLIANCE_SHOP_BADGE_X_TOLERANCE and dy <= ALLIANCE_SHOP_BADGE_Y_TOLERANCE:
            distance = dx + dy
            if best is None or distance < best[0]:
                best = (distance, percent)
    return None if best is None else best[1]


def _read_alliance_shop_lines(screenshot_path):
    """Read all OCR text lines from the Alliance Shop content area."""
    roi = get_roi("alliance_shop_content")
    if not roi:
        return []
    try:
        return read_text_lines_on_screen(screenshot_path, roi=roi)
    except Exception as exc:
        log_message(f"Could not read alliance shop discounts: {exc}", level="warning")
        return []


def _read_alliance_shop_discounts(screenshot_path):
    """Read discount badge texts from a shop screenshot with OCR."""
    return parse_alliance_shop_discounts(_read_alliance_shop_lines(screenshot_path))


def _row_tops_from_discounts(discounts):
    """Estimate icon row top y coordinates from OCR discount badge boxes."""
    estimates = []
    for _percent, (x, y, width, _height) in discounts:
        badge_center_x = x + width / 2
        if not any(abs(badge_center_x - (column - ALLIANCE_SHOP_BADGE_X_OFFSET)) <= ALLIANCE_SHOP_BADGE_X_TOLERANCE for column in ALLIANCE_SHOP_ITEM_COLUMNS):
            continue
        estimates.append(y + ALLIANCE_SHOP_BADGE_Y_OFFSET)
    estimates.sort()
    rows = []
    cluster = []
    for value in estimates:
        if cluster and value - cluster[-1] > 15:
            rows.append(round(cluster[len(cluster) // 2]))
            cluster = []
        cluster.append(value)
    if cluster:
        rows.append(round(cluster[len(cluster) // 2]))
    return rows


def _soldout_cells(lines, rows):
    """Return (row_y, column_center) cells still showing a Sold out label."""
    soldout = set()
    for text, (x, y, width, height) in lines:
        if "sold out" not in text.casefold():
            continue
        center_x = x + width / 2
        center_y = y + height / 2
        if not rows:
            continue
        column = min(ALLIANCE_SHOP_ITEM_COLUMNS, key=lambda value: abs(value - center_x))
        row_y = min(rows, key=lambda value: abs(value + ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET - center_y))
        if abs(column - center_x) <= 60 and abs(row_y + ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET - center_y) <= 60:
            soldout.add((row_y, column))
    return soldout


def _scroll_alliance_shop_down(session):
    """Scroll the Today item list once with a long, fast swipe."""
    scroll_screen(
        ALLIANCE_SHOP_SCROLL_START[0],
        ALLIANCE_SHOP_SCROLL_START[1],
        ALLIANCE_SHOP_SCROLL_END[0],
        ALLIANCE_SHOP_SCROLL_END[1],
        ALLIANCE_SHOP_SCROLL_DURATION_MS,
        session,
        hold_end_ms=ALLIANCE_SHOP_SCROLL_HOLD_END_MS,
        delay=ALLIANCE_SHOP_SCROLL_DELAY,
    )


def _has_alliance_shop_tabs(screenshot_path):
    """Return True when the bottom Today and Week tabs are visible in the shop."""
    roi = get_roi("alliance_shop_tabs")
    if not roi:
        return False
    today = find_all_text_on_screen(screenshot_path, "Today", roi=roi)
    week = find_all_text_on_screen(screenshot_path, "Week", roi=roi)
    return bool(today) and bool(week)


def _ensure_alliance_shop_screen(session):
    """Verify the shop opened by checking the Today and Week tabs by OCR."""
    screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take screenshot to verify the alliance shop screen.", level="error")
        return False
    try:
        return _has_alliance_shop_tabs(screenshot_path)
    finally:
        delete_temp_screenshot(screenshot_path)


def _should_buy_alliance_shop_item(choice, discount_percent):
    """Return True when an item's discount satisfies its template choice."""
    if choice == ALLIANCE_SHOP_DISCOUNT_NONE:
        return False
    if choice == ALLIANCE_SHOP_DISCOUNT_ALL:
        return True
    if discount_percent is None:
        return False
    if choice == ALLIANCE_SHOP_DISCOUNT_GT40:
        return discount_percent > 40
    if choice == ALLIANCE_SHOP_DISCOUNT_GT70:
        return discount_percent > 70
    return False


def _buy_alliance_shop_item(session, column_center, row_y):
    """Purchase one item by clicking its price button below the icon and confirming."""
    click_y = row_y + ALLIANCE_SHOP_ITEM_CLICK_BELOW_OFFSET
    click_on_coordinates(column_center, click_y, session, delay=ALLIANCE_SHOP_PURCHASE_DELAY)
    click_on_coordinates(*ALLIANCE_SHOP_PURCHASE_SELECT_COORDINATES, session, delay=ALLIANCE_SHOP_PURCHASE_DELAY)
    click_on_coordinates(*ALLIANCE_SHOP_PURCHASE_CONFIRM_COORDINATES, session, delay=ALLIANCE_SHOP_PURCHASE_DELAY)


def _capture_alliance_shop_tab(session, tab):
    """Buy selected items and capture missing templates from one tab.

    Takes a screenshot, detects the visible item icons, reads the discount
    badges with OCR, saves icons that match no existing template (legacy
    rectangular crops are upgraded in place keeping their filename), and buys
    each visible offer whose discount matches its template preference. Today
    performs one long downward scroll to reveal its hidden fourth row; Week
    fits all nine items and does not scroll. The overlapping rows in Today's
    second screenshot are used only for template dedupe, not bought twice.

    Args:
        session (InstanceSession): Instance session.
        tab (str): Tab name used in logs ('Today' or 'Week').

    Returns:
        int or None: Number of newly saved templates, or None when a screenshot
            could not be taken or loaded.
    """
    ensure_alliance_shop_templates()
    existing_templates = load_alliance_shop_item_templates()
    stored_preferences = load_preferences()
    new_items = 0
    upgraded_items = 0
    purchased_items = 0
    scroll_count = ALLIANCE_SHOP_TAB_SCROLL_COUNTS.get(tab, 0)
    previous_rows = None
    for scroll_index in range(scroll_count + 1):
        session.runtime.stop_signal.check()
        screenshot_path = take_screenshot(session)
        if not screenshot_path:
            log_message(f"Could not take screenshot for the alliance shop '{tab}' tab.", level="error")
            return None
        try:
            image_bgr = cv2.imread(screenshot_path)
            if image_bgr is None:
                log_message("Could not load the alliance shop screenshot.", level="error")
                return None
            lines = _read_alliance_shop_lines(screenshot_path)
            discounts = parse_alliance_shop_discounts(lines)
            rows = detect_alliance_shop_item_rows(image_bgr)
            for row_y in _row_tops_from_discounts(discounts):
                if not any(abs(row_y - existing) <= 8 for existing in rows):
                    rows.append(row_y)
            rows.sort()
            soldout_cells = _soldout_cells(lines, rows)
            if scroll_index == 0:
                purchase_rows = rows
            elif previous_rows is not None and rows != previous_rows and rows:
                # The single scroll reveals one new bottom row; upper rows overlap.
                purchase_rows = rows[-1:]
            else:
                purchase_rows = []
            purchase_row_set = set(purchase_rows)
            purchases = []
            for row_y in rows:
                for column_center in ALLIANCE_SHOP_ITEM_COLUMNS:
                    if (row_y, column_center) in soldout_cells:
                        continue
                    item_bgr = crop_alliance_shop_item(image_bgr, row_y, column_center)
                    if item_bgr.size == 0:
                        continue
                    discount = _discount_for_cell(discounts, row_y, column_center)
                    match = find_matching_alliance_shop_item(item_bgr, existing_templates)
                    if match is not None:
                        index, path, image, _score = match
                        template_name = os.path.basename(path)
                        if image.shape != item_bgr.shape:
                            if _upgrade_legacy_alliance_shop_template(item_bgr, path):
                                existing_templates[index] = (path, item_bgr)
                                upgraded_items += 1
                        else:
                            log_message(f"Alliance shop item already captured on '{tab}' tab, skipping.", level="debug")
                    else:
                        saved_path = save_alliance_shop_item(item_bgr)
                        if not saved_path:
                            continue
                        existing_templates.append((saved_path, item_bgr))
                        new_items += 1
                        template_name = os.path.basename(saved_path)
                        discount_text = f"-{discount}%" if discount is not None else "discount not read"
                        log_message(f"Captured new alliance shop item on '{tab}' tab ({discount_text}): {template_name}", level="success")
                    if row_y not in purchase_row_set:
                        continue
                    choice = get_alliance_shop_discount(template_name, stored_preferences)
                    if _should_buy_alliance_shop_item(choice, discount):
                        purchases.append((template_name, discount, row_y, column_center))

            for template_name, discount, row_y, column_center in purchases:
                discount_text = f"-{discount}%" if discount is not None else "discount not read"
                log_message(f"Buying alliance shop item on '{tab}' tab ({discount_text}): {template_name}", level="info")
                _buy_alliance_shop_item(session, column_center, row_y)
                purchased_items += 1
                log_message(f"Bought alliance shop item on '{tab}' tab: {template_name}", level="success")
            previous_rows = rows
        finally:
            delete_temp_screenshot(screenshot_path)
        if scroll_index < scroll_count:
            _scroll_alliance_shop_down(session)
    log_message(
        f"Alliance shop '{tab}' tab: {new_items} new item(s) captured, {upgraded_items} legacy template(s) upgraded, {purchased_items} item(s) bought.",
        level="info",
    )
    return new_items


def _leave_alliance_shop(session):
    """Close the Alliance Shop and alliance screen back to the city."""
    press_android_back_button(session)
    press_android_back_button(session)


def capture_alliance_shop_items(session):
    """Buy chosen Alliance Shop offers and capture missing item templates.

    Opens the Alliance Shop from the alliance tab, verifies the Today and Week
    tabs are visible, buys each visible offer whose OCR discount satisfies the
    template's saved preference (all, >40%, >70%, or none), saves every item
    icon not captured before as a centered 88x88
    ``alliance_shop_item_NNN.png`` (legacy rectangular crops are upgraded in
    place keeping their filenames), presses Android back twice to return to
    the city, and reschedules to the next 00:00 UTC (12 hours fallback when
    the UTC clock was not read yet).

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting alliance shop purchases and item capture...", level="info")
    if not go_alliance_shop(session):
        return TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
    if not _ensure_alliance_shop_screen(session):
        log_message("Alliance shop screen NOT confirmed (Today/Week tabs missing). Aborting.", level="warning")
        _leave_alliance_shop(session)
        return TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)

    total_new = 0
    for tab in ALLIANCE_SHOP_TABS:
        if not click_on_text(tab, session, roi="alliance_shop_tabs", delay=1.0):
            log_message(f"Alliance shop '{tab}' tab NOT found. Aborting.", level="warning")
            _leave_alliance_shop(session)
            return TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
        new_items = _capture_alliance_shop_tab(session, tab)
        if new_items is None:
            log_message(f"Alliance shop task failed on the '{tab}' tab. Aborting.", level="warning")
            _leave_alliance_shop(session)
            return TaskResult(False, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
        total_new += new_items

    log_message(f"Alliance shop task finished: {total_new} new item(s) saved to {ALLIANCE_SHOP_TEMPLATES_DIR}.", level="success")
    reschedule = midnight_reschedule(session, ALLIANCE_SHOP_FALLBACK_RESCHEDULE_SECONDS)
    _leave_alliance_shop(session)
    return TaskResult(True, reschedule)
