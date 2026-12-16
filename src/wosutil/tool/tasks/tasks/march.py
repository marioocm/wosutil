"""March deployment and beast attack helpers."""

from wosutil.config import (
    INTEL_BEAST_MARCH_SENT_WAIT_SECONDS,
    INTEL_BEAST_MAX_WAIT_SECONDS,
    INTEL_BEAST_TIMER_MAX_SECONDS,
)
from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    scroll_screen,
    take_screenshot,
)
from wosutil.emulator.image_utils import (
    find_multiple_templates,
    find_text_center_on_screen,
    find_text_on_screen,
    read_screen_time,
)
from wosutil.preferences import GATHER_RESOURCES, get_kill_beast_march
from wosutil.stop import stop_signal
from wosutil.tool.tasks.interactions import click_leftmost_template, click_on_template, click_on_text
from wosutil.tool.tasks.navigation import go_worldmap_search, is_game_on_screen
from wosutil.utils import get_roi, get_template_path, log_message

KILL_BEAST_MARCH_POSITIONS = {
    1: (63, 122),
    2: (137, 122),
    3: (211, 122),
    4: (286, 122),
    5: (361, 122),
    6: (435, 122),
    7: (511, 122),
    8: (584, 122),
    9: (337, 122),
    10: (411, 122),
    11: (486, 122),
    12: (560, 122),
}

KILL_BEAST_MARCH_SCROLL_START = (511, 122)

KILL_BEAST_MARCH_SCROLL_END = (63, 122)


def recall_march(instance_index):
    """Recalls every march currently away from the city on the world map.

    Takes a single screenshot and searches the world-map marching panel ROI
    (``worldmap_marching``) for the 'recall_march' template, clicking each
    occurrence and confirming the recall popup at the fixed coordinates
    (510, 792) before moving to the next one.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int: Number of marches recalled (0 when there is nothing to recall).
    """
    screenshot_path = take_screenshot(instance_index)
    if not screenshot_path:
        return 0

    template_path = get_template_path("recall_march")
    roi = get_roi("worldmap_marching")
    if not template_path or not roi:
        log_message("Could not get the recall_march template or the worldmap_marching ROI.", level="error")
        delete_temp_screenshot(screenshot_path)
        return 0

    try:
        matches = find_multiple_templates(template_path, screenshot_path, roi=roi)
        if not matches:
            log_message("No marching units to recall on the world map.", level="info")
            return 0
        for x, y, w, h in matches:
            stop_signal.check()
            cx, cy = x + w // 2, y + h // 2
            click_on_coordinates(cx, cy, instance_index, delay=0.6)
            click_on_coordinates(510, 792, instance_index, delay=0.6)
            log_message(f"Recalled a march by clicking ({cx}, {cy}) and confirming at (510, 792).", level="success")
        return len(matches)
    finally:
        delete_temp_screenshot(screenshot_path)


def send_march(instance_index):
    """Read the march timer and deploy the march by clicking its Deploy button.

    The timer, the no-troops check and the Deploy button are all resolved from a
    single screenshot, so no extra captures are taken between those steps.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int: Time in seconds to wait (detected timer * 2, capped at
            INTEL_BEAST_MAX_WAIT_SECONDS, or
            INTEL_BEAST_MARCH_SENT_WAIT_SECONDS when the march was sent without
            a readable timer).
        False: When no troops are available to send the march.
        None: When the send-march screen could not be confirmed (the Deploy
            button is not on screen).
    """
    screenshot_path = take_screenshot(instance_index)
    if not screenshot_path:
        log_message("Could not take a screenshot to send the march.", level="error")
        return None

    try:
        timer = read_screen_time(
            instance_index,
            roi=get_roi("walking_march_time"),
            debug_label="walking_march_time",
            max_seconds=INTEL_BEAST_TIMER_MAX_SECONDS,
            screenshot_path=screenshot_path,
        )
        if timer is None and is_game_on_screen(instance_index, "no_troops_left", screenshot_path=screenshot_path):
            log_message("No troops left to send to the march, skipping it.", level="warning")
            return False

        deploy_found, deploy_center = find_text_center_on_screen(
            screenshot_path,
            "Deploy",
            instance_index=instance_index,
            debug_label="click_text_Deploy",
            last=True,
        )

        if timer is None:
            if deploy_found and deploy_center:
                log_message("Timer unreadable but the Deploy button is on screen, sending the march.", level="warning")
                click_on_coordinates(deploy_center[0], deploy_center[1], instance_index)
                return INTEL_BEAST_MARCH_SENT_WAIT_SECONDS
            log_message("Deploy button NOT found, not on the correct screen; the march will be retried.", level="warning")
            return None

        if deploy_found and deploy_center:
            click_on_coordinates(deploy_center[0], deploy_center[1], instance_index)
        else:
            log_message("Deploy button NOT found, cannot send the march.", level="warning")
            return None
        return min(timer * 2, INTEL_BEAST_MAX_WAIT_SECONDS)
    finally:
        delete_temp_screenshot(screenshot_path)


