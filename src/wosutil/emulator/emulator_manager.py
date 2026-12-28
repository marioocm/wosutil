"""Emulator control primitives shared by every backend.

Handles ADB commands, input gestures, screenshots and game launching for an
instance session.
"""

import contextlib
import os
import tempfile
import time

from wosutil.config import (
    BACK_BUTTON_DELAY,
    CLICK_DELAY,
    WHITEOUT_ACTIVITY,
    WHITEOUT_PACKAGE,
)
from wosutil.stop import ToolStopped
from wosutil.utils import get_coordinates, log_message

# PNG file signature: exec-out payloads must start with it, otherwise the
# stream carried an error message instead of a screenshot.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Minimum seconds between two global ADB server restarts. Losing one device
# must not restart the server shared by every instance on every failure:
# each restart disconnects the healthy instances too, so a single hung
# instance would otherwise drag all the others into a restart storm.
ADB_RESTART_MIN_INTERVAL_SECONDS = 30.0


class AdbCommandError(RuntimeError):
    """Raised when an emulator input command cannot be completed."""


def _require_adb_success(result, operation):
    """Raise when an ADB input operation timed out or returned an error."""
    if result is None:
        raise AdbCommandError(f"ADB operation '{operation}' timed out.")
    if result.returncode != 0:
        details = (result.stderr or result.stdout or "").strip()
        suffix = f": {details}" if details else ""
        raise AdbCommandError(f"ADB operation '{operation}' failed with exit code {result.returncode}{suffix}")


def execute_adb_command(session, command_parts, timeout=10):
    """Executes an ADB command on the session's emulator backend.

    Args:
        session (InstanceSession): Instance session owning the backend context.
        command_parts (list): Command parts to execute.
        timeout (int): Command timeout in seconds.

    Returns:
        subprocess.CompletedProcess: Command execution result.
    """
    runtime = session.runtime
    runtime.stop_signal.check()
    serial = runtime.get_serial(session.index)
    short_command = " ".join(["adb", "-s", serial, *command_parts])

    log_message(f"Executing on instance {session.index}: {short_command}", level="adb")

    result = session.backend.adb.run(serial, command_parts, timeout=timeout)
    if result is None:
        log_message(f"ADB command timed out after {timeout} seconds on instance {session.index}: {short_command}", level="error")
        return None

    # adb pull/push writes normal progress ("1 file pulled...") to stderr:
    # only treat stderr as a warning when the command actually failed.
    if result.stderr and result.returncode != 0:
        log_message(f"ADB stderr on instance {session.index}: {result.stderr}", level="warning")
    return result


def _list_adb_devices(session):
    """Runs 'adb devices' and parses the output into a {serial: state} dict.

    Returns:
        dict: Mapping of device serial to connection state ("device", "offline", ...).
    """
    return session.backend.adb.devices()


def _connect_adb_device(session, serial):
    """Explicitly connects the ADB server to the emulator endpoint."""
    session.backend.adb.connect(serial)


