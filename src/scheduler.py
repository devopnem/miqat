"""Suspend-safe systemd --user scheduler, notification sender, and audio controller.

Designed for mobile Linux (Phosh, GNOME Mobile, Plasma Mobile, …) where a
systemd --user session is available, e.g. Debian/Mobian, postmarketOS with
systemd, Arch, Fedora or Nura.
Zero external dependencies — uses only the Python standard library.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from prayer_math import (
    ASR_METHODS,
    HIGH_LAT_RULES,
    METHODS,
    PRAYER_LABELS,
    PRAYER_ORDER,
    calculate_prayer_times,
    gregorian_to_hijri,
    resolve_timezone,
)

CONFIG_DIR = Path.home() / ".config" / "miqat"
CONFIG_FILE = CONFIG_DIR / "config.json"
# Pre-rename location, read once so existing installs keep their settings.
LEGACY_CONFIG_FILE = Path.home() / ".config" / "phosh-salat" / "config.json"
PID_FILE = Path("/tmp/miqat-adhan.pid")

SYSTEMD_USER_DIR = Path.home() / ".config" / "systemd" / "user"
SERVICE_NAME = "miqat-next.service"
TIMER_NAME = "miqat-next.timer"
BIN_PATH = Path.home() / ".local" / "bin" / "miqat"


def default_config() -> Dict[str, Any]:
    """Return a clean default configuration dictionary."""
    return {
        "latitude": 36.1905,
        "longitude": 5.4137,
        "timezone": "auto",
        "method": "Algeria",
        "asr_method": "Standard",
        "high_lat_rule": "NightMiddle",
        "hijri_adjustment": 0,
        "offsets": {p: 0 for p in PRAYER_ORDER},
        "enabled_prayers": {
            "fajr": True,
            "sunrise": False,
            "dhuhr": True,
            "asr": True,
            "maghrib": True,
            "isha": True,
        },
        "notifications_enabled": True,
        "adhan_enabled": True,
        "adhan_audio_path": "",
    }


def load_config() -> Dict[str, Any]:
    """Load config from ~/.config/miqat/config.json, merging with defaults."""
    cfg = default_config()
    source = CONFIG_FILE
    if not source.is_file():
        if not LEGACY_CONFIG_FILE.is_file():
            return cfg
        source = LEGACY_CONFIG_FILE
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cfg

    if not isinstance(raw, dict):
        return cfg

    for key in (
        "latitude",
        "longitude",
        "timezone",
        "method",
        "asr_method",
        "high_lat_rule",
        "hijri_adjustment",
        "notifications_enabled",
        "adhan_enabled",
        "adhan_audio_path",
    ):
        if key in raw:
            cfg[key] = raw[key]

    if cfg["method"] not in METHODS:
        cfg["method"] = "Algeria"
    if cfg["asr_method"] not in ASR_METHODS:
        cfg["asr_method"] = "Standard"
    if cfg["high_lat_rule"] not in HIGH_LAT_RULES:
        cfg["high_lat_rule"] = "NightMiddle"
    cfg["hijri_adjustment"] = max(-2, min(2, int(cfg.get("hijri_adjustment", 0))))

    if isinstance(raw.get("offsets"), dict):
        for p in PRAYER_ORDER:
            if p in raw["offsets"]:
                try:
                    cfg["offsets"][p] = int(raw["offsets"][p])
                except (TypeError, ValueError):
                    pass

    if isinstance(raw.get("enabled_prayers"), dict):
        for p in PRAYER_ORDER:
            if p in raw["enabled_prayers"]:
                cfg["enabled_prayers"][p] = bool(raw["enabled_prayers"][p])

    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    """Atomically write configuration to ~/.config/miqat/config.json."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = CONFIG_FILE.with_suffix(".json.tmp")
    tmp_file.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_file, CONFIG_FILE)


