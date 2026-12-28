"""Image processing utilities for template matching and OCR.

Provides functions for finding templates on screen, reading text from screenshots,
and managing template caching.
"""

import os
import re
import time
from collections.abc import Sequence

import cv2
import numpy as np
from PIL import Image

from wosutil.config import DEBUG_DIR, SCREEN_CHECK_THRESHOLD
from wosutil.emulator import ocr
from wosutil.stop import ToolStopped
from wosutil.utils import ensure_directory_exists, log_message

# Template cache to avoid reloading images
_template_cache: dict[str, np.ndarray] = {}

# Timer OCR settings
_TIME_RE = re.compile(r"(?<!\d)(\d{1,2}):(\d{2}):(\d{2})")
_DAY_RE = re.compile(r"(\d{1,2})\s*[dD]")
_DIGIT_CONFUSIONS = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "I": "1",
        "i": "1",
        "l": "1",
        "|": "1",
        "S": "5",
        "s": "5",
        "B": "8",
        "b": "8",
        "Z": "2",
        "z": "2",
        "G": "6",
        "g": "6",
    }
)

# Red timer text settings: some timers (e.g. pet skills) draw red digits over
# warm-colored artwork, so grayscale cannot separate text from background; the
# digits are isolated with an HSV filter and the OCR pass is retried on them.
_TIMER_RED_HUE_MAX = 12
_TIMER_RED_HUE_MIN = 160
_TIMER_RED_SAT_MIN = 70
_TIMER_RED_VAL_MIN = 100

# UTC clock OCR settings (world map schedule panel: 'UTC MM-DD HH:MM:SS')
_UTC_TIME_RE = re.compile(r"UTC\s*(\d{1,2})-(\d{1,2})\s*(\d{1,2}):(\d{2}):(\d{2})", re.IGNORECASE)


def load_template(template_path: str) -> np.ndarray | None:
    """Load template image with caching for better performance.

    Args:
        template_path (str): Path to the template image file.

    Returns:
        np.ndarray or None: Loaded template image or None if failed.
    """
    if template_path in _template_cache:
        return _template_cache[template_path]

    template = cv2.imread(template_path)
    if template is not None:
        _template_cache[template_path] = template
    return template


def clear_template_cache():
    """Clear the template cache to free memory."""
    _template_cache.clear()


