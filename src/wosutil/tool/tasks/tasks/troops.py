"""Troop training automation tasks."""

from wosutil.emulator.emulator_manager import click_on_coordinates, press_android_back_button
from wosutil.emulator.image_utils import find_first_non_zero_digit_position, read_screen_time
from wosutil.stop import stop_signal
from wosutil.tool.tasks.interactions import click_on_template, click_on_text
from wosutil.tool.tasks.navigation import go_sidemenu_city, is_game_on_screen
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.utils import get_roi, log_message


def _train_troop_camp(instance_index):
    """Promotes or trains the troops of the currently open troop camp.

    1. Taps the camp header 4 times (0.5s delay) to open the training queue.
    2. Up to 3 times:
       a. If the speed-up template is on screen, troops are being trained:
          the remaining timer is returned.
       b. Otherwise the camp is idle/completed: clicks 84px above the first
          non-zero troop count digit, searches the promote button and trains.
          On the next check the timer should be found.
    3. When the timer could not be read after all attempts, None is returned
       so the caller can fall back to its own default reschedule time.

    Returns:
        int or None: Remaining training time in seconds, or None if not detected.
    """
    click_on_coordinates(360, 40, instance_index, delay=0.5, clicks=4)

    for _ in range(3):
        stop_signal.check()

        if is_game_on_screen(instance_index, "troop_train_speed_up", "troop_train_speed_up"):
            return read_screen_time(instance_index, roi=get_roi("troop_train_timer"), debug_label="troop_train_timer")

        # No troops being trained: try to promote the existing ones first.
        digit_position = find_first_non_zero_digit_position(instance_index, roi=get_roi("troop_promote_text"))
        if digit_position is not None:
            cx, cy = digit_position
            click_on_coordinates(cx, cy - 84, instance_index, delay=1.0)
            log_message(f"Clicked at ({cx}, {cy - 84}) above the first non-zero troop digit.", level="success")
        else:
            log_message("No non-zero troop digit found to promote from, skipping that step.", level="info")

        if click_on_template("train_troop_promote", instance_index, roi="train_troop_promote", delay=1.0):
            click_on_coordinates(521, 904, instance_index, delay=1.0)
        else:
            click_on_coordinates(531, 1119, instance_index, delay=1.0)

    log_message("Could not read a troop training timer after all attempts.", level="warning")
    return None


def train_troops(instance_index):
    """Trains and promotes troops in the 3 troop camps.

    1. Ensures the main city screen and opens the side menu.
    2. Selects the City tab and clicks the Infantry entry by text, then opens
       the train troop screen.
    3. Runs the camp flow for the infantry (default) camp, then switches to the
       other two camps using their bottom tabs.
    4. Reschedules with the shortest readable training timer, or 6 hours when
       no camp reports a timer.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to promote or train troops...", level="info")
    if not go_sidemenu_city(instance_index):
        return TaskResult(False, 6 * 60 * 60)

    if not click_on_text("Infantry", instance_index, roi="sidemenu", delay=3):
        log_message("Infantry camp entry NOT found in side menu. Aborting.", level="warning")
        return TaskResult(False, 6 * 60 * 60)

    click_on_coordinates(359, 578, instance_index, delay=0.5, clicks=4)

    if not click_on_template("train_troop", instance_index, delay=1.0):
        log_message("Train troop button NOT found. Aborting.", level="warning")
        press_android_back_button(instance_index)
        return TaskResult(False, 6 * 60 * 60)

    # Infantry camp is shown by default after opening the screen.
    timers = [_train_troop_camp(instance_index)]
    # Second and third troop camps, switched through their bottom tabs.
    for tab_x in (362, 586):
        click_on_coordinates(tab_x, 1238, instance_index, delay=1.0)
        timers.append(_train_troop_camp(instance_index))

    measured = [t for t in timers if t is not None]
    if measured:
        reschedule = min(measured)
        log_message(f"Task will be rescheduled in {reschedule} seconds according to the shortest troop training timer.", level="info")
    else:
        reschedule = 6 * 60 * 60
        log_message("No training timer detected, using default value (6 hours).", level="warning")

    press_android_back_button(instance_index)
    return TaskResult(True, reschedule)
