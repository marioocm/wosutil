"""Game navigation and screen detection helpers.

Screen detection (is_game_on_*), navigation (go_*, ensure_*, launch_*) and the
side menu scroll helpers.
"""

import time

# Import configuration and utility functions
from wosutil.config import (
    CLICK_DELAY,
    GAME_BOOT_GRACE_SECONDS,
    GAME_PROCESS_RECHECK_SECONDS,
    MAIN_SCREEN_MAX_ATTEMPTS,
    SCREEN_CHECK_THRESHOLD,
)
from wosutil.emulator.emulator_manager import (
    click_on,
    click_on_coordinates,
    delete_temp_screenshot,
    force_stop_game,
    is_wos_installed,
    is_wos_running,
    launch_game_activity,
    press_android_back_button,
    scroll_screen,
    take_screenshot,
)
from wosutil.emulator.image_utils import (
    find_template_center_on_screen,
)
from wosutil.stop import ToolStopped
from wosutil.tool.tasks.interactions import click_on_template, click_on_text
from wosutil.utils import get_roi, get_template_path, log_message, retry_operation

WORLD_MAP_SEARCH_SCROLL_START = (636, 912)

WORLD_MAP_SEARCH_SCROLL_END = (86, 912)

WORLD_MAP_SEARCH_SCROLL_DURATION_MS = 200

SIDEMENU_SCROLL_START = (13, 500)

SIDEMENU_SCROLL_END = (13, 0)

SIDEMENU_SCROLL_DURATION_MS = 500

SIDEMENU_SCROLL_HOLD_END_MS = 500

SIDEMENU_SEARCH_MAX_SCROLLS = 1

EVENTS_SCROLL_START = (626, 140)

EVENTS_SCROLL_END = (20, 140)

EVENTS_SCROLL_DURATION_MS = 500

EVENTS_SCROLL_HOLD_END_MS = 500

EVENTS_SEARCH_MAX_SCROLLS = 3


def is_game_on_screen(session, template_name, roi_name=None, screenshot_path=None, threshold=SCREEN_CHECK_THRESHOLD):
    """Checks if the game is on the screen identified by a template and ROI.

    Args:
        session (InstanceSession): Instance session.
        template_name (str): Template name in TEMPLATE_PATHS.
        roi_name (str, optional): ROI name in the ROI dict. When omitted the
            template is searched on the full screen.
        screenshot_path (str, optional): Reuse an already taken screenshot
            instead of capturing a new one. Only valid when the caller can
            guarantee no screen change has happened since the capture (that is,
            no click, tap, or navigation between captures).
        threshold (float): Minimum confidence threshold for a match.

    Returns:
        bool: True if on the screen, False otherwise.
    """
    log_message(f"Checking if on '{template_name}' screen on instance {session.index}...", level="info")
    owned_screenshot = screenshot_path is None
    captured_screenshot_path = take_screenshot(session) if screenshot_path is None else screenshot_path
    if not captured_screenshot_path:
        return False

    template_path = get_template_path(template_name)
    if not template_path:
        if owned_screenshot:
            delete_temp_screenshot(captured_screenshot_path)
        return False

    roi = get_roi(roi_name) if roi_name else None

    try:
        found, _ = find_template_center_on_screen(template_path, captured_screenshot_path, threshold=threshold, roi=roi)
        return found
    finally:
        if owned_screenshot:
            delete_temp_screenshot(captured_screenshot_path)


def is_game_on_city_screen(session):
    """Checks if the main city screen icon is present.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on city screen, False otherwise.
    """
    return is_game_on_screen(session, "city_icon", "city")


def is_game_on_hero_recruit_screen(session):
    """Checks if the game is on the hero recruit screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on the hero recruit screen, False otherwise.
    """
    return is_game_on_screen(session, "hero_recruit_screen", "hero_recruit_screen")


def is_game_on_intel_screen(session):
    """Checks if the game is on the intel screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on the intel screen, False otherwise.
    """
    return is_game_on_screen(session, "intel_screen", "intel_screen")


def is_game_on_pet_adventure_screen(session):
    """Checks if the game is on the pet adventure screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on the pet adventure screen, False otherwise.
    """
    return is_game_on_screen(session, "pet_adventure_screen", "pet_adventure_screen")


