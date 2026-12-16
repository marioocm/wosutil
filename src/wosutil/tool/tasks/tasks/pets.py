"""Pet adventure and pet skill automation tasks."""

import time

from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    take_screenshot,
)
from wosutil.emulator.image_utils import (
    find_all_text_on_screen,
    find_multiple_templates,
    get_box_center,
    read_screen_time,
)
from wosutil.preferences import get_gather_resource
from wosutil.stop import stop_signal
from wosutil.tool.tasks.interactions import click_first_found_template, click_on_template, click_on_text
from wosutil.tool.tasks.navigation import (
    ensure_pet_adventure_screen,
    ensure_pet_skill_screen,
    go_pet_adventure,
    go_pet_skill,
    is_game_on_pet_adventure_screen,
    is_game_on_screen,
)
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import midnight_reschedule
from wosutil.tool.tasks.tasks.march import gather_tile
from wosutil.utils import get_roi, get_template_path, log_message

PET_ADVENTURE_CHEST_THRESHOLD = 0.9  # Minimum confidence for chest templates

PET_ADVENTURE_CHEST_DETECTION_DELAY = 1.5  # Seconds between the two detection screenshots

PET_ADVENTURE_CHEST_MAX_STARTS = 5  # Max start attempts per run (4 chests per day + guard)

PET_ADVENTURE_CHEST_SELECT_RETRY_SECONDS = 1.0  # Wait before retrying the select pet search

PET_ADVENTURE_CHEST_START_RETRY_ATTEMPTS = 3  # Re-detect attempts while starting chests

PET_ADVENTURE_CHEST_START_RETRY_SECONDS = 2.0  # Wait between start re-detection attempts

PET_ADVENTURE_CHEST_ATTEMPT_PROXIMITY = 60  # px: chest centers closer than this are the same chest

PET_ADVENTURE_CHEST_TEMPLATES = [
    ("pet_adventure_chest1", 1, "start"),
    ("pet_adventure_chest1_ready", 1, "ready"),
    ("pet_adventure_chest2", 2, "start"),
    ("pet_adventure_chest2_ready", 2, "ready"),
    ("pet_adventure_chest3", 3, "start"),
    ("pet_adventure_chest3_ready", 3, "ready"),
]

PET_ADVENTURE_CHEST_FILLING_TEMPLATES = [
    ("pet_adventure_chest1b", 1),
    ("pet_adventure_chest2b", 2),
    ("pet_adventure_chest3b", 3),
]

PET_ADVENTURE_CHEST_STATE_PRECEDENCE = {"start": 3, "ready": 2, "filling": 1}

PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS = 5 * 60 * 60  # Default reschedule (chest 3 takes 5h)
PET_ADVENTURE_CHESTS_DAILY_LIMIT_RESCHEDULE_SECONDS = 6 * 60 * 60  # Reschedule when daily attempts are exhausted
PET_ADVENTURE_CHESTS_MAX_LOOP_ITERATIONS = 15  # Safety guard against infinite loops
PET_ADVENTURE_CHESTS_DETECT_RETRY_ATTEMPTS = 3  # Re-detect attempts after opening a chest
PET_ADVENTURE_CHESTS_DETECT_RETRY_SECONDS = 3.0  # Wait between re-detection attempts

PET_SKILL_RESCHEDULE_SECONDS = 6 * 60 * 60  # Default reschedule when no timer is detected
PET_SKILLS = [
    ("pet_skill_wolf", "pet_skill_wolf_timer"),
    ("pet_skill_ox", "pet_skill_ox_timer"),
    ("pet_skill_tapir", "pet_skill_tapir_timer"),
    ("pet_skill_elk", "pet_skill_elk_timer"),
]