def verify_adb_connected(session, max_attempts=5, wait=3, cache_seconds=15):
    """Verifies that ADB is connected to the emulator.

    Checks the real 'adb devices' list for the instance's serial instead of
    blindly matching the word "device" in the output (which matches the header
    "List of devices attached" even when no device is present). If the device
    is missing or offline, explicitly reconnects to it and retries. If 'adb
    devices' itself returns nothing, the server is broken and the retries are
    skipped in favor of restarting it directly. Restarting severs the
    emulator's connection, so it is only used as a last resort otherwise.

    Successful verifications are cached for ``cache_seconds`` so repeated
    checks (e.g. before every screenshot) don't spam the log or re-run
    subprocesses unnecessarily.

    Args:
        session (InstanceSession): Instance session owning the runtime cache.
        max_attempts (int): Attempts before restarting the ADB server.
        wait (int): Seconds to wait between attempts.
        cache_seconds (int): Seconds a successful verification stays valid.

    Returns:
        bool: True if ADB is connected, False otherwise.
    """
    runtime = session.runtime
    serial = runtime.get_serial(session.index)

    last_verified = runtime.adb_verified_cache.get(serial)
    if last_verified and time.time() - last_verified < cache_seconds:
        return True

    log_message(f"Attempting to connect ADB ({serial}) on instance {session.index}...", level="adb")

    for attempt in range(max_attempts):
        runtime.stop_signal.check()
        devices = _list_adb_devices(session)
        if not devices:
            # The 'adb devices' command itself failed or returned nothing: the
            # ADB server is broken, so re-running the same command won't help.
            # Skip the remaining retries and restart the server directly.
            log_message(f"ADB devices command failed or returned no output (instance {session.index}).", level="warning")
            break
        state = devices.get(serial)
        if state == "device":
            log_message(f"ADB connected successfully on instance {session.index}.", level="success")
            runtime.adb_verified_cache[serial] = time.time()
            return True
        if state == "offline":
            log_message(f"ADB device {serial} is offline. Reconnecting (instance {session.index})...", level="warning")
        else:
            log_message(f"ADB device {serial} not found in device list. Connecting (instance {session.index})...", level="warning")
        _connect_adb_device(session, serial)

        if attempt < max_attempts - 1:
            time.sleep(wait)

    # Last resort: restart the ADB server and reconnect explicitly
    restart_adb_server(runtime)
    runtime.stop_signal.check()
    time.sleep(3)
    _connect_adb_device(session, serial)
    devices = _list_adb_devices(session)
    if devices.get(serial) == "device":
        log_message(f"ADB connected successfully after server restart on instance {session.index}.", level="success")
        runtime.adb_verified_cache[serial] = time.time()
        return True

    log_message(f"Could not establish or verify ADB connection with the emulator on instance {session.index}.", level="error")
    return False


def is_wos_running(session, verbose=True):
    """Checks if Whiteout Survival is running on the emulator.

    Args:
        session (InstanceSession): Instance session.
        verbose (bool): If True, log the check and its result.

    Returns:
        bool: True if the game is running, False otherwise.
    """
    if verbose:
        log_message(f"Checking if the game is already running on instance {session.index}...", level="info")
    result = execute_adb_command(session, ["shell", "pidof", WHITEOUT_PACKAGE])

    if result and result.stdout.strip():
        if verbose:
            log_message(f"Whiteout Survival is already running on instance {session.index}.", level="success")
        return True
    if verbose:
        log_message(f"Whiteout Survival is not running on instance {session.index}.", level="info")
    return False


def is_wos_installed(session, retries=3):
    """Checks if Whiteout Survival is installed on the emulator.

    The check is resilient to transient ADB drops and a still-booting
    Android: it re-verifies the ADB connection and retries the package query
    before concluding. It only returns ``False`` when the device is
    reachable, the package query succeeds AND the package is truly absent.
    If the query itself fails (e.g. Android is still booting and the
    ``package`` service is not up yet) or the connection cannot be
    established after the retries, it returns ``True`` so callers never
    abort an otherwise-healthy instance on a false negative; the subsequent
    launch phase will surface a real problem and retry/requeue as needed.

    Args:
        session (InstanceSession): Instance session.
        retries (int): Number of times to retry the check before giving up.

    Returns:
        bool: True if the game is installed (or could not be ruled out),
            False only when it is confirmed absent.
    """
    log_message(f"Checking if the game is installed on instance {session.index}...", level="info")
    for attempt in range(retries):
        if verify_adb_connected(session, max_attempts=2, wait=2):
            result = execute_adb_command(session, ["shell", "pm", "list", "packages", WHITEOUT_PACKAGE])
            if result and result.returncode == 0:
                installed = any(line.strip() == f"package:{WHITEOUT_PACKAGE}" for line in result.stdout.splitlines())
                if installed:
                    log_message(f"Whiteout Survival ({WHITEOUT_PACKAGE}) is installed on instance {session.index}.", level="success")
                    return True
                # The query succeeded and the package is absent: definitive.
                log_message(f"Whiteout Survival ({WHITEOUT_PACKAGE}) not installed on instance {session.index}.", level="info")
                return False
            # The package manager is not ready yet (e.g. Android is still
            # booting); wait before retrying (transient).
            log_message(f"Package query failed on instance {session.index}, retrying...", level="warning")
        # Device unreachable or query failed this attempt; wait before retrying.
        if attempt < retries - 1:
            time.sleep(3)
    # Never confirmed the device: assume installed to avoid a false abort.
    log_message(
        f"Could not verify whether Whiteout Survival is installed on instance {session.index} (ADB unreachable). Assuming installed to avoid a false 'not installed' abort.",
        level="warning",
    )
    return True