def is_game_on_pet_skill_screen(session):
    """Checks if the game is on the pet skill screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on the pet skill screen, False otherwise.
    """
    return is_game_on_screen(session, "pet_skill_screen", "pet_skill_screen")


def is_game_on_world_screen(session):
    """Checks if the game is on the world screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on world screen, False otherwise.
    """
    return is_game_on_screen(session, "world", "world")


def go_alliance_tab(session):
    """Navigates to the alliance tab from the city or world screen.

    The alliance button is reachable with the same click from both the
    city and the world screen, so only when on neither screen it ensures
    the city screen first.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the alliance tab was reached, False otherwise.
    """
    if not is_game_on_city_screen(session) and not is_game_on_world_screen(session) and not ensure_city_screen(session):
        return False
    click_on("alliance", session, delay=1.5)
    return True


def go_alliance_shop(session):
    """Navigates to the alliance shop through the alliance tab.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the alliance tab was reached and the shop was opened, False otherwise.
    """
    if not go_alliance_tab(session):
        return False
    click_on_coordinates(196, 934, session, delay=1.5)
    return True


def go_cityworld(session):
    """Navigates to the city world by clicking on the world button and waiting for it to open.

    Args:
        session (InstanceSession): Instance session.
    """
    click_on("world", session, delay=2.0)


def go_endless_trial_tab(session):
    """Navigates to the Endless Trial tab inside the Events screen.

    Opens the Events screen from the city and searches the top tab bar for the
    Endless Trial icon, scrolling horizontally up to
    ``EVENTS_SEARCH_MAX_SCROLLS`` times when it is not visible.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the Endless Trial tab was found and clicked, False otherwise.
    """
    if not go_events_tab(session):
        return False
    if not click_on_events_template(session, "endless_trial", delay=1.0):
        log_message("Endless Trial tab NOT found in events tabs. Aborting.", level="warning")
        return False
    return True


def go_events_tab(session):
    """Navigates to the Events screen, ensuring the city screen first.

    The Events icon is searched inside the ``events`` ROI on the city screen and
    clicked to open the Events screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the Events icon was found and clicked, False otherwise.
    """
    if not ensure_city_screen(session):
        return False
    if not click_on_template("events", session, roi="events", delay=1.5):
        log_message("Events icon NOT found. Aborting.", level="warning")
        return False
    return True


def go_exploration_tab(session):
    """Navigates to the exploration tab, ensuring the city screen first.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the exploration tab was opened, False otherwise.
    """
    if not ensure_city_screen(session):
        return False
    click_on("exploration", session)
    return True


def go_hero_recruit_screen(session):
    """Navigates to the hero recruit screen by clicking on the heroes button and the recruit tab.

    If the game is already on the hero recruit screen, skips the navigation.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the hero recruit screen was reached, False otherwise.
    """
    if is_game_on_hero_recruit_screen(session):
        log_message("Already on the hero recruit screen.", level="info")
        return True
    if not ensure_city_screen(session):
        return False
    click_on("heroes", session)
    click_on_coordinates(535, 1215, session, delay=0.7)
    return True


def go_intel(session):
    """Navigates to the intel through the world screen, and uses Agnes skill.

    If the game is already on the intel screen, skips the navigation.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the intel screen was reached, False otherwise.
    """
    if is_game_on_intel_screen(session):
        log_message("Already on intel screen.", level="info")
        return True
    if not ensure_world_screen(session):
        return False
    click_on_template("intel_button", session, roi="bottom_right_side_icons", delay=0.8)
    click_on_coordinates(58, 210, session)
    return True


def go_island(session):
    """Navigates to the island screen by opening the side menu on the Daily tab and clicking the Tree entry by text.

    Scrolls the side menu to reveal the Tree entry, retrying with another scroll
    when it is not found, then dismisses the hand tutorial overlay once the
    island is open.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the island was reached, False otherwise.
    """
    if not go_sidemenu_daily(session):
        return False

    scroll_sidemenu(session)

    if not click_on_sidemenu_text(session, "Tree", delay=4):
        log_message("Tree entry NOT found in side menu. Aborting.", level="warning")
        return False

    # Removing hand tutorial from screen
    click_on_coordinates(100, 70, session)
    click_on_coordinates(100, 70, session, delay=0.8)
    return True


