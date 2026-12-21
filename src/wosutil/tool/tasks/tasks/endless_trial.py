"""Endless Trial automation task."""

import re
import time

from wosutil.emulator.emulator_manager import click_on_coordinates, press_android_back_button
from wosutil.emulator.image_utils import get_box_center, read_screen_text_line, read_screen_time
from wosutil.stop import ToolStopped
from wosutil.tool.tasks.interactions import click_on_template
from wosutil.tool.tasks.navigation import go_endless_trial_tab
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.utc_time import get_cached_utc_time, get_seconds_until_utc_midnight
from wosutil.utils import get_roi, log_message

ENDLESS_TRIAL_MAX_ATTACKS = 3
ENDLESS_TRIAL_TIMER_MAX_SECONDS = 30 * 60
ENDLESS_TRIAL_RESET_OFFSET_SECONDS = 30 * 60  # reschedule to 00:30 UTC (daily reset + 30 min)
ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS = 12 * 60 * 60

ENDLESS_TRIAL_GO_COORDINATES = (360, 1180)
ENDLESS_TRIAL_DEPLOY_COORDINATES = (360, 1215)

_ENDLESS_TRIAL_PROGRESS_RE = re.compile(r"(\d)\s*[/|]\s*(\d)")


def parse_endless_trial_progress(text):
    """Parse the Endless Trial progress text (e.g. '2/3') from OCR.

    Args:
        text (str or None): Text recognized in the progress ROI.

    Returns:
        tuple or None: (attacks_done, total) when the text is a valid x/3 with
            0 <= x <= 3, otherwise None.
    """
    if not text:
        return None
    match = _ENDLESS_TRIAL_PROGRESS_RE.search(text)
    if not match:
        return None
    current, total = int(match.group(1)), int(match.group(2))
    if total != ENDLESS_TRIAL_MAX_ATTACKS or not 0 <= current <= total:
        return None
    return current, total


def _read_endless_trial_progress(session):
    """Read the attacks progress shown at the bottom-left of the event tab.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        tuple or None: (attacks_done, 3) or None when the progress text could
            not be read reliably.
    """
    roi = get_roi("endless_trial_progress")
    if not roi:
        log_message("Could not get the endless_trial_progress ROI.", level="error")
        return None
    text = read_screen_text_line(session, roi=roi, debug_label="endless_trial_progress")
    progress = parse_endless_trial_progress(text)
    if progress is None:
        log_message(f"Could not parse Endless Trial progress from OCR text: '{text or ''}'.", level="warning")
    return progress


def _attack_endless_trial_beast(session):
    """Open the event map, click Attack, read the march timer and Deploy.

    The Go button on the event tab teleports to the Endless Trial beast on the
    world map. The Attack button has a slightly different position than normal
    beasts, so it is located by template inside its ROI. The march screen keeps
    the formation already selected by the game, so after reading the moved timer
    the Deploy button is clicked at its fixed position.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        tuple or None: (wait_seconds, deployed_at), where ``wait_seconds`` is
            the round-trip wait (on-screen timer * 2) and ``deployed_at`` is
            the epoch time when Deploy was clicked; None when the attack could
            not be sent.
    """
    click_on_coordinates(*ENDLESS_TRIAL_GO_COORDINATES, session, delay=2.0)
    if not click_on_template("endless_trial_attack", session, roi="endless_trial_attack", delay=1.5):
        log_message("Endless Trial attack button NOT found on the beast panel.", level="warning")
        return None

    timer = read_screen_time(
        session,
        roi=get_roi("endless_trial_timer"),
        debug_label="endless_trial_timer",
        max_seconds=ENDLESS_TRIAL_TIMER_MAX_SECONDS,
    )
    if timer is None:
        log_message("Could not read the Endless Trial march timer.", level="warning")
        return None

    deployed_at = time.time()
    click_on_coordinates(*ENDLESS_TRIAL_DEPLOY_COORDINATES, session, delay=1.5)
    log_message(f"Endless Trial march deployed, march timer: {timer} seconds.", level="success")
    return timer * 2, deployed_at