def select_march(instance_index, march):
    """Selects a march formation on the send-march screen, scrolling when needed.

    Marches 9 to 12 live on a second row reached by scrolling the formation
    selector horizontally first.

    Args:
        instance_index (int): Emulator instance index.
        march (int): March number between 1 and 12.
    """
    if march > 8:
        scroll_screen(
            KILL_BEAST_MARCH_SCROLL_START[0],
            KILL_BEAST_MARCH_SCROLL_START[1],
            KILL_BEAST_MARCH_SCROLL_END[0],
            KILL_BEAST_MARCH_SCROLL_END[1],
            200,
            instance_index,
            delay=0.5,
        )
    click_on_coordinates(*KILL_BEAST_MARCH_POSITIONS[march], instance_index, delay=0.3)


def kill_beast(instance_index):
    """Kills a beast with the configured march if the beast is already clicked and centered on the screen.

    The march comes from the preferences, falling back to the default march.
    That formation is selected on the march row (scrolling horizontally first
    when needed) before attacking. The march itself is deployed by
    :func:`send_march`.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int: Time in seconds to wait (detected timer * 2, capped at INTEL_BEAST_MAX_WAIT_SECONDS,
            or INTEL_BEAST_MARCH_SENT_WAIT_SECONDS when the march was sent without a readable timer).
        False: If the attack was skipped because no troops are available to send.
        None: If the send-march screen could not be confirmed (not on the correct screen).
    """
    click_on_coordinates(360, 620, instance_index)
    select_march(instance_index, get_kill_beast_march())
    return send_march(instance_index)


def _read_gathering_tile_time(instance_index):
    """Read the gathering duration to the right of the ``Gathering Time`` label.

    Locating the label first avoids depending on a fixed modal position while
    still restricting the timer OCR to the area where the value is displayed.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        int or None: Gathering duration in seconds, or None when unreadable.
    """
    screenshot_path = take_screenshot(instance_index)
    if not screenshot_path:
        return None

    try:
        found, label_box = find_text_on_screen(
            screenshot_path,
            "Gathering Time",
            instance_index=instance_index,
            debug_label="gathering_tile_time",
        )
    finally:
        delete_temp_screenshot(screenshot_path)

    if not found or label_box is None:
        log_message("'Gathering Time' label NOT found on the resource tile.", level="warning")
        return None

    label_x, label_y, label_w, label_h = label_box
    timer_x = label_x + label_w
    search_roi = get_roi("worldmap_search")
    if not search_roi:
        log_message("Could not get the world-map search ROI.", level="error")
        return None
    screen_right = search_roi[0] + search_roi[2]
    # The timer sits centered between the label and the modal edge, so the empty
    # padding on both sides is reduced with fixed offsets.
    timer_roi = (
        timer_x + 20,
        max(0, label_y - 10),
        max(1, screen_right - timer_x - 45),
        max(50, label_h + 20),
    )
    return read_screen_time(
        instance_index,
        roi=timer_roi,
        debug_label="gathering_tile_timer",
    )


def gather_tile(instance_index, resource):
    """Find and deploy a gathering march for the selected resource.

    The helper opens the world-map search, selects the resource, raises the
    search level up to ten times when the increase control is available, finds
    a tile, reads its gathering duration, removes the left-most hero and deploys
    the march with :func:`send_march`.

    Args:
        instance_index (int): Emulator instance index.
        resource (str): Resource to search: ``meat``, ``wood``, ``coal`` or
            ``iron``.

    Returns:
        int or None: The march round-trip time in seconds (the value returned
            by :func:`send_march`), or None when any required step cannot be
            completed.
    """
    if resource not in GATHER_RESOURCES:
        log_message(f"Unsupported gathering resource '{resource}'.", level="error")
        return None
    if not go_worldmap_search(instance_index):
        return None

    if not click_on_template(f"worldmap_search_{resource}", instance_index, roi="worldmap_search"):
        log_message(f"Resource '{resource}' NOT found in the world-map search.", level="warning")
        return None

    click_on_template("gather_tile_increase_level", instance_index, roi="worldmap_search", gray=False, threshold=0.92, clicks=10)

    if not click_on_text("Search", instance_index, roi="worldmap_search", delay=3.0, last=True):
        log_message("Search button NOT found in the world-map search.", level="warning")
        return None

    gathering_time = _read_gathering_tile_time(instance_index)
    if gathering_time is None:
        return None

    if not click_on_text("Gather", instance_index, roi="gathering_tile_info", last=True):
        log_message("Gather button NOT found on the resource tile.", level="warning")
        return None
    if not click_leftmost_template(instance_index, "remove_hero", delay=1.0):
        log_message("No hero removal control found on the march screen.", level="warning")
        return None

    march_walking_time = send_march(instance_index)
    if march_walking_time is None or march_walking_time is False:
        log_message("Could not send the gathering march.", level="warning")
        return None

    log_message(f"Gathering march deployed; march round-trip is {march_walking_time} seconds.", level="success")
    return march_walking_time