def go_pet_adventure(session):
    """Navigates to the pet adventure screen by opening the side menu on the Daily tab and clicking the lowest Pet Adventure entry by text.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the Pet Adventure entry was found and clicked, False otherwise.
    """
    if not go_sidemenu_daily(session):
        return False

    if not click_on_sidemenu_text(session, "Pet Adventure", delay=1.0, last=True):
        log_message("Pet Adventure entry NOT found in side menu. Aborting.", level="warning")
        return False
    return True


def go_pet_skill(session):
    """Navigates to the pet skill screen, ensuring the city screen first, by clicking the pet skill button.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the pet skill button was found and clicked, False otherwise.
    """
    if not ensure_city_screen(session):
        return False
    if not click_on_template("pet_skill_button", session, roi="bottom_right_side_icons", delay=1.0):
        log_message("Pet skill button NOT found. Aborting.", level="warning")
        return False
    return True


def go_rally_tab(session):
    """Navigates to the alliance rally tab.

    Opens the alliance tab and then the rally tab with the two fixed
    clicks used e.g. by the autojoin flow.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the rally tab was reached, False otherwise.
    """
    if not go_alliance_tab(session):
        return False
    click_on_coordinates(196, 665, session)
    click_on_coordinates(130, 130, session)
    return True


def go_shop(session):
    """Navigates to the shop, ensuring the city screen first, by clicking on the shop icon.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the shop was opened, False otherwise.
    """
    if not ensure_city_screen(session):
        return False
    click_on("shop", session)
    return True


def go_sidemenu(session):
    """Navigates to the side menu, ensuring the city screen first.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the side menu was opened, False otherwise.
    """
    if not ensure_city_screen(session):
        return False
    click_on("sidemenu", session, delay=0.6)
    return True


def go_sidemenu_city(session):
    """Opens the side menu and selects the City tab.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the side menu opened and the City tab was clicked, False otherwise.
    """
    if not go_sidemenu(session):
        return False
    if not click_on_text("City", session, roi="sidemenu", delay=1.0):
        log_message("City tab NOT found in side menu. Aborting.", level="warning")
        return False
    return True


def go_sidemenu_daily(session):
    """Opens the side menu and selects the Daily tab.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the side menu opened and the Daily tab was clicked, False otherwise.
    """
    if not go_sidemenu(session):
        return False
    if not click_on_text("Daily", session, roi="sidemenu", delay=1.0):
        log_message("Daily tab NOT found in side menu. Aborting.", level="warning")
        return False
    # Uncheck "Hide completed mission" if it is checked (no-op when unchecked).
    click_on_template("sidemenu_daily_hide_completed_mission", session, roi="sidemenu")
    return True


def scroll_sidemenu(session, delay=1.0):
    """Scrolls the side menu down one step.

    Args:
        session (InstanceSession): Instance session.
        delay (float): Delay after the scroll in seconds.
    """
    scroll_screen(
        SIDEMENU_SCROLL_START[0],
        SIDEMENU_SCROLL_START[1],
        SIDEMENU_SCROLL_END[0],
        SIDEMENU_SCROLL_END[1],
        SIDEMENU_SCROLL_DURATION_MS,
        session,
        hold_end_ms=SIDEMENU_SCROLL_HOLD_END_MS,
        delay=delay,
    )


def scroll_events(session, delay=1.0):
    """Scrolls the Events top tab bar horizontally one step.

    Args:
        session (InstanceSession): Instance session.
        delay (float): Delay after the scroll in seconds.
    """
    scroll_screen(
        EVENTS_SCROLL_START[0],
        EVENTS_SCROLL_START[1],
        EVENTS_SCROLL_END[0],
        EVENTS_SCROLL_END[1],
        EVENTS_SCROLL_DURATION_MS,
        session,
        hold_end_ms=EVENTS_SCROLL_HOLD_END_MS,
        delay=delay,
    )


def click_on_events_template(session, template_name, delay=CLICK_DELAY, max_scrolls=EVENTS_SEARCH_MAX_SCROLLS):
    """Clicks an Events tab icon by template, scrolling the top bar when it is not visible.

    The Events screen shows its tabs horizontally and only a few are visible at
    once, so a missing icon triggers a horizontal scroll and another search, up
    to ``max_scrolls`` times.

    Args:
        session (InstanceSession): Instance session.
        template_name (str): Template name in ``TEMPLATE_PATHS`` to click.
        delay (float): Delay after the click.
        max_scrolls (int): Number of extra scrolls performed when the icon is
            not found.

    Returns:
        bool: True if the icon was found and clicked, False otherwise.
    """
    for scroll_count in range(max_scrolls + 1):
        if click_on_template(template_name, session, roi="events_tabs", delay=delay):
            return True
        if scroll_count == max_scrolls:
            break
        log_message(f"Template '{template_name}' NOT found in events tabs, scrolling and searching again.", level="info")
        scroll_events(session)
    return False