def _claim_endless_trial_rewards(session):
    """Open the reward window by clicking the 3/3 progress and claim the rewards.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True when the claim button was found and clicked, False otherwise.
    """
    roi = get_roi("endless_trial_progress")
    if not roi:
        log_message("Could not get the endless_trial_progress ROI.", level="error")
        return False
    click_on_coordinates(*get_box_center(roi), session, delay=1.0)
    if not click_on_template("endless_trial_claim", session, roi="endless_trial_claim", delay=1.0):
        log_message("Endless Trial claim button NOT found. Aborting task.", level="warning")
        return False
    log_message("Endless Trial rewards claimed.", level="success")
    for _ in range(3):
        press_android_back_button(session)
    return True


def _endless_trial_reschedule(session):
    """Return the seconds until the next 00:30 UTC (daily reset + 30 minutes).

    Args:
        session (InstanceSession): Instance session.

    Returns:
        float: Seconds until the next 00:30 UTC, or the default fallback when
            the UTC clock was not read yet.
    """
    fallback = ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS
    seconds_until_midnight = get_seconds_until_utc_midnight(session, fallback=fallback)
    has_clock = get_cached_utc_time(session) is not None
    if seconds_until_midnight is not None and (has_clock or seconds_until_midnight != fallback):
        reschedule = seconds_until_midnight + ENDLESS_TRIAL_RESET_OFFSET_SECONDS
        log_message(f"Task will be rescheduled in {reschedule:.0f} seconds (until 00:30 UTC).", level="info")
        return reschedule
    log_message(f"No UTC clock available, using default value ({fallback // 3600} hours).", level="warning")
    return fallback


def play_endless_trial(session):
    """Complete the daily Endless Trial event.

    Navigates to Events > Endless Trial and reads the attacks progress (0/3 to
    3/3) from the bottom-left of the event tab. While the progress is below 3/3
    it clicks Go, attacks the beast, reads the march timer and clicks Deploy,
    then returns to the Endless Trial tab and waits the timer doubled before
    checking the progress again. At most 3 attacks are attempted: if 3/3 is not
    reached after them the task fails. Once 3/3 is seen it clicks the progress
    to open the reward window, clicks the claim button and presses Android back
    three times. On success it reschedules to the next 00:30 UTC.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    fallback = ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS
    log_message("Attempting Endless Trial...", level="info")
    if not go_endless_trial_tab(session):
        log_message("Could not reach the Endless Trial tab. Aborting task.", level="warning")
        return TaskResult(False, fallback)

    attacks = 0
    while True:
        session.runtime.stop_signal.check()
        progress = _read_endless_trial_progress(session)
        if progress is None:
            log_message("Could not read the Endless Trial progress. Aborting task.", level="warning")
            return TaskResult(False, fallback)
        current, total = progress
        log_message(f"Endless Trial progress: {current}/{total}.", level="info")
        if current >= total:
            break
        if attacks >= ENDLESS_TRIAL_MAX_ATTACKS:
            log_message(
                f"Endless Trial progress did not reach {total}/{total} after {ENDLESS_TRIAL_MAX_ATTACKS} attacks. Aborting task.",
                level="warning",
            )
            return TaskResult(False, fallback)

        attacks += 1
        log_message(f"Endless Trial attack {attacks}/{ENDLESS_TRIAL_MAX_ATTACKS} (progress {current}/{total})...", level="info")
        attack_result = _attack_endless_trial_beast(session)
        if attack_result is None:
            log_message("Failed to attack the Endless Trial beast. Aborting task.", level="warning")
            return TaskResult(False, fallback)
        wait_seconds, deployed_at = attack_result

        if not go_endless_trial_tab(session):
            log_message("Could not return to the Endless Trial tab after deploying the attack. Aborting task.", level="warning")
            return TaskResult(False, fallback)

        # The march timer starts counting when Deploy is clicked, so the time
        # spent navigating back to the event tab is part of the wait.
        remaining = wait_seconds - (time.time() - deployed_at)
        if remaining <= 0:
            log_message("Endless Trial march timer elapsed while returning to the tab, checking progress again.", level="info")
            continue
        log_message(f"Waiting {remaining:.0f} seconds for the Endless Trial march to return...", level="info")
        if session.runtime.stop_signal.wait(timeout=remaining):
            raise ToolStopped()

    if not _claim_endless_trial_rewards(session):
        return TaskResult(False, fallback)
    return TaskResult(True, _endless_trial_reschedule(session))