def take_screenshot(session):
    """Takes a screenshot from the emulator and saves it to a temporary file.

    Streams the PNG through a single ``exec-out screencap`` round trip
    instead of the historical screencap-to-file plus pull plus remote
    cleanup (three trips). Same contract: callers get a local path and
    must delete it with :func:`delete_temp_screenshot`.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        str or None: Path to the saved temporary screenshot, or None if failed.
    """
    runtime = session.runtime
    runtime.stop_signal.check()
    if not verify_adb_connected(session):
        log_message(f"No active ADB connection on instance {session.index}. Cannot take screenshot.", level="error")
        return None

    # Close the descriptor before writing the file. Keeping a
    # NamedTemporaryFile open while writing the same path can fail on
    # Windows because of the file sharing mode.
    descriptor, local_full_path = tempfile.mkstemp(suffix=".png", prefix="wosutil_")
    os.close(descriptor)
    screenshot_ready = False
    try:
        log_message(f"Taking screenshot on instance {session.index} via exec-out.", level="debug")
        serial = runtime.get_serial(session.index)
        result = session.backend.adb.run_bytes(serial, ["exec-out", "screencap", "-p"], timeout=10)
        if result is None or result.returncode != 0 or not result.stdout.startswith(_PNG_SIGNATURE):
            log_message(f"Failed to take screenshot from the emulator on instance {session.index}.", level="error")
            return None
        with open(local_full_path, "wb") as screenshot_file:
            screenshot_file.write(result.stdout)
        screenshot_ready = True
        log_message(f"Screenshot saved to temporary file on instance {session.index}: {local_full_path}", level="debug")
        return local_full_path
    finally:
        if not screenshot_ready:
            delete_temp_screenshot(local_full_path)


def delete_temp_screenshot(screenshot_path):
    """Delete a temporary screenshot file created by take_screenshot.

    Callers must remove the file after they are done with it; failures are
    ignored (the file is cleaned up by cleanup_stale_temp_screenshots later).

    Args:
        screenshot_path (str or None): Path to the temporary screenshot.
    """
    if not screenshot_path:
        return
    with contextlib.suppress(OSError):
        os.remove(screenshot_path)


def cleanup_stale_temp_screenshots(max_age_seconds=24 * 60 * 60):
    """Remove leftover ``wosutil_*.png`` screenshot files from the system temp folder.

    Screenshots are deleted right after use; this only catches files left
    behind by crashed sessions. Call it once at application startup.

    Args:
        max_age_seconds (int): Files older than this are removed.
    """
    try:
        temp_dir = tempfile.gettempdir()
        now = time.time()
        for name in os.listdir(temp_dir):
            if not name.startswith("wosutil_") or not name.endswith(".png"):
                continue
            path = os.path.join(temp_dir, name)
            try:
                if now - os.path.getmtime(path) > max_age_seconds:
                    os.remove(path)
            except OSError:
                continue
    except OSError:
        pass


def click_on_coordinates(x, y, session, delay=CLICK_DELAY, clicks=1):
    """Clicks on specific coordinates on the emulator screen.

    Args:
        x (int): X coordinate.
        y (int): Y coordinate.
        session (InstanceSession): Instance session.
        delay (float): Delay after each click in seconds.
        clicks (int): Number of times to click the same coordinates.
    """
    if clicks > 1:
        log_message(f"Clicking {clicks} times on coordinates on instance {session.index}: ({x}, {y})", level="info")
    else:
        log_message(f"Clicking on coordinates on instance {session.index}: ({x}, {y})", level="info")
    for _ in range(clicks):
        result = execute_adb_command(session, ["shell", "input", "tap", str(x), str(y)])
        _require_adb_success(result, f"tap ({x}, {y})")
        session.runtime.stop_signal.check()
        time.sleep(delay)
    return True