def click_on_sidemenu_text(session, text, delay=CLICK_DELAY, last=False, max_scrolls=SIDEMENU_SEARCH_MAX_SCROLLS):
    """Clicks a side menu entry by text, scrolling the menu when it is not visible.

    The side menu keeps growing as the game adds new events, which can push
    entries that used to be visible below the fold. When the text is not found
    the menu is scrolled down and the search is retried, up to ``max_scrolls``
    times.

    Args:
        session (InstanceSession): Instance session.
        text (str): Text to search for and click, e.g. 'Tundra Trek'.
        delay (float): Delay after the click.
        last (bool): When True click the lowest occurrence of the text instead
            of the first one.
        max_scrolls (int): Number of extra scrolls performed when the text is
            not found.

    Debug captures are only saved when the text is still missing after the
    last scroll, so a retry that succeeds is not reported as an error.

    Returns:
        bool: True if the text was found and clicked, False otherwise.
    """
    for scroll_count in range(max_scrolls + 1):
        is_last_attempt = scroll_count == max_scrolls
        if click_on_text(text, session, roi="sidemenu", delay=delay, last=last, save_debug=is_last_attempt):
            return True
        if is_last_attempt:
            break
        log_message(f"Text '{text}' NOT found in side menu, scrolling and searching again.", level="info")
        scroll_sidemenu(session)
    return False


def go_tundra_trek(session):
    """Navigates to the tundra trek screen by opening the side menu on the Daily tab and clicking the tundra trek entry by text.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if the tundra trek entry was found and clicked, False otherwise.
    """
    if not go_sidemenu_daily(session):
        return False

    if not click_on_sidemenu_text(session, "Tundra Trek", delay=1.0):
        log_message("Tundra trek entry NOT found in side menu. Aborting.", level="warning")
        return False
    return True


def go_worldmap_search(session, scroll=True):
    """Open the world-map resource search panel.

    Args:
        session (InstanceSession): Instance session.
        scroll (bool): Whether to scroll the resource selector from right to
            left after opening it.

    Returns:
        bool: True when the world map was reached and the search was opened.
    """
    if not ensure_world_screen(session):
        return False

    click_on_coordinates(44, 878, session)
    if scroll:
        scroll_screen(
            WORLD_MAP_SEARCH_SCROLL_START[0],
            WORLD_MAP_SEARCH_SCROLL_START[1],
            WORLD_MAP_SEARCH_SCROLL_END[0],
            WORLD_MAP_SEARCH_SCROLL_END[1],
            WORLD_MAP_SEARCH_SCROLL_DURATION_MS,
            session,
            delay=1.0,
        )
    return True


def ensure_screen_with_back(session, is_on_screen_fn, max_attempts=3, back_delay=1.0):
    """Ensures the game is on a screen, pressing the Android back button to close overlays.

    Generic version of the "press back until detected" pattern used by the
    pet adventure and pet skill screens.

    Args:
        session (InstanceSession): Instance session.
        is_on_screen_fn (callable): Function that checks if the screen is detected.
        max_attempts (int): Maximum back button presses.
        back_delay (float): Delay after each back press.

    Returns:
        bool: True if on the screen, False otherwise.
    """
    for _ in range(max_attempts):
        session.runtime.stop_signal.check()
        if is_on_screen_fn(session):
            return True
        # The screen template is not detected while an overlay is open, so
        # close it before trying again.
        press_android_back_button(session, delay=back_delay)
    return is_on_screen_fn(session)


