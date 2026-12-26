"""The next of the five daily prayers, worked out on the Pi from the sun - no web service.

Shown in countries where most people are Muslim, because that is where a household is most
likely to want it on the wall. Elsewhere it simply does not appear. (Until 0.20.0 it took a
constitution naming Islam the state religion, which left out Indonesia, Turkey and Senegal.)

Each country gets the calculation its own religious authority publishes: the sun's depth
below the horizon that starts Fajr and Isha, or a fixed time after sunset for Isha, the
shadow length for Asr, and the minutes some authorities add to be on the safe side. Times
are rounded to the minute and can differ from the local mosque's timetable by a few minutes:
the authorities also allow for hills and for each town's own horizon, which Beranda does not.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from astral import Observer, SunDirection
from astral.sun import elevation, noon, time_at_elevation

HORIZON = -0.833  # the sun's centre at sunrise and sunset, its top edge touching the horizon
PRAYERS = ("fajr", "dhuhr", "asr", "maghrib", "isha")


@dataclass(frozen=True)
class Method:
    fajr: float  # degrees below the horizon at dawn
    isha: float | None = None  # degrees below the horizon at nightfall...
    isha_minutes: int | None = None  # ...or minutes after Maghrib, where that is the rule
    maghrib: float | None = None  # degrees below the horizon; None = at sunset
    asr_shadow: int = 1  # 1: shadow as long as the object (most schools), 2: twice (Hanafi)
    # Minutes the authority adds to the sun's own time, so that nobody prays, or breaks a fast,
    # too early. Dhuhr always gets one at least: it must not start with the sun at its height.
    dhuhr_after: int = 1
    asr_after: int = 0
    maghrib_after: int = 0
    # Fajr and Isha never further from sunrise and sunset than this share of the night, where
    # the authority says so: in the far north the summer sun never gets low enough otherwise.
    night_share: float | None = None


MWL = Method(18, 17)  # Muslim World League, the usual default
MWL_HANAFI = Method(18, 17, asr_shadow=2)  # the same, with the later Asr of Central Asia
EGYPT = Method(19.5, 17.5)  # Egyptian General Authority of Survey
KARACHI = Method(18, 18, asr_shadow=2)  # University of Islamic Sciences, Karachi; Hanafi Asr
UMM_AL_QURA = Method(18.5, isha_minutes=90)  # Saudi Arabia's official calendar
GULF = Method(19.5, isha_minutes=90)
OMAN = Method(18, 18, dhuhr_after=5, asr_after=5, maghrib_after=5)
KUWAIT = Method(18, 17.5)
QATAR = Method(18, isha_minutes=90, asr_after=1, maghrib_after=2)
DUBAI = Method(18.2, 18.2, dhuhr_after=3, asr_after=3, maghrib_after=3)
TEHRAN = Method(17.7, 14, maghrib=4.5)  # Institute of Geophysics, University of Tehran
JAKIM = Method(20, 18)  # Malaysia and Brunei
KEMENAG = Method(20, 18, dhuhr_after=3, asr_after=2, maghrib_after=3)  # Indonesia's ministry
MALDIVES = Method(19.2, 19.6, maghrib=1.8)
MOROCCO = Method(19, 17, dhuhr_after=5, maghrib_after=3)
ALGERIA = Method(18, 17, maghrib_after=3)
TUNISIA = Method(18, 18, dhuhr_after=7, maghrib_after=2)
JORDAN = Method(18, 18)
DIYANET = Method(18, 17, dhuhr_after=5, asr_after=4, maghrib_after=7)  # Turkey; Albania's too
KAZAKHSTAN = Method(15, 15, asr_shadow=2, dhuhr_after=3, asr_after=3, maghrib_after=3, night_share=0.25)

# The members of the Organisation of Islamic Cooperation (ISO 3166-1 codes), without the ten
# where Muslims are a minority: Benin, Cameroon, Gabon, Guinea-Bissau, Guyana, Ivory Coast,
# Mozambique, Suriname, Togo and Uganda. Kosovo is added: it is not a member, but most people
# there are Muslim and it follows the same timetable as Albania. A country whose authority
# publishes no rule we could find gets the Muslim World League's.
COUNTRIES: dict[str, Method] = {
    # Middle East
    "SA": UMM_AL_QURA, "BH": GULF, "OM": OMAN, "YE": MWL, "KW": KUWAIT, "QA": QATAR, "AE": DUBAI,
    "IR": TEHRAN, "IQ": MWL, "JO": JORDAN, "PS": JORDAN, "SY": MWL, "LB": MWL, "TR": DIYANET,
    # North Africa and the Horn
    "EG": EGYPT, "LY": EGYPT, "TN": TUNISIA, "DZ": ALGERIA, "MA": MOROCCO, "MR": MWL,
    "SD": MWL, "SO": MWL, "DJ": EGYPT, "KM": MWL,
    # West Africa and the Sahel
    "SN": MWL, "GM": MWL, "GN": MWL, "SL": MWL, "ML": MWL, "BF": MWL, "NE": MWL, "NG": MWL, "TD": MWL,
    # Asia
    "AF": KARACHI, "BD": KARACHI, "PK": KARACHI, "MV": MALDIVES,
    "MY": JAKIM, "BN": JAKIM, "ID": KEMENAG,
    "KZ": KAZAKHSTAN, "UZ": MWL_HANAFI, "TJ": MWL_HANAFI, "TM": MWL_HANAFI, "KG": MWL_HANAFI, "AZ": MWL,
    # Europe
    "AL": DIYANET, "XK": DIYANET,
}


def applies(country: str) -> bool:
    return country.upper() in COUNTRIES


def _round(moment: datetime) -> datetime:
    # Prayer timetables are printed to the minute; half a minute or more goes up.
    return (moment + timedelta(seconds=30)).replace(second=0, microsecond=0)


def times(day: date, latitude: float, longitude: float, tz: str, country: str) -> dict[str, datetime | None]:
    """The five prayers of `day`, local time. A prayer is None on the rare day the sun never
    gets low enough to mark it (far north in summer), rather than an invented time."""
    method = COUNTRIES[country.upper()]
    zone = ZoneInfo(tz)
    where = Observer(latitude, longitude)

    midday = noon(where, day, tzinfo=zone)

    def at_height(height: float, direction: SunDirection) -> datetime | None:
        # The library works by the day in universal time, so far from Greenwich a dawn can come
        # back dated a day late. It is asked again for the day that is off by, then moved by
        # whole days if the answer still falls on the wrong side of midnight. The heights are
        # the plain ones timetables use, so the bending of light must not be added once more.
        middle = midday + timedelta(hours=-9 if direction is SunDirection.RISING else 9)
        ask, one = day, timedelta(days=1)
        try:
            for _ in range(2):
                found = time_at_elevation(where, height, ask, direction, tzinfo=zone, with_refraction=False)
                off = round((middle - found) / one)
                ask += off * one
        except ValueError:
            return None
        return found + off * one

    # Asr begins when an object's shadow has grown by `asr_shadow` times its own length
    # beyond its shortest shadow at noon; from the sun's height at noon that is a fixed height.
    noon_height = math.radians(elevation(where, midday))
    shortest = 1 / math.tan(noon_height) if noon_height > 0 else math.inf
    asr = at_height(math.degrees(math.atan(1 / (method.asr_shadow + shortest))), SunDirection.SETTING)
    dawn, sundown = (at_height(HORIZON, way) for way in (SunDirection.RISING, SunDirection.SETTING))
    maghrib = at_height(-method.maghrib, SunDirection.SETTING) if method.maghrib else sundown
    if asr:
        asr += timedelta(minutes=method.asr_after)
    if maghrib:
        maghrib += timedelta(minutes=method.maghrib_after)
    fajr = at_height(-method.fajr, SunDirection.RISING)
    if method.isha_minutes is not None:
        isha = maghrib + timedelta(minutes=method.isha_minutes) if maghrib else None
    else:
        isha = at_height(-method.isha, SunDirection.SETTING)
    if method.night_share and dawn and sundown:
        share = (timedelta(days=1) - (sundown - dawn)) * method.night_share
        fajr = max(fajr or dawn - share, dawn - share)
        isha = min(isha or sundown + share, sundown + share)
    found = {
        "fajr": fajr,
        "dhuhr": midday + timedelta(minutes=method.dhuhr_after),
        "asr": asr,
        "maghrib": maghrib,
        "isha": isha,
    }
    return {name: _round(at) if at else None for name, at in found.items()}


def next_prayer(now: datetime, latitude: float, longitude: float, tz: str, country: str) -> dict | None:
    """{"name": "asr", "at": iso} for the next prayer after `now`, or None outside the countries."""
    if not applies(country):
        return None
    local = now.astimezone(ZoneInfo(tz))
    for day in (local.date(), local.date() + timedelta(days=1)):
        for name, at in times(day, latitude, longitude, tz, country).items():
            if at and at > local:
                return {"name": name, "at": at.isoformat(timespec="minutes")}
    return None