def click_on(coordinate_name, session, delay=CLICK_DELAY, clicks=1):
    """Clicks on a named coordinate from the COORDINATES dictionary.

    Args:
        coordinate_name (str): Name of the coordinate (e.g., "world", "alliance", "shop").
        session (InstanceSession): Instance session.
        delay (float): Delay after each click in seconds.
        clicks (int): Number of times to click the same coordinates.

    Returns:
        bool: True if click was successful, False if coordinate not found.
    """
    coordinates = get_coordinates(coordinate_name)
    if not coordinates:
        log_message(f"Could not click on '{coordinate_name}' on instance {session.index}: coordinate not found", level="error")
        return False
    x, y = coordinates
    click_on_coordinates(x, y, session, delay, clicks)
    return True


# Lateral pixels for the anti-fling wiggle at the end of a held scroll (see
# _scroll_with_hold): a short sideways nudge and back, perpendicular to the
# swipe direction, zeroes the release velocity like the classic mouse-drag
# wiggle before letting go.
SCROLL_WIGGLE_PX = 12


def _anti_fling_wiggle_points(start_x, start_y, end_x, end_y):
    """Return the sideways nudge-and-back points ending a held scroll.

    The wiggle runs perpendicular to the swipe direction so it never extends
    the scroll itself: sideways and back for a vertical swipe, up and back
    for a horizontal one. Coordinates are clamped at zero; overshooting the
    far screen edge by a few pixels is harmless (the system ignores it).

    Args:
        start_x (int): Starting X coordinate of the swipe.
        start_y (int): Starting Y coordinate of the swipe.
        end_x (int): Ending X coordinate of the swipe.
        end_y (int): Ending Y coordinate of the swipe.

    Returns:
        list: Two (x, y) points: nudged, then back at the end point.
    """
    horizontal = abs(end_x - start_x) >= abs(end_y - start_y)
    nudged = (end_x, max(0, end_y - SCROLL_WIGGLE_PX)) if horizontal else (max(0, end_x - SCROLL_WIGGLE_PX), end_y)
    return [nudged, (end_x, end_y)]


def _scroll_with_hold(start_x, start_y, end_x, end_y, duration_ms, hold_end_ms, session, steps=8):
    """Scrolls while keeping the finger pressed at the end point.

    ``adb input swipe`` always lifts the finger at the end, so the list keeps
    gliding (fling) after release. This helper sends a continuous gesture with
    ``input touchscreen motionevent`` (DOWN -> several MOVEs -> hold -> UP):
    the finger reaches the end, stays still for ``hold_end_ms`` and only then
    lifts, which makes the release velocity zero and stops the scroll exactly
    where expected. The explicit ``touchscreen`` source is required: with the
    bare ``input motionevent`` form Waydroid's Android rejects the command.
    Before the hold, the finger wiggles a few pixels sideways and back
    (perpendicular to the swipe): the direction reversal kills any residual
    fling momentum, mirroring the mouse-drag trick of wiggling before release.

    On Android versions without ``motionevent`` the command fails and a slow
    swipe followed by a press at the end point is used as a fallback.

    Args:
        start_x (int): Starting X coordinate.
        start_y (int): Starting Y coordinate.
        end_x (int): Ending X coordinate.
        end_y (int): Ending Y coordinate.
        duration_ms (int): Approximate duration of the scroll in milliseconds.
        hold_end_ms (int): Milliseconds the finger stays pressed at the end point.
        session (InstanceSession): Instance session.
        steps (int): Number of intermediate movement events.
    """
    down = ["shell", "input", "touchscreen", "motionevent", "DOWN", str(start_x), str(start_y)]
    result = execute_adb_command(session, down)
    if result is None or result.returncode != 0:
        log_message(f"input touchscreen motionevent not supported on instance {session.index}, falling back to swipe + press at the end point.", level="warning")
        fallback_swipe = execute_adb_command(
            session,
            ["shell", "input", "swipe", str(start_x), str(start_y), str(end_x), str(end_y), str(duration_ms + hold_end_ms)],
        )
        _require_adb_success(fallback_swipe, "fallback scroll swipe")
        fallback_hold = execute_adb_command(
            session,
            ["shell", "input", "swipe", str(end_x), str(end_y), str(end_x), str(end_y), str(hold_end_ms)],
        )
        _require_adb_success(fallback_hold, "fallback scroll hold")
        return True
    try:
        for i in range(1, steps + 1):
            mx = start_x + (end_x - start_x) * i // steps
            my = start_y + (end_y - start_y) * i // steps
            move = execute_adb_command(session, ["shell", "input", "touchscreen", "motionevent", "MOVE", str(mx), str(my)])
            _require_adb_success(move, f"scroll move {i}/{steps}")
            time.sleep(duration_ms / steps / 1000.0)
        for wx, wy in _anti_fling_wiggle_points(start_x, start_y, end_x, end_y):
            wiggle = execute_adb_command(session, ["shell", "input", "touchscreen", "motionevent", "MOVE", str(wx), str(wy)])
            _require_adb_success(wiggle, "scroll anti-fling wiggle")
        time.sleep(hold_end_ms / 1000.0)
        up = execute_adb_command(session, ["shell", "input", "touchscreen", "motionevent", "UP", str(end_x), str(end_y)])
        _require_adb_success(up, "scroll release")
    except Exception:
        # Best effort release when a move or the first release fails. Preserve
        # the original exception so the task cannot report a false success.
        with contextlib.suppress(Exception):
            execute_adb_command(session, ["shell", "input", "touchscreen", "motionevent", "UP", str(end_x), str(end_y)])
        raise


