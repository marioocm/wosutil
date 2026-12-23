"""Task definitions module.

Provides metadata and configuration for all available automation tasks.
"""

from wosutil.preferences import get_task_priorities
from wosutil.tool.tasks.task_model import TaskSpec
from wosutil.tool.tasks.tasks.alliance import (
    claim_alliance_chests,
    claim_triumph,
    donate_to_alliance_tech,
    turn_on_autojoin,
)
from wosutil.tool.tasks.tasks.alliance_shop import capture_alliance_shop_items
from wosutil.tool.tasks.tasks.bear_trap import BEAR_TRAP_SCHEDULE_RETRY_SECONDS, play_bear_trap
from wosutil.tool.tasks.tasks.daily import (
    claim_idle_income,
    claim_island_idle,
    claim_mail,
    claim_recruit_hero_free_chest,
    claim_storehouse_stamina,
    claim_vip_daily_rewards,
)
from wosutil.tool.tasks.tasks.endless_trial import ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS, play_endless_trial
from wosutil.tool.tasks.tasks.intel import do_intel_missions
from wosutil.tool.tasks.tasks.pets import (
    activate_daily_pet_skills,
    claim_pet_adventure_ally_treasure,
    send_pet_adventure_chests,
)
from wosutil.tool.tasks.tasks.shops import claim_mystery_shop, claim_nomadic_shop_rss_and_vip
from wosutil.tool.tasks.tasks.troops import train_troops
from wosutil.tool.tasks.tasks.tundra import claim_tundra_trek_supplies, start_tundra_trek_idle