def ensure_screen_with_navigation(session, is_on_screen_fn, navigate_fn, max_attempts=3, retry_delay=0.8):
    """Ensures the game is on a screen, navigating until it is confirmed.

    Generic version of the "navigate until detected" pattern used by the
    hero recruit and intel screens.

    Args:
        session (InstanceSession): Instance session.
        is_on_screen_fn (callable): Function that checks if the screen is detected.
        navigate_fn (callable): Function that navigates to the screen.
        max_attempts (int): Maximum navigation attempts.
        retry_delay (float): Seconds to wait between navigation attempts.

    Returns:
        bool: True if the screen was reached, False otherwise.
    """
    for attempt in range(1, max_attempts + 1):
        session.runtime.stop_signal.check()
        if is_on_screen_fn(session):
            return True
        log_message(f"Not on the screen, navigating (Attempt {attempt}/{max_attempts}).", level="info")
        navigate_fn(session)
        time.sleep(retry_delay)
    return is_on_screen_fn(session)


def ensure_city_screen(session):
    """Ensures the game is on the main city screen. If the game is not open, it launches it.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if city screen is reached, False otherwise.
    """
    backend = session.backend
    # Step 1: Check if the game is running
    if not is_wos_running(session):
        if not is_wos_installed(session):
            log_message(f"Whiteout Survival is not installed on instance {session.index}. Install it and try again.", "error")
            return False
        log_message(f"Game not running on instance {session.index}. Attempting to launch...", "info")
        if not retry_operation(
            lambda: launch_and_reach_city_screen(session),
            max_attempts=3,
            delay=2.0,
            retry_on_false=True,
        ):
            log_message(f"Failed to launch game after 3 attempts on instance {session.index}. Restarting emulator...", "error")
            try:
                backend.stop_instance(session.index)
                if session.runtime.stop_signal.wait(timeout=5):
                    raise ToolStopped()
                if not backend.start_instance(session.index):
                    log_message(f"Could not restart emulator {session.index}.", "error")
                    return False
                if session.runtime.stop_signal.wait(timeout=30):
                    raise ToolStopped()
                log_message(f"Emulator {session.index} restarted. Attempting to launch game again...", "info")
                if not launch_and_reach_city_screen(session):
                    log_message(f"Failed to launch game after emulator restart on instance {session.index}.", "error")
                    return False
            except ToolStopped:
                raise
            except Exception as e:
                log_message(f"Error restarting emulator {session.index}: {e}", "error")
                return False
        else:
            log_message(f"Game successfully launched on instance {session.index}.", "success")
    else:
        log_message(f"Game already running on instance {session.index}.", "info")
        if _back_until_reach_city_screen(session, "Attempt"):
            return True
        # The game is running but its screen is stuck: restart it once.
        log_message(f"Could not reach city screen after all attempts on instance {session.index}. Restarting game and retrying...", level="warning")
        session.runtime.stop_signal.check()
        if not launch_and_reach_city_screen(session):
            log_message(f"Game restart failed on instance {session.index}. Cannot reach city screen.", level="error")
            return False
    return True


def _back_until_reach_city_screen(session, attempt_label):
    """Press back / navigate until the main city screen is detected.

    Args:
        session (InstanceSession): Instance session.
        attempt_label (str): Label for the attempt counter in the log, e.g.
            "Attempt" or "Retry".

    Returns:
        bool: True if the city screen was detected.
    """
    for attempt in range(1, MAIN_SCREEN_MAX_ATTEMPTS + 1):
        session.runtime.stop_signal.check()
        if is_game_on_city_screen(session):
            log_message(f"Successfully on main screen ('city') on instance {session.index}!", level="success")
            return True
        if is_game_on_world_screen(session):
            log_message(f"Game is on world screen on instance {session.index}.", level="info")
            go_cityworld(session)
        else:
            log_message(f"Not on main screen on instance {session.index}. Pressing back ({attempt_label} {attempt}/{MAIN_SCREEN_MAX_ATTEMPTS}).", level="info")
            press_android_back_button(session)
    return False


