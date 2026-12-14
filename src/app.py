"""Native GTK4 / libadwaita Islamic Prayer Times (Salat) GUI for Linux phones.

Runs on any mobile Linux desktop that provides GTK 4 and libadwaita
(Phosh, GNOME Mobile, Plasma Mobile, wlroots compositors, …).
Portrait-first, 360px-safe, battery-aware, 100% offline.
Zero external Python dependencies beyond PyGObject (gi: Gtk 4.0, Adw 1).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sys
import threading
from typing import Any, Dict, List, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from prayer_math import (  # noqa: E402
    ASR_METHODS,
    HIGH_LAT_RULES,
    METHODS,
    PRAYER_LABELS,
    PRAYER_ORDER,
    gregorian_to_hijri,
    resolve_timezone,
)
from scheduler import (  # noqa: E402
    find_next_prayer,
    get_prayer_times_for_date,
    is_adhan_playing,
    load_config,
    play_adhan,
    save_config,
    schedule_next_prayer,
    stop_adhan,
)

APP_ID = "io.github.devopnem.Miqat"

METHOD_KEYS: List[str] = list(METHODS.keys())
ASR_KEYS: List[str] = list(ASR_METHODS.keys())
ASR_LABELS: List[str] = [
    "Standard (Shafi'i / Maliki / Hanbali)",
    "Hanafi",
]
HIGH_LAT_KEYS: List[str] = list(HIGH_LAT_RULES)
HIGH_LAT_LABELS: List[str] = [
    "None",
    "Middle of the Night",
    "1/7th of the Night",
    "Angle-Based",
]

APP_CSS = """
.miqat-hero-card {
    padding: 16px 18px;
    border-radius: 14px;
    background-color: alpha(@accent_bg_color, 0.14);
    border: 1px solid alpha(@accent_bg_color, 0.30);
}
.miqat-countdown {
    font-size: 28px;
    font-weight: 800;
    font-variant-numeric: tabular-nums;
}
.miqat-prayer-time {
    font-size: 16px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
}
.next-prayer-row {
    background-color: alpha(@accent_bg_color, 0.14);
}
.next-prayer-time {
    color: @accent_color;
    font-weight: 700;
}
.miqat-date-btn {
    padding: 4px 8px;
}
"""


class MiqatPreferencesDialog(Adw.PreferencesDialog):
    """Settings dialog using libadwaita Adw.PreferencesDialog (360px mobile-safe)."""

    def __init__(self, parent_win: "MiqatWindow") -> None:
        super().__init__()
        self.parent_win = parent_win
        self.cfg: Dict[str, Any] = load_config()
        self.set_title("Settings")

        self._build_location_method_page()
        self._build_offsets_audio_page()

        self.connect("closed", self._on_closed)

    def _build_location_method_page(self) -> None:
        page = Adw.PreferencesPage(
            title="Location",
            icon_name="mark-location-symbolic",
        )
        self.add(page)

        # --- Location Group ---
        loc_group = Adw.PreferencesGroup(title="Location & Timezone")
        page.add(loc_group)

        self.lat_row = Adw.SpinRow.new_with_range(-90.0, 90.0, 0.01)
        self.lat_row.set_title("Latitude")
        self.lat_row.set_digits(4)
        self.lat_row.set_value(float(self.cfg["latitude"]))
        loc_group.add(self.lat_row)

        self.lon_row = Adw.SpinRow.new_with_range(-180.0, 180.0, 0.01)
        self.lon_row.set_title("Longitude")
        self.lon_row.set_digits(4)
        self.lon_row.set_value(float(self.cfg["longitude"]))
        loc_group.add(self.lon_row)

        tz_val = str(self.cfg.get("timezone", "auto"))
        is_auto = tz_val.lower() == "auto"

        self.auto_tz_row = Adw.SwitchRow(
            title="Auto-detect Timezone",
            subtitle="Use system timezone",
            active=is_auto,
        )
        self.auto_tz_row.connect("notify::active", self._on_auto_tz_toggled)
        loc_group.add(self.auto_tz_row)

        self.tz_entry_row = Adw.EntryRow(title="Manual Timezone (e.g. Africa/Algiers)")
        self.tz_entry_row.set_text("" if is_auto else tz_val)
        self.tz_entry_row.set_sensitive(not is_auto)
        loc_group.add(self.tz_entry_row)

        # --- Calculation Group ---
        calc_group = Adw.PreferencesGroup(title="Calculation")
        page.add(calc_group)

        method_model = Gtk.StringList.new([METHODS[k].name for k in METHOD_KEYS])
        self.method_row = Adw.ComboRow(title="Calculation Method", model=method_model)
        cur_method = str(self.cfg.get("method", "Algeria"))
        if cur_method in METHOD_KEYS:
            self.method_row.set_selected(METHOD_KEYS.index(cur_method))
        calc_group.add(self.method_row)

        asr_model = Gtk.StringList.new(ASR_LABELS)
        self.asr_row = Adw.ComboRow(title="Asr Method", model=asr_model)
        cur_asr = str(self.cfg.get("asr_method", "Standard"))
        if cur_asr in ASR_KEYS:
            self.asr_row.set_selected(ASR_KEYS.index(cur_asr))
        calc_group.add(self.asr_row)

        hl_model = Gtk.StringList.new(HIGH_LAT_LABELS)
        self.hl_row = Adw.ComboRow(title="High-Latitude Rule", model=hl_model)
        cur_hl = str(self.cfg.get("high_lat_rule", "NightMiddle"))
        if cur_hl in HIGH_LAT_KEYS:
            self.hl_row.set_selected(HIGH_LAT_KEYS.index(cur_hl))
        calc_group.add(self.hl_row)

        self.hijri_adj_row = Adw.SpinRow.new_with_range(-2, 2, 1)
        self.hijri_adj_row.set_title("Hijri Date Adjustment")
        self.hijri_adj_row.set_subtitle("Shift Hijri calendar by -2 to +2 days")
        self.hijri_adj_row.set_value(int(self.cfg.get("hijri_adjustment", 0)))
        calc_group.add(self.hijri_adj_row)

    def _build_offsets_audio_page(self) -> None:
        page = Adw.PreferencesPage(
            title="Audio & Offsets",
            icon_name="audio-volume-high-symbolic",
        )
        self.add(page)

        # --- Notifications & Adhan Audio Group ---
        audio_group = Adw.PreferencesGroup(title="Notifications & Adhan")
        page.add(audio_group)

        self.notif_row = Adw.SwitchRow(
            title="Desktop Notifications",
            subtitle="Alert on lockscreen & notification shade",
            active=bool(self.cfg.get("notifications_enabled", True)),
        )
        audio_group.add(self.notif_row)

        self.adhan_enable_row = Adw.SwitchRow(
            title="Play Adhan Audio",
            subtitle="Uses PipeWire (pw-play), PulseAudio, or mpv",
            active=bool(self.cfg.get("adhan_enabled", True)),
        )
        audio_group.add(self.adhan_enable_row)

        self.audio_path: str = str(self.cfg.get("adhan_audio_path", ""))
        self.audio_file_row = Adw.ActionRow(title="Adhan Audio File")
        self._update_audio_file_subtitle()

        file_btn_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        choose_btn = Gtk.Button(label="Choose…")
        choose_btn.connect("clicked", self._on_choose_audio)
        file_btn_box.append(choose_btn)

        self.clear_audio_btn = Gtk.Button(
            icon_name="edit-clear-symbolic",
            tooltip_text="Clear audio file",
        )
        self.clear_audio_btn.add_css_class("flat")
        self.clear_audio_btn.set_visible(bool(self.audio_path))
        self.clear_audio_btn.connect("clicked", self._on_clear_audio)
        file_btn_box.append(self.clear_audio_btn)

        self.audio_file_row.add_suffix(file_btn_box)
        audio_group.add(self.audio_file_row)

        self.test_row = Adw.ActionRow(
            title="Test Adhan Playback",
            subtitle="Verify audio output & Stop banner",
        )
        self.test_btn = Gtk.Button(
            label="Stop" if is_adhan_playing() else "Test Adhan",
            valign=Gtk.Align.CENTER,
        )
        self.test_btn.connect("clicked", self._on_test_adhan)
        self.test_row.add_suffix(self.test_btn)
        audio_group.add(self.test_row)

        # --- Per-Prayer Minute Offsets ---
        offset_group = Adw.PreferencesGroup(
            title="Manual Offsets (Minutes)",
            description="Fine-tune calculated times (-30 to +30 min)",
        )
        page.add(offset_group)

        self.offset_rows: Dict[str, Adw.SpinRow] = {}
        offsets = self.cfg.get("offsets", {})
        for prayer in PRAYER_ORDER:
            row = Adw.SpinRow.new_with_range(-30, 30, 1)
            row.set_title(PRAYER_LABELS[prayer])
            row.set_value(int(offsets.get(prayer, 0)))
            offset_group.add(row)
            self.offset_rows[prayer] = row

    def _on_auto_tz_toggled(self, switch_row: Adw.SwitchRow, _pspec: Any) -> None:
        self.tz_entry_row.set_sensitive(not switch_row.get_active())

    def _update_audio_file_subtitle(self) -> None:
        if self.audio_path:
            self.audio_file_row.set_subtitle(Path(self.audio_path).name)
        else:
            self.audio_file_row.set_subtitle("None selected (.ogg, .mp3, .wav)")

    def _on_clear_audio(self, _btn: Gtk.Button) -> None:
        self.audio_path = ""
        self._update_audio_file_subtitle()
        self.clear_audio_btn.set_visible(False)

    def _on_choose_audio(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Select Adhan Audio")
        audio_filter = Gtk.FileFilter()
        audio_filter.set_name("Audio files (OGG, MP3, WAV)")
        for pattern in ("*.ogg", "*.oga", "*.mp3", "*.wav", "*.OGG", "*.MP3", "*.WAV"):
            audio_filter.add_pattern(pattern)

        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(audio_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(audio_filter)
        dialog.open(self.parent_win, None, self._on_audio_file_chosen)

    def _on_audio_file_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is not None:
            path = gfile.get_path()
            if path:
                self.audio_path = path
                self._update_audio_file_subtitle()
                self.clear_audio_btn.set_visible(True)

    def _on_test_adhan(self, _btn: Gtk.Button) -> None:
        if is_adhan_playing():
            stop_adhan()
            self.test_btn.set_label("Test Adhan")
            self.parent_win.update_adhan_banner()
            return

        if not self.audio_path:
            self.add_toast(Adw.Toast.new("Select an Adhan audio file first."))
            return

        ok, msg = play_adhan(self.audio_path)
        if ok:
            self.test_btn.set_label("Stop")
            self.parent_win.update_adhan_banner()
        else:
            self.add_toast(Adw.Toast.new(msg))

    def _on_closed(self, _dialog: Adw.PreferencesDialog) -> None:
        new_cfg = load_config()
        new_cfg["latitude"] = round(self.lat_row.get_value(), 4)
        new_cfg["longitude"] = round(self.lon_row.get_value(), 4)

        if self.auto_tz_row.get_active():
            new_cfg["timezone"] = "auto"
        else:
            entered_tz = self.tz_entry_row.get_text().strip()
            if not entered_tz:
                new_cfg["timezone"] = "auto"
            else:
                try:
                    resolve_timezone(entered_tz, date.today())
                    new_cfg["timezone"] = entered_tz
                except Exception:
                    self.parent_win.show_toast(
                        f"Invalid timezone '{entered_tz}'; using system timezone."
                    )
                    new_cfg["timezone"] = "auto"

        new_cfg["method"] = METHOD_KEYS[self.method_row.get_selected()]
        new_cfg["asr_method"] = ASR_KEYS[self.asr_row.get_selected()]
        new_cfg["high_lat_rule"] = HIGH_LAT_KEYS[self.hl_row.get_selected()]
        new_cfg["hijri_adjustment"] = int(round(self.hijri_adj_row.get_value()))
        new_cfg["notifications_enabled"] = self.notif_row.get_active()
        new_cfg["adhan_enabled"] = self.adhan_enable_row.get_active()
        new_cfg["adhan_audio_path"] = self.audio_path
        new_cfg["offsets"] = {
            p: int(round(self.offset_rows[p].get_value())) for p in PRAYER_ORDER
        }

        save_config(new_cfg)
        self.parent_win.reload_and_reschedule()


class MiqatWindow(Adw.ApplicationWindow):
    """Main 360px portrait-first mobile window."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Miqat")
        self.set_default_size(360, 680)
        self.set_size_request(320, 480)

        self.cfg: Dict[str, Any] = load_config()
        self.selected_date: date = self._current_local_now().date()
        self._tick_source_id: Optional[int] = None
        self._updating_toggles: bool = False

        self.prayer_rows: Dict[str, Adw.ActionRow] = {}
        self.prayer_time_labels: Dict[str, Gtk.Label] = {}
        self.prayer_mute_btns: Dict[str, Gtk.ToggleButton] = {}

        self._build_ui()

        # Pause 1-second countdown timer whenever unfocused/minimized to save battery.
        self.connect("notify::is-active", self._on_active_changed)
        self.connect("map", lambda *_: self._start_countdown_timer())
        self.connect("unmap", lambda *_: self._stop_countdown_timer())

        self.refresh_view()
        self._reschedule_async()

    def _current_local_now(self) -> datetime:
        tzinfo, _ = resolve_timezone(str(self.cfg.get("timezone", "auto")), date.today())
        return datetime.now(tz=tzinfo)

    def _build_ui(self) -> None:
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self.toast_overlay.set_child(toolbar_view)

        # --- Header Bar ---
        header = Adw.HeaderBar()
        title_widget = Adw.WindowTitle(title="Miqat", subtitle="")
        self.window_title = title_widget
        header.set_title_widget(title_widget)

        self.today_btn = Gtk.Button(label="Today")
        self.today_btn.set_visible(False)
        self.today_btn.connect("clicked", self._on_jump_today)
        header.pack_start(self.today_btn)

        settings_btn = Gtk.Button(
            icon_name="emblem-system-symbolic",
            tooltip_text="Settings",
        )
        settings_btn.connect("clicked", self._on_open_settings)
        header.pack_end(settings_btn)

        toolbar_view.add_top_bar(header)

        # --- Stop Adhan Banner (only visible when Adhan is playing) ---
        self.adhan_banner = Adw.Banner(
            title="Adhan is playing",
            button_label="Stop Adhan",
            revealed=False,
        )
        self.adhan_banner.connect("button-clicked", self._on_stop_adhan_clicked)
        toolbar_view.add_top_bar(self.adhan_banner)

        # --- Scrollable Portrait Content ---
        scrolled = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vexpand=True,
        )
        toolbar_view.set_content(scrolled)

        clamp = Adw.Clamp(
            maximum_size=480,
            tightening_threshold=340,
            margin_top=12,
            margin_bottom=18,
            margin_start=12,
            margin_end=12,
        )
        scrolled.set_child(clamp)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        clamp.set_child(main_box)

        # --- Top Hero Card (Next Prayer + Live Countdown) ---
        hero_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        hero_box.add_css_class("miqat-hero-card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.next_caption_label = Gtk.Label(
            label="NEXT PRAYER",
            xalign=0.0,
            hexpand=True,
        )
        self.next_caption_label.add_css_class("caption-heading")
        self.next_caption_label.add_css_class("dim-label")
        top_row.append(self.next_caption_label)

        self.next_time_label = Gtk.Label(label="--:--", xalign=1.0)
        self.next_time_label.add_css_class("title-3")
        self.next_time_label.add_css_class("numeric")
        top_row.append(self.next_time_label)
        hero_box.append(top_row)

        mid_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.next_name_label = Gtk.Label(label="—", xalign=0.0, hexpand=True)
        self.next_name_label.add_css_class("title-1")
        mid_row.append(self.next_name_label)

        self.countdown_label = Gtk.Label(label="--:--:--", xalign=1.0)
        self.countdown_label.add_css_class("miqat-countdown")
        mid_row.append(self.countdown_label)
        hero_box.append(mid_row)

        main_box.append(hero_box)

        # --- Date Bar (< Gregorian + Hijri >) ---
        date_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=4,
            halign=Gtk.Align.FILL,
        )

        prev_btn = Gtk.Button(
            icon_name="go-previous-symbolic",
            tooltip_text="Previous day",
            valign=Gtk.Align.CENTER,
        )
        prev_btn.add_css_class("flat")
        prev_btn.connect("clicked", lambda *_: self._shift_day(-1))
        date_bar.append(prev_btn)

        date_center_btn = Gtk.Button(hexpand=True)
        date_center_btn.add_css_class("flat")
        date_center_btn.add_css_class("miqat-date-btn")
        date_center_btn.set_tooltip_text("Tap to return to today")
        date_center_btn.connect("clicked", self._on_jump_today)

        date_text_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            halign=Gtk.Align.CENTER,
        )
        self.gregorian_label = Gtk.Label(label="", ellipsize=3)
        self.gregorian_label.add_css_class("heading")
        date_text_box.append(self.gregorian_label)

        self.hijri_label = Gtk.Label(label="", ellipsize=3)
        self.hijri_label.add_css_class("caption")
        self.hijri_label.add_css_class("dim-label")
        date_text_box.append(self.hijri_label)

        date_center_btn.set_child(date_text_box)
        date_bar.append(date_center_btn)

        next_btn = Gtk.Button(
            icon_name="go-next-symbolic",
            tooltip_text="Next day",
            valign=Gtk.Align.CENTER,
        )
        next_btn.add_css_class("flat")
        next_btn.connect("clicked", lambda *_: self._shift_day(1))
        date_bar.append(next_btn)

        main_box.append(date_bar)

        # --- Prayer Times List (Adw.PreferencesGroup) ---
        self.prayer_group = Adw.PreferencesGroup()
        for prayer in PRAYER_ORDER:
            row = Adw.ActionRow(title=PRAYER_LABELS[prayer])

            time_lbl = Gtk.Label(label="--:--", valign=Gtk.Align.CENTER)
            time_lbl.add_css_class("miqat-prayer-time")
            row.add_suffix(time_lbl)

            mute_btn = Gtk.ToggleButton(valign=Gtk.Align.CENTER)
            mute_btn.add_css_class("flat")
            mute_btn.add_css_class("circular")
            mute_btn.connect("toggled", self._on_prayer_toggle, prayer)
            row.add_suffix(mute_btn)

            self.prayer_group.add(row)
            self.prayer_rows[prayer] = row
            self.prayer_time_labels[prayer] = time_lbl
            self.prayer_mute_btns[prayer] = mute_btn

        main_box.append(self.prayer_group)

    # ------------------------------------------------------------------
    # Timer & Battery Management
    # ------------------------------------------------------------------

    def _on_active_changed(self, _win: Any, _pspec: Any) -> None:
        if self.is_active():
            self.refresh_view()
            self._start_countdown_timer()
        else:
            self._stop_countdown_timer()

    def _start_countdown_timer(self) -> None:
        if self._tick_source_id is None:
            self._tick_source_id = GLib.timeout_add_seconds(1, self._on_tick)

    def _stop_countdown_timer(self) -> None:
        if self._tick_source_id is not None:
            GLib.source_remove(self._tick_source_id)
            self._tick_source_id = None

    def _on_tick(self) -> bool:
        self.update_countdown_and_banner()
        return True

    # ------------------------------------------------------------------
    # Data & UI Refresh
    # ------------------------------------------------------------------

    def show_toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def update_adhan_banner(self) -> None:
        self.adhan_banner.set_revealed(is_adhan_playing())

    def update_countdown_and_banner(self) -> None:
        self.update_adhan_banner()
        now = self._current_local_now()
        nxt = find_next_prayer(self.cfg, now=now, only_enabled=False)
        if nxt is None:
            self.next_name_label.set_label("—")
            self.next_time_label.set_label("--:--")
            self.countdown_label.set_label("--:--:--")
            return

        prayer_key, prayer_dt = nxt
        remaining = max(0, int((prayer_dt - now).total_seconds()))
        hours, rem = divmod(remaining, 3600)
        minutes, seconds = divmod(rem, 60)

        self.next_name_label.set_label(PRAYER_LABELS[prayer_key])
        self.next_time_label.set_label(prayer_dt.strftime("%H:%M"))
        self.countdown_label.set_label(f"{hours:02d}:{minutes:02d}:{seconds:02d}")

        # Highlight next prayer row when viewing today; refresh if date rolled over.
        if self.selected_date == now.date():
            for p in PRAYER_ORDER:
                row = self.prayer_rows[p]
                lbl = self.prayer_time_labels[p]
                if p == prayer_key and prayer_dt.date() == now.date():
                    row.add_css_class("next-prayer-row")
                    lbl.add_css_class("next-prayer-time")
                    row.set_subtitle("Next prayer")
                else:
                    row.remove_css_class("next-prayer-row")
                    lbl.remove_css_class("next-prayer-time")
                    row.set_subtitle("")

    def refresh_view(self) -> None:
        now = self._current_local_now()
        today = now.date()
        is_today = self.selected_date == today
        self.today_btn.set_visible(not is_today)

        method_key = str(self.cfg.get("method", "Algeria"))
        self.window_title.set_subtitle(method_key)

        # Update date bar
        self.gregorian_label.set_label(self.selected_date.strftime("%a, %d %b %Y"))
        hijri = gregorian_to_hijri(
            self.selected_date,
            int(self.cfg.get("hijri_adjustment", 0)),
        )
        self.hijri_label.set_label(hijri.format_en())

        # Update prayer times list
        times = get_prayer_times_for_date(self.cfg, self.selected_date)
        enabled_map = self.cfg.get("enabled_prayers", {})

        self._updating_toggles = True
        try:
            for p in PRAYER_ORDER:
                self.prayer_time_labels[p].set_label(times[p].strftime("%H:%M"))
                is_enabled = bool(enabled_map.get(p, False))
                btn = self.prayer_mute_btns[p]
                btn.set_active(is_enabled)
                self._style_mute_button(btn, is_enabled)

                if not is_today:
                    self.prayer_rows[p].remove_css_class("next-prayer-row")
                    self.prayer_time_labels[p].remove_css_class("next-prayer-time")
                    self.prayer_rows[p].set_subtitle("")
        finally:
            self._updating_toggles = False

        self.update_countdown_and_banner()

    @staticmethod
    def _style_mute_button(btn: Gtk.ToggleButton, enabled: bool) -> None:
        if enabled:
            btn.set_icon_name("audio-volume-high-symbolic")
            btn.set_tooltip_text("Alarm enabled (tap to mute)")
            btn.remove_css_class("dim-label")
        else:
            btn.set_icon_name("audio-volume-muted-symbolic")
            btn.set_tooltip_text("Alarm muted (tap to enable)")
            btn.add_css_class("dim-label")

    # ------------------------------------------------------------------
    # User Actions
    # ------------------------------------------------------------------

    def _shift_day(self, delta: int) -> None:
        self.selected_date += timedelta(days=delta)
        self.refresh_view()

    def _on_jump_today(self, _btn: Gtk.Button) -> None:
        self.selected_date = self._current_local_now().date()
        self.refresh_view()

    def _on_prayer_toggle(self, btn: Gtk.ToggleButton, prayer_key: str) -> None:
        if self._updating_toggles:
            return
        enabled = btn.get_active()
        self._style_mute_button(btn, enabled)
        self.cfg.setdefault("enabled_prayers", {})[prayer_key] = enabled
        save_config(self.cfg)
        self._reschedule_async()

    def _on_stop_adhan_clicked(self, _banner: Adw.Banner) -> None:
        stop_adhan()
        self.update_adhan_banner()

    def _on_open_settings(self, _btn: Gtk.Button) -> None:
        dialog = MiqatPreferencesDialog(self)
        dialog.present(self)

    def reload_and_reschedule(self) -> None:
        self.cfg = load_config()
        self.refresh_view()
        self._reschedule_async()

    def _reschedule_async(self) -> None:
        cfg_snapshot = dict(self.cfg)

        def _worker() -> None:
            schedule_next_prayer(cfg_snapshot)

        threading.Thread(target=_worker, daemon=True).start()


class MiqatApplication(Adw.Application):
    """GTK4 / libadwaita Application wrapper."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        # Respect system dark/light theme automatically.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)

        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS.encode("utf-8"))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            win = MiqatWindow(self)
        win.present()


def main() -> int:
    app = MiqatApplication()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
