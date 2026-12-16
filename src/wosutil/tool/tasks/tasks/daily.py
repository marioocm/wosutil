"""Daily automation tasks."""

from wosutil.emulator.emulator_manager import (
    click_on,
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    take_screenshot,
)
from wosutil.emulator.image_utils import find_multiple_templates, read_screen_time
from wosutil.tool.tasks.interactions import click_on_template
from wosutil.tool.tasks.navigation import (
    ensure_city_screen,
    ensure_hero_recruit_screen,
    go_cityworld,
    go_exploration_tab,
    go_island,
)
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.utc_time import get_cached_utc_time, get_seconds_until_utc_midnight
from wosutil.utils import get_roi, get_template_path, log_message


def midnight_reschedule(instance_index, fallback_seconds, *, success_prefix="Task will be rescheduled", fallback_prefix="No UTC clock available"):
    """Reschedule a daily task to the next 00:00 UTC, logging which schedule was used."""
    reschedule = get_seconds_until_utc_midnight(instance_index, fallback=fallback_seconds)
    has_clock = get_cached_utc_time(instance_index) is not None
    if reschedule is not None and (has_clock or reschedule != fallback_seconds):
        log_message(f"{success_prefix} in {reschedule:.0f} seconds (until 00:00 UTC).", level="info")
    else:
        log_message(f"{fallback_prefix}, using default value ({fallback_seconds // 3600} hours).", level="warning")
    return reschedule


