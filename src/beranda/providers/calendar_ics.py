"""Read-only calendars over ICS URLs.

Google ("secret address in iCal format"), Apple iCloud (public calendar link), Outlook,
Nextcloud, Proton... all hand out an .ics URL. One parser covers them all: no OAuth,
no Google Cloud project, nothing to configure but a link.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
import recurring_ical_events
from icalendar import Calendar

from beranda.urls import checked_url

log = logging.getLogger(__name__)

USER_AGENT = "Beranda/0.4 (+https://github.com/regis57/Beranda)"
MAX_ICS_BYTES = 8 * 1024 * 1024  # a Pi 3B should not be fed a 200 MB calendar
MAX_REPEATS_A_DAY = 24  # an event every hour is the most a real calendar ever holds
MAX_STEPS = 1_000_000  # dates to count through for one calendar: a full one needs about a quarter of that
_EVERY_DAYS = {"DAILY": 1, "WEEKLY": 7, "MONTHLY": 30, "YEARLY": 365}
_TIMES_A_DAY = {"HOURLY": 24, "MINUTELY": 24 * 60, "SECONDLY": 24 * 60 * 60}


def normalise_url(url: str) -> str:
    """Accept the links people actually copy, and turn them into the feed address.

    * `webcal://...` and `webcals://...` are https in disguise.
    * Nextcloud's public share page `https://cloud/apps/calendar/p/TOKEN` (or the older
      `.../index.php/apps/calendar/p/TOKEN`) becomes its ICS export
      `https://cloud/remote.php/dav/public-calendars/TOKEN?export`.
    """
    url = url.strip()
    for disguise in ("webcal://", "webcals://"):
        if url.lower().startswith(disguise):
            url = "https://" + url[len(disguise) :]
            break
    share = re.match(r"^(https?://.+?)(?:/index\.php)?/apps/calendar/p/([A-Za-z0-9]+)", url)
    if share:
        return f"{share.group(1)}/remote.php/dav/public-calendars/{share.group(2)}?export"
    if "/remote.php/dav/public-calendars/" in url and "export" not in url:
        return url + ("&" if "?" in url else "?") + "export"
    return url


async def download(url: str) -> str:
    # Checked again here, not only when the settings were saved (see news.fetch). Downloading
    # from an address the owner typed is the whole point of a calendar link, so code scanning's
    # "request forgery" warning here is expected: checked_url keeps it to http(s) web sites.
    address = checked_url(normalise_url(url), "calendar address")
    async with httpx.AsyncClient(
        timeout=15, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    ) as client, client.stream("GET", address) as response:
        response.raise_for_status()
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_ICS_BYTES:
                # Stop at the cap: a wrong link to a huge file must never be loaded whole into a small Pi's memory.
                raise ValueError("calendar file is too large")
            chunks.append(chunk)
        encoding = response.encoding or "utf-8"
    return b"".join(chunks).decode(encoding, errors="replace")


def _as_local(value: date | datetime, zone: ZoneInfo) -> tuple[datetime, bool]:
    """Return (aware datetime in `zone`, is_all_day)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=zone), False
        return value.astimezone(zone), False
    return datetime.combine(value, time.min, tzinfo=zone), True


def _repeats(rule) -> tuple[float, float]:
    """(times on a day it falls on, times per day on average) for one RRULE, rounded up."""

    def many(part: str) -> int:
        return len({str(value) for value in rule.get(part, [])})

    freq = str((rule.get("FREQ") or [""])[0]).upper()
    seconds = many("BYSECOND") or 1
    if freq in _TIMES_A_DAY:
        # BYMINUTE adds times to an hourly rule and only narrows a faster one.
        minutes = (many("BYMINUTE") or 1) if freq == "HOURLY" else 1
        busy = _TIMES_A_DAY[freq] * minutes * (seconds if freq != "SECONDLY" else 1)
        days = 1.0
    else:
        busy = (many("BYHOUR") or 1) * (many("BYMINUTE") or 1) * seconds
        weekdays = many("BYDAY")
        if freq == "WEEKLY":
            days = (weekdays or 1) / 7
        elif freq == "MONTHLY":
            days = max(1, weekdays * 5, many("BYMONTHDAY")) / 30
        elif freq == "YEARLY":
            months = many("BYMONTH") or (12 if weekdays or many("BYMONTHDAY") else 1)
            in_month = max(1, weekdays * 5, many("BYMONTHDAY"))
            days = max(months * in_month, many("BYYEARDAY"), many("BYWEEKNO") * 7) / 365
        else:
            days = 1.0
    try:
        interval = max(1, int((rule.get("INTERVAL") or [1])[0]))
    except (TypeError, ValueError):
        interval = 1
    if freq in _TIMES_A_DAY:
        busy /= interval
        interval = 1
    return busy, busy * min(days, 1.0) / interval


def tame_repeats(calendar: Calendar, until: date) -> int:
    """Take the repeat rule off events that would keep the Pi counting; how many were changed.

    A calendar can hold an invitation somebody else wrote. One line, "repeat every second", is
    86,400 events a day: the Pi would count through them for minutes, with the screen frozen.
    Nobody has such an appointment, so the event stays, on its first date, without its repeats.
    A rule that starts centuries ago costs just as much, hence the total for the whole calendar.
    """
    steps = 0.0
    changed = 0
    for component in calendar.walk("VEVENT"):
        found = component.get("RRULE")
        if found is None:
            continue
        rules = found if isinstance(found, list) else [found]
        start = component.get("DTSTART")
        first = getattr(start, "dt", None)
        if isinstance(first, datetime):
            first = first.date()
        length = max(1, (until - first).days) if isinstance(first, date) else 1
        counts = [_repeats(rule) for rule in rules]
        cost = sum(average for _busy, average in counts) * length
        if any(busy > MAX_REPEATS_A_DAY for busy, _average in counts) or steps + cost > MAX_STEPS:
            del component["RRULE"]
            changed += 1
        else:
            steps += cost
    if changed:
        # How many, never which: a title belongs to somebody's private calendar.
        log.warning("%d calendar event(s) repeat too often to be read: shown once, without repeats", changed)
    return changed


def events_from_ics(text: str, start: date, end: date, tz: str, source: int = 0) -> list[dict]:
    """Events overlapping [start, end] (inclusive), recurring ones expanded."""
    zone = ZoneInfo(tz)
    calendar = Calendar.from_ical(text)
    window_end = end + timedelta(days=1)
    tame_repeats(calendar, window_end)
    out: list[dict] = []

    for component in recurring_ical_events.of(calendar).between(start, window_end):
        # STATUS:CANCELLED means it will not take place. Nextcloud, Outlook and Exchange keep a
        # cancelled event, or one cancelled week of a series, in the feed instead of removing it.
        if str(component.get("STATUS", "")).strip().upper() == "CANCELLED":
            continue
        begin, all_day = _as_local(component.start, zone)
        finish_raw = component.end
        finish, _ = _as_local(finish_raw, zone)
        title = str(component.get("SUMMARY", "")).strip() or "—"
        out.append(
            {
                "title": title,
                "start": begin.isoformat(),
                "end": finish.isoformat(),
                "all_day": all_day,
                "calendar": source,
            }
        )

    out.sort(key=lambda e: (e["start"], e["title"]))
    return out
