"""Unit tests for pure-Python offline prayer time & Hijri calculation engine."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sys
import unittest

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from prayer_math import (  # noqa: E402
    METHODS,
    PRAYER_ORDER,
    calculate_prayer_times,
    gregorian_to_hijri,
)


def _minutes_of_day(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


def _hm(hour: int, minute: int) -> int:
    return hour * 60 + minute


class TestPrayerMath(unittest.TestCase):
    """Verify prayer times against known reference dates and locations (±2 min)."""

    def _assert_close(
        self,
        actual: datetime,
        expected_h: int,
        expected_m: int,
        tolerance_min: int = 2,
        label: str = "",
    ) -> None:
        diff = abs(_minutes_of_day(actual) - _hm(expected_h, expected_m))
        self.assertLessEqual(
            diff,
            tolerance_min,
            f"{label}: expected {expected_h:02d}:{expected_m:02d} ±{tolerance_min}m, "
            f"got {actual.strftime('%H:%M')} (diff={diff}m)",
        )

    def test_algiers_equinox_algeria_method(self) -> None:
        """Algiers (36.7538° N, 3.0588° E, UTC+1) on 2025-03-21, Algeria method."""
        times = calculate_prayer_times(
            target_date=date(2025, 3, 21),
            latitude=36.7538,
            longitude=3.0588,
            timezone_name="UTC+1",
            method="Algeria",
            asr_method="Standard",
        )
        # Astronomical reference for Algiers on 2025-03-21 (Fajr 18°, Isha 17°):
        self._assert_close(times["fajr"], 5, 22, 2, "Algiers Fajr")
        self._assert_close(times["sunrise"], 6, 48, 2, "Algiers Sunrise")
        self._assert_close(times["dhuhr"], 12, 55, 2, "Algiers Dhuhr")
        self._assert_close(times["asr"], 16, 20, 2, "Algiers Asr")
        self._assert_close(times["maghrib"], 19, 1, 2, "Algiers Maghrib")
        self._assert_close(times["isha"], 20, 21, 2, "Algiers Isha")

    def test_setif_winter_algeria_method(self) -> None:
        """Sétif (36.1905° N, 5.4137° E, UTC+1) on 2026-12-06, Algeria method."""
        times = calculate_prayer_times(
            target_date=date(2026, 12, 6),
            latitude=36.1905,
            longitude=5.4137,
            timezone_name="UTC+1",
            method="Algeria",
            asr_method="Standard",
        )
        # Astronomical reference for Sétif on 2026-12-06 (Fajr 18°, Isha 17°):
        self._assert_close(times["fajr"], 6, 4, 2, "Setif Fajr")
        self._assert_close(times["sunrise"], 7, 35, 2, "Setif Sunrise")
        self._assert_close(times["dhuhr"], 12, 29, 2, "Setif Dhuhr")
        self._assert_close(times["asr"], 15, 5, 2, "Setif Asr")
        self._assert_close(times["maghrib"], 17, 23, 2, "Setif Maghrib")
        self._assert_close(times["isha"], 18, 50, 2, "Setif Isha")

    def test_mecca_umm_al_qura(self) -> None:
        """Mecca (21.4225° N, 39.8262° E, UTC+3) on 2025-03-21, Umm al-Qura method."""
        times = calculate_prayer_times(
            target_date=date(2025, 3, 21),
            latitude=21.4225,
            longitude=39.8262,
            timezone_name="UTC+3",
            method="Umm al-Qura",
            asr_method="Standard",
        )
        # Umm al-Qura: Fajr 18.5°, Isha exactly 90 minutes after Maghrib.
        self._assert_close(times["fajr"], 5, 8, 2, "Mecca Fajr")
        self._assert_close(times["sunrise"], 6, 25, 2, "Mecca Sunrise")
        self._assert_close(times["dhuhr"], 12, 28, 2, "Mecca Dhuhr")
        self._assert_close(times["asr"], 15, 51, 2, "Mecca Asr")
        self._assert_close(times["maghrib"], 18, 32, 2, "Mecca Maghrib")
        self._assert_close(times["isha"], 20, 2, 2, "Mecca Isha")
        self.assertEqual(
            _minutes_of_day(times["isha"]) - _minutes_of_day(times["maghrib"]),
            90,
            "Umm al-Qura Isha must be exactly 90 minutes after Maghrib",
        )

    def test_chronological_order_all_methods(self) -> None:
        """All 7 supported calculation methods must produce strictly increasing times."""
        for method_key in METHODS:
            with self.subTest(method=method_key):
                times = calculate_prayer_times(
                    target_date=date(2026, 6, 21),
                    latitude=36.1905,
                    longitude=5.4137,
                    timezone_name="UTC+1",
                    method=method_key,
                )
                ordered = [times[p] for p in PRAYER_ORDER]
                self.assertEqual(ordered, sorted(ordered))
                for i in range(len(ordered) - 1):
                    self.assertLess(ordered[i], ordered[i + 1])

    def test_asr_hanafi_later_than_standard(self) -> None:
        """Hanafi Asr must be significantly later than Standard Asr."""
        std = calculate_prayer_times(
            target_date=date(2026, 5, 15),
            latitude=36.7538,
            longitude=3.0588,
            timezone_name="UTC+1",
            method="Algeria",
            asr_method="Standard",
        )
        hanafi = calculate_prayer_times(
            target_date=date(2026, 5, 15),
            latitude=36.7538,
            longitude=3.0588,
            timezone_name="UTC+1",
            method="Algeria",
            asr_method="Hanafi",
        )
        diff_min = _minutes_of_day(hanafi["asr"]) - _minutes_of_day(std["asr"])
        self.assertGreaterEqual(diff_min, 45)
        self.assertLessEqual(diff_min, 75)
        for p in ("fajr", "sunrise", "dhuhr", "maghrib", "isha"):
            self.assertEqual(std[p], hanafi[p])

    def test_manual_minute_offsets(self) -> None:
        """Manual per-prayer minute offsets must shift times exactly."""
        base = calculate_prayer_times(
            target_date=date(2026, 12, 6),
            latitude=36.1905,
            longitude=5.4137,
            timezone_name="UTC+1",
            method="Algeria",
        )
        shifted = calculate_prayer_times(
            target_date=date(2026, 12, 6),
            latitude=36.1905,
            longitude=5.4137,
            timezone_name="UTC+1",
            method="Algeria",
            offsets={"fajr": -2, "maghrib": 5, "isha": 3},
        )
        self.assertEqual(_minutes_of_day(shifted["fajr"]) - _minutes_of_day(base["fajr"]), -2)
        self.assertEqual(_minutes_of_day(shifted["maghrib"]) - _minutes_of_day(base["maghrib"]), 5)
        self.assertEqual(_minutes_of_day(shifted["isha"]) - _minutes_of_day(base["isha"]), 3)
        self.assertEqual(shifted["dhuhr"], base["dhuhr"])

    def test_high_latitude_summer_solstice(self) -> None:
        """Oslo (59.91° N) on June 21 never reaches 18° depression; high-lat rules recover."""
        for rule in ("NightMiddle", "OneSeventh", "AngleBased"):
            with self.subTest(rule=rule):
                times = calculate_prayer_times(
                    target_date=date(2026, 6, 21),
                    latitude=59.9139,
                    longitude=10.7522,
                    timezone_name="UTC+2",
                    method="MWL",
                    high_lat_rule=rule,
                )
                self.assertLess(times["fajr"], times["sunrise"])
                self.assertGreater(times["isha"], times["maghrib"])

    def test_hijri_conversion_and_adjustment(self) -> None:
        """Verify Hijri dates and +/- 2 day manual adjustment."""
        h_ramadan = gregorian_to_hijri(date(2024, 3, 11), adjustment_days=0)
        self.assertEqual((h_ramadan.year, h_ramadan.month), (1445, 9))
        self.assertIn(h_ramadan.day, (1, 2))
        self.assertEqual(h_ramadan.month_name, "Ramadan")

        h_today = gregorian_to_hijri(date(2026, 12, 6), adjustment_days=0)
        self.assertEqual((h_today.year, h_today.month), (1448, 6))
        self.assertIn(h_today.day, (25, 26, 27))

        h_minus2 = gregorian_to_hijri(date(2026, 12, 6), adjustment_days=-2)
        h_plus2 = gregorian_to_hijri(date(2026, 12, 6), adjustment_days=2)
        self.assertEqual(h_today.day - h_minus2.day, 2)
        self.assertEqual(h_plus2.day - h_today.day, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