def get_task_definitions() -> dict[str, TaskSpec]:
    """Get task definitions with optimized structure.

    User-defined priorities from the preferences are applied on top of the
    default ones, so tasks can be reordered without touching this file.

    Returns:
        dict: Dictionary of task specs keyed by task id.
    """
    task_specs = [
        TaskSpec(
            id="play_bear_trap",
            name="Play Bear Trap",
            description="Recalls every march to prepare the bear trap attack and then attacks the bear trap with all marches.",
            function=play_bear_trap,
            priority=0,
            reschedule_seconds=BEAR_TRAP_SCHEDULE_RETRY_SECONDS,  # poll the task list; only runs when a hunt time was seen
            category="world",
        ),
        TaskSpec(
            id="claim_idle",
            name="Claim Idle Income",
            description="Claims idle income from exploration area",
            function=claim_idle_income,
            priority=4,
            reschedule_seconds=7 * 60 * 60,  # 7 hours
            category="exploration",
        ),
        TaskSpec(
            id="donate_tech",
            name="Donate to Alliance Tech",
            description="Donates resources to alliance technology",
            function=donate_to_alliance_tech,
            priority=13,
            reschedule_seconds=4 * 60 * 60,  # 4 hours
            category="alliance",
        ),
        TaskSpec(
            id="autojoin",
            name="Activate Auto-Join",
            description="Turns on auto-join for alliance rallies",
            function=turn_on_autojoin,
            priority=14,
            reschedule_seconds=7 * 60 * 60,  # 7 hours
            category="alliance",
        ),
        TaskSpec(
            id="claim_island",
            name="Claim Island Life Essence",
            description="Claims life essence from the island",
            function=claim_island_idle,
            priority=5,
            reschedule_seconds=7 * 60 * 60,  # 7 hours
            category="island",
        ),
        TaskSpec(
            id="claim_mail",
            name="Claim Mail Rewards",
            description="Claims rewards from mail inbox",
            function=claim_mail,
            priority=15,
            reschedule_seconds=8 * 60 * 60,  # 8 hours
            category="mail",
        ),
        TaskSpec(
            id="play_endless_trial",
            name="Endless Trial",
            description="Attacks the Endless Trial beast up to 3 times, claims the 3 rewards, and reschedules to 00:30 UTC.",
            function=play_endless_trial,
            priority=16,
            reschedule_seconds=ENDLESS_TRIAL_FALLBACK_RESCHEDULE_SECONDS,
            category="events",
        ),
        TaskSpec(
            id="claim_alliance_chests",
            name="Claim Alliance Chests",
            description="Claims alliance chests from the alliance menu",
            function=claim_alliance_chests,
            priority=17,
            reschedule_seconds=10 * 60 * 60,  # 10 hours
            category="alliance",
        ),
        TaskSpec(
            id="claim_triumph",
            name="Claim Triumph Rewards",
            description="Claims triumph rewards from the alliance menu",
            function=claim_triumph,
            priority=18,
            reschedule_seconds=12 * 60 * 60,  # 12 hours
            category="alliance",
        ),
        TaskSpec(
            id="claim_recruit_hero_free_chest",
            name="Claim Recruit Hero Free Chest",
            description="Claims the free hero chests on the recruit hero chest screen.",
            function=claim_recruit_hero_free_chest,
            priority=1,
            reschedule_seconds=12 * 60 * 60,  # 12 hours
            category="heroes",
        ),
        TaskSpec(
            id="claim_storehouse_stamina",
            name="Claim Storehouse Stamina",
            description="Claims stamina from the storehouse using the stamina shortcut on the city screen and reschedules from the on-screen timer.",
            function=claim_storehouse_stamina,
            priority=6,
            reschedule_seconds=4 * 60 * 60,  # 4 hours
            category="profile",
        ),
        TaskSpec(
            id="do_intel_missions",
            name="Do Intel Missions",
            description="Completes intel missions using the mode selected in Preferences: Execute All (instant) or Classic (beasts, survivors, exploration).",
            function=do_intel_missions,
            priority=11,
            reschedule_seconds=4 * 60 * 60,  # 4 hours
            category="intel",
        ),
        TaskSpec(
            id="claim_nomadic_shop_rss_and_vip",
            name="Claim Nomadic Shop Resources and VIP",
            description="Claims resources (iron, coal, wood, meat) and VIP from the nomadic shop, using free refresh when available, and reschedules to 00:00 UTC when everything is claimed.",
            function=claim_nomadic_shop_rss_and_vip,
            priority=19,
            reschedule_seconds=4 * 60 * 60,  # 4 hours
            category="shop",
        ),
        TaskSpec(
            id="claim_mystery_shop",
            name="Claim Mystery Shop Items",
            description="Claims redeemable items from the mystery shop (free items always, widgets depending on the user preference), rescheduling to 00:00 UTC when everything is claimed.",
            function=claim_mystery_shop,
            priority=20,
            reschedule_seconds=4 * 60 * 60,  # 4 hours
            category="shop",
        ),
        TaskSpec(
            id="capture_alliance_shop_items",
            name="Capture Alliance Shop Items",
            description="Experimental: visits the Alliance Shop, captures every new item icon from the Today and Week tabs into the templates folder, and reschedules to 00:00 UTC.",
            function=capture_alliance_shop_items,
            priority=21,
            reschedule_seconds=12 * 60 * 60,  # 12 hours
            category="shop",
        ),
        TaskSpec(
            id="claim_vip_daily_rewards",
            name="Claim VIP Daily Rewards",
            description="Claims the daily rewards from the VIP menu, rescheduling to the next 00:00 UTC once claimed.",
            function=claim_vip_daily_rewards,
            priority=8,
            reschedule_seconds=12 * 60 * 60,  # 12 hours
            category="vip",
        ),
        TaskSpec(
            id="claim_tundra_trek_supplies",
            name="Claim Tundra Trek Supplies",
            description="Claims the free supplies from the tundra trek, using the on-screen timer to reschedule or 6 hours by default.",
            function=claim_tundra_trek_supplies,
            priority=2,
            reschedule_seconds=6 * 60 * 60,  # 6 hours
            category="tundra_trek",
        ),
        TaskSpec(
            id="start_tundra_trek_idle",
            name="Start Tundra Trek Idle",
            description="Clicks the idle button on the tundra trek screen to start idle hunting, always right after claim tundra trek supplies.",
            function=start_tundra_trek_idle,
            priority=3,
            reschedule_seconds=12 * 60 * 60,  # 12 hours fallback, normally pulled by claim_tundra_trek_supplies
            category="tundra_trek",
            run_after="claim_tundra_trek_supplies",
        ),
        TaskSpec(
            id="claim_pet_adventure_ally_treasure",
            name="Claim Pet Adventure Ally Treasure",
            description="Claims the ally treasure from the pet adventure screen, rescheduling to the next 00:00 UTC once claimed.",
            function=claim_pet_adventure_ally_treasure,
            priority=10,
            reschedule_seconds=12 * 60 * 60,  # 12 hours
            category="pet_adventure",
        ),
        TaskSpec(
            id="send_pet_adventure_chests",
            name="Send Pet Adventure Chests",
            description="Opens ready chests and starts available chests in pet adventure, prioritizing chest 3. When the daily attempts are exhausted it reschedules to the next 00:00 UTC.",
            function=send_pet_adventure_chests,
            priority=9,
            reschedule_seconds=5 * 60 * 60,  # 5 hours
            category="pet_adventure",
        ),
        TaskSpec(
            id="activate_daily_pet_skills",
            name="Activate Daily Pet Skills",
            description="Activates the daily pet skills (wolf, ox, tapir, elk), gathers a tile with the active ox skill, and reschedules with the shortest on-screen timer or 6 hours by default.",
            function=activate_daily_pet_skills,
            priority=7,
            reschedule_seconds=6 * 60 * 60,  # 6 hours
            category="pet_adventure",
        ),
        TaskSpec(
            id="train_troops",
            name="Train Troops",
            description="Trains and promotes troops in the 3 camps, rescheduling with the shortest training timer or 6 hours by default.",
            function=train_troops,
            priority=12,
            reschedule_seconds=6 * 60 * 60,  # 6 hours
            category="troops",
        ),
    ]

    task_definitions = {spec.id: spec for spec in task_specs}

    # Apply user-defined priorities on top of the defaults
    for task_id, priority in get_task_priorities().items():
        spec = task_definitions.get(task_id)
        if spec is not None:
            spec.priority = priority

    return task_definitions


def get_all_task_ids():
    """Return the IDs of all available tasks, in definition order.

    This is the canonical "all tasks" list, derived from the task
    definitions so newly added tasks are included automatically.

    Returns:
        list: List of all task IDs.
    """
    return list(get_task_definitions().keys())