def _pet_adventure_boxes_overlap(box1, box2, iou_threshold=0.2):
    """Returns True when two template match boxes overlap enough to be the same chest.

    Args:
        box1 (tuple): (x, y, w, h) of the first match.
        box2 (tuple): (x, y, w, h) of the second match.
        iou_threshold (float): Minimum intersection over union to consider the
            boxes the same chest (default 0.2).

    Returns:
        bool: True if the boxes belong to the same physical chest.
    """
    ax, ay, aw, ah = box1
    bx, by, bw, bh = box2
    ix1, iy1 = max(ax, bx), max(ay, by)
    ix2, iy2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    iw, ih = ix2 - ix1, iy2 - iy1
    if iw <= 0 or ih <= 0:
        return False
    inter = iw * ih
    union = aw * ah + bw * bh - inter
    return inter / union >= iou_threshold


def merge_pet_adventure_chest_matches(chests, positions, chest_type, state):
    """Merges template matches into a chest detection accumulator.

    Matches are grouped per physical chest by their rounded position or by box
    overlap, so the same chest found by several templates (e.g. the "start" and
    "_ready" templates of the same type) or in the two screenshots is only
    counted once. Every state occurrence is tallied and the winning state is the
    most frequent one, with "start" breaking ties over "ready" over "filling".

    Args:
        chests (dict): Accumulator mapping position key -> chest dict. Updated
            in place.
        positions (list): List of (x, y, w, h) template matches.
        chest_type (int): Chest type (1, 2 or 3).
        state (str): Chest state ("start", "ready" or "filling").
    """
    for x, y, w, h in positions:
        key = (x // 10, y // 10)
        chest = chests.get(key)
        if chest is None:
            for existing in chests.values():
                if existing["type"] == chest_type and _pet_adventure_boxes_overlap((existing["x"], existing["y"], existing["w"], existing["h"]), (x, y, w, h)):
                    chest = existing
                    break
        if chest is None:
            chests[key] = {
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "type": chest_type,
                "state": state,
                "state_counts": {state: 1},
            }
        else:
            chest["state_counts"][state] = chest["state_counts"].get(state, 0) + 1
            chest["state"] = max(
                chest["state_counts"],
                key=lambda s: (chest["state_counts"][s], PET_ADVENTURE_CHEST_STATE_PRECEDENCE[s]),
            )


def detect_pet_adventure_chests(instance_index):
    """Detects the three pet adventure chests currently on screen.

    Takes two screenshots 1.5 seconds apart (chests vibrate a little) and
    matches every chest template with a 0.9 confidence threshold in both. The
    six main templates (chestN / chestN_ready) identify the chest type and
    state; the "b" templates are only used to fill in missing positions and
    identify them as filling chests (already activated, timer running).

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        list or None: List of chest dicts ({x, y, w, h, type, state}) or None
            if a screenshot could not be taken.
    """
    first_shot = take_screenshot(instance_index)
    time.sleep(PET_ADVENTURE_CHEST_DETECTION_DELAY)
    second_shot = take_screenshot(instance_index)
    if not first_shot or not second_shot:
        log_message("Could not take screenshots to detect pet adventure chests.", level="error")
        delete_temp_screenshot(first_shot)
        delete_temp_screenshot(second_shot)
        return None

    try:
        chests = {}
        for screenshot_path in (first_shot, second_shot):
            for template_name, chest_type, state in PET_ADVENTURE_CHEST_TEMPLATES:
                template_path = get_template_path(template_name)
                if not template_path:
                    continue
                positions = find_multiple_templates(template_path, screenshot_path, threshold=PET_ADVENTURE_CHEST_THRESHOLD)
                merge_pet_adventure_chest_matches(chests, positions, chest_type, state)

        if len(chests) < 3:
            for screenshot_path in (first_shot, second_shot):
                for template_name, chest_type in PET_ADVENTURE_CHEST_FILLING_TEMPLATES:
                    template_path = get_template_path(template_name)
                    if not template_path:
                        continue
                    positions = find_multiple_templates(template_path, screenshot_path, threshold=PET_ADVENTURE_CHEST_THRESHOLD)
                    merge_pet_adventure_chest_matches(chests, positions, chest_type, "filling")

        log_message(f"Detected {len(chests)} pet adventure chests.", level="info")
        return list(chests.values())
    finally:
        delete_temp_screenshot(first_shot)
        delete_temp_screenshot(second_shot)


def _chest_center_is_attempted(chest, attempted_centers):
    """Returns True when a chest center is within proximity of an attempted center.

    Chests vibrate and shift a few pixels between detections, so an exact
    position match would re-attempt the same physical chest (e.g. one that is
    mid-animation). Centers closer than PET_ADVENTURE_CHEST_ATTEMPT_PROXIMITY
    pixels are considered the same chest.

    Args:
        chest (dict): Chest detection dict.
        attempted_centers (list): List of (x, y) centers already attempted.

    Returns:
        bool: True if the chest was already attempted.
    """
    cx = chest["x"] + chest["w"] // 2
    cy = chest["y"] + chest["h"] // 2
    return any(abs(cx - ax) <= PET_ADVENTURE_CHEST_ATTEMPT_PROXIMITY and abs(cy - ay) <= PET_ADVENTURE_CHEST_ATTEMPT_PROXIMITY for ax, ay in attempted_centers)


def _detect_three_pet_adventure_chests(instance_index):
    """Detects the 3 pet adventure chests, retrying until they are visible.

    After a chest is started or opened the remaining chests can animate for a
    few seconds, during which fewer than 3 chests are detected. This retries the
    detection (closing leftover panels between attempts) instead of failing.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        list: Detected chests, or a list with fewer than 3 entries if they never
            became visible within the retry budget.
    """
    for _ in range(PET_ADVENTURE_CHEST_START_RETRY_ATTEMPTS):
        chests = detect_pet_adventure_chests(instance_index)
        if chests and len(chests) >= 3:
            return chests
        time.sleep(PET_ADVENTURE_CHEST_START_RETRY_SECONDS)
        ensure_pet_adventure_screen(instance_index)
    return chests


def start_pet_adventure_chest(instance_index, x, y):
    """Starts a single pet adventure chest by clicking it and confirming with the select pet and start buttons.

    Args:
        instance_index (int): Emulator instance index.
        x (int): Chest center X coordinate.
        y (int): Chest center Y coordinate.

    Returns:
        bool or str: True if the chest was started, "no_attempts" if the start
            button is missing (daily attempts exhausted), "already_active" if
            the chest showed no select pet panel (it was already active), or
            False on unexpected failure.
    """
    log_message(f"Starting pet adventure chest at ({x}, {y})...", level="info")
    if not ensure_pet_adventure_screen(instance_index):
        log_message("Not on the pet adventure screen, cannot start the chest.", level="warning")
        return False

    click_on_coordinates(x, y, instance_index, delay=1.0)

    if not click_on_template("pet_adventure_select_pet_button", instance_index, delay=1.0):
        # The panel may still be animating in, retry once before giving up.
        time.sleep(PET_ADVENTURE_CHEST_SELECT_RETRY_SECONDS)
        if not click_on_template("pet_adventure_select_pet_button", instance_index, delay=1.0):
            log_message("Select pet button NOT found, the chest is probably already active. Returning to pet adventure screen.", level="warning")
            # A single back closes the chest panel if it opened. Pressing a second
            # one could exit the pet adventure screen entirely, so verify the
            # screen instead of pressing blindly.
            press_android_back_button(instance_index, delay=1.0)
            ensure_pet_adventure_screen(instance_index)
            return "already_active"

    if not click_on_template("pet_adventure_start_button", instance_index, delay=1.5):
        log_message("Start button NOT found, daily chest attempts are probably exhausted.", level="warning")
        press_android_back_button(instance_index, delay=1.0)
        press_android_back_button(instance_index, delay=1.0)
        return "no_attempts"

    # The start button opens a confirmation panel; press back to return to the
    # pet adventure screen so the next chest can be started.
    press_android_back_button(instance_index, delay=1.0)
    if not ensure_pet_adventure_screen(instance_index):
        log_message("Could not return to the pet adventure screen after starting the chest.", level="warning")
        return False
    return True


def start_pet_adventure_chests(instance_index):
    """Starts every available pet adventure chest, one at a time.

    The screen is re-detected between each chest so fresh coordinates are used
    and the start animation of a previous chest cannot swallow the click on the
    next one (which caused starts to fail when reusing stale positions). Chest 3
    is always started before type 2, and type 2 before type 1; chests that are
    already active are skipped instead of failing the task.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        str: "done" if the starts finished cleanly, "no_attempts" if the start
            button was missing (all 4 daily attempts used), or "failed" if the
            3 chests could not be detected to keep going.
    """
    attempted_centers = []
    for _ in range(PET_ADVENTURE_CHEST_MAX_STARTS):
        stop_signal.check()

        chests = _detect_three_pet_adventure_chests(instance_index)
        if not chests or len(chests) < 3:
            # The chest clicks may have exited the pet adventure screen (e.g. a
            # misclassified chest opened no panel and a back press closed the
            # screen); re-enter it once before giving up.
            if not is_game_on_pet_adventure_screen(instance_index):
                log_message("Not on the pet adventure screen while starting chests, re-entering.", level="info")
                go_pet_adventure(instance_index)
                ensure_pet_adventure_screen(instance_index)
            chests = _detect_three_pet_adventure_chests(instance_index)
            if not chests or len(chests) < 3:
                log_message("Could not detect the 3 pet adventure chests while starting them.", level="warning")
                return "failed"

        candidates = sorted(
            (c for c in chests if c["state"] == "start" and not _chest_center_is_attempted(c, attempted_centers)),
            key=lambda c: (c["type"] != 3, -c["type"]),  # chest 3 first, then type 2, then type 1
        )
        if not candidates:
            return "done"
        chest = candidates[0]
        center = (chest["x"] + chest["w"] // 2, chest["y"] + chest["h"] // 2)
        attempted_centers.append(center)

        result = start_pet_adventure_chest(instance_index, center[0], center[1])
        if result == "no_attempts":
            return "no_attempts"
        if result == "already_active":
            log_message("Skipping a pet adventure chest that is already active.", level="info")
            continue
        if result is not True:
            return "failed"

    return "done"


def open_pet_adventure_chest(instance_index, x, y):
    """Opens a ready pet adventure chest.

    Args:
        instance_index (int): Emulator instance index.
        x (int): Chest center X coordinate.
        y (int): Chest center Y coordinate.

    Returns:
        bool: True if the chest was opened, False if not on the pet adventure screen.
    """
    log_message(f"Opening pet adventure chest at ({x}, {y})...", level="info")
    if not ensure_pet_adventure_screen(instance_index):
        log_message("Not on the pet adventure screen, cannot open the chest.", level="warning")
        return False
    click_on_coordinates(x, y, instance_index, delay=1.0)
    click_on_coordinates(371, 810, instance_index)
    time.sleep(2.0)
    press_android_back_button(instance_index, delay=1.0)
    press_android_back_button(instance_index, delay=1.0)
    return True


def activate_battle_pet_skills(instance_index):
    """Activates the battle pet skills used before the bear trap attack.

    Navigates to the pet skill screen, clicks the three battle skill entries
    in sequence and closes the screen with an Android back press.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        bool: True when the pet skill screen was reached and the sequence was
            clicked, False otherwise.
    """
    if not go_pet_skill(instance_index):
        return False
    click_on_coordinates(140, 454, instance_index, delay=0.6)
    click_on_coordinates(196, 1089, instance_index, delay=0.6)
    click_on_coordinates(512, 819, instance_index, delay=0.6)
    press_android_back_button(instance_index)
    return True


def _share_ally_treasures(instance_index):
    """Shares every visible ally treasure from a single screenshot.

    The 'Share' buttons are located with OCR inside the treasure list ROI.
    Only the exact word is matched, so the 'My Shares' and 'Alliance Shares'
    tabs at the top of the panel are never clicked. Sharing keeps the panel
    unchanged, so every detected button is clicked from the same capture.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int: Number of Share buttons clicked.
    """
    screenshot_path = take_screenshot(instance_index)
    if not screenshot_path:
        log_message("Could not take a screenshot to share the ally treasures.", level="error")
        return 0

    try:
        boxes = find_all_text_on_screen(screenshot_path, "Share", roi=get_roi("ally_treasure_shares"))
    finally:
        delete_temp_screenshot(screenshot_path)

    for box in boxes:
        cx, cy = get_box_center(box)
        click_on_coordinates(cx, cy, instance_index, delay=0.7)

    if boxes:
        log_message(f"Shared {len(boxes)} ally treasure(s).", level="success")
    else:
        log_message("No ally treasures to share.", level="info")
    return len(boxes)


def claim_pet_adventure_ally_treasure(instance_index):
    """Claims the ally treasure from the pet adventure screen.

    1. Ensures the main city screen is active.
    2. Navigates to the pet adventure via the side menu.
    3. Opens the Ally Treasure panel from the bottom-right button.
    4. Shares every visible ally treasure: the panel may open on the
       'My Shares' tab, where the claim button is not available.
    5. Switches to the 'Alliance Shares' tab and claims the rewards.
    6. Presses back to return.
    7. Reschedules to the next 00:00 UTC on the game clock (12 hours as a
       fallback when the UTC clock was not read yet).

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim pet adventure ally treasure...", level="info")
    if not go_pet_adventure(instance_index):
        return TaskResult(False, 12 * 60 * 60)

    click_on_coordinates(634, 1201, instance_index, delay=1.0)
    _share_ally_treasures(instance_index)
    if not click_on_text("Alliance Shares", instance_index, roi="ally_treasure_tabs", delay=1.0):
        log_message("Alliance Shares tab NOT found by text, using its fixed position.", level="warning")
        click_on_coordinates(521, 235, instance_index, delay=1.0)

    click_on_coordinates(363, 1083, instance_index)
    click_on_coordinates(359, 1254, instance_index, clicks=3)
    press_android_back_button(instance_index)
    return TaskResult(True, midnight_reschedule(instance_index, 12 * 60 * 60))


def _detect_pet_adventure_chests_with_retry(instance_index):
    """Detects the 3 pet adventure chests, retrying until they are visible.

    After opening a ready chest a new one spawns with an animation that can take
    a few seconds, during which fewer than 3 chests are detected. Retrying (and
    closing leftover popups between attempts) prevents the task from aborting on
    a transient detection.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        list: Detected chests, or a list with fewer than 3 entries if they never
            became visible within the retry budget.
    """
    for _ in range(PET_ADVENTURE_CHESTS_DETECT_RETRY_ATTEMPTS):
        chests = detect_pet_adventure_chests(instance_index)
        if chests and len(chests) >= 3:
            return chests
        log_message("Fewer than 3 pet adventure chests detected, retrying...", level="info")
        time.sleep(PET_ADVENTURE_CHESTS_DETECT_RETRY_SECONDS)
        ensure_pet_adventure_screen(instance_index)
    return chests


def _finish_pet_adventure_starts(instance_index, result):
    """Closes the task after starting chests and returns its result.

    Presses the two closing Android back buttons, and maps the start result
    ("done", "no_attempts" or "failed") to a TaskResult.

    Args:
        instance_index (int): Emulator instance index.
        result (str): Result of start_pet_adventure_chests.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    if result == "no_attempts":
        reschedule = midnight_reschedule(
            instance_index,
            PET_ADVENTURE_CHESTS_DAILY_LIMIT_RESCHEDULE_SECONDS,
            success_prefix="Daily chest attempts exhausted, rescheduling",
            fallback_prefix="Daily chest attempts exhausted and no UTC clock available",
        )
        return TaskResult(True, reschedule)
    if result == "failed":
        log_message("Failed to start the pet adventure chests. Aborting task.", level="warning")
        return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)
    return TaskResult(True, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)


def send_pet_adventure_chests(instance_index):
    """Opens and starts the pet adventure chests, prioritizing chest 3.

    Once on the pet adventure screen the three chests are detected with the
    chest templates (0.9 confidence, two screenshots 1.5s apart). The task:

    1. Opens a chest 3 that is ready to be opened, then re-detects (opening a
       chest spawns a new one).
    2. When a chest 3 is on screen, starts it (and any other startable chest)
       and reschedules in 5 hours to wait until it is ready to open.
    3. When no chest 3 is on screen, opens the ready chests preferring type 2
       over type 1 and re-detects after each open to check whether a chest 3
       appeared, then starts the remaining startable chests.
    4. If fewer than 3 chests are detected, the task aborts.

    If the start button never appears it means the 4 daily attempts are
    exhausted: there is nothing left to do until the daily reset, so the task
    reschedules to the next 00:00 UTC (6 hours as a fallback when the UTC
    clock was not read yet). Once the attempts are exhausted the game also
    hides the pet adventure icon from the side menu, in which case the same
    midnight reschedule applies.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to send pet adventure chests...", level="info")
    if not go_pet_adventure(instance_index):
        # When the daily attempts are exhausted the game hides the pet adventure
        # icon from the side menu: there is nothing left to do until the daily
        # reset, so reschedule to the next 00:00 UTC without checking inside.
        reschedule = midnight_reschedule(
            instance_index,
            PET_ADVENTURE_CHESTS_DAILY_LIMIT_RESCHEDULE_SECONDS,
            success_prefix="Pet adventure icon NOT found in side menu (daily attempts exhausted), rescheduling",
            fallback_prefix="Pet adventure icon NOT found in side menu and no UTC clock available",
        )
        return TaskResult(True, reschedule)

    if not is_game_on_pet_adventure_screen(instance_index):
        log_message("Not on the pet adventure screen after navigating. Aborting task.", level="warning")
        return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)

    for _ in range(PET_ADVENTURE_CHESTS_MAX_LOOP_ITERATIONS):
        stop_signal.check()

        chests = _detect_pet_adventure_chests_with_retry(instance_index)
        if not chests or len(chests) < 3:
            log_message(f"Detected {len(chests) if chests else 0} pet adventure chests, expected 3. Aborting task.", level="warning")
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)

        # Step 1: open a chest 3 that is ready, then re-detect (a new chest appeared)
        chest3_ready = next((c for c in chests if c["type"] == 3 and c["state"] == "ready"), None)
        if chest3_ready is not None:
            if not open_pet_adventure_chest(
                instance_index,
                chest3_ready["x"] + chest3_ready["w"] // 2,
                chest3_ready["y"] + chest3_ready["h"] // 2,
            ):
                log_message("Could not open the ready chest 3, aborting task.", level="warning")
                press_android_back_button(instance_index)
                press_android_back_button(instance_index)
                return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)
            continue

        # Step 2: a chest 3 is on screen (starting or filling): start every startable chest
        if any(c["type"] == 3 for c in chests):
            result = start_pet_adventure_chests(instance_index)
            return _finish_pet_adventure_starts(instance_index, result)

        # Step 3: no chest 3 on screen: open the ready chests, type 2 before type 1
        ready_chests = [c for c in chests if c["state"] == "ready"]
        if ready_chests:
            chest_to_open = max(ready_chests, key=lambda c: c["type"])
            log_message(f"Opening ready pet adventure chest (type {chest_to_open['type']})...", level="info")
            if not open_pet_adventure_chest(
                instance_index,
                chest_to_open["x"] + chest_to_open["w"] // 2,
                chest_to_open["y"] + chest_to_open["h"] // 2,
            ):
                log_message("Could not open the ready pet adventure chest, aborting task.", level="warning")
                press_android_back_button(instance_index)
                press_android_back_button(instance_index)
                return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)
            continue  # a chest 3 may have appeared, re-detect it

        # Step 4: no chest 3 and nothing ready: start the remaining startable chests
        if any(c["state"] == "start" for c in chests):
            result = start_pet_adventure_chests(instance_index)
            return _finish_pet_adventure_starts(instance_index, result)

        # Step 5: nothing to do, reschedule in 5 hours
        log_message("Nothing to do with the pet adventure chests, rescheduling in 5 hours.", level="info")
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        return TaskResult(True, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)

    log_message("Pet adventure chests task exceeded its safety bound and aborted.", level="warning")
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(False, PET_ADVENTURE_CHESTS_RESCHEDULE_SECONDS)


def activate_daily_pet_skills(instance_index):
    """Activates the available daily pet skills on the pet skill screen.

    1. Ensures the main city screen is active.
    2. Navigates to the pet skill screen (go_pet_skill).
    3. Ensures the pet skill screen before activating a skill or reading a timer.
    4. When the ox active marker is found, starts a gathering march with the
       configured resource and reschedules in the march round-trip time so the
       ox timer is checked again when the march returns.
    5. Searches the four pet skills; the first one found is clicked and confirmed
       with the use button, then the search is repeated for the rest.
    6. When no skill is ready, reads the remaining timers and reschedules with the
       shortest one, or 6 hours when no timer is detected.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to activate daily pet skills...", level="info")
    if not go_pet_skill(instance_index):
        return TaskResult(False, PET_SKILL_RESCHEDULE_SECONDS)

    ox_gathered = False

    while True:
        stop_signal.check()

        if not ensure_pet_skill_screen(instance_index):
            log_message("Not on the pet skill screen, aborting task.", level="warning")
            return TaskResult(False, PET_SKILL_RESCHEDULE_SECONDS)

        if not ox_gathered and is_game_on_screen(instance_index, "pet_skill_ox_active", "pet_skill_ox_timer"):
            press_android_back_button(instance_index)
            resource = get_gather_resource()
            log_message(f"Ox skill is active; gathering {resource} before continuing pet skills.", level="info")
            march_walking_time = gather_tile(instance_index, resource)
            ox_gathered = True
            if march_walking_time is None or march_walking_time is False:
                log_message("Could not start the ox gathering march; continuing with the remaining pet skills.", level="warning")
            else:
                log_message(f"Ox gathering march sent; rescheduling pet skills in {march_walking_time} seconds to check the ox timer.", level="info")
                return TaskResult(True, march_walking_time)
            if not go_pet_skill(instance_index):
                log_message("Could not return to the pet skill screen after gathering.", level="warning")
                return TaskResult(False, PET_SKILL_RESCHEDULE_SECONDS)
            continue

        # Try to activate a pet skill
        activated = False
        skill_templates = [skill_name for skill_name, _ in PET_SKILLS if not ox_gathered or skill_name != "pet_skill_ox"]
        clicked_skill = click_first_found_template(
            instance_index,
            skill_templates,
            roi="pet_skill_buttons",
            delay=0.8,
        )
        if clicked_skill is not None:
            log_message(f"Found {clicked_skill}, clicking to activate it...", level="info")
            if click_on_template("pet_skill_use", instance_index, roi="pet_skill_use", delay=1.0):
                activated = True
            else:
                log_message("Use button NOT found after clicking a pet skill.", level="warning")

        if activated:
            continue  # re-detect the remaining skills

        # No skill to activate: reschedule with the shortest on-screen timer.
        # The ox timer is skipped when its gathering march was already started,
        # since the skill is active instead of waiting on a cooldown.
        timers = []
        for skill_name, timer_roi in PET_SKILLS:
            if ox_gathered and skill_name == "pet_skill_ox":
                continue
            seconds = read_screen_time(instance_index, roi=get_roi(timer_roi), debug_label=timer_roi)
            if seconds is not None:
                timers.append(seconds)

        if timers:
            reschedule = min(timers)
            log_message(f"Task will be rescheduled in {reschedule} seconds according to the shortest on-screen timer.", level="info")
        else:
            reschedule = PET_SKILL_RESCHEDULE_SECONDS
            log_message("No timers detected on screen, using default value (6 hours).", level="warning")

        press_android_back_button(instance_index)
        return TaskResult(True, reschedule)