def scroll_screen(start_x, start_y, end_x, end_y, duration_ms, session, hold_end_ms=0, delay=0):
    """Performs a scroll gesture on the emulator screen.

    When ``hold_end_ms`` is greater than zero the finger is kept still at the
    end point before lifting, which stops the scrolling momentum instead of
    letting the list keep gliding after the finger is released.

    Args:
        start_x (int): Starting X coordinate.
        start_y (int): Starting Y coordinate.
        end_x (int): Ending X coordinate.
        end_y (int): Ending Y coordinate.
        duration_ms (int): Duration of the scroll in milliseconds.
        session (InstanceSession): Instance session.
        hold_end_ms (int): Extra milliseconds to hold the finger at the end point (0 to skip).
        delay (float): Delay after scrolling in seconds (0 to skip).
    """
    log_message(f"Performing scroll on instance {session.index} from ({start_x}, {start_y}) to ({end_x}, {end_y}) over {duration_ms}ms", level="info")
    if hold_end_ms > 0:
        _scroll_with_hold(start_x, start_y, end_x, end_y, duration_ms, hold_end_ms, session)
    else:
        result = execute_adb_command(session, ["shell", "input", "swipe", str(start_x), str(start_y), str(end_x), str(end_y), str(duration_ms)])
        _require_adb_success(result, "scroll swipe")
    if delay > 0:
        time.sleep(delay)
    return True


def long_press_on_coordinates(x, y, duration_ms, session):
    """Performs a long press on specific coordinates.

    Args:
        x (int): X coordinate.
        y (int): Y coordinate.
        duration_ms (int): Duration of the press in milliseconds.
        session (InstanceSession): Instance session.
    """
    log_message(f"Long pressing on coordinates on instance {session.index}: ({x}, {y}) for {duration_ms}ms", level="info")
    result = execute_adb_command(session, ["shell", "input", "swipe", str(x), str(y), str(x), str(y), str(duration_ms)])
    _require_adb_success(result, f"long press ({x}, {y})")


def press_android_back_button(session, delay=BACK_BUTTON_DELAY):
    """Presses the Android back button.

    Args:
        session (InstanceSession): Instance session.
        delay (float): Delay after pressing in seconds.
    """
    log_message(f"Pressing Android back button on instance {session.index}...", level="info")
    result = execute_adb_command(session, ["shell", "input", "keyevent", "4"])
    _require_adb_success(result, "Android back button")
    session.runtime.stop_signal.check()
    time.sleep(delay)


def force_stop_game(session):
    """Forces the game to stop.

    Args:
        session (InstanceSession): Instance session.
    """
    log_message(f"Forcing game '{WHITEOUT_PACKAGE}' to stop on instance {session.index}...", level="warning")
    result = execute_adb_command(session, ["shell", "am", "force-stop", WHITEOUT_PACKAGE])
    _require_adb_success(result, "force-stop game")
    return True