def get_prayer_times_for_date(cfg: Dict[str, Any], target_date: date) -> Dict[str, datetime]:
    """Calculate prayer times for `target_date` using the provided config."""
    return calculate_prayer_times(
        target_date=target_date,
        latitude=float(cfg["latitude"]),
        longitude=float(cfg["longitude"]),
        timezone_name=str(cfg.get("timezone", "auto")),
        method=str(cfg.get("method", "Algeria")),
        asr_method=str(cfg.get("asr_method", "Standard")),
        high_lat_rule=str(cfg.get("high_lat_rule", "NightMiddle")),
        offsets=cfg.get("offsets", {}),
    )


def find_next_prayer(
    cfg: Dict[str, Any],
    now: Optional[datetime] = None,
    only_enabled: bool = False,
    min_lead_seconds: int = 0,
) -> Optional[Tuple[str, datetime]]:
    """Find the next upcoming prayer after `now + min_lead_seconds`.

    Checks today and tomorrow so wrap-around after Isha is seamless.
    """
    tzinfo, _ = resolve_timezone(str(cfg.get("timezone", "auto")), date.today())
    if now is None:
        now = datetime.now(tz=tzinfo)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=tzinfo)
    else:
        now = now.astimezone(tzinfo)

    threshold = now + timedelta(seconds=min_lead_seconds)
    enabled_map = cfg.get("enabled_prayers", {})

    for day_offset in (0, 1):
        target_day = now.date() + timedelta(days=day_offset)
        times = get_prayer_times_for_date(cfg, target_day)
        for prayer in PRAYER_ORDER:
            if only_enabled and not enabled_map.get(prayer, False):
                continue
            dt = times[prayer]
            if dt > threshold:
                return prayer, dt
    return None


# ---------------------------------------------------------------------------
# Audio Playback Controller (pw-play -> paplay -> mpv --no-video)
# ---------------------------------------------------------------------------

def detect_audio_player() -> Optional[List[str]]:
    """Return the preferred command prefix for offline audio playback."""
    if shutil.which("pw-play"):
        return ["pw-play"]
    if shutil.which("paplay"):
        return ["paplay"]
    if shutil.which("mpv"):
        return ["mpv", "--no-video", "--really-quiet"]
    return None


def _read_pid() -> Optional[int]:
    if not PID_FILE.is_file():
        return None
    try:
        return int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    # Check Linux /proc to avoid treating a zombie process as still playing.
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.is_file():
        try:
            content = stat_path.read_text(encoding="utf-8")
            rparen = content.rfind(")")
            if rparen != -1:
                state = content[rparen + 2 : rparen + 3]
                if state == "Z":
                    return False
        except OSError:
            pass
    return True


def is_adhan_playing() -> bool:
    """Return True if an Adhan audio process recorded in /tmp/miqat-adhan.pid is active."""
    pid = _read_pid()
    if pid is None:
        return False
    if _pid_is_alive(pid):
        return True
    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def stop_adhan() -> bool:
    """Stop currently playing Adhan audio and remove /tmp/miqat-adhan.pid."""
    pid = _read_pid()
    if pid is None:
        return False

    stopped = False
    if _pid_is_alive(pid):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            # Wait briefly for clean exit after SIGTERM.
            deadline = time.monotonic() + (0.4 if sig == signal.SIGTERM else 0.1)
            while time.monotonic() < deadline:
                if not _pid_is_alive(pid):
                    stopped = True
                    break
                time.sleep(0.05)
            if stopped:
                break
        stopped = stopped or not _pid_is_alive(pid)

    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    return stopped


