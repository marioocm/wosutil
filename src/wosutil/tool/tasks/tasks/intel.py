"""Intel mission automation tasks."""

import re
import time

from wosutil.config import (
    INTEL_BEAST_MAX_RETRIES,
    INTEL_CLAIM_ALL_MIN_SATURATION,
    INTEL_EXECUTE_ALL_MAX_ROUNDS,
    INTEL_EXECUTE_ALL_WAIT_SECONDS,
    INTEL_TIMER_MIN_SECONDS,
)
from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    take_screenshot,
)
from wosutil.emulator.image_utils import (
    find_template_center_on_screen,
    find_text_on_screen,
    get_box_center,
    read_screen_time,
    read_text_lines_on_screen,
)
from wosutil.preferences import INTEL_MODE_EXECUTE_ALL, get_intel_mode
from wosutil.tool.tasks.interactions import click_first_found_template, click_on_template
from wosutil.tool.tasks.navigation import ensure_intel_screen, is_game_on_intel_screen, is_game_on_screen
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.march import kill_beast
from wosutil.utils import get_roi, get_template_path, log_message


def _read_intel_reschedule(session):
    """Read the intel refresh timer and return the reschedule delay.

    The timer can appear in two different locations on the intel screen. Only
    one of them usually contains a timer, so a miss in one ROI while the other
    reads is expected and does not save debug captures. Captures are saved only
    when neither location yields a timer.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        int: Seconds until the next intel refresh, or 4 hours when the timer
            cannot be read reliably.
    """
    if is_game_on_intel_screen(session):
        screenshot_path = take_screenshot(session)
        if not screenshot_path:
            log_message("Could not take a screenshot to read the intel timer.", level="error")
            return 4 * 60 * 60

        def read_timers(save_debug):
            timers = []
            for roi_name in ("intel_timer", "intel_timer2"):
                timer = read_screen_time(
                    session,
                    roi=get_roi(roi_name),
                    screenshot_path=screenshot_path,
                    debug_label=roi_name if save_debug else None,
                    quiet=True,
                )
                if timer is not None:
                    timers.append((roi_name, timer))
            return timers

        try:
            timers = read_timers(save_debug=False)
            valid = [timer for _roi_name, timer in timers if timer >= INTEL_TIMER_MIN_SECONDS]
            if valid:
                return valid[0]
            if timers:
                log_message(f"Intel timer read too low: {timers}.", level="warning")
            else:
                read_timers(save_debug=True)
        finally:
            delete_temp_screenshot(screenshot_path)
    log_message("No reliable intel timer detected, using default value (4 hours).", level="warning")
    return 4 * 60 * 60


