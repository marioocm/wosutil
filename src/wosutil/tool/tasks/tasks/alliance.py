"""Alliance automation tasks."""

from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    long_press_on_coordinates,
    press_android_back_button,
)
from wosutil.tool.tasks.interactions import click_on_template
from wosutil.tool.tasks.navigation import go_alliance_tab, go_rally_tab
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.utils import log_message


def donate_to_alliance_tech(instance_index):
    """Donates to alliance technology by finding the tech thumbnail and performing a long press.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to donate to alliance technology...", level="info")
    if not go_alliance_tab(instance_index):
        return TaskResult(False)

    click_on_coordinates(535, 935, instance_index)

    if not click_on_template("tech_thumb", instance_index, roi="tech_thumb"):
        log_message("Tech thumbnail NOT found. Aborting task.", level="warning")
        press_android_back_button(instance_index)
        press_android_back_button(instance_index)
        return TaskResult(False)

    long_press_on_coordinates(513, 1032, 5000, instance_index)  # 5 seconds

    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True)


def turn_on_autojoin(instance_index):
    """Turns on the auto-join option for the alliance.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to turn on auto-join for alliance...", level="info")
    if not go_rally_tab(instance_index):
        return TaskResult(False)

    click_on_coordinates(360, 1225, instance_index)
    click_on_coordinates(434, 600, instance_index)
    click_on_coordinates(500, 1095, instance_index)

    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True)


def claim_alliance_chests(instance_index):
    """Claims alliance chests by navigating through the alliance menu and opening chests.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim alliance chests...", level="info")
    if not go_alliance_tab(instance_index):
        return TaskResult(False)

    # Click on chest icon
    click_on_coordinates(535, 668, instance_index)
    # Click on chest tab
    click_on_coordinates(360, 206, instance_index)
    # Click on top tab 3 times
    click_on_coordinates(360, 54, instance_index, clicks=3)
    # Click on open chest
    click_on_coordinates(534, 400, instance_index)
    # Click on claim button 5 times
    click_on_coordinates(565, 1186, instance_index, clicks=5)
    # Click on left tab
    click_on_coordinates(190, 400, instance_index)
    # Click on claim button 5 times
    click_on_coordinates(360, 1208, instance_index, clicks=5)
    # Android back button 2 times
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True)


def claim_triumph(instance_index):
    """Claims triumph rewards from the alliance menu.

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim triumph rewards...", level="info")
    if not go_alliance_tab(instance_index):
        return TaskResult(False)

    click_on_coordinates(360, 1205, instance_index)
    click_on_coordinates(360, 460, instance_index)
    click_on_coordinates(360, 38, instance_index, clicks=3)
    click_on_coordinates(360, 870, instance_index)
    click_on_coordinates(360, 38, instance_index, clicks=3)
    press_android_back_button(instance_index)
    press_android_back_button(instance_index)
    return TaskResult(True)