def launch_and_reach_city_screen(session):
    """Launch the game and wait until the main city screen is reached.

    After relaunching, the game process is polled (without screenshots or
    navigation) until it appears, so loading screens are never hammered with
    back presses while the game is still cold-booting. Each navigation check
    then re-verifies a missing process once before giving up, since a single
    empty pidof is often a transient ADB hiccup (e.g. right after an ADB
    server restart) rather than a dead game.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True when the city screen was reached, False otherwise.
    """
    log_message(f"Closing and relaunching the game on instance {session.index}...", "info")

    # Close the game
    force_stop_game(session)

    # Wait a bit before relaunching
    if session.runtime.stop_signal.wait(timeout=2):
        raise ToolStopped()

    # Relaunch the game
    if not launch_game_activity(session):
        log_message(f"Could not launch the game on instance {session.index}.", level="error")
        return False

    # Let the game cold-boot: poll the process without screenshots or back
    # presses, so navigation only starts once the game is actually up.
    boot_polls = max(1, int(GAME_BOOT_GRACE_SECONDS / 3))
    for _ in range(boot_polls):
        if is_wos_running(session, verbose=False):
            break
        if session.runtime.stop_signal.wait(timeout=3):
            raise ToolStopped()
    else:
        log_message(f"Game process not detected during boot on instance {session.index}.", "warning")
        return False

    # Verify the process stays active and navigate to the main screen
    for check in range(1, 11):
        if session.runtime.stop_signal.wait(timeout=3):
            raise ToolStopped()
        if not is_wos_running(session, verbose=False):
            # A single missing process reading can be a transient ADB hiccup
            # rather than a dead game: re-check once before failing.
            if session.runtime.stop_signal.wait(timeout=GAME_PROCESS_RECHECK_SECONDS):
                raise ToolStopped()
            if not is_wos_running(session, verbose=False):
                log_message(f"Game process not detected during check {check}/10 on instance {session.index}.", "warning")
                return False
        if is_game_on_city_screen(session):
            log_message(f"Game main screen reached on instance {session.index}.", "success")
            return True
        if is_game_on_world_screen(session):
            log_message(f"Game is on world screen on instance {session.index}.", "info")
            go_cityworld(session)
        else:
            log_message(f"Not on main screen on instance {session.index}. Pressing back (check {check}/10).", "info")
            press_android_back_button(session)

    log_message(f"Could not reach the main city screen on instance {session.index}.", "error")
    return False


def ensure_hero_recruit_screen(session, max_attempts=3):
    """Ensures the game is on the hero recruit screen, navigating until it is confirmed.

    Args:
        session (InstanceSession): Instance session.
        max_attempts (int): Maximum navigation attempts.

    Returns:
        bool: True if the hero recruit screen was reached, False otherwise.
    """
    return ensure_screen_with_navigation(
        session,
        is_game_on_hero_recruit_screen,
        go_hero_recruit_screen,
        max_attempts=max_attempts,
    )


def ensure_intel_screen(session, max_attempts=3):
    """Ensures the game is on the intel screen, navigating until it is confirmed.

    Args:
        session (InstanceSession): Instance session.
        max_attempts (int): Maximum navigation attempts.

    Returns:
        bool: True if the intel screen was reached, False otherwise.
    """
    return ensure_screen_with_navigation(
        session,
        is_game_on_intel_screen,
        go_intel,
        max_attempts=max_attempts,
    )


def ensure_pet_adventure_screen(session, max_attempts=2):
    """Ensures the game is on the pet adventure screen before acting on chests.

    If a previous panel (e.g. the start button overlay) is still open the
    screen template is not detected, so the Android back button is pressed to
    close it before trying again.

    Args:
        session (InstanceSession): Instance session.
        max_attempts (int): Maximum back button presses.

    Returns:
        bool: True if on the pet adventure screen, False otherwise.
    """
    return ensure_screen_with_back(
        session,
        is_game_on_pet_adventure_screen,
        max_attempts=max_attempts,
    )


def ensure_pet_skill_screen(session, max_attempts=3):
    """Ensures the game is on the pet skill screen before activating a skill or reading a timer.

    If the screen template is not detected, a popup or overlay is probably
    open, so the Android back button is pressed to close it before retrying.

    Args:
        session (InstanceSession): Instance session.
        max_attempts (int): Maximum back button presses.

    Returns:
        bool: True if on the pet skill screen, False otherwise.
    """
    return ensure_screen_with_back(
        session,
        is_game_on_pet_skill_screen,
        max_attempts=max_attempts,
    )


def ensure_world_screen(session):
    """Ensures the game is on the world screen.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if on world screen, False otherwise.
    """
    if is_game_on_world_screen(session):
        log_message("Already on world screen.", level="info")
        return True
    if not ensure_city_screen(session):
        log_message("Failed to reach city screen before going to world screen.", level="error")
        return False
    go_cityworld(session)
    if is_game_on_world_screen(session):
        log_message("Successfully reached world screen.", level="success")
        return True
    log_message("Failed to reach world screen after navigation.", level="error")
    return False