def claim_idle_income(instance_index):
    """Claims idle income from the exploration area.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim idle income...", level="info")
    if not go_exploration_tab(instance_index):
        return TaskResult(False)

    click_on_coordinates(617, 866, instance_index)
    click_on_coordinates(360, 925, instance_index, delay=0.6)

    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True)


def claim_island_idle(instance_index):
    """Claims idle income from the island by navigating through the side menu and searching for the life essence icon.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim island idle income...", level="info")
    if not go_island(instance_index):
        return TaskResult(False)

    # Search for life essence
    found_any = False
    clicked_positions = set()  # Prevent duplicate clicks

    essence_template_path = get_template_path("life_essence")
    essence_roi = get_roi("island_life_essence")

    if not essence_template_path or not essence_roi:
        go_cityworld(instance_index)
        return TaskResult(False)

    for _ in range(2):  # Try to click it up to 2 times
        essence_path = take_screenshot(instance_index)
        if not essence_path:
            break

        essence_positions = find_multiple_templates(essence_template_path, essence_path, roi=essence_roi)
        delete_temp_screenshot(essence_path)

        if essence_positions:
            found_any = True
            new_clicks = 0  # Counter of new clicks in this iteration

            for ex, ey, ew, eh in essence_positions:
                # Create a unique key for this position (rounded to avoid duplicates from small differences)
                position_key = (ex // 10, ey // 10)  # Round to multiples of 10

                if position_key not in clicked_positions:
                    click_on_coordinates(ex + ew // 2, ey + eh // 2, instance_index, delay=1.0)
                    clicked_positions.add(position_key)
                    new_clicks += 1
                    log_message(f"Clicked on life essence at position ({ex + ew // 2}, {ey + eh // 2})", "info")

            # If no new clicks were made in this iteration, exit the loop
            if new_clicks == 0:
                log_message("No new life essences found to click, stopping search", "info")
                break
        else:
            log_message("No life essences found in this iteration", "info")
            break

    if not found_any:
        log_message("No life essence found on the island. Task failed.", level="warning")
        go_cityworld(instance_index)
        return TaskResult(False)

    go_cityworld(instance_index)
    return TaskResult(True)


def claim_mail(instance_index):
    """Claims mail rewards by navigating through the mail interface.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim mail rewards...", level="info")
    if not ensure_city_screen(instance_index):
        return TaskResult(False)

    # Click sequence to navigate and claim mail
    click_on_coordinates(665, 1050, instance_index)
    click_on_coordinates(88, 120, instance_index)
    click_on_coordinates(560, 1240, instance_index, clicks=3)
    click_on_coordinates(226, 120, instance_index)
    click_on_coordinates(560, 1240, instance_index, clicks=3)
    click_on_coordinates(360, 120, instance_index)
    click_on_coordinates(560, 1240, instance_index, clicks=3)
    click_on_coordinates(500, 120, instance_index)
    click_on_coordinates(560, 1240, instance_index, clicks=3)

    press_android_back_button(instance_index)
    return TaskResult(True)


def claim_recruit_hero_free_chest(instance_index):
    """Claims free hero chests on the recruit hero chest screen.

    1. Ensures the main screen is active.
    2. Navigates to the recruit hero chest screen.
    3. Ensures the recruit hero chest screen is confirmed before searching for chests.
    4. Searches for all free chests using find_multiple_templates.
    5. For each chest found, clicks and waits 2 seconds.
    6. Ensures the recruit hero chest screen is confirmed before reading the timer.
    7. Reads countdown timer on screen using read_screen_time.
    8. Presses back twice to return to the main screen.

    Returns:
        TaskResult: Outcome and seconds until reschedule.
    """
    log_message("Attempting to claim free hero chests on the recruit hero chest screen...", level="info")
    if not ensure_city_screen(instance_index):
        return TaskResult(False, 2 * 60 * 60)

    # Navigate to the recruit hero chest screen
    click_on("heroes", instance_index)
    click_on_coordinates(535, 1215, instance_index, delay=0.7)

    # Make sure we are on the recruit hero chest screen before looking for chests
    if not ensure_hero_recruit_screen(instance_index):
        log_message("Could not reach the recruit hero chest screen, aborting task.", level="warning")
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        return TaskResult(False, 2 * 60 * 60)

    # Take screenshot and search for free chests
    screenshot_path = take_screenshot(instance_index)
    template_path = get_template_path("free_hero_chest")
    roi = get_roi("recruit_free_chest")
    if not screenshot_path or not template_path or not roi:
        delete_temp_screenshot(screenshot_path)
        log_message("Could not get screenshot, template, or ROI for free hero chests.", level="error")
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        return TaskResult(False, 2 * 60 * 60)

    chests = find_multiple_templates(template_path, screenshot_path, roi=roi)
    delete_temp_screenshot(screenshot_path)
    if chests:
        for x, y, w, h in chests:
            # Click on the center of the chest
            click_on_coordinates(x + w // 2, y + h // 2, instance_index, delay=2.0)
            # Return to the recruit hero chest screen
            click_on_coordinates(360, 125, instance_index, delay=2.0)
            click_on_coordinates(360, 125, instance_index)
    else:
        log_message("No free hero chests found.", level="info")

    # Make sure we are back on the recruit hero chest screen before reading the timer
    if not ensure_hero_recruit_screen(instance_index):
        log_message("Could not return to the recruit hero chest screen to read the timer, using default value (2 hours).", level="warning")
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        return TaskResult(False, 2 * 60 * 60)

    # Read the countdown timer on screen
    seconds = read_screen_time(instance_index, roi=get_roi("recruit_free_chest_timer"), debug_label="recruit_free_chest_timer")
    if seconds is not None and seconds > 0:
        log_message(f"Task will be rescheduled in {seconds} seconds according to on-screen timer.", level="info")
        reschedule = seconds
    else:
        log_message("No timer detected on screen, using default value (2 hours).", level="warning")
        reschedule = 2 * 60 * 60

    # Return to main screen
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True, reschedule)


def claim_storehouse_stamina(instance_index):
    """Claims stamina from the storehouse.

    1. Ensures the main menu is active.
    2. Clicks the stamina shortcut below the profile icon.
    3. Takes a screenshot and searches for the template.
    4. Searches for a timer using read_screen_time.
    5. Presses the back button to return to the main menu.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim storehouse 120 stamina...", level="info")
    if not ensure_city_screen(instance_index):
        return TaskResult(False)

    click_on("stamina", instance_index, delay=0.7)

    if not click_on_template("storehouse_claim_stamina", instance_index, roi="storehouse_claim_stamina", delay=0.7):
        log_message("Stamina was already claimed, reescheduling task.", level="info")

    # Search for timer in the same ROI
    # Save the processed ROI for visual debugging (change the path as needed)
    seconds = read_screen_time(instance_index, roi=get_roi("storehouse_claim_stamina_timer"), debug_label="storehouse_claim_stamina_timer")
    if seconds is not None:
        log_message(f"Task will be rescheduled in {seconds} seconds according to on-screen timer.", level="info")
        reschedule = seconds
    else:
        log_message("No timer detected on screen, using default value (4 hours).", level="warning")
        return TaskResult(False)

    press_android_back_button(instance_index)
    return TaskResult(True, reschedule)


def claim_vip_daily_rewards(instance_index):
    """Claims the daily VIP rewards from the VIP menu on the main screen.

    1. Ensures the main city screen is active.
    2. Clicks the 'vip' coordinate in the top bar.
    3. Clicks the daily rewards button and presses back.
    4. Clicks the VIP gift button and presses back.
    5. Reschedules to the next 00:00 UTC on the game clock (12 hours as a
       fallback when the UTC clock was not read yet).

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim VIP daily rewards...", level="info")
    if not ensure_city_screen(instance_index):
        return TaskResult(False, 12 * 60 * 60)

    click_on("vip", instance_index, delay=0.7)
    click_on_coordinates(628, 282, instance_index, delay=2)
    press_android_back_button(instance_index)
    click_on_coordinates(585, 826, instance_index, delay=0.7, clicks=3)

    reschedule = midnight_reschedule(instance_index, 12 * 60 * 60)
    press_android_back_button(instance_index)
    return TaskResult(True, reschedule)
