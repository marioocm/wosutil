"""Bear trap automation task and bear rally helpers."""

import calendar
import re
import time

from wosutil.config import COORDINATES
from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    take_screenshot,
)
from wosutil.emulator.image_utils import (
    find_multiple_templates,
    find_text_center_on_screen,
    read_text_lines_on_screen,
)
from wosutil.preferences import get_bear_rally_call_march, get_bear_trap_marches
from wosutil.stop import stop_signal
from wosutil.tool.tasks.interactions import click_on_template
from wosutil.tool.tasks.navigation import ensure_world_screen, go_rally_tab
from wosutil.tool.tasks.task_model import TaskResult, TaskState
from wosutil.tool.tasks.tasks.march import recall_march, select_march, send_march
from wosutil.tool.tasks.tasks.pets import activate_battle_pet_skills
from wosutil.tool.utc_time import get_cached_bear_hunt_times, sync_utc_time
from wosutil.utils import get_roi, get_template_path, log_message

# --- Bear trap ---
BEAR_TRAP_DURATION_SECONDS = 30 * 60  # Duration of the bear trap attack window
BEAR_TRAP_PREP_SECONDS = 5 * 60  # Preparation lead time before the bear hunt starts
BEAR_TRAP_SCHEDULE_RETRY_SECONDS = 6 * 60 * 60  # Retry when no bear hunt schedule is known
BEAR_TRAP_SCHEDULE_REFRESH_MARGIN_SECONDS = 2 * 60 * 60  # Re-read the schedule when the cached next hunt is farther than this

BEAR_RALLY_MIN_TIMER_SECONDS = 25  # Discard rallies that start in less than this

BEAR_RALLY_RETRY_SECONDS = 25  # Wait before retrying when no valid rally is on screen

BEAR_RALLY_MARGIN_SECONDS = 30  # March cooldown margin added to the read rally timer

BEAR_TRAP_OWN_RALLY_PREP_SECONDS = 5 * 60  # Time our own bear rally takes to prepare

_RALLY_COUNTDOWN_RE = re.compile(r"(\d+):(\d+):(\d+)")


def _read_rally_countdowns(screenshot_path):
    """Read the 'Rallying: HH:MM:SS' countdowns of the rallies on the panel.

    Args:
        screenshot_path (str): Path to the screenshot of the rallies panel.

    Returns:
        list: (timer_seconds, (x, y, w, h)) countdown text boxes in full-screen
            coordinates, in reading order.
    """
    roi = get_roi("rally_tab")
    if not roi:
        log_message("Could not get the rally_tab ROI.", level="error")
        return []
    countdowns = []
    for text, box in read_text_lines_on_screen(screenshot_path, roi=roi):
        normalized = re.sub(r"[^a-z0-9: ]", "", text.lower())
        if "rallying" not in normalized:
            continue
        match = _RALLY_COUNTDOWN_RE.search(text)
        if not match:
            continue
        hours, minutes, seconds = (int(group) for group in match.groups())
        countdowns.append((hours * 3600 + minutes * 60 + seconds, box))
    log_message(f"rally_tab: {len(countdowns)} countdown(s) found", level="debug")
    for seconds, box in countdowns:
        log_message(f"  countdown {seconds}s at {box}", level="debug")
    return countdowns


