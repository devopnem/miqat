"""Pure-Python offline Islamic Prayer Times & Hijri Calendar engine.

Zero external dependencies (uses only Python standard library).
Astronomical solar position equations follow the USNO / Jean Meeus low-precision
algorithm (accurate to within ~1 minute for latitudes between 60°S and 60°N).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
from typing import Dict, Optional, Tuple
from zoneinfo import ZoneInfo

PRAYER_ORDER: Tuple[str, ...] = (
    "fajr",
    "sunrise",
    "dhuhr",
    "asr",
    "maghrib",
    "isha",
)

PRAYER_LABELS: Dict[str, str] = {
    "fajr": "Fajr",
    "sunrise": "Sunrise",
    "dhuhr": "Dhuhr",
    "asr": "Asr",
    "maghrib": "Maghrib",
    "isha": "Isha",
}


@dataclass(frozen=True)
class CalculationMethod:
    """Parameters defining a prayer time calculation convention."""

    key: str
    name: str
    fajr_angle: float
    isha_angle: Optional[float] = None
    isha_minutes: Optional[int] = None
    maghrib_angle: Optional[float] = None
    maghrib_minutes: int = 0


METHODS: Dict[str, CalculationMethod] = {
    "Algeria": CalculationMethod(
        key="Algeria",
        name="Algeria (Ministry of Religious Affairs)",
        fajr_angle=18.0,
        isha_angle=17.0,
    ),
    "MWL": CalculationMethod(
        key="MWL",
        name="Muslim World League (MWL)",
        fajr_angle=18.0,
        isha_angle=17.0,
    ),
    "Egyptian": CalculationMethod(
        key="Egyptian",
        name="Egyptian General Authority of Survey",
        fajr_angle=19.5,
        isha_angle=17.5,
    ),
    "ISNA": CalculationMethod(
        key="ISNA",
        name="Islamic Society of North America (ISNA)",
        fajr_angle=15.0,
        isha_angle=15.0,
    ),
    "Umm al-Qura": CalculationMethod(
        key="Umm al-Qura",
        name="Umm al-Qura University, Makkah",
        fajr_angle=18.5,
        isha_minutes=90,
    ),
    "Karachi": CalculationMethod(
        key="Karachi",
        name="University of Islamic Sciences, Karachi",
        fajr_angle=18.0,
        isha_angle=18.0,
    ),
    "Tehran": CalculationMethod(
        key="Tehran",
        name="Institute of Geophysics, Univ. of Tehran",
        fajr_angle=17.7,
        isha_angle=14.0,
        maghrib_angle=4.5,
    ),
}

ASR_METHODS: Dict[str, int] = {
    "Standard": 1,  # Shafi'i, Maliki, Hanbali
    "Hanafi": 2,
}

HIGH_LAT_RULES: Tuple[str, ...] = (
    "None",
    "NightMiddle",
    "OneSeventh",
    "AngleBased",
)

HIJRI_MONTHS_EN: Tuple[str, ...] = (
    "Muharram",
    "Safar",
    "Rabi' al-Awwal",
    "Rabi' al-Thani",
    "Jumada al-Ula",
    "Jumada al-Akhirah",
    "Rajab",
    "Sha'ban",
    "Ramadan",
    "Shawwal",
    "Dhu al-Qi'dah",
    "Dhu al-Hijjah",
)

HIJRI_MONTHS_AR: Tuple[str, ...] = (
    "محرم",
    "صفر",
    "ربيع الأول",
    "ربيع الثاني",
    "جمادى الأولى",
    "جمادى الآخرة",
    "رجب",
    "شعبان",
    "رمضان",
    "شوال",
    "ذو القعدة",
    "ذو الحجة",
)


@dataclass(frozen=True)
class HijriDate:
    """Represents a date in the Islamic (Hijri) calendar."""

    year: int
    month: int
    day: int

    @property
    def month_name(self) -> str:
        return HIJRI_MONTHS_EN[self.month - 1]

    @property
    def month_name_ar(self) -> str:
        return HIJRI_MONTHS_AR[self.month - 1]

    def format_en(self) -> str:
        return f"{self.day} {self.month_name} {self.year} AH"

    def format_ar(self) -> str:
        return f"{self.day} {self.month_name_ar} {self.year} هـ"


# ---------------------------------------------------------------------------
# Degree-based trigonometry helpers
# ---------------------------------------------------------------------------

def _dsin(deg: float) -> float:
    return math.sin(math.radians(deg))


def _dcos(deg: float) -> float:
    return math.cos(math.radians(deg))


def _dtan(deg: float) -> float:
    return math.tan(math.radians(deg))


def _darcsin(x: float) -> float:
    return math.degrees(math.asin(max(-1.0, min(1.0, x))))


def _darccos(x: float) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, x))))


def _darctan2(y: float, x: float) -> float:
    return math.degrees(math.atan2(y, x))


def _darccot(x: float) -> float:
    return math.degrees(math.atan(1.0 / x))


def _fix_angle(deg: float) -> float:
    return deg % 360.0


def _fix_hour(hour: float) -> float:
    return hour % 24.0


# ---------------------------------------------------------------------------
# Astronomical calculations
# ---------------------------------------------------------------------------

def julian_date(year: int, month: int, day: int) -> float:
    """Return Julian Day Number at 00:00 UT for a Gregorian date."""
    if month <= 2:
        year -= 1
        month += 12
    a = math.floor(year / 100.0)
    b = 2 - a + math.floor(a / 4.0)
    return (
        math.floor(365.25 * (year + 4716))
        + math.floor(30.6001 * (month + 1))
        + day
        + b
        - 1524.5
    )


def sun_position(jd: float) -> Tuple[float, float]:
    """Return (declination_deg, equation_of_time_hours) for a Julian Date."""
    d = jd - 2451545.0
    g = _fix_angle(357.529 + 0.98560028 * d)
    q = _fix_angle(280.459 + 0.98564736 * d)
    l_sun = _fix_angle(q + 1.915 * _dsin(g) + 0.020 * _dsin(2.0 * g))
    e = 23.439 - 0.00000036 * d

    ra = _darctan2(_dcos(e) * _dsin(l_sun), _dcos(l_sun)) / 15.0
    eqt = q / 15.0 - _fix_hour(ra)
    # Normalize EqT into [-12, 12] hours around year wrap-around.
    if eqt > 12.0:
        eqt -= 24.0
    elif eqt < -12.0:
        eqt += 24.0
    decl = _darcsin(_dsin(e) * _dsin(l_sun))
    return decl, eqt


def _midday(jd_base: float, day_fraction: float) -> float:
    _, eqt = sun_position(jd_base + day_fraction)
    return _fix_hour(12.0 - eqt)


def _sun_angle_time(
    jd_base: float,
    lat: float,
    angle: float,
    day_fraction: float,
    ccw: bool = False,
) -> Optional[float]:
    """Compute local solar time (hours) when sun depression reaches `angle`.

    Positive `angle` means below horizon (e.g. Fajr 18°, Sunrise 0.833°).
    Negative `angle` means above horizon (used for Asr).
    `ccw=True` selects the morning (before midday) solution.
    Returns None if the sun never reaches `angle` on this date/latitude.
    """
    decl, eqt = sun_position(jd_base + day_fraction)
    noon = _fix_hour(12.0 - eqt)
    denom = _dcos(lat) * _dcos(decl)
    if abs(denom) < 1e-12:
        return None
    cos_h = (-_dsin(angle) - _dsin(lat) * _dsin(decl)) / denom
    if cos_h < -1.0 or cos_h > 1.0:
        return None
    t = _darccos(cos_h) / 15.0
    return noon - t if ccw else noon + t


def _asr_time(
    jd_base: float,
    lat: float,
    shadow_factor: int,
    day_fraction: float,
) -> Optional[float]:
    decl, _ = sun_position(jd_base + day_fraction)
    angle = -_darccot(shadow_factor + _dtan(abs(lat - decl)))
    return _sun_angle_time(jd_base, lat, angle, day_fraction, ccw=False)


def _time_diff(t1: float, t2: float) -> float:
    return _fix_hour(t2 - t1)


def _night_portion(rule: str, angle: float, night_hours: float) -> float:
    if rule == "NightMiddle":
        return 0.5 * night_hours
    if rule == "OneSeventh":
        return (1.0 / 7.0) * night_hours
    if rule == "AngleBased":
        return (angle / 60.0) * night_hours
    return 0.0


def resolve_timezone(
    tz_name: Optional[str],
    target_date: date,
) -> Tuple[timezone | ZoneInfo, float]:
    """Resolve an IANA timezone name, fixed UTC offset string, or system local tz.

    Returns (tzinfo, offset_hours) evaluated at noon on `target_date` so DST
    transitions are handled accurately.
    """
    tzinfo: timezone | ZoneInfo
    if not tz_name or tz_name.lower() == "auto":
        local_dt = datetime.combine(target_date, time(12, 0)).astimezone()
        tzinfo = local_dt.tzinfo or timezone.utc
    else:
        stripped = tz_name.strip()
        if stripped.upper().startswith(("UTC", "GMT")) and len(stripped) > 3:
            offset_str = stripped[3:]
            hours = _parse_utc_offset(offset_str)
            tzinfo = timezone(timedelta(hours=hours))
        elif stripped[0] in "+-":
            hours = _parse_utc_offset(stripped)
            tzinfo = timezone(timedelta(hours=hours))
        else:
            tzinfo = ZoneInfo(stripped)

    probe = datetime.combine(target_date, time(12, 0), tzinfo=tzinfo)
    offset = probe.utcoffset() or timedelta(0)
    return tzinfo, offset.total_seconds() / 3600.0


def _parse_utc_offset(text: str) -> float:
    sign = -1.0 if text.startswith("-") else 1.0
    body = text.lstrip("+-")
    if ":" in body:
        h_str, m_str = body.split(":", 1)
        return sign * (int(h_str) + int(m_str) / 60.0)
    return sign * float(body)


def calculate_prayer_times(
    target_date: date,
    latitude: float,
    longitude: float,
    timezone_name: Optional[str] = "auto",
    method: str = "Algeria",
    asr_method: str = "Standard",
    high_lat_rule: str = "NightMiddle",
    offsets: Optional[Dict[str, int]] = None,
    elevation: float = 0.0,
) -> Dict[str, datetime]:
    """Calculate all six prayer times for `target_date` as timezone-aware datetimes."""
    if method not in METHODS:
        raise ValueError(f"Unknown calculation method: {method!r}")
    if asr_method not in ASR_METHODS:
        raise ValueError(f"Unknown Asr method: {asr_method!r}")
    if high_lat_rule not in HIGH_LAT_RULES:
        raise ValueError(f"Unknown high-latitude rule: {high_lat_rule!r}")

    params = METHODS[method]
    shadow_factor = ASR_METHODS[asr_method]
    tzinfo, tz_offset = resolve_timezone(timezone_name, target_date)
    offsets_map = offsets or {}

    jd_base = julian_date(target_date.year, target_date.month, target_date.day) - (
        longitude / (15.0 * 24.0)
    )
    rise_set_angle = 0.833 + 0.0347 * math.sqrt(max(0.0, elevation))

    # Initial fractional-day guesses (in hours, divided by 24 inside loop).
    raw: Dict[str, Optional[float]] = {
        "fajr": 5.0,
        "sunrise": 6.0,
        "dhuhr": 12.0,
        "asr": 13.0,
        "sunset": 18.0,
        "maghrib": 18.0,
        "isha": 18.0,
    }

    # Two refinement passes converge to < 1 second of solar position accuracy.
    for _ in range(2):
        f_frac = (raw["fajr"] if raw["fajr"] is not None else 5.0) / 24.0
        sr_frac = (raw["sunrise"] if raw["sunrise"] is not None else 6.0) / 24.0
        dh_frac = (raw["dhuhr"] if raw["dhuhr"] is not None else 12.0) / 24.0
        as_frac = (raw["asr"] if raw["asr"] is not None else 13.0) / 24.0
        ss_frac = (raw["sunset"] if raw["sunset"] is not None else 18.0) / 24.0
        mg_frac = (raw["maghrib"] if raw["maghrib"] is not None else 18.0) / 24.0
        is_frac = (raw["isha"] if raw["isha"] is not None else 18.0) / 24.0

        raw["fajr"] = _sun_angle_time(jd_base, latitude, params.fajr_angle, f_frac, ccw=True)
        raw["sunrise"] = _sun_angle_time(jd_base, latitude, rise_set_angle, sr_frac, ccw=True)
        raw["dhuhr"] = _midday(jd_base, dh_frac)
        raw["asr"] = _asr_time(jd_base, latitude, shadow_factor, as_frac)
        raw["sunset"] = _sun_angle_time(jd_base, latitude, rise_set_angle, ss_frac, ccw=False)

        if params.maghrib_angle is not None:
            raw["maghrib"] = _sun_angle_time(
                jd_base, latitude, params.maghrib_angle, mg_frac, ccw=False
            )
        else:
            raw["maghrib"] = raw["sunset"]

        if params.isha_angle is not None:
            raw["isha"] = _sun_angle_time(
                jd_base, latitude, params.isha_angle, is_frac, ccw=False
            )
        elif raw["maghrib"] is not None and params.isha_minutes is not None:
            raw["isha"] = raw["maghrib"] + (params.isha_minutes / 60.0)
        else:
            raw["isha"] = None

    # Apply high-latitude adjustments when Fajr/Isha/Maghrib fail or exceed rule.
    if (
        high_lat_rule != "None"
        and raw["sunrise"] is not None
        and raw["sunset"] is not None
    ):
        sunrise_h = raw["sunrise"]
        sunset_h = raw["sunset"]
        night_hours = _time_diff(sunset_h, sunrise_h)

        # Fajr
        fajr_portion = _night_portion(high_lat_rule, params.fajr_angle, night_hours)
        if raw["fajr"] is None or _time_diff(raw["fajr"], sunrise_h) > fajr_portion:
            raw["fajr"] = sunrise_h - fajr_portion

        # Maghrib (if angle-based, e.g. Tehran)
        if params.maghrib_angle is not None:
            mg_portion = _night_portion(high_lat_rule, params.maghrib_angle, night_hours)
            if raw["maghrib"] is None or _time_diff(sunset_h, raw["maghrib"]) > mg_portion:
                raw["maghrib"] = sunset_h + mg_portion

        # Isha (angle-based)
        if params.isha_angle is not None:
            isha_portion = _night_portion(high_lat_rule, params.isha_angle, night_hours)
            if raw["isha"] is None or _time_diff(sunset_h, raw["isha"]) > isha_portion:
                raw["isha"] = sunset_h + isha_portion

    # Apply fixed-minute offsets for methods like Umm al-Qura.
    if params.maghrib_minutes and raw["maghrib"] is not None:
        raw["maghrib"] += params.maghrib_minutes / 60.0
    if params.isha_minutes is not None and raw["maghrib"] is not None:
        raw["isha"] = raw["maghrib"] + (params.isha_minutes / 60.0)

    # Convert local solar hours to wall-clock timezone datetimes + manual offsets.
    base_midnight = datetime.combine(target_date, time(0, 0), tzinfo=tzinfo)
    lon_shift = tz_offset - (longitude / 15.0)
    results: Dict[str, datetime] = {}

    for prayer in PRAYER_ORDER:
        solar_h = raw.get(prayer)
        if solar_h is None:
            # Extreme polar fallback when high_lat_rule == "None": clamp to midnight.
            wall_h = 0.0
        else:
            wall_h = solar_h + lon_shift

        manual_min = int(offsets_map.get(prayer, 0))
        # Round to nearest minute (standard prayer timetable convention).
        total_minutes = round(wall_h * 60.0) + manual_min
        results[prayer] = base_midnight + timedelta(minutes=total_minutes)

    return results


# ---------------------------------------------------------------------------
# Offline Hijri Calendar Converter (Tabular / Kuwaiti Astronomical Algorithm)
# ---------------------------------------------------------------------------

def gregorian_to_hijri(target_date: date, adjustment_days: int = 0) -> HijriDate:
    """Convert a Gregorian date to an Islamic (Hijri) date.

    Uses the standard arithmetic/tabular Islamic calendar (epoch JD 1948439.5,
    matching the widely used Kuwaiti algorithm) with a manual day adjustment
    in [-2, +2] to align with local moon sighting.
    """
    adj = max(-2, min(2, int(adjustment_days)))
    shifted = target_date + timedelta(days=adj)

    # Compute integer Julian Day Number for shifted Gregorian date.
    y = shifted.year
    m = shifted.month
    d = shifted.day
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    jdn = (
        d
        + (153 * m_adj + 2) // 5
        + 365 * y_adj
        + y_adj // 4
        - y_adj // 100
        + y_adj // 400
        - 32045
    )

    # Convert JDN to Islamic tabular date (Fliegel & Van Flandern / Kuwaiti).
    l_val = jdn - 1948440 + 10632
    n_val = (l_val - 1) // 10631
    l_val = l_val - 10631 * n_val + 354
    j_val = (
        ((10985 - l_val) // 5316) * ((50 * l_val) // 17719)
        + (l_val // 5670) * ((43 * l_val) // 15238)
    )
    l_val = (
        l_val
        - ((30 - j_val) // 15) * ((17719 * j_val) // 50)
        - (j_val // 16) * ((15238 * j_val) // 43)
        + 29
    )
    h_month = (24 * l_val) // 709
    h_day = l_val - (709 * h_month) // 24
    h_year = 30 * n_val + j_val - 30

    return HijriDate(year=h_year, month=h_month, day=h_day)