def _load_screenshot_and_template(screenshot_path: str, template_path: str, roi: tuple[int, int, int, int] | None = None) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Load the screenshot and template for a search, cropping the screenshot to the ROI.

    Each element is None when its own load failed, so callers keep their
    own error handling (logging vs silent skip).

    Args:
        screenshot_path (str): Path to the screenshot image file.
        template_path (str): Path to the template image file.
        roi (tuple, optional): Region of interest as (x, y, w, h) to crop
            the screenshot to.

    Returns:
        tuple: (screenshot, template) images, either None on load failure.
    """
    img = cv2.imread(screenshot_path)
    if img is None:
        return None, None
    template = load_template(template_path)
    if template is None:
        return img, None
    if roi:
        x, y, w, h = roi
        img = img[y : y + h, x : x + w]
    return img, template


def _load_roi_image(session, roi=None, screenshot_path=None):
    """Load a screenshot ROI as a PIL image, deleting the capture if owned.

    Args:
        session (InstanceSession): Instance session.
        roi (tuple, optional): Region of interest as (x, y, w, h).
        screenshot_path (str, optional): Reuse an existing capture instead of
            taking a new one. Owned captures are removed before returning.

    Returns:
        PIL.Image or None: The ROI crop, or None when no screenshot was taken.
    """
    from wosutil.emulator.emulator_manager import delete_temp_screenshot, take_screenshot

    owned = screenshot_path is None
    path = take_screenshot(session) if owned else screenshot_path
    if not path:
        return None
    try:
        with Image.open(path) as opened_img:
            img = opened_img.copy()
    finally:
        if owned:
            delete_temp_screenshot(path)
    if roi:
        x, y, w, h = roi
        img = img.crop((x, y, x + w, y + h))
    return img


def _load_screenshot_bgr(screenshot_path, roi=None):
    """Load a screenshot as a BGR array, cropping it to the ROI when given.

    Args:
        screenshot_path (str): Path to the screenshot image file.
        roi (tuple, optional): Region of interest as (x, y, w, h).

    Returns:
        tuple or None: (image, offset_x, offset_y), or None when the image
            cannot be read.
    """
    img_bgr = cv2.imread(screenshot_path)
    if img_bgr is None:
        return None
    offset_x = offset_y = 0
    if roi:
        x, y, w, h = roi
        img_bgr = img_bgr[y : y + h, x : x + w]
        offset_x, offset_y = x, y
    return img_bgr, offset_x, offset_y


def find_multiple_templates(
    template_path: str,
    screenshot_path: str,
    threshold: float = SCREEN_CHECK_THRESHOLD,
    roi: tuple[int, int, int, int] | None = None,
    nms_threshold: float = 0.5,
) -> list:
    """Find all instances of a template in the screenshot, applying non-maximum suppression to avoid overlapping matches.

    Args:
        template_path (str): Path to the template image file.
        screenshot_path (str): Path to the screenshot image file (should be a temporary file, not deleted by this function).
        threshold (float): Minimum confidence threshold for a match.
        roi (tuple, optional): Region of interest as (x, y, w, h).
        nms_threshold (float): Overlap threshold for non-maximum suppression (default 0.5).

    Returns:
        list: List of tuples (x, y, w, h) for each found instance (after NMS).
    """
    try:
        img_bgr, template = _load_screenshot_and_template(screenshot_path, template_path, roi)
        if img_bgr is None or template is None:
            return []

        res = cv2.matchTemplate(img_bgr, template, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= threshold)
        if xs.size == 0:
            return []

        offset_x, offset_y = (roi[0], roi[1]) if roi else (0, 0)
        h, w = template.shape[:2]
        boxes = [(x + offset_x, y + offset_y, w, h) for x, y in zip(xs.tolist(), ys.tolist(), strict=True)]
        scores = res[ys, xs].astype(float).tolist()

        # Apply non-maximum suppression, keeping the strongest match in each
        # overlapping group rather than whichever box happens to be last.
        matches_nms = non_max_suppression(boxes, overlap_thresh=nms_threshold, scores=scores)
        return sorted(matches_nms, key=lambda box: (box[1], box[0]))

    except ToolStopped:
        raise
    except Exception as e:
        msg = f"Error in multiple template matching: {e}"
        log_message(msg, level="error")
        return []


def non_max_suppression(boxes: list[tuple[int, int, int, int]], overlap_thresh: float = 0.5, scores: Sequence[float] | None = None) -> list[tuple[int, int, int, int]]:
    """Applies non-maximum suppression to avoid overlapping boxes.

    Args:
        boxes (list): List of (x, y, w, h) tuples.
        overlap_thresh (float): Overlap threshold for suppression.
        scores (sequence, optional): Match confidence for each box. When
            provided, higher-confidence boxes are kept before lower-confidence
            overlapping boxes.

    Returns:
        list: Filtered list of boxes after NMS.
    """
    if len(boxes) == 0:
        return []
    if scores is not None and len(scores) != len(boxes):
        raise ValueError("scores must contain one value per box")
    boxes_np = np.array(boxes)
    x1 = boxes_np[:, 0]
    y1 = boxes_np[:, 1]
    x2 = x1 + boxes_np[:, 2]
    y2 = y1 + boxes_np[:, 3]
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    idxs = np.argsort(np.asarray(scores) if scores is not None else y2)
    pick = []
    while len(idxs) > 0:
        last = idxs[-1]
        pick.append(last)
        xx1 = np.maximum(x1[last], x1[idxs[:-1]])
        yy1 = np.maximum(y1[last], y1[idxs[:-1]])
        xx2 = np.minimum(x2[last], x2[idxs[:-1]])
        yy2 = np.minimum(y2[last], y2[idxs[:-1]])
        w = np.maximum(0, xx2 - xx1 + 1)
        h = np.maximum(0, yy2 - yy1 + 1)
        overlap = (w * h) / areas[idxs[:-1]]
        idxs = np.delete(idxs, np.concatenate(([len(idxs) - 1], np.where(overlap > overlap_thresh)[0])))
    return [(int(boxes_np[i][0]), int(boxes_np[i][1]), int(boxes_np[i][2]), int(boxes_np[i][3])) for i in pick]


def _save_ocr_debug_images(
    label: str,
    instance_index: int,
    original_img: Image.Image | None,
    processed_img: Image.Image | None,
) -> None:
    """Save the original and processed ROI images to the debug folder for OCR troubleshooting.

    Only runs when debug (verbose) mode is enabled; normal sessions skip the
    captures entirely.

    Args:
        label (str): Label used to name the files.
        instance_index (int): Emulator instance index, included in the file name.
        original_img (Image or None): Original ROI crop, before preprocessing.
        processed_img (Image or None): Image after preprocessing, as fed to
            the OCR engine.
    """
    from wosutil.preferences import get_debug_mode

    if not get_debug_mode():
        return
    ensure_directory_exists(DEBUG_DIR)
    timestamp = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}"
    if original_img is not None:
        original_img.save(os.path.join(DEBUG_DIR, f"{label}_inst{instance_index}_{timestamp}_original.png"))
    if processed_img is not None:
        processed_img.save(os.path.join(DEBUG_DIR, f"{label}_inst{instance_index}_{timestamp}_processed.png"))
    log_message(
        f"Saved OCR debug captures to {DEBUG_DIR} for label '{label}' (instance {instance_index}) at {timestamp}.",
        level="warning",
    )


def _preprocess_timer_red_text(img: Image.Image) -> Image.Image:
    """Isolate red timer digits as white glyphs on a black background.

    Some game timers (e.g. the pet skills) draw red digits over warm-colored
    artwork; the raw crop can merge them into the background. This retains only
    strongly red pixels (hue near 0/180, saturated enough and bright enough),
    producing a binary image with the digits in white, and
    ``read_screen_time`` retries the OCR on it.

    Args:
        img (PIL.Image): Source ROI crop containing the red timer text.

    Returns:
        PIL.Image: Upscaled binary image with the red digits in white.
    """
    arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    arr = cv2.resize(arr, (arr.shape[1] * 2, arr.shape[0] * 2), interpolation=cv2.INTER_LANCZOS4)
    hsv = cv2.cvtColor(arr, cv2.COLOR_BGR2HSV)
    mask = (((hsv[:, :, 0] <= _TIMER_RED_HUE_MAX) | (hsv[:, :, 0] >= _TIMER_RED_HUE_MIN)) & (hsv[:, :, 1] >= _TIMER_RED_SAT_MIN) & (hsv[:, :, 2] >= _TIMER_RED_VAL_MIN)).astype(np.uint8) * 255
    return Image.fromarray(mask)


def _pil_to_bgr(img: Image.Image) -> np.ndarray:
    """Convert a PIL image to the BGR array expected by the OCR backend."""
    return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)


def _preprocess_gray_text(img: Image.Image) -> Image.Image:
    """Upscale and binarize a timer crop as a low-contrast fallback."""
    gray = img.convert("L")
    gray = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
    _, binary = cv2.threshold(np.array(gray), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return Image.fromarray(binary)


def _parse_timer_text(text: str) -> tuple[int, int, int, int] | None:
    """Parse a timer only when its hour, minute and second fields are valid.

    Accepts the optional ``Nd`` prefix the game shows for timers of a day or
    more (e.g. ``1d 01:03:47``) and folds it into the total seconds.
    """
    match = _TIME_RE.search(text)
    if not match:
        return None
    hours, minutes, seconds = map(int, match.groups())
    if hours > 99 or minutes > 59 or seconds > 59:
        return None
    total_seconds = hours * 3600 + minutes * 60 + seconds
    day_match = _DAY_RE.search(text)
    if day_match:
        total_seconds += int(day_match.group(1)) * 86400
    return hours, minutes, seconds, total_seconds


def _parse_timer_candidate(text: str) -> tuple[int, int, int, int] | None:
    """Parse a timer, retrying with common OCR letter/digit confusions corrected.

    The corrected pass is also preferred when it recovers a day prefix the raw
    text lost (e.g. ``ld 01:03:47`` for ``1d 01:03:47``), because parsing only
    the clock part would silently drop the days and understate the timer.
    """
    parsed = _parse_timer_text(text)
    corrected_text = text.translate(_DIGIT_CONFUSIONS)
    corrected = _parse_timer_text(corrected_text)
    if parsed is None:
        return corrected
    if corrected is not None and _DAY_RE.search(corrected_text) and not _DAY_RE.search(text):
        return corrected
    return parsed


def read_screen_time(
    session,
    roi: tuple[int, int, int, int] | None = None,
    debug_label: str | None = None,
    max_seconds: int | None = None,
    screenshot_path: str | None = None,
    quiet: bool = False,
) -> int | None:
    """Read a timer from an emulator screenshot, returning the time in seconds.

    Timers are expected in ``HH:MM:SS`` format, optionally prefixed with the
    game's ``Nd`` day marker (e.g. ``1d 01:03:47``) for values of 24h or more.

    By default a fresh screenshot is captured; a caller can pass ``screenshot_path``
    to reuse one it already owns so the same capture can be shared with other OCR
    steps. The shared file is never deleted here.

    The ROI is fed to the recognition-only OCR engine, which is much faster and
    more reliable than text detection for tight timer strips. When the raw crop
    cannot be parsed, a red-text mask and a grayscale/Otsu pass are tried before
    giving up.

    On failure (no timer matched, an unexpected error, or a detected value over
    ``max_seconds``) the original ROI image and the last processed image are
    saved to the debug directory so the failure can be reviewed.

    Args:
        session (InstanceSession): Instance session to take the screenshot from.
        roi (tuple, optional): Region of interest (x, y, w, h) to search for the timer.
        debug_label (str, optional): Label used to name the debug images on failure.
        max_seconds (int, optional): Maximum plausible value in seconds. Reads above
            this are treated as OCR errors (logged and debug captured) and return ``None``.
        screenshot_path (str, optional): Reuse an already taken screenshot instead
            of capturing a new one. The file is not deleted by this function.
        quiet (bool): Log a missing timer at debug level instead of warning. Use
            it for optional probes where an empty ROI is expected.

    Returns:
        int or None: Time in seconds if detected, None if not found or implausible.
    """
    original_img: Image.Image | None = None
    processed_img: Image.Image | None = None

    try:
        img = _load_roi_image(session, roi, screenshot_path)
        if img is None:
            log_message("Could not take screenshot for timer OCR.", level="error")
            return None
        original_img = img.copy()

        def candidates():
            yield "raw", original_img
            red_mask = _preprocess_timer_red_text(original_img)
            if np.any(np.asarray(red_mask)):
                yield "red text", red_mask
            yield "grayscale", _preprocess_gray_text(original_img)

        last_text = ""
        for label, candidate in candidates():
            processed_img = candidate
            text, score = ocr.read_line(_pil_to_bgr(candidate))
            if score < ocr.MIN_SCORE:
                continue
            last_text = text
            parsed = _parse_timer_candidate(text)
            if parsed is None:
                continue
            hours, minutes, seconds, total_seconds = parsed
            if max_seconds is not None and total_seconds > max_seconds:
                log_message(
                    f"Timer read {hours:02}:{minutes:02}:{seconds:02} ({total_seconds}s) exceeds the maximum plausible value of {max_seconds}s, treating it as an invalid timer read.",
                    level="error",
                )
                if debug_label:
                    _save_ocr_debug_images(debug_label, session.index, original_img, processed_img)
                return None
            suffix = "" if label == "raw" else f" ({label})"
            log_message(f"Detected timer on screen{suffix}: {hours:02}:{minutes:02}:{seconds:02} ({total_seconds} seconds)", level="info")
            return total_seconds

        log_message(f"No timer in HH:MM:SS format detected in OCR text: '{last_text.strip()}'", level="debug" if quiet else "warning")
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, processed_img)
        return None
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error reading timer from screen: {e}", level="error")
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, processed_img)
        return None


def read_screen_text_line(
    session,
    roi: tuple[int, int, int, int] | None = None,
    debug_label: str | None = None,
    screenshot_path: str | None = None,
    quiet: bool = False,
) -> str | None:
    """Read a short single-line text from an ROI using recognition-only OCR.

    Small fixed strips such as the Endless Trial progress ("2/3") are too tight
    for the text detector, so the crop is fed directly to the recognition-only
    engine, like the timers. On failure the original ROI image is saved to the
    debug directory so the read can be reviewed.

    Args:
        session (InstanceSession): Instance session to take the screenshot from.
        roi (tuple, optional): Region of interest (x, y, w, h) to read.
        debug_label (str, optional): Label used to name the debug image on failure.
        screenshot_path (str, optional): Reuse an already taken screenshot
            instead of capturing a new one. The file is not deleted here.
        quiet (bool): Log a missing text at debug level instead of warning.

    Returns:
        str or None: The recognized text, or None when it could not be read.
    """
    original_img: Image.Image | None = None
    try:
        img = _load_roi_image(session, roi, screenshot_path)
        if img is None:
            log_message("Could not take screenshot for text OCR.", level="error")
            return None
        original_img = img.copy()
        text, score = ocr.read_line(_pil_to_bgr(img))
        if score >= ocr.MIN_SCORE and text.strip():
            return text.strip()
        log_message(f"No text detected in OCR text: '{text.strip()}'", level="debug" if quiet else "warning")
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, None)
        return None
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error reading text from screen: {e}", level="error")
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, None)
        return None


def parse_utc_text(text: str) -> tuple[int, int, int, int, int] | None:
    """Parse the game clock (date and time in UTC) from OCR text.

    The schedule panel of the world map shows a small icon, the 'UTC' text,
    the date in MM-DD format and the time in HH:MM:SS format; OCR can merge or
    drop the spaces, e.g. 'UTC 08-10 11:12:26' or 'UTC08-1011:12:26'.

    Args:
        text (str): OCR text that should contain the UTC clock.

    Returns:
        tuple or None: (month, day, hour, minute, second) when the text
            contains a plausible date and time, None otherwise.
    """
    match = _UTC_TIME_RE.search(text)
    if not match:
        return None
    month, day, hour, minute, second = map(int, match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return month, day, hour, minute, second


def _parse_utc_candidate(text: str) -> tuple[int, int, int, int, int] | None:
    """Parse the UTC clock, retrying with common OCR letter/digit confusions corrected."""
    parsed = parse_utc_text(text)
    if parsed is not None:
        return parsed
    return parse_utc_text(text.translate(_DIGIT_CONFUSIONS))


def _parse_utc_and_log(text, suffix=""):
    """Parse the UTC clock and log a successful read with the given suffix."""
    parsed = _parse_utc_candidate(text)
    if parsed is None:
        return None
    month, day, hour, minute, second = parsed
    log_message(
        f"Detected UTC clock on screen{suffix}: {month:02d}-{day:02d} {hour:02d}:{minute:02d}:{second:02d}",
        level="info",
    )
    return parsed


def read_screen_utc_time(
    session,
    roi: tuple[int, int, int, int] | None = None,
    debug_label: str | None = None,
) -> tuple[int, int, int, int, int] | None:
    """Takes a screenshot and reads the game clock (UTC date and time) from the specified ROI using OCR.

    The schedule panel of the world map shows a small icon, the 'UTC' text,
    the date in MM-DD format and the time in HH:MM:SS format inside the ROI,
    e.g. 'UTC 08-10 11:12:26'. The ROI is read as a single line first; when
    that fails a full detection pass is tried over the same crop.

    On failure the original ROI image and the last processed image are saved to
    the debug directory so the failure can be reviewed.

    Args:
        session (InstanceSession): Instance session to take the screenshot from.
        roi (tuple, optional): Region of interest (x, y, w, h) with the UTC clock.
        debug_label (str, optional): Label used to name the debug images on failure.

    Returns:
        tuple or None: (month, day, hour, minute, second) if detected, None otherwise.
    """
    original_img: Image.Image | None = None
    processed_img: Image.Image | None = None

    try:
        img = _load_roi_image(session, roi)
        if img is None:
            log_message("Could not take screenshot for UTC clock OCR.", level="error")
            return None
        original_img = img.copy()

        last_text = ""
        text, score = ocr.read_line(_pil_to_bgr(original_img))
        if score >= ocr.MIN_SCORE:
            last_text = text
            parsed = _parse_utc_and_log(text)
            if parsed is not None:
                return parsed

        lines = ocr.read_lines(_pil_to_bgr(original_img))
        if lines:
            last_text = " ".join(line_text for line_text, _box in lines)
            parsed = _parse_utc_and_log(last_text)
            if parsed is not None:
                return parsed

        processed_img = _preprocess_gray_text(original_img)
        text, score = ocr.read_line(_pil_to_bgr(processed_img))
        if score >= ocr.MIN_SCORE:
            last_text = text
            parsed = _parse_utc_and_log(text, " (grayscale)")
            if parsed is not None:
                return parsed

        log_message(
            f"No UTC clock in 'UTC MM-DD HH:MM:SS' format detected in OCR text: '{last_text.strip()}'",
            level="warning",
        )
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, processed_img)
        return None
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error reading UTC clock from screen: {e}", level="error")
        if debug_label:
            _save_ocr_debug_images(debug_label, session.index, original_img, processed_img)
        return None


def _find_first_non_zero_digit_on_image(original_img: Image.Image) -> tuple[int, int] | None:
    """Locate the first non-zero digit in the given image.

    Uses the OCR backend's per-character boxes and returns the center of the
    leftmost character that is a digit from 1 to 9, in original-image
    coordinates (no ROI offset applied).

    Args:
        original_img (PIL.Image): Original image to search for digits.

    Returns:
        tuple or None: (cx, cy) of the first non-zero digit, or None if none is found.
    """
    try:
        best: tuple[int, int, int, int] | None = None
        for char, box in ocr.read_chars(_pil_to_bgr(original_img)):
            if char in "123456789" and (best is None or box[0] < best[0]):
                best = box
        if best is None:
            return None
        x, y, width, height = best
        return x + width // 2, y + height // 2
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error reading first non-zero digit on image: {e}", level="error")
        return None


def find_first_non_zero_digit_position(session, roi: tuple[int, int, int, int] | None = None) -> tuple[int, int] | None:
    """Takes a screenshot and returns the screen position of the first non-zero digit in the ROI.

    Used to click on text (not on a template), e.g. the troop counts shown in
    the training screen: the leftmost legible digit that is not zero is
    located and returned so the caller can click above it.

    Args:
        session (InstanceSession): Instance session to take the screenshot from.
        roi (tuple, optional): Region of interest (x, y, w, h) to search for digits.

    Returns:
        tuple or None: (x, y) absolute screen center of the first non-zero digit, or None.
    """
    img = _load_roi_image(session, roi)
    if img is None:
        log_message("Could not take screenshot to detect a non-zero digit.", "error")
        return None
    try:
        position = _find_first_non_zero_digit_on_image(img)
        if position is None:
            return None
        cx, cy = position
        if roi:
            cx += roi[0]
            cy += roi[1]
        return int(cx), int(cy)
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error detecting a non-zero digit on screen: {e}", level="error")
        return None


def get_box_center(box: tuple[int, int, int, int]) -> tuple[int, int]:
    """Returns the center point of a (x, y, w, h) box.

    Args:
        box (tuple): (x, y, w, h) bounding box.

    Returns:
        tuple: (cx, cy) center point of the box.
    """
    x, y, w, h = box
    return x + w // 2, y + h // 2


def find_template_center_on_screen(
    template_path: str,
    screenshot_path: str,
    threshold: float = SCREEN_CHECK_THRESHOLD,
    roi: tuple[int, int, int, int] | None = None,
    grayscale: bool = False,
    min_saturation: float | None = None,
) -> tuple[bool, tuple[int, int] | None]:
    """Search for a template and return the center of the match.

    Unifies the former color / gray-scale and box / center variants: set
    ``grayscale`` to True for gray-scale matching (robust against color
    shifts), otherwise color matching is used. The center is always
    returned because every caller either clicks it or only checks ``found``.

    Args:
        template_path (str): Path to the template image file.
        screenshot_path (str): Path to the screenshot image file (should be a temporary file, not deleted by this function).
        threshold (float): Minimum confidence threshold for a match.
        roi (tuple, optional): Region of interest as (x, y, w, h) to search within the screenshot.
        grayscale (bool): Match in gray scale when True, in color otherwise.
        min_saturation (float, optional): Minimum mean HSV saturation (0-255)
            of the matched area. Used to reject disabled buttons that keep the
            same artwork but are drawn in gray. When None, saturation is not
            checked.

    Returns:
        tuple: (True, (cx, cy)) if found, (False, None) if not.
    """
    try:
        img, template = _load_screenshot_and_template(screenshot_path, template_path, roi)
        if img is None:
            msg = f"Error loading screenshot: {screenshot_path}"
            log_message(msg, level="error")
            return False, None

        if template is None:
            msg = f"Error loading template: {template_path}"
            log_message(msg, level="error")
            return False, None

        template_name = os.path.basename(template_path)
        prefix = "[GRAY] " if grayscale else ""
        color_img = img

        if grayscale:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

        res = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
        _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(res)

        if max_val >= threshold:
            top_left = max_loc
            h, w = template.shape[:2]

            if min_saturation is not None:
                matched = color_img[top_left[1] : top_left[1] + h, top_left[0] : top_left[0] + w]
                saturation = float(cv2.cvtColor(matched, cv2.COLOR_BGR2HSV)[:, :, 1].mean())
                if saturation < min_saturation:
                    msg = f"{prefix}Template '{template_name}' matches but is too desaturated ({saturation:.0f} < {min_saturation:.0f}), treating it as disabled."
                    log_message(msg, level="info")
                    return False, None

            if roi:
                top_left = (top_left[0] + roi[0], top_left[1] + roi[1])
            msg = f"{prefix}Template '{template_name}' found at {top_left} with confidence {max_val:.2f}"
            log_message(msg, level="success")
            return True, get_box_center((top_left[0], top_left[1], w, h))

        msg = f"{prefix}Template '{template_name}' not found or confidence too low ({max_val:.2f} < {threshold})"
        log_message(msg, level="info")
        return False, None

    except ToolStopped:
        raise
    except Exception as e:
        msg = f"Error in template matching: {e}"
        log_message(msg, level="error")
        return False, None


def _normalize_word(word: str) -> str:
    """Lowercase a word and strip every non-alphanumeric character.

    Args:
        word (str): Raw OCR word.

    Returns:
        str: Normalized word, empty when the word is only punctuation.
    """
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _union_boxes(boxes: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int]:
    """Merge several (x, y, w, h) boxes into the smallest box containing them all.

    Args:
        boxes (list): Non-empty list of (x, y, w, h) boxes.

    Returns:
        tuple: (x, y, w, h) union box.
    """
    x1 = min(b[0] for b in boxes)
    y1 = min(b[1] for b in boxes)
    x2 = max(b[0] + b[2] for b in boxes)
    y2 = max(b[1] + b[3] for b in boxes)
    return x1, y1, x2 - x1, y2 - y1


def _ocr_word_lines(img: Image.Image) -> list[list[tuple[str, tuple[int, int, int, int]]]]:
    """Run OCR over a PIL image and return its words grouped by text line."""
    return ocr.read_word_lines(_pil_to_bgr(img))


def _target_words(target: str) -> list[str]:
    """Normalize a target phrase into its non-empty word list."""
    return [word for word in (_normalize_word(part) for part in target.split()) if word]


def _find_text_matches(lines: list[list[tuple[str, tuple[int, int, int, int]]]], target_words: list[str]) -> list[tuple[int, int, int, int]]:
    """Find consecutive target words in OCR lines and return their boxes."""
    if not target_words:
        return []
    matches: list[tuple[int, int, int, int]] = []
    count = len(target_words)
    for line in lines:
        words = [(_normalize_word(word), box) for word, box in line]
        for i in range(len(words) - count + 1):
            if [w for w, _ in words[i : i + count]] == target_words:
                matches.append(_union_boxes([box for _, box in words[i : i + count]]))
    return matches


def read_words_on_image(img: Image.Image) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Read every recognized word of an image with OCR, keeping its position.

    Unlike :func:`read_text_lines_on_screen`, which groups words into lines,
    this returns the individual words so the caller can relate them by
    position (e.g. a label and the value drawn to its right).

    Args:
        img (PIL.Image): Source image containing text.

    Returns:
        list: (word, (x, y, w, h)) pairs in original image coordinates.
            Punctuation-only words are dropped.
    """
    words = [word for line in _ocr_word_lines(img) for word in line]
    words.sort(key=lambda item: (item[1][1], item[1][0]))
    return words


