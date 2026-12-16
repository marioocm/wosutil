"""Tundra trek automation tasks."""

from wosutil.emulator.emulator_manager import click_on_coordinates, press_android_back_button
from wosutil.emulator.image_utils import read_screen_time
from wosutil.tool.tasks.interactions import click_on_template, click_on_text
from wosutil.tool.tasks.navigation import go_tundra_trek
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.utils import get_roi, log_message


def end_tundra_trek_idle_if_active(instance_index):
    """Ends an active tundra trek idle hunt if the end button is on screen.

    Searches the full screen for the 'tundra_trek_idle_end_button' template.
    If found, clicks it and presses the Android back button.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        bool: True if the end button was found and clicked, False otherwise.
    """
    if click_on_template("tundra_trek_idle_end_button", instance_index, delay=0.7):
        press_android_back_button(instance_index)
        return True
    log_message("Tundra trek idle end button NOT found, continuing without ending idle.", level="info")
    return False


def claim_tundra_trek_supplies(instance_index):
    """Claims the free supplies from the tundra trek screen.

    1. Ensures the main city screen is active.
    2. Navigates to the tundra trek via the side menu.
    3. Searches for the 'tundra_trek_free_supplies' template and clicks it.
    4. Clicks the claim button.
    5. Reads the countdown timer to reschedule the task; defaults to 6 hours
       if no timer is found or if it is longer than 12 hours.
    6. Presses back twice.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim tundra trek supplies...", level="info")
    if not go_tundra_trek(instance_index):
        return TaskResult(False, 6 * 60 * 60)

    end_tundra_trek_idle_if_active(instance_index)

    if click_on_template("tundra_trek_free_supplies", instance_index, delay=0.7):
        click_on_coordinates(575, 594, instance_index, delay=2)
    else:
        log_message("Free supplies icon NOT found, skipping claim.", level="warning")

    seconds = read_screen_time(instance_index, roi=get_roi("tundra_trek_supplies_timer"), debug_label="tundra_trek_supplies_timer")
    if seconds is not None and seconds <= 16 * 60 * 60:
        log_message(f"Task will be rescheduled in {seconds} seconds according to on-screen timer.", level="info")
        reschedule = seconds
    else:
        log_message("No timer detected on screen or timer exceeds 16 hours, using default value (6 hours).", level="warning")
        reschedule = 6 * 60 * 60

    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True, reschedule)


def start_tundra_trek_idle(instance_index):
    """Clicks the idle button on the tundra trek screen.

    1. Ensures the main city screen is active.
    2. Navigates to the tundra trek via the side menu.
    3. Searches for the 'Idle' text in the idle button ROI and clicks it.

    Returns:
        TaskResult: True if the idle button was clicked, False otherwise.
    """
    log_message("Attempting to click tundra trek idle button...", level="info")
    if not go_tundra_trek(instance_index):
        return TaskResult(False)

    end_tundra_trek_idle_if_active(instance_index)

    if not click_on_text("Idle", instance_index, roi="tundra_trek_idle"):
        log_message("Tundra trek idle button NOT found.", level="warning")
        return TaskResult(False)

    click_on_coordinates(362, 877, instance_index)
    return TaskResult(True)
