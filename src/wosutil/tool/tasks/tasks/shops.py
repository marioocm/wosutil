"""Shop automation tasks."""

from collections.abc import Callable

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

SHOP_RESCHEDULE_FALLBACK_SECONDS = 10 * 60 * 60


def _collect_shop_items(
    session,
    items: dict[str, float | None],
    items_roi,
    refresh_template: str,
    refresh_roi,
    click_item: Callable[[str, tuple[int, int]], None],
    kind: str,
) -> bool:
    """Click matching shop items and free refreshes until nothing is left.

    Each pass takes one screenshot and searches every item against it; clicking
    an item changes the screen, so only the first match is clicked and the
    outer loop re-scans for the remaining ones. When no item matches, the free
    refresh button is clicked; when it is gone too the collection is complete.

    Returns:
        bool: False only when a screenshot could not be taken.
    """
    while True:
        screenshot_path = take_screenshot(session)
        if not screenshot_path:
            log_message(f"Could not take screenshot for {kind} search.", level="error")
            return False
        try:
            clicked_item = None
            for item, threshold in items.items():
                template_path = get_template_path(item)
                if not template_path:
                    log_message(f"Template path for {item} not found.", level="warning")
                    continue
                if threshold is None:
                    found, center = find_template_center_on_screen(template_path, screenshot_path, roi=items_roi)
                else:
                    found, center = find_template_center_on_screen(template_path, screenshot_path, roi=items_roi, threshold=threshold)
                if found and center:
                    log_message(f"Found {item}, clicking...", level="info")
                    click_item(item, center)
                    clicked_item = item
                    break
        finally:
            delete_temp_screenshot(screenshot_path)

        if clicked_item:
            continue  # screen changed, re-scan for any remaining items

        log_message(f"No more {kind}s found, checking for refresh button...", level="info")
        if click_on_template(refresh_template, session, roi=refresh_roi, delay=1.0):
            continue
        log_message("No free refresh button found, finishing task.", level="info")
        return True


def claim_nomadic_shop_rss_and_vip(session):
    """Claims resources and VIP from the nomadic shop.

    Opens the Nomadic tab, collects every available resource/VIP offer using
    free refreshes while they last, then reschedules to 00:00 UTC (10 hours as
    a fallback when the game clock was not read yet).

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim nomadic shop resources and VIP...", level="info")
    if not go_shop(session):
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    if not click_on_text("Nomadic", session, roi="shop_tabs", delay=1.0):
        log_message("Nomadic shop tab NOT found. Aborting.", level="warning")
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    resources = ["nomadic_shop_iron", "nomadic_shop_coal", "nomadic_shop_wood", "nomadic_shop_meat", "nomadic_shop_vip"]
    resources_roi = (34, 465, 648, 510)
    refresh_roi = (508, 233, 177, 59)

    def click_resource(resource: str, center: tuple[int, int]) -> None:
        cx, cy = center
        if resource == "nomadic_shop_vip":
            click_on_coordinates(cx, cy + 100, session)
            click_on_coordinates(360, 830, session)
            click_on_coordinates(360, 790, session)
        else:
            click_on_coordinates(cx, cy, session)

    items = dict.fromkeys(resources)
    if not _collect_shop_items(session, items, resources_roi, "nomadic_shop_free_refresh", refresh_roi, click_resource, "resource"):
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    reschedule = midnight_reschedule(session, SHOP_RESCHEDULE_FALLBACK_SECONDS)
    press_android_back_button(session)
    return TaskResult(True, reschedule)


def claim_mystery_shop(session):
    """Claims redeemable items from the mystery shop.

    Searches the items ROI for redeemable objects (free items always, widgets
    depending on the user preference), clicks and confirms each one, uses free
    refreshes while they last, then reschedules to 00:00 UTC (10 hours as a
    fallback when the game clock was not read yet).

    Returns:
        TaskResult: Outcome and reschedule seconds.
    """
    log_message("Attempting to claim mystery shop items...", level="info")
    if not go_shop(session):
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    if not click_on_text("Mystery", session, roi="shop_tabs", delay=1.0):
        log_message("Mystery shop tab NOT found. Aborting.", level="warning")
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    items_roi = (0, 375, 710, 817)
    refresh_roi = (403, 146, 317, 343)

    mystery_shop_level = get_mystery_shop_level()
    # The free item template matches slightly differently across game
    # renderings, so it uses a lower threshold; the widget templates must stay
    # strict because their discount badges (-50%/-20%) are visually similar
    # to unrelated shop discounts.
    items: dict[str, float | None] = {"mystery_shop_free": 0.93}
    if mystery_shop_level in (MYSTERY_SHOP_LEVEL_WIDGETS_50, MYSTERY_SHOP_LEVEL_WIDGETS_20):
        items["mystery_shop_widget_50"] = 0.97
    if mystery_shop_level == MYSTERY_SHOP_LEVEL_WIDGETS_20:
        items["mystery_shop_widget_20"] = 0.97
    log_message(f"Mystery shop level is '{mystery_shop_level}', searching for: {list(items)}.", level="info")

    def click_item(_item: str, center: tuple[int, int]) -> None:
        cx, cy = center
        click_on_coordinates(cx, cy, session, delay=0.7)
        click_on_coordinates(366, 829, session, delay=0.7)

    if not _collect_shop_items(session, items, items_roi, "mystery_shop_free_refresh", refresh_roi, click_item, "item"):
        return TaskResult(False, SHOP_RESCHEDULE_FALLBACK_SECONDS)

    reschedule = midnight_reschedule(session, SHOP_RESCHEDULE_FALLBACK_SECONDS)
    press_android_back_button(session)
    return TaskResult(True, reschedule)