def play_adhan(audio_path: str) -> Tuple[bool, str]:
    """Start playing Adhan audio asynchronously and store PID in /tmp/miqat-adhan.pid."""
    if not audio_path:
        return False, "No Adhan audio file configured."

    resolved = Path(audio_path).expanduser()
    if not resolved.is_file():
        return False, f"Audio file not found: {resolved}"

    player_cmd = detect_audio_player()
    if not player_cmd:
        return False, "No supported audio player found (pw-play, paplay, or mpv)."

    stop_adhan()

    try:
        proc = subprocess.Popen(
            [*player_cmd, str(resolved)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        PID_FILE.write_text(f"{proc.pid}\n", encoding="utf-8")
        return True, f"Playing via {player_cmd[0]} (PID {proc.pid})."
    except OSError as exc:
        return False, f"Failed to start audio player: {exc}"


# ---------------------------------------------------------------------------
# Desktop Notifications (notify-send with optional "Stop Adhan" action)
# ---------------------------------------------------------------------------

def _notify_send_supports_actions() -> bool:
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False
    try:
        res = subprocess.run(
            [notify_bin, "--help"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return "--action" in (res.stdout + res.stderr)
    except (OSError, subprocess.SubprocessError):
        return False


def send_notification(
    prayer_key: str,
    prayer_time_str: str,
    with_stop_action: bool = False,
) -> bool:
    """Send a persistent desktop notification for a prayer time."""
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False

    label = PRAYER_LABELS.get(prayer_key, prayer_key.capitalize())
    title = f"Time for {label}"
    body = f"{label} prayer time is now ({prayer_time_str})."

    base_cmd = [
        notify_bin,
        "--app-name=Miqat",
        "--icon=miqat",
        "--urgency=critical",
    ]

    if with_stop_action and _notify_send_supports_actions():
        # Block until user taps "Stop Adhan" or dismisses, or timeout after 6 min.
        cmd = [*base_cmd, "--action=stop=Stop Adhan", "--wait", title, body]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            deadline = time.monotonic() + 360.0
            while time.monotonic() < deadline:
                ret = proc.poll()
                if ret is not None:
                    out = (proc.stdout.read() if proc.stdout else "").strip()
                    if out == "stop":
                        stop_adhan()
                    return True
                # If audio finished on its own, no need to keep waiting forever.
                if not is_adhan_playing():
                    proc.terminate()
                    return True
                time.sleep(0.5)
            proc.terminate()
            return True
        except OSError:
            return False

    try:
        subprocess.run(
            [*base_cmd, title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------------------
# Suspend-Safe systemd --user Timer Management
# ---------------------------------------------------------------------------

def _run_systemctl(*args: str) -> Tuple[bool, str]:
    systemctl_bin = shutil.which("systemctl")
    if not systemctl_bin:
        return False, "systemctl not found in PATH."
    try:
        res = subprocess.run(
            [systemctl_bin, "--user", *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            return True, (res.stdout or "").strip()
        return False, (res.stderr or res.stdout or f"exit {res.returncode}").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def _exec_command_for_trigger(prayer_key: str) -> str:
    if BIN_PATH.is_file():
        return f"{BIN_PATH} --trigger {prayer_key}"
    script_path = Path(__file__).resolve()
    return f"{sys.executable} {script_path} --trigger {prayer_key}"


def disable_timer() -> Tuple[bool, str]:
    """Disable and stop the systemd --user timer."""
    ok, msg = _run_systemctl("disable", "--now", TIMER_NAME)
    return ok, msg


def schedule_next_prayer(
    cfg: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Tuple[bool, str]:
    """Write and enable a single one-shot systemd --user timer for the next prayer."""
    if cfg is None:
        cfg = load_config()

    nxt = find_next_prayer(cfg, now=now, only_enabled=True, min_lead_seconds=10)
    if nxt is None:
        disable_timer()
        return True, "All prayers are muted; timer disabled."

    prayer_key, prayer_dt = nxt
    prayer_label = PRAYER_LABELS.get(prayer_key, prayer_key.capitalize())

    # Convert to local system clock for systemd OnCalendar accuracy.
    local_dt = prayer_dt.astimezone()
    on_calendar = local_dt.strftime("%Y-%m-%d %H:%M:%S")
    display_time = local_dt.strftime("%H:%M")

    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    service_path = SYSTEMD_USER_DIR / SERVICE_NAME
    timer_path = SYSTEMD_USER_DIR / TIMER_NAME

    service_unit = (
        "[Unit]\n"
        f"Description=Miqat Alarm ({prayer_label})\n"
        "After=pipewire.service pipewire-pulse.service\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={_exec_command_for_trigger(prayer_key)}\n"
    )

    timer_unit = (
        "[Unit]\n"
        f"Description=Next Islamic Prayer Timer ({prayer_label} at {display_time})\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar={on_calendar}\n"
        "AccuracySec=15s\n"
        "WakeSystem=true\n"
        "Persistent=false\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )

    service_path.write_text(service_unit, encoding="utf-8")
    timer_path.write_text(timer_unit, encoding="utf-8")

    ok_reload, msg_reload = _run_systemctl("daemon-reload")
    if not ok_reload:
        return False, f"Units written, but daemon-reload failed: {msg_reload}"

    ok_enable, msg_enable = _run_systemctl("enable", "--now", TIMER_NAME)
    if not ok_enable:
        return False, f"Units written, but enable failed: {msg_enable}"

    # Restart timer so systemd immediately refreshes the new OnCalendar target.
    _run_systemctl("restart", TIMER_NAME)
    return True, f"Scheduled {prayer_label} for {on_calendar}."


def trigger_prayer(prayer_key: str) -> int:
    """Handle a fired prayer alarm: reschedule next, play Adhan, and notify."""
    cfg = load_config()
    now = datetime.now().astimezone()

    # 1. Immediately schedule the *next* prayer before blocking on notification.
    schedule_next_prayer(cfg, now=now)

    enabled_map = cfg.get("enabled_prayers", {})
    if not enabled_map.get(prayer_key, False):
        return 0

    times = get_prayer_times_for_date(cfg, now.date())
    prayer_dt = times.get(prayer_key, now)
    time_str = prayer_dt.strftime("%H:%M")

    # 2. Play Adhan audio if enabled and configured.
    adhan_started = False
    if cfg.get("adhan_enabled", True) and cfg.get("adhan_audio_path"):
        adhan_started, _ = play_adhan(str(cfg["adhan_audio_path"]))

    # 3. Send persistent desktop notification (with Stop Adhan action if playing).
    if cfg.get("notifications_enabled", True):
        send_notification(prayer_key, time_str, with_stop_action=adhan_started)

    return 0


def print_status() -> int:
    """Print today's prayer times, Hijri date, and next scheduled prayer."""
    cfg = load_config()
    tzinfo, _ = resolve_timezone(str(cfg.get("timezone", "auto")), date.today())
    now = datetime.now(tz=tzinfo)
    today = now.date()
    times = get_prayer_times_for_date(cfg, today)
    hijri = gregorian_to_hijri(today, int(cfg.get("hijri_adjustment", 0)))

    print(f"Date:   {today.strftime('%a, %d %b %Y')} | {hijri.format_en()}")
    print(
        f"Loc:    {cfg['latitude']:.4f}, {cfg['longitude']:.4f} "
        f"({cfg['method']} / {cfg['asr_method']})"
    )
    print("-" * 40)
    enabled = cfg.get("enabled_prayers", {})
    for p in PRAYER_ORDER:
        mark = "ON " if enabled.get(p, False) else "OFF"
        print(f"  {PRAYER_LABELS[p]:<8} {times[p].strftime('%H:%M')}  [{mark}]")

    nxt = find_next_prayer(cfg, now=now, only_enabled=True)
    if nxt:
        p_key, p_dt = nxt
        print("-" * 40)
        print(f"Next alarm: {PRAYER_LABELS[p_key]} at {p_dt.strftime('%Y-%m-%d %H:%M')}")
    else:
        print("-" * 40)
        print("Next alarm: None (all prayers muted)")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="miqat",
        description="Offline Islamic Prayer Times scheduler for Linux phones",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--schedule",
        action="store_true",
        help="Calculate next prayer and update the systemd --user timer",
    )
    group.add_argument(
        "--trigger",
        metavar="PRAYER",
        choices=list(PRAYER_ORDER),
        help="Trigger notification/Adhan for a prayer and schedule the next one",
    )
    group.add_argument(
        "--stop-adhan",
        action="store_true",
        help="Stop currently playing Adhan audio",
    )
    group.add_argument(
        "--status",
        action="store_true",
        help="Print today's prayer schedule and next alarm",
    )
    args = parser.parse_args(argv)

    if args.schedule:
        ok, msg = schedule_next_prayer()
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.trigger:
        return trigger_prayer(args.trigger)

    if args.stop_adhan:
        stopped = stop_adhan()
        print("Adhan stopped." if stopped else "No Adhan currently playing.")
        return 0

    if args.status:
        return print_status()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