def _read_join_rally_buttons(screenshot_path):
    """Read the centers of every join_rally button on the rallies panel.

    The template is matched in color (BGR, TM_CCOEFF_NORMED) with a strict
    0.96 threshold so the green join button is not confused with visually
    similar elements.

    Args:
        screenshot_path (str): Path to the screenshot of the rallies panel.

    Returns:
        list: (cx, cy) join button centers, ordered top to bottom.
    """
    template_path = get_template_path("join_rally")
    roi = get_roi("rally_tab")
    if not template_path or not roi:
        log_message("Could not get the join_rally template or the rally_tab ROI.", level="error")
        return []
    matches = find_multiple_templates(template_path, screenshot_path, roi=roi, threshold=0.96)
    log_message(f"join_rally: {len(matches)} match(es) found at threshold 0.96", level="debug")
    for x, y, w, h in matches:
        log_message(f"  match at ({x}, {y}, {w}, {h})", level="debug")
    centers = [(x + w // 2, y + h // 2) for x, y, w, h in matches]
    return sorted(centers, key=lambda center: center[1])


def _pick_valid_rally(countdowns, join_buttons):
    """Pick the highest valid rally on the panel.

    Countdowns are considered top to bottom and the first one with at least
    BEAR_RALLY_MIN_TIMER_SECONDS remaining and a join button below its
    countdown text (never above it) is picked, so the rally higher up on the
    screen always wins over lower ones.

    Args:
        countdowns (list): (timer_seconds, (x, y, w, h)) countdown text boxes.
        join_buttons (list): (cx, cy) join button centers.

    Returns:
        tuple or None: (timer_seconds, (cx, cy)) of the rally to join, or None
            when no valid rally is on screen.
    """
    for seconds, box in sorted(countdowns, key=lambda item: item[1][1]):
        if seconds < BEAR_RALLY_MIN_TIMER_SECONDS:
            continue
        text_bottom = box[1] + box[3]
        below = [button for button in join_buttons if button[1] >= text_bottom]
        if not below:
            continue
        return seconds, min(below, key=lambda button: button[1])
    return None


def join_bear_rally(instance_index, march):
    """Joins an ally rally against the bear with the given march.

    Opens the alliance rally tab and joins the first rally whose
    'Rallying: HH:MM:SS' countdown still has enough time, clicking the
    join button right below that countdown and deploying the march with
    :func:`send_march`, closing the screens with an Android back press so the
    next attempt starts clean. When no valid rally is on
    screen it closes the panel the same way and retries after
    BEAR_RALLY_RETRY_SECONDS, looping until a rally is joined or the tool is
    stopped.

    Args:
        instance_index (int): Emulator instance index.
        march (int): March number to send, between 1 and 12.

    Returns:
        int or None: Seconds until the march can be launched again (the read
            rally timer plus BEAR_RALLY_MARGIN_SECONDS, counting from when the
            timer was read because it keeps running), or None when the rally
            could not be joined.
    """
    while True:
        stop_signal.check()
        if not go_rally_tab(instance_index):
            return None

        read_at = time.time()
        screenshot_path = take_screenshot(instance_index)
        if not screenshot_path:
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            time.sleep(BEAR_RALLY_RETRY_SECONDS)
            continue
        try:
            countdowns = _read_rally_countdowns(screenshot_path)
            join_buttons = _read_join_rally_buttons(screenshot_path)
        finally:
            delete_temp_screenshot(screenshot_path)

        rally = _pick_valid_rally(countdowns, join_buttons)
        if rally is None:
            # Close the rallies panel before retrying.
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            time.sleep(BEAR_RALLY_RETRY_SECONDS)
            continue

        timer_seconds, join_center = rally
        log_message(f"Joining a bear rally starting in {timer_seconds}s with march {march}.", level="info")
        click_on_coordinates(join_center[0], join_center[1], instance_index, delay=0.8)
        select_march(instance_index, march)
        result = send_march(instance_index)
        if result is False:
            log_message("No troops left to send to the bear rally, skipping it.", level="warning")
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            return None
        if result is None:
            # The join click did not open the send-march screen (e.g. the rally
            # already started or the button was stale): close the panel and
            # retry instead of counting the march as sent.
            log_message("Could not open the send-march screen, closing the panel and retrying.", level="warning")
            press_android_back_button(instance_index)
            press_android_back_button(instance_index)
            time.sleep(BEAR_RALLY_RETRY_SECONDS)
            continue
        # Back so the next rally attempt starts clean.
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        elapsed = time.time() - read_at
        return max(0, timer_seconds + BEAR_RALLY_MARGIN_SECONDS - elapsed)


def call_bear_rally(instance_index):
    """Open the bear trap panel and call our own rally with the configured march.

    Clicks the bear trap icon on the world map, waits for the panel to open,
    clicks the rally button (matched in color, never in gray), confirms at the
    fixed coordinates and lands on the send-march screen, where the squad
    selected by the user is deployed with :func:`send_march`.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int: Seconds to wait before calling another rally (the march time
            returned by send_march doubled, plus the rally preparation time).
        False: When there are no troops left to send.
        None: When the rally could not be called (a step of the flow failed).
    """
    if not ensure_world_screen(instance_index):
        return None

    if not click_on_template("bear_trap_icon", instance_index, delay=2.0):
        log_message("Bear trap icon not found on the world map, cannot call a rally.", level="warning")
        return None

    if not click_on_template("bear_trap_rally", instance_index, delay=0.8):
        log_message("Bear trap rally button not found, cannot call a rally.", level="warning")
        press_android_back_button(instance_index)
        return None

    click_on_coordinates(*COORDINATES["bear_trap_confirm"], instance_index, delay=0.8)
    select_march(instance_index, get_bear_rally_call_march())
    result = send_march(instance_index)
    if result is False:
        log_message("No troops left to call the bear rally, skipping it.", level="warning")
        press_android_back_button(instance_index)
        return False
    if result is None:
        log_message("Could not confirm the send-march screen for the bear rally.", level="warning")
        press_android_back_button(instance_index)
        return None
    wait = result * 2 + BEAR_TRAP_OWN_RALLY_PREP_SECONDS
    log_message(f"Bear rally called, waiting {wait} seconds before calling another one.", level="info")
    return wait


def play_bear_trap(instance_index):
    """Recalls every march, activates the battle pet skills and joins ally bear rallies.

    The task is scheduled around the next Bear Hunt read from the task list
    (see :func:`get_cached_bear_hunt_times`): when it runs before the hunt it
    reschedules itself so it fires BEAR_TRAP_PREP_SECONDS before the hunt
    starts, when it runs in that window it prepares (recall marches and
    activate the battle pet skills), waits until the hunt start and then keeps
    every march joining ally rallies for the whole BEAR_TRAP_DURATION_SECONDS
    window.

    The bear trap is only ever attacked when a hunt time was actually seen in
    the task list. When no upcoming hunt is known (empty schedule, only ended
    hunts, or a failed task-list read) the task does nothing and reschedules
    itself for a later retry: it must never start an attack "just in case".

    The cached schedule is refreshed from the task list when it does not point
    to an imminent hunt (empty, only ended hunts, or the next hunt is farther
    than BEAR_TRAP_SCHEDULE_REFRESH_MARGIN_SECONDS away): a partial read or a
    tool restart must not make the task skip a hunt that is about to start.
    Once a hunt window ends the task list is read again and the task
    reschedules for the next hunt.

    The bear trap must be attacked with all marches available, so every march
    still gathering or marching away from the city is recalled first. The task
    ensures the world map, checks the marching panel for the 'Marching' label,
    recalls every march listed in it (with extra passes so a march that
    appeared or was skipped is not left behind) and activates the battle pet
    skills.

    Being the highest-priority task, it preempts whatever task comes next in
    the queue: once it fires the instance is dedicated to it for the whole
    attack window.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: True when the task ran or was scheduled for an upcoming
            bear hunt, False otherwise. The reschedule places the task exactly
            BEAR_TRAP_PREP_SECONDS before the hunt starts, or retries in
            BEAR_TRAP_SCHEDULE_RETRY_SECONDS when no hunt time was seen.
    """
    now = time.time()
    bear_hunts = get_cached_bear_hunt_times(instance_index)
    hunt_start = _next_bear_hunt_start(bear_hunts, now)
    # Refresh the schedule when the cache does not point to an imminent hunt:
    # a partial read (or a tool restart, which empties the in-memory cache)
    # must not make the task skip a hunt that is about to start.
    if hunt_start is None or hunt_start - now > BEAR_TRAP_SCHEDULE_REFRESH_MARGIN_SECONDS:
        log_message("Refreshing the Bear Hunt schedule from the task list...", level="info")
        sync_utc_time(instance_index)
        now = time.time()
        bear_hunts = get_cached_bear_hunt_times(instance_index)
        hunt_start = _next_bear_hunt_start(bear_hunts, now)
    if hunt_start is None:
        if not bear_hunts:
            log_message("Bear Hunt schedule not available, skipping the bear trap until its time is seen in the task list.", level="warning")
        else:
            log_message("No upcoming Bear Hunt in the schedule, retrying later.", level="warning")
        return TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS)
    else:
        prep_at = hunt_start - BEAR_TRAP_PREP_SECONDS
        if now < prep_at:
            wait = prep_at - now
            log_message(
                f"Bear Hunt starts at {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(hunt_start))}, preparing in {wait:.0f} seconds.",
                level="info",
            )
            return TaskResult(True, wait)

        log_message(
            f"Bear Hunt window ({BEAR_TRAP_DURATION_SECONDS // 60} min) starting at {time.strftime('%H:%M:%S UTC', time.gmtime(hunt_start))}, preparing...",
            level="info",
        )
        played = _bear_trap_prepare_and_join(instance_index, end=hunt_start + BEAR_TRAP_DURATION_SECONDS)

    if not played:
        return TaskResult(False, BEAR_TRAP_SCHEDULE_RETRY_SECONDS)
    return _reschedule_after_bear_hunt(instance_index)


def _reschedule_after_bear_hunt(instance_index):
    """Re-read the task list after a Bear Hunt ends and reschedule for the next one.

    The schedule is read again instead of trusting the cache used to join this
    hunt: the list can change during or right after a hunt (the next hunt
    becomes visible, times are adjusted...).

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Success with the seconds until the preparation of the
            next Bear Hunt, or BEAR_TRAP_SCHEDULE_RETRY_SECONDS when none is
            known.
    """
    log_message("Bear Hunt window over, re-reading the task list schedule...", level="info")
    sync_utc_time(instance_index)
    now = time.time()
    next_hunt = _next_bear_hunt_start(get_cached_bear_hunt_times(instance_index), now)
    if next_hunt is None:
        log_message("No upcoming Bear Hunt in the schedule, retrying later.", level="warning")
        return TaskResult(True, BEAR_TRAP_SCHEDULE_RETRY_SECONDS)
    wait = next_hunt - BEAR_TRAP_PREP_SECONDS - now
    log_message(
        f"Next Bear Hunt starts at {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(next_hunt))}, preparing in {max(0.0, wait):.0f} seconds.",
        level="info",
    )
    return TaskResult(True, max(0.0, wait))


def _next_bear_hunt_start(bear_hunt_times, now):
    """Return the epoch start of the next bear hunt that can still be joined.

    A hunt counts while its attack window has not fully ended, so a hunt that
    already started is returned when it is still in progress (the caller will
    join the remaining window).

    Args:
        bear_hunt_times (list): (year, month, day, hour, minute) UTC tuples.
        now (float): Current epoch time in seconds.

    Returns:
        float or None: Epoch start (UTC seconds) of the next joinable bear
            hunt, or None when there is none.
    """
    window_starts = []
    for year, month, day, hour, minute in bear_hunt_times:
        try:
            start = calendar.timegm((year, month, day, hour, minute, 0, 0, 0, 0))
        except (ValueError, OverflowError):
            # A corrupted/OCR-misread time must never crash the task.
            continue
        if start + BEAR_TRAP_DURATION_SECONDS > now:
            window_starts.append(start)
    return min(window_starts) if window_starts else None


def reconcile_bear_trap_schedule(instance_index, tasks: list[TaskState], now=None):
    """Move a stale bear trap schedule forward to the next known hunt.

    The task list read when an instance is opened is the source of truth for
    the Bear Hunt times. When the persisted next run of ``play_bear_trap``
    points farther into the future than the next joinable hunt (e.g. a value
    produced by an old OCR misread), move it to the preparation time of that
    hunt instead of waiting for the wrong date.

    Args:
        instance_index (int): Emulator instance index.
        tasks (list): Running task states.
        now (float, optional): Current epoch seconds. If None, uses time.time().

    Returns:
        bool: True when the play_bear_trap task was moved forward.
    """
    now = time.time() if now is None else now
    hunt_start = _next_bear_hunt_start(get_cached_bear_hunt_times(instance_index), now)
    if hunt_start is None:
        return False
    task = next((task for task in tasks if task.spec.id == "play_bear_trap"), None)
    if task is None:
        return False
    expected = max(now, hunt_start - BEAR_TRAP_PREP_SECONDS)
    if expected >= task.next_run_time:
        return False
    task.next_run_time = expected
    log_message(
        f"Bear trap schedule corrected to {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(hunt_start))}, preparing in {max(0.0, expected - now):.0f} seconds.",
        level="info",
    )
    return True


def _bear_trap_prepare_and_join(instance_index, end):
    """Recall every march, activate the battle pet skills and join ally bear rallies.

    Prepares right away (recall + battle pet skills) and then keeps the
    marches joining ally rallies until ``end`` (epoch seconds); when the task
    fires before the attack window starts the function waits inside so the
    joining begins at the exact bear hunt start.

    Args:
        instance_index (int): Emulator instance index.
        end (float): Epoch time at which the bear rally window ends.

    Returns:
        bool: True when the task ran, False otherwise.
    """
    log_message("Preparing the bear trap attack by recalling all marches...", level="info")
    if not ensure_world_screen(instance_index):
        return False

    screenshot_path = take_screenshot(instance_index)
    if not screenshot_path:
        return False
    roi = get_roi("worldmap_marching")
    try:
        found, marching_center = find_text_center_on_screen(
            screenshot_path,
            "Marching",
            roi=roi,
            instance_index=instance_index,
            debug_label="play_bear_trap_marching",
        )
    finally:
        delete_temp_screenshot(screenshot_path)

    if not found or marching_center is None:
        log_message("No 'Marching' label on the world map, all marches are at the city.", level="success")
    else:
        recall_march(instance_index)
        click_on_coordinates(marching_center[0], marching_center[1], instance_index, delay=0.8)
        recall_march(instance_index)
        # Final pass: catch any march that appeared or was skipped while recalling.
        recall_march(instance_index)

    activate_battle_pet_skills(instance_index)

    if not ensure_world_screen(instance_index):
        return False

    # Wait inside until the attack window starts when firing during preparation.
    window_start = end - BEAR_TRAP_DURATION_SECONDS
    while time.time() < window_start:
        stop_signal.check()
        if stop_signal.wait(timeout=min(10, window_start - time.time())):
            return False

    marches = [{"number": number, "next_available": time.time()} for number in get_bear_trap_marches()]
    log_message(f"Joining bear rallies with marches {[m['number'] for m in marches]} for {int(end - time.time())} seconds...", level="info")
    own_rally_next = 0.0
    while time.time() < end:
        stop_signal.check()
        now = time.time()
        # Our own rally has priority over joining ally rallies, as long as the
        # bear hunt has enough time left for the rally to prepare.
        if own_rally_next <= now and end - now > BEAR_TRAP_OWN_RALLY_PREP_SECONDS:
            wait = call_bear_rally(instance_index)
            own_rally_next = now + BEAR_RALLY_RETRY_SECONDS if wait is None or wait is False else now + wait
            continue
        for march in marches:
            if march["next_available"] <= now:
                wait = join_bear_rally(instance_index, march["number"])
                march["next_available"] = time.time() + (wait if wait is not None else 25)
                break
        else:
            # No march is ready yet: wait until the next one is, in short
            # slices so the stop signal is honored promptly.
            next_ready = min(march["next_available"] for march in marches)
            timeout = max(1, min(10, int(next_ready - time.time())))
            if stop_signal.wait(timeout=timeout):
                break
    return True
