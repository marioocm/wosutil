"""Shop automation tasks."""

from wosutil.emulator.emulator_manager import (
    click_on_coordinates,
    delete_temp_screenshot,
    press_android_back_button,
    take_screenshot,
)
from wosutil.emulator.image_utils import find_template_center_on_screen
from wosutil.preferences import (
    MYSTERY_SHOP_LEVEL_WIDGETS_20,
    MYSTERY_SHOP_LEVEL_WIDGETS_50,
    get_mystery_shop_level,
)
from wosutil.tool.tasks.interactions import click_on_template, click_on_text
from wosutil.tool.tasks.navigation import go_shop
from wosutil.tool.tasks.task_model import TaskResult
from wosutil.tool.tasks.tasks.daily import midnight_reschedule
from wosutil.utils import get_template_path, log_message


def claim_nomadic_shop_rss_and_vip(instance_index):
    """Claims resources and VIP from the nomadic shop.

    1. Ensures the main city screen is active.
    2. Navigates to the shop using go_shop and clicks the Nomadic tab.
    3. Searches for nomadic shop resources and VIP.
    4. Clicks on found resources and VIP.
    5. Continues searching until no more resources are found.
    6. Searches for free refresh button.
    7. If refresh button is found, clicks it and restarts.
    8. If no refresh button is found, finishes the task.
    9. Reschedules to the next 00:00 UTC on the game clock (10 hours as a
       fallback when the UTC clock was not read yet).

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim nomadic shop resources and VIP...", level="info")
    if not go_shop(instance_index):
        return TaskResult(False, 10 * 60 * 60)

    if not click_on_text("Nomadic", instance_index, roi="shop_tabs", delay=1.0):
        log_message("Nomadic shop tab NOT found. Aborting.", level="warning")
        return TaskResult(False, 10 * 60 * 60)

    # Define the resources to search for
    resources = ["nomadic_shop_iron", "nomadic_shop_coal", "nomadic_shop_wood", "nomadic_shop_meat", "nomadic_shop_vip"]
    resources_roi = (34, 465, 648, 510)
    refresh_roi = (508, 233, 177, 59)

    while True:
        # Take a single screenshot per pass and search every resource against
        # it; clicking a resource changes the screen, so only the first match
        # is clicked and the outer loop re-scans for the remaining ones.
        screenshot_path = take_screenshot(instance_index)
        if not screenshot_path:
            log_message("Could not take screenshot for resource search.", level="error")
            return TaskResult(False, 10 * 60 * 60)

        try:
            clicked_resource = None
            for resource in resources:
                template_path = get_template_path(resource)
                if not template_path:
                    log_message(f"Template path for {resource} not found.", level="warning")
                    continue

                found, center = find_template_center_on_screen(template_path, screenshot_path, roi=resources_roi)
                if found and center:
                    log_message(f"Found {resource}, clicking...", level="info")
                    cx, cy = center
                    # Special handling for VIP template
                    if resource == "nomadic_shop_vip":
                        click_on_coordinates(cx, cy + 100, instance_index)
                        click_on_coordinates(360, 830, instance_index)
                        click_on_coordinates(360, 790, instance_index)
                    else:
                        click_on_coordinates(cx, cy, instance_index)
                    clicked_resource = resource
                    break
        finally:
            delete_temp_screenshot(screenshot_path)

        if clicked_resource:
            continue  # screen changed, re-scan for any remaining resources

        log_message("No more resources found, checking for refresh button...", level="info")

        # Search for free refresh button
        if click_on_template("nomadic_shop_free_refresh", instance_index, roi=refresh_roi, delay=1.0):
            continue
        log_message("No free refresh button found, finishing task.", level="info")
        reschedule = midnight_reschedule(instance_index, 10 * 60 * 60)
        press_android_back_button(instance_index)
        return TaskResult(True, reschedule)


def claim_mystery_shop(instance_index):
    """Claims redeemable items from the mystery shop.

    1. Ensures the main city screen is active.
    2. Navigates to the shop using go_shop and clicks the Mystery tab.
    3. Searches the items ROI for redeemable objects (free items always,
       widgets depending on the user preference) and clicks them.
    4. Continues searching until no more items are found.
    5. Searches for the free refresh button; if found, clicks it and restarts.
    6. If no refresh button is found, finishes the task and reschedules to the
       next 00:00 UTC on the game clock (10 hours as a fallback when the UTC
       clock was not read yet).

    Args:
        instance_index (int): Emulator instance index.

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim mystery shop items...", level="info")
    if not go_shop(instance_index):
        return TaskResult(False, 10 * 60 * 60)

    if not click_on_text("Mystery", instance_index, roi="shop_tabs", delay=1.0):
        log_message("Mystery shop tab NOT found. Aborting.", level="warning")
        return TaskResult(False, 10 * 60 * 60)

    items_roi = (0, 375, 710, 817)
    refresh_roi = (403, 146, 317, 343)

    mystery_shop_level = get_mystery_shop_level()
    # The free item template matches slightly differently across game
    # renderings, so it uses a lower threshold; the widget templates must stay
    # strict because their discount badges (-50%/-20%) are visually similar
    # to unrelated shop discounts.
    items = {"mystery_shop_free": 0.93}
    if mystery_shop_level in (MYSTERY_SHOP_LEVEL_WIDGETS_50, MYSTERY_SHOP_LEVEL_WIDGETS_20):
        items["mystery_shop_widget_50"] = 0.97
    if mystery_shop_level == MYSTERY_SHOP_LEVEL_WIDGETS_20:
        items["mystery_shop_widget_20"] = 0.97
    log_message(f"Mystery shop level is '{mystery_shop_level}', searching for: {list(items)}.", level="info")

    while True:
        # Take a single screenshot per pass and search every item template
        # against it; clicking an item changes the screen, so only the first
        # match is clicked and the outer loop re-scans for the remaining ones.
        screenshot_path = take_screenshot(instance_index)
        if not screenshot_path:
            log_message("Could not take screenshot for item search.", level="error")
            return TaskResult(False, 10 * 60 * 60)

        try:
            clicked_item = None
            for item, threshold in items.items():
                template_path = get_template_path(item)
                if not template_path:
                    log_message(f"Template path for {item} not found.", level="warning")
                    continue

                found, center = find_template_center_on_screen(template_path, screenshot_path, roi=items_roi, threshold=threshold)
                if found and center:
                    log_message(f"Found {item}, clicking...", level="info")
                    cx, cy = center
                    click_on_coordinates(cx, cy, instance_index, delay=0.7)
                    click_on_coordinates(366, 829, instance_index, delay=0.7)
                    clicked_item = item
                    break
        finally:
            delete_temp_screenshot(screenshot_path)

        if clicked_item:
            continue  # screen changed, re-scan for any remaining items

        log_message("No more items found, checking for refresh button...", level="info")

        # Search for free refresh button
        if click_on_template("mystery_shop_free_refresh", instance_index, roi=refresh_roi, delay=1.0):
            continue
        log_message("No free refresh button found, finishing task.", level="info")
        reschedule = midnight_reschedule(instance_index, 10 * 60 * 60)
        press_android_back_button(instance_index)
        return TaskResult(True, reschedule)