def read_text_lines_on_screen(
    screenshot_path: str,
    roi: tuple[int, int, int, int] | None = None,
) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Read the text lines of a screenshot, optionally within an ROI.

    Args:
        screenshot_path (str): Path to the screenshot image file.
        roi (tuple, optional): Region of interest as (x, y, w, h).

    Returns:
        list: (line text, (x, y, w, h)) pairs for every recognized text line,
            in full-screen coordinates.
    """
    loaded = _load_screenshot_bgr(screenshot_path, roi)
    if loaded is None:
        return []
    img_bgr, offset_x, offset_y = loaded
    lines = ocr.read_lines(img_bgr)
    return [(text, (box[0] + offset_x, box[1] + offset_y, box[2], box[3])) for text, box in lines]


def find_all_text_on_image(img: Image.Image, target: str) -> list[tuple[int, int, int, int]]:
    """Search every occurrence of a piece of text inside an image with OCR.

    Words are normalized (lowercased, punctuation stripped) and matched as a
    consecutive run of words within a single OCR line, just like
    :func:`find_text_on_image`, but every match is returned instead of a single
    one. Useful to click all the buttons sharing the same label (e.g. every
    'Share' button of a list).

    Args:
        img (PIL.Image): Source image containing text.
        target (str): Text to search for, e.g. 'Share' or 'Claim All'.

    Returns:
        list: Every matched (x, y, w, h) box in original image coordinates.
    """
    target_words = _target_words(target)
    if not target_words:
        return []
    return _find_text_matches(_ocr_word_lines(img), target_words)


def find_text_on_image(img: Image.Image, target: str, last: bool = False) -> tuple[bool, tuple[int, int, int, int] | None]:
    """Search a piece of text (one or several words) inside an image with OCR.

    Words are normalized (lowercased, punctuation stripped) and the target is
    matched as a consecutive run of words within a single OCR line, so menu
    entries such as 'Tundra Trek' are found even when the line carries extra
    OCR noise around the words.

    When the target appears several times, the topmost occurrence is returned
    by default; set ``last`` to True to return the lowest one instead (e.g.
    when a section header and its clickable entry share the same label).

    Args:
        img (PIL.Image): Source image containing text.
        target (str): Text to search for, e.g. 'City' or 'Tundra Trek'.
        last (bool): When True return the lowest occurrence instead of the first.

    Returns:
        tuple: (True, (x, y, w, h)) with the matched text position in original
            image coordinates, or (False, None) when not found.
    """
    matches = find_all_text_on_image(img, target)
    if not matches:
        return False, None
    if last:
        return True, max(matches, key=lambda box: box[1])
    return True, matches[0]


def find_text_on_screen(
    screenshot_path: str,
    target: str,
    roi: tuple[int, int, int, int] | None = None,
    session=None,
    debug_label: str | None = None,
    last: bool = False,
) -> tuple[bool, tuple[int, int, int, int] | None]:
    """Search a piece of text inside a screenshot, optionally within an ROI.

    When the text is not found and both ``session`` and ``debug_label``
    are given, the original ROI crop and the processed image are saved to the
    debug directory (only in debug mode) so the OCR failure can be reviewed.

    Args:
        screenshot_path (str): Path to the screenshot image file.
        target (str): Text to search for, e.g. 'City' or 'Tundra Trek'.
        roi (tuple, optional): Region of interest (x, y, w, h) to search within
            the screenshot.
        session (InstanceSession, optional): Instance session, used to name
            the debug captures on failure.
        debug_label (str, optional): Label used to name the debug captures on
            failure.
        last (bool): When True return the lowest occurrence instead of the first.

    Returns:
        tuple: (True, (x, y, w, h)) in full-screen coordinates when found,
            (False, None) otherwise.
    """
    try:
        loaded = _load_screenshot_bgr(screenshot_path, roi)
        if loaded is None:
            msg = f"Error loading screenshot: {screenshot_path}"
            log_message(msg, level="error")
            return False, None
        img_bgr, offset_x, offset_y = loaded
        matches = _find_text_matches(ocr.read_word_lines(img_bgr), _target_words(target))
        if not matches:
            if debug_label is not None and session is not None:
                lines_text = [text for text, _ in ocr.read_lines(img_bgr)]
                log_message(f"OCR lines while looking for '{target}': {lines_text}", level="debug")
                img = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
                processed = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)
                _save_ocr_debug_images(debug_label, session.index, img, processed)
            return False, None
        box = max(matches, key=lambda item: item[1]) if last else matches[0]
        return True, (box[0] + offset_x, box[1] + offset_y, box[2], box[3])
    except ToolStopped:
        raise
    except Exception as e:
        msg = f"Error in text search: {e}"
        log_message(msg, level="error")
        return False, None


def find_all_text_on_screen(
    screenshot_path: str,
    target: str,
    roi: tuple[int, int, int, int] | None = None,
) -> list[tuple[int, int, int, int]]:
    """Search every occurrence of a piece of text inside a screenshot.

    Args:
        screenshot_path (str): Path to the screenshot image file.
        target (str): Text to search for, e.g. 'Share' or 'Claim All'.
        roi (tuple, optional): Region of interest (x, y, w, h) to search within
            the screenshot.

    Returns:
        list: Every matched (x, y, w, h) box in full-screen coordinates.
    """
    try:
        loaded = _load_screenshot_bgr(screenshot_path, roi)
        if loaded is None:
            msg = f"Error loading screenshot: {screenshot_path}"
            log_message(msg, level="error")
            return []
        img_bgr, offset_x, offset_y = loaded
        boxes = _find_text_matches(ocr.read_word_lines(img_bgr), _target_words(target))
        return [(box[0] + offset_x, box[1] + offset_y, box[2], box[3]) for box in boxes]
    except ToolStopped:
        raise
    except Exception as e:
        msg = f"Error in text search: {e}"
        log_message(msg, level="error")
        return []


def find_text_center_on_screen(
    screenshot_path: str,
    target: str,
    roi: tuple[int, int, int, int] | None = None,
    session=None,
    debug_label: str | None = None,
    last: bool = False,
) -> tuple[bool, tuple[int, int] | None]:
    """Search a piece of text inside a screenshot and returns the center of the match.

    Wraps :func:`find_text_on_screen` returning the center (cx, cy) of the
    matched text instead of the (x, y, w, h) box, so callers can click directly
    without computing it.

    Returns:
        tuple: (True, (cx, cy)) if found, (False, None) if not.
    """
    found, box = find_text_on_screen(
        screenshot_path,
        target,
        roi=roi,
        session=session,
        debug_label=debug_label,
        last=last,
    )
    if not found or box is None:
        return False, None
    return True, get_box_center(box)