def do_intel_missions(session):
    """Completes the missions in the intel tab using the selected mode.

    The default 'execute all' mode claims the completed missions, clicks the
    game's Execute All button (which completes every available mission
    instantly) and claims the new rewards. The classic mode keeps the original
    behavior: the beast is always prioritized, and survivors and exploration
    fill the time while its march is in flight.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    if get_intel_mode() == INTEL_MODE_EXECUTE_ALL:
        success = execute_all_intel_missions(session)
        return TaskResult(success, _read_intel_reschedule(session))

    while True:
        # Highest priority: kill the beast whenever it is available
        seconds = kill_intel_beast(session)
        if seconds is False:
            # No troops left to send to the beast, stop trying.
            break
        if seconds is None:
            # The beast is not reachable right now (in cooldown or a march is
            # still on the way). Do one round of the fast intel tasks and then
            # immediately re-check the beast instead of ignoring it.
            did_any = False
            if rescue_intel_survivor(session):
                did_any = True
            if do_intel_exploration(session):
                did_any = True
            if not did_any:
                break
            continue

        # A march is in flight: fill its round-trip time with the other intel
        # tasks. When there is nothing left to fill, reschedule for the remaining
        # time so the scheduler can run other tasks while the march returns.
        end = time.time() + seconds
        while time.time() < end:
            did_any = False
            # Rescue survivors
            if rescue_intel_survivor(session):
                did_any = True
            # Do exploration
            if do_intel_exploration(session):
                did_any = True
            if not did_any:
                # Nothing fast left to do: reschedule for the march return
                # instead of blocking the instance until it comes back.
                remaining = end - time.time()
                if remaining <= 0:
                    break
                log_message(
                    f"Waiting for the beast march to return, rescheduling in {remaining:.0f}s to do other tasks.",
                    level="info",
                )
                return TaskResult(True, remaining)
    # When there are no more beasts, try survivors and exploration until none are left
    while True:
        did_any = False
        if rescue_intel_survivor(session):
            did_any = True
        if do_intel_exploration(session):
            did_any = True
        if not did_any:
            break
    # Only trust the intel refresh timer when on the intel screen and the read is plausible
    return TaskResult(True, _read_intel_reschedule(session))


_INTEL_EXECUTE_ALL_RE = re.compile(r"execute\s+all\s*\(?\s*(\d+)", re.IGNORECASE)


def _ensure_intel_screenshot(session, screenshot_path):
    """Ensure the intel screen is open and return a screenshot of it.

    Args:
        session (InstanceSession): Instance session.
        screenshot_path (str): Current screenshot path to reuse when already on
            the intel screen.

    Returns:
        str or None: Path to a screenshot of the intel screen, or None when the
            screen could not be reached or captured.
    """
    if is_game_on_screen(session, "intel_screen", "intel_screen", screenshot_path=screenshot_path):
        return screenshot_path
    if not ensure_intel_screen(session):
        log_message("Could not reach the intel screen, skipping the collection.", level="warning")
        return None
    delete_temp_screenshot(screenshot_path)
    screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take a screenshot for the intel template search.", level="error")
        return None
    return screenshot_path


def _claim_intel_rewards(session, screenshot_path):
    """Claim the completed intel missions when the Claim All button is enabled.

    Args:
        session (InstanceSession): Instance session.
        screenshot_path (str): Screenshot to use for the Claim All search.

    Returns:
        str or None: Screenshot to keep using after the claim, or None when the
            intel screen could not be reached or captured.
    """
    screenshot_path = _ensure_intel_screenshot(session, screenshot_path)
    if not screenshot_path:
        return None

    if click_on_template(
        "intel_claim_all",
        session,
        roi="intel_buttons",
        screenshot_path=screenshot_path,
        min_saturation=INTEL_CLAIM_ALL_MIN_SATURATION,
    ):
        press_android_back_button(session)
        delete_temp_screenshot(screenshot_path)
        screenshot_path = take_screenshot(session)
        if not screenshot_path:
            log_message("Could not take a screenshot after claiming the intel missions.", level="error")
            return None
    else:
        log_message("'intel_claim_all' not found or disabled on the screen.", level="info")
    return screenshot_path


def _click_intel_template(session, templates):
    """After navigating to the intel screen, claims the rewards and clicks the first matching template.

    The 'intel_claim_all' button is only clicked when it is drawn in color
    (mean HSV saturation above INTEL_CLAIM_ALL_MIN_SATURATION); the disabled
    button keeps the same artwork in gray, which color matching alone still
    finds.

    Takes a single screenshot and reuses it across the intel screen check, the
    'intel_claim_all' search and the template search. A fresh screenshot is only
    captured right after an action that redraws the screen (navigating to the
    intel screen or pressing the Android back button after claiming).

    Args:
        session (InstanceSession): Instance session.
        templates (list): Template names or (template_name, gray) tuples.

    Returns:
        str or None: The name of the clicked template, or None if none was found.
    """
    screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take a screenshot for the intel template search.", level="error")
        return None

    try:
        screenshot_path = _claim_intel_rewards(session, screenshot_path)
        if not screenshot_path:
            return None
        return click_first_found_template(session, templates, roi="intel", screenshot_path=screenshot_path)
    finally:
        delete_temp_screenshot(screenshot_path)


def _read_execute_all_button(screenshot_path):
    """Read the Execute All button label, its mission count and its center.

    The game draws the button as 'Execute All (N)', where N is the number of
    missions available to run. The mission count is used to skip the click when
    the button is enabled but there is nothing to execute.

    Args:
        screenshot_path (str): Path to a screenshot of the intel screen.

    Returns:
        tuple: (mission_count, (cx, cy)). ``mission_count`` is None when the
            button could not be found. When only the label (not the count) is
            recognized, the count is reported as 1 so the click is still tried.
    """
    roi = get_roi("intel_buttons")
    if roi is None:
        log_message("Could not get the intel_buttons ROI.", level="error")
        return None, None

    for text, box in read_text_lines_on_screen(screenshot_path, roi=roi):
        match = _INTEL_EXECUTE_ALL_RE.search(text)
        if match:
            return int(match.group(1)), get_box_center(box)

    found, match_box = find_text_on_screen(screenshot_path, "Execute All", roi=roi)
    if found and match_box:
        return 1, get_box_center(match_box)
    return None, None


def execute_all_intel_missions(session):
    """Use the game's Execute All button to complete the intel missions.

    Claims the completed missions, then repeatedly clicks Execute All, waits
    INTEL_EXECUTE_ALL_WAIT_SECONDS and claims the new rewards until the button
    no longer reports any mission available. Claiming can reveal more missions,
    so the button is re-read after every claim. When the button is missing or
    has no missions, nothing is clicked.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True when the intel flow finished (even with nothing to execute),
            False when the intel screen or a screenshot could not be obtained.
    """
    screenshot_path = take_screenshot(session)
    if not screenshot_path:
        log_message("Could not take a screenshot for the intel mission execution.", level="error")
        return False

    try:
        screenshot_path = _claim_intel_rewards(session, screenshot_path)
        if not screenshot_path:
            return False

        for round_number in range(1, INTEL_EXECUTE_ALL_MAX_ROUNDS + 1):
            missions, center = _read_execute_all_button(screenshot_path)
            if missions is None:
                log_message("'Execute All' not found on the intel screen.", level="info")
                return True
            if missions <= 0 or center is None:
                log_message("No intel missions left to execute.", level="info")
                return True

            log_message(f"'Execute All' found with {missions} mission(s) (round {round_number}); executing them.", level="info")
            click_on_coordinates(center[0], center[1], session, delay=INTEL_EXECUTE_ALL_WAIT_SECONDS)

            delete_temp_screenshot(screenshot_path)
            screenshot_path = take_screenshot(session)
            if not screenshot_path:
                log_message("Could not take a screenshot after executing the intel missions.", level="error")
                return False

            screenshot_path = _claim_intel_rewards(session, screenshot_path)
            if not screenshot_path:
                return False

        log_message(
            f"Stopping the Execute All loop after {INTEL_EXECUTE_ALL_MAX_ROUNDS} rounds; missions are still available.",
            level="warning",
        )
        return True
    finally:
        delete_temp_screenshot(screenshot_path)


def kill_intel_beast(session):
    """Kills the intel beast.

    Goes to the intel screen, searches for the 'intel_beast' template.
    If not found, searches for 'intel_fcbeast' in the same ROI.
    Clicks the center of the found template, then clicks (360, 935),
    then calls kill_beast and returns its result in seconds.
    Returns to the intel screen before returning.

    When kill_beast cannot confirm the send-march screen (the flow is not on
    the correct screen), the attempt is retried from the intel screen up to
    INTEL_BEAST_MAX_RETRIES times.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        int: The value in seconds returned by kill_beast, False when no troops
            are available to send, or None if no beast is found or the attack
            could not be confirmed after the retry limit.
    """
    for attempt in range(1, INTEL_BEAST_MAX_RETRIES + 1):
        clicked = _click_intel_template(
            session,
            [("intel_beast", True), ("intel_fcbeast", True), ("intel_firehunter", False)],
        )
        if not clicked:
            return None  # No beast found
        click_on_coordinates(360, 908, session)
        result = kill_beast(session)
        if result is None:
            log_message(
                f"Send-march screen not confirmed on attempt {attempt}/{INTEL_BEAST_MAX_RETRIES}, retrying from the intel screen.",
                level="warning",
            )
            press_android_back_button(session)
            continue
        click_on_template("intel_button", session, roi="bottom_right_side_icons", delay=0.8)
        return result
    log_message("The beast attack could not be confirmed after several attempts, skipping for now.", level="warning")
    return None


def rescue_intel_survivor(session):
    """Rescues intel survivors.

    Navigates to the intel screen, searches for the 'intel_survivor' template.
    If not found, searches for 'intel_fcsurvivor' in the same ROI.
    Clicks the center of the found template, then clicks (360, 908)(view),
    and finally on rescue(360, 620). Returns to the intel screen before returning.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if a survivor was rescued, False if none was found.
    """
    clicked = _click_intel_template(
        session,
        [("intel_survivor", True), ("intel_fcsurvivor", True)],
    )
    if not clicked:
        return False  # No survivor found
    click_on_coordinates(360, 908, session)
    click_on_coordinates(360, 620, session)
    click_on_template("intel_button", session, roi="bottom_right_side_icons", delay=0.8)
    return True


def do_intel_exploration(session):
    """Completes an exploration mission from the intel tab if available.

    1. Navigates to the intel screen and claims all completed missions.
    2. Searches for 'intel_exploration' and 'intel_fcexploration' in gray mode.
    3. If found, clicks the center and follows the sequence.
    4. Searches for 'exploration_victory' for up to 30 seconds.
    5. If found or after 30 seconds, presses the Android back button and
       returns to the intel screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if an exploration was completed, False otherwise.
    """
    clicked = _click_intel_template(
        session,
        [("intel_exploration", True), ("intel_fcexploration", True)],
    )
    if not clicked:
        return False
    click_on_coordinates(360, 908, session)
    click_on_coordinates(360, 620, session)
    click_on_coordinates(200, 1200, session)
    click_on_coordinates(525, 1200, session)
    # Wait up to 30s for exploration_victory, checking first at 4s
    # and then every 5s to detect the victory earlier.
    victory_template = get_template_path("exploration_victory")
    victory_roi = (230, 425, 256, 79)
    start = time.time()
    first_retry = True
    while time.time() - start < 30:
        session.runtime.stop_signal.check()
        screenshot_path = take_screenshot(session)
        if screenshot_path:
            try:
                if victory_template and find_template_center_on_screen(victory_template, screenshot_path, roi=victory_roi, grayscale=True)[0]:
                    break
            finally:
                delete_temp_screenshot(screenshot_path)
        time.sleep(4 if first_retry else 5)
        first_retry = False
    press_android_back_button(session)
    click_on_template("intel_button", session, roi="bottom_right_side_icons", delay=0.8)
    return True
