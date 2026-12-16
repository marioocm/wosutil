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


def donate_to_alliance_tech(session):
    """Donates to alliance technology by finding the tech thumbnail and performing a long press.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to donate to alliance technology...", level="info")
    if not go_alliance_tab(session):
        return TaskResult(False)

    click_on_coordinates(535, 935, session)

    if not click_on_template("tech_thumb", session, roi="tech_thumb"):
        log_message("Tech thumbnail NOT found. Aborting task.", level="warning")
        press_android_back_button(session)
        press_android_back_button(session)
        return TaskResult(False)

    long_press_on_coordinates(513, 1032, 5000, session)  # 5 seconds

    press_android_back_button(session)
    press_android_back_button(session)
    press_android_back_button(session)
    return TaskResult(True)


def turn_on_autojoin(session):
    """Turns on the auto-join option for the alliance.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to turn on auto-join for alliance...", level="info")
    if not go_rally_tab(session):
        return TaskResult(False)

    click_on_coordinates(360, 1225, session)
    click_on_coordinates(434, 600, session)
    click_on_coordinates(500, 1095, session)

    press_android_back_button(session)
    press_android_back_button(session)
    press_android_back_button(session)
    return TaskResult(True)


def claim_alliance_chests(session):
    """Claims alliance chests by navigating through the alliance menu and opening chests.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim alliance chests...", level="info")
    if not go_alliance_tab(session):
        return TaskResult(False)

    # Click on chest icon
    click_on_coordinates(535, 668, session)
    # Click on chest tab
    click_on_coordinates(360, 206, session)
    # Click on top tab 3 times
    click_on_coordinates(360, 54, session, clicks=3)
    # Click on open chest
    click_on_coordinates(534, 400, session)
    # Click on claim button 5 times
    click_on_coordinates(565, 1186, session, clicks=5)
    # Click on left tab
    click_on_coordinates(190, 400, session)
    # Click on claim button 5 times
    click_on_coordinates(360, 1208, session, clicks=5)
    # Android back button 2 times
    press_android_back_button(session)
    press_android_back_button(session)
    return TaskResult(True)


def claim_triumph(session):
    """Claims triumph rewards from the alliance menu.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        TaskResult: Whether the task succeeded.
    """
    log_message("Attempting to claim triumph rewards...", level="info")
    if not go_alliance_tab(session):
        return TaskResult(False)

    click_on_coordinates(360, 1205, session)
    click_on_coordinates(360, 460, session)
    click_on_coordinates(360, 38, session, clicks=3)
    click_on_coordinates(360, 870, session)
    click_on_coordinates(360, 38, session, clicks=3)
    press_android_back_button(session)
    press_android_back_button(session)
    return TaskResult(True)