def launch_game_activity(session):
    """Launches the main activity of Whiteout Survival.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if successful, False otherwise.
    """
    log_message(f"Starting Whiteout Survival on instance {session.index}...", level="info")
    result = execute_adb_command(session, ["shell", "am", "start", "-n", f"{WHITEOUT_PACKAGE}/{WHITEOUT_ACTIVITY}"])
    if result and result.returncode == 0:
        return True
    log_message(f"Could not start the main activity '{WHITEOUT_ACTIVITY}' on instance {session.index}. Attempting to start with the general launcher...", level="warning")
    # Fall back to the general launcher when the main activity is unknown.
    result_alt = execute_adb_command(session, ["shell", "monkey", "-p", WHITEOUT_PACKAGE, "1"])
    return bool(result_alt and result_alt.returncode == 0)


def restart_adb_server(runtime):
    """Restarts the ADB server using the runtime's emulator binary.

    Serialized with a lock: several instances can call this at the same time
    (each one that fails to connect restarts the server) and overlapping
    ``kill-server``/``start-server`` calls corrupt the server state.

    Rate-limited: at most one restart per
    ``ADB_RESTART_MIN_INTERVAL_SECONDS`` is honored. Callers that arrive
    sooner get ``False`` and must only reconnect their own device instead of
    restarting the server shared by every instance.

    Returns:
        bool: True when the server was restarted, False when the call was
            skipped because the previous restart is still too recent or the
            restart itself failed.
    """
    with runtime.adb_restart_lock:
        now = time.time()
        if now - runtime.last_adb_restart_time < ADB_RESTART_MIN_INTERVAL_SECONDS:
            log_message("Skipping ADB server restart (previous restart is still too recent).", level="info")
            return False
        log_message("Restarting ADB server...", level="warning")
        try:
            restarted = runtime.backend.adb.restart_server()
            if restarted is False:
                log_message("ADB server restart failed.", level="error")
                return False
            log_message("ADB server restarted successfully.", level="success")
            runtime.last_adb_restart_time = now
            return True
        except Exception as e:
            log_message(f"Error restarting ADB server: {e}", level="error")
            return False


def check_emulator_health(session):
    """Checks if the emulator is healthy and responsive.

    Args:
        session (InstanceSession): Instance session.

    Returns:
        bool: True if emulator is healthy, False if hanging or unresponsive.
    """
    log_message(f"Checking health of emulator instance {session.index}...", level="info")

    # Try a simple ADB command with short timeout
    result = execute_adb_command(session, ["shell", "echo", "health_check"], timeout=5)

    if result and result.returncode == 0:
        log_message(f"Emulator instance {session.index} is healthy.", level="success")
        return True
    log_message(f"Emulator instance {session.index} appears to be hanging or unresponsive.", level="warning")
    return False


def force_restart_emulator(session, boot_timeout=60):
    """Forces a restart of the emulator instance when it's hanging.

    After restarting, waits for the instance to boot (Android takes longer
    than a few seconds to come up after a cold start) instead of declaring
    the restart failed immediately.

    Args:
        session (InstanceSession): Instance session.
        boot_timeout (int): Maximum seconds to wait for the instance to
            respond after restarting.

    Returns:
        bool: True if restart was successful, False otherwise.
    """
    runtime = session.runtime
    backend = session.backend
    log_message(f"Force restarting emulator instance {session.index} due to hanging...", level="warning")

    try:
        runtime.invalidate_adb_verification(runtime.get_serial(session.index))
        backend.stop_instance(session.index)
        runtime.stop_signal.check()
        time.sleep(3)  # Wait for emulator to close

        backend.start_instance(session.index)
        runtime.stop_signal.check()

        # Android needs time to boot after a cold start: poll the health
        # check for up to boot_timeout seconds before giving up. The ADB
        # connection is re-established on every probe because a freshly
        # started instance is not registered with the ADB server until the
        # guest's adbd comes up and the server has seen it.
        log_message(
            f"Waiting up to {boot_timeout} seconds for emulator instance {session.index} to boot after restart...",
            level="info",
        )
        serial = runtime.get_serial(session.index)
        deadline = time.time() + boot_timeout
        while time.time() < deadline:
            if runtime.stop_signal.wait(timeout=5):
                raise ToolStopped()
            _connect_adb_device(session, serial)
            if check_emulator_health(session):
                log_message(f"Emulator instance {session.index} restarted successfully.", level="success")
                return True

        log_message(f"Emulator instance {session.index} still unresponsive after restart.", level="error")
        return False
    except ToolStopped:
        raise
    except Exception as e:
        log_message(f"Error during force restart of emulator instance {session.index}: {e}", level="error")
        return False
