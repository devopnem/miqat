# Miqat

**Miqat** (Arabic: ميقات, "the appointed time") is a native, fully offline Islamic
prayer times and Adhan app for **Linux phones**. It is built with GTK 4 and
libadwaita, runs as a regular desktop app in Phosh, GNOME Mobile, Plasma Mobile or
any other mobile Linux session, and needs no network connection at all.

> Previously known as *Phosh Salat*. The project was renamed because the app is not
> tied to Phosh: any Linux phone with GTK 4 + libadwaita can run it.

## Features

- **Offline prayer time calculation** — USNO / Jean Meeus low-precision solar
  equations, two refinement passes, accurate to about a minute at normal latitudes.
- **Seven calculation methods** — Algeria (Ministry of Religious Affairs), Muslim
  World League, Egyptian, ISNA, Umm al-Qura, Karachi, Tehran.
- **Asr method** — Standard (Shafi'i / Maliki / Hanbali) or Hanafi.
- **High-latitude rules** — none, middle of the night, 1/7th of the night,
  angle-based.
- **Hijri date** — offline tabular calendar with a ±2 day adjustment for local
  moon sighting.
- **Live countdown** to the next prayer, with the upcoming row highlighted.
- **Day browsing** — step through previous/next days and jump back to today.
- **Per-prayer mute** — sunnah times such as sunrise start muted.
- **Adhan audio** — plays through `pw-play`, `paplay` or `mpv`, with a persistent
  "Stop Adhan" banner in the window and action button in the notification.
- **Suspend-safe alarms** — a one-shot `systemd --user` timer is written for the
  next prayer only; when it fires, the app plays the Adhan, sends a notification
  and immediately schedules the following prayer.
- **Battery aware** — the 1-second countdown tick stops when the window is hidden,
  and every widget is designed for a 360 px portrait phone screen.

## Requirements

| Component | Needed for |
| --- | --- |
| Python ≥ 3.9 | everything |
| PyGObject + GTK 4.0 | UI |
| libadwaita 1 | UI |
| `systemd --user` | automatic Adhan alarms |
| `notify-send` (libnotify) | desktop notifications |
| notification daemon with `--action` support | "Stop Adhan" button |
| PipeWire or PulseAudio + `pw-play`/`paplay`/`mpv` | Adhan playback |

The app and its CLI run without systemd, but automatic alarms are driven by
`systemd --user` timers, so on OpenRC-only systems (default postmarketOS/Alpine,
Sxmo) only the UI and manual CLI commands work.

## Platform support

| Platform | UI | Automatic alarms |
| --- | --- | --- |
| Phosh (Debian, Mobian, Arch, Fedora, postmarketOS systemd images, Nura) | ✅ | ✅ |
| GNOME / GNOME Mobile | ✅ | ✅ |
| Plasma Mobile (GTK app under Wayland/XWayland) | ✅ | ✅ with a systemd user session |
| Sway / Sxmo / other compositors on a systemd distro | ✅ | ✅ |
| postmarketOS / Alpine with OpenRC | ✅ | ❌ (no `systemctl`) |
| Ubuntu Touch (Lomiri) | untested | untested |

If you want to help close the OpenRC gap, a portable fallback scheduler is a
welcome contribution.

## Install

Install the runtime dependencies first:

```sh
# Debian / Ubuntu / Mobian
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libnotify-bin pipewire-bin

# Fedora
sudo dnf install python3-gobject gtk4 libadwaita libnotify pipewire-utils

# Arch Linux
sudo pacman -S python-gobject gtk4 libadwaita libnotify pipewire

# postmarketOS / Alpine
sudo apk add py3-gobject gtk4.0 libadwaita libnotify pipewire
```

Then install Miqat for the current user:

```sh
./install.sh
```

This copies the Python modules to `~/.local/share/miqat`, adds a launcher at
`~/.local/bin/miqat`, installs the desktop entry and icon, and schedules the next
prayer. No root access is required.

Launch **Miqat** from your app grid, or run `miqat`.

> Upgrading from Phosh Salat? `install.sh` detects the old install, removes its
> launcher, desktop entry, icon and timer, and keeps your settings — they are read
> from `~/.config/phosh-salat/config.json` and saved to the new location on the
> next change.

### Uninstall

```sh
./uninstall.sh          # keeps your settings
./uninstall.sh --purge  # also removes ~/.config/miqat
```

## Usage

```sh
miqat                    # open the GTK app
miqat --status           # print today's times, Hijri date and next alarm
miqat --schedule         # recalculate and arm the next prayer timer
miqat --trigger fajr     # fire an alarm now and schedule the next one
miqat --stop-adhan       # stop Adhan playback
```

Configuration lives in `~/.config/miqat/config.json`. Location, timezone,
calculation method, Asr method, high-latitude rule, Hijri adjustment, per-prayer
offsets, mute states and the Adhan file can all be changed from the in-app
settings dialog.

The generated units are `~/.config/systemd/user/miqat-next.{service,timer}`; the
timer fires once for the next enabled prayer only and is then replaced by the next
one.

## Project layout

```
src/prayer_math.py   Pure-Python prayer time + Hijri calendar engine (stdlib only)
src/scheduler.py     Config, systemd timer, notifications, Adhan audio, CLI
src/app.py           GTK 4 / libadwaita UI
data/                Desktop entry and scalable icon
tests/               Unit tests for the calculation engine
install.sh           Per-user installer
uninstall.sh         Per-user uninstaller
```

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The suite checks known reference timetables for Algiers, Sétif and Makkah across
several calculation methods, verifies chronological ordering for every method, the
Hanafi Asr offset, manual minute offsets, high-latitude recovery at the summer
solstice in Oslo, and Hijri conversion with ±2 day adjustment.

## Roadmap

- Portable scheduler fallback for OpenRC / non-systemd systems
- Arabic and French translations
- Qibla direction
- Flatpak packaging

## License

No license has been chosen yet. Until one is added, the source is
all-rights-reserved.
