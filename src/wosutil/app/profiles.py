"""Profile use cases shared by every view."""

from wosutil.app.actions import ActionResult

_MISSING = object()


def save_profile(profile_manager, name: str, task_ids: list, known_task_ids=None) -> ActionResult:
    """Create or replace a profile.

    Args:
        profile_manager: Manager owning the profiles and their persistence.
        name: Profile name typed by the user.
        task_ids: Task ids selected for the profile.
        known_task_ids: Optional set used to drop ids of removed tasks.

    Returns:
        ActionResult: Whether the profile was saved.
    """
    name = (name or "").strip()
    if not name:
        return ActionResult(False, "Profile name is required.")
    if known_task_ids is not None:
        task_ids = [task_id for task_id in task_ids if task_id in known_task_ids]
    previous = profile_manager.profiles.get(name, _MISSING)
    profile_manager.profiles[name] = list(task_ids)
    if not profile_manager.save_profiles():
        if previous is _MISSING:
            profile_manager.profiles.pop(name, None)
        else:
            profile_manager.profiles[name] = previous
        return ActionResult(False, "Could not save the profile.")
    return ActionResult(True)


def delete_profile(profile_manager, name: str) -> ActionResult:
    """Delete a profile.

    Args:
        profile_manager: Manager owning the profiles and their persistence.
        name: Profile name to delete.

    Returns:
        ActionResult: Whether the profile was deleted.
    """
    if not name or name not in profile_manager.profiles:
        return ActionResult(False, "No profile selected to be deleted.")
    previous = profile_manager.profiles.pop(name)
    if not profile_manager.save_profiles():
        profile_manager.profiles[name] = previous
        return ActionResult(False, "Could not delete the profile.")
    return ActionResult(True)
