"""Feeds and calendars written to freeze the mirror, tried again at every version.

Beranda reads things other people write: a news feed, an invitation that landed in a shared
calendar. Each of these used to keep the Pi busy for minutes or hours, with the screen frozen.
"""

import time
from datetime import date

import pytest

from beranda.providers import calendar_ics as ics
from beranda.providers import news

START, END = date(2026, 12, 1), date(2027, 1, 31)
LIMIT = 5.0  # seconds; far above what they take now, far below what they took before


def _event(rule: str, start: str = "20261201T080000Z", uid: str = "1", title: str = "Trap") -> str:
    return (
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261201T000000Z\r\nDTSTART:{start}\r\n"
        f"RRULE:{rule}\r\nSUMMARY:{title}\r\nEND:VEVENT\r\n"
    )


def _calendar(*events: str) -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def _read(*events: str) -> list[dict]:
    began = time.perf_counter()
    found = ics.events_from_ics(_calendar(*events), START, END, "Europe/Paris")
    assert time.perf_counter() - began < LIMIT
    return found


def test_a_title_full_of_brackets_does_not_freeze_the_screen():
    title = b"&lt;" * 200_000  # a feed four times smaller than the size Beranda accepts
    began = time.perf_counter()
    items = news.parse(b"<rss><channel><item><title>" + title + b"</title></item></channel></rss>", "x")
    assert time.perf_counter() - began < LIMIT
    assert len(items) == 1


def test_markup_still_leaves_a_title():
    feed = b"<rss><channel><item><title>One &lt;b class='x'&gt;big&lt;/b&gt; story, 3 &lt; 5</title></item></channel></rss>"
    assert news.parse(feed, "x")[0]["title"] == "One big story, 3 < 5"


def test_xml_that_reads_a_file_or_swells_is_refused():
    for doctype in (
        b'<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
        b'<!DOCTYPE r [<!ENTITY a "ha"><!ENTITY x "&a;&a;&a;&a;">]>',
    ):
        with pytest.raises(ValueError):
            news.parse(doctype + b"<rss><channel><item><title>&x;</title></item></channel></rss>", "x")


@pytest.mark.parametrize(
    "rule",
    [
        "FREQ=SECONDLY",
        "FREQ=MINUTELY",
        "FREQ=HOURLY;BYMINUTE=" + ",".join(map(str, range(60))),
        "FREQ=DAILY;BYHOUR=" + ",".join(map(str, range(24))) + ";BYMINUTE=" + ",".join(map(str, range(60))),
    ],
)
def test_an_event_that_repeats_all_day_long_is_shown_once(rule):
    found = _read(_event(rule), _event("FREQ=WEEKLY", uid="2", title="Yoga"))
    assert [e["title"] for e in found].count("Trap") == 1
    assert [e["title"] for e in found].count("Yoga") == 9  # the rest of the calendar is untouched


def test_hundreds_of_rules_from_long_ago_do_not_add_up_to_minutes():
    old = [_event("FREQ=DAILY", start="19000101T080000Z", uid=str(i)) for i in range(300)]
    assert _read(*old)


def test_real_calendars_keep_every_repeat():
    # An hourly reminder, a daily pill, weekdays, "the second Tuesday", a birthday since 1950.
    assert len(_read(_event("FREQ=HOURLY"))) > 1400
    assert len(_read(_event("FREQ=DAILY", start="20200101T080000Z"))) == 62
    assert len(_read(_event("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", start="20260105T080000Z"))) == 44
    assert len(_read(_event("FREQ=MONTHLY;BYDAY=2TU", start="20260113T080000Z"))) == 2
    assert len(_read(_event("FREQ=YEARLY", start="19501224T080000Z"))) == 1
    full = [_event("FREQ=WEEKLY;BYDAY=MO", start="20150105T090000Z", uid=str(i)) for i in range(400)]
    assert len(_read(*full)) == 400 * 8


def test_the_log_never_names_the_event(caplog):
    _read(_event("FREQ=SECONDLY", title="Dr Martin"))
    assert "1 calendar event" in caplog.text
    assert "Martin" not in caplog.text
