import datetime as dt
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

import icalendar

from home_display import calendar_feed as cf
from home_display.calendar_feed import CalendarFeed, build_days, clean_ics, filter_events, fmt_time

TZ = ZoneInfo("America/Los_Angeles")
TODAY = dt.date(2026, 12, 19)

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:lunch
SUMMARY:Lunch\\, Linda
DTSTART;TZID=America/Los_Angeles:20261219T113000
DTEND;TZID=America/Los_Angeles:20261219T130000
LOCATION:Cafe
X-APPLE-STRUCTURED-LOCATION;VALUE=URI;X-TITLE="broken
 \\"quote":geo:1,2
END:VEVENT
BEGIN:VEVENT
UID:utc
SUMMARY:UTC call
DTSTART:20261220T060000Z
DTEND:20261220T070000Z
END:VEVENT
BEGIN:VEVENT
UID:bday
SUMMARY:B-day: Earl
DTSTART;VALUE=DATE:20261221
DTEND;VALUE=DATE:20261222
END:VEVENT
BEGIN:VEVENT
UID:trip
SUMMARY:Trip
DTSTART;VALUE=DATE:20261218
DTEND;VALUE=DATE:20261221
END:VEVENT
BEGIN:VEVENT
UID:weekly
SUMMARY:Lupe
DTSTART;TZID=America/Los_Angeles:20261204T080000
DTEND;TZID=America/Los_Angeles:20261204T090000
RRULE:FREQ=WEEKLY
END:VEVENT
BEGIN:VEVENT
UID:meds
SUMMARY: MEDS
DTSTART;TZID=America/Los_Angeles:20261201T080000
DTEND;TZID=America/Los_Angeles:20261201T081500
RRULE:FREQ=DAILY
END:VEVENT
BEGIN:VEVENT
UID:hidden-uid
SUMMARY:Secret
DTSTART;TZID=America/Los_Angeles:20261219T150000
DTEND;TZID=America/Los_Angeles:20261219T160000
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


def parse():
    cal = icalendar.Calendar.from_ical(clean_ics(ICS))
    return filter_events(cal, ["hidden-uid"], ["Meds"])


def titles(day):
    return [e["title"] for e in day["events"]]


def test_fmt_time():
    assert fmt_time(dt.time(9, 30)) == "9:30a"
    assert fmt_time(dt.time(12, 0)) == "12p"
    assert fmt_time(dt.time(0, 5)) == "12:05a"
    assert fmt_time(dt.time(22, 0)) == "10p"


def test_clean_removes_structured_location():
    assert "X-APPLE-STRUCTURED-LOCATION" not in clean_ics(ICS)


def test_days_and_exclusions():
    days = build_days(parse(), TODAY, 14, TZ)
    assert len(days) == 14
    assert days[0]["label"] == "Today" and days[1]["label"] == "Tomorrow"
    assert days[0]["short"] == "Sat, Dec 19"
    # All-day first, excluded title (any case) and UID are gone, comma unescaped.
    # UTC 06:00 on the 20th is 10 PM on the 19th in Los Angeles.
    assert titles(days[0]) == ["Trip", "Lunch, Linda", "UTC call"]
    assert days[0]["events"][2]["time"] == "10p"
    lunch = days[0]["events"][1]
    assert lunch["time"] == "11:30a" and lunch["range"] == "11:30a – 1p"
    assert lunch["location"] == "Cafe"
    # Multi-day all-day event ends before its DTEND date.
    assert titles(days[1]) == ["Trip"]
    assert titles(days[2]) == ["B-day: Earl"]
    # Weekly repeat (Fridays) expanded.
    fridays = [d for d in days if d["weekday"] == "Fri"]
    assert all("Lupe" in titles(d) for d in fridays) and len(fridays) == 2
    assert not any("MEDS" in t.upper() for d in days for t in titles(d))


def test_feed_keeps_old_data_on_failure(monkeypatch):
    monkeypatch.setattr(cf.cfg, "EXCLUDE_EVENT_UIDS", ["hidden-uid"])
    monkeypatch.setattr(cf.cfg, "EXCLUDE_EVENT_TITLES", ["meds"])
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        if calls["n"] > 1:
            raise OSError("down")
        return ICS

    feed = CalendarFeed("x", "America/Los_Angeles", fetch=fetch)
    assert feed.update()
    assert not feed.update()
    data = feed.as_json(today=TODAY)
    assert data["ok"] and data["stale"]
    assert titles(data["days"][0]) == ["Trip", "Lunch, Linda", "UTC call"]


def test_feed_not_loaded():
    feed = CalendarFeed("x", "America/Los_Angeles", fetch=lambda: "nope")
    feed.update()
    assert feed.as_json(today=TODAY)["ok"] is False


def test_loading_and_missing_url():
    feed = CalendarFeed("webcal://example.com/cal", "America/Los_Angeles", fetch=lambda: ICS)
    assert feed.url == "https://example.com/cal"
    assert feed.as_json(today=TODAY) == {"ok": False, "loading": True, "days": []}
    empty = CalendarFeed("", "America/Los_Angeles")
    assert "ICLOUD_URL" in empty.as_json(today=TODAY)["error"]


ALARM_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:withalarm
SUMMARY:Dentist
DTSTART;TZID=America/Los_Angeles:20261219T140000
DTEND;TZID=America/Los_Angeles:20261219T150000
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT1H
END:VALARM
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER;RELATED=END:PT0M
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:plain
SUMMARY:Lunch
DTSTART;TZID=America/Los_Angeles:20261219T120000
DTEND;TZID=America/Los_Angeles:20261219T130000
END:VEVENT
BEGIN:VEVENT
UID:allday
SUMMARY:Holiday
DTSTART;VALUE=DATE:20261219
DTEND;VALUE=DATE:20261220
END:VEVENT
BEGIN:VEVENT
UID:weekly
SUMMARY:Lupe
DTSTART;TZID=America/Los_Angeles:20261218T080000
DTEND;TZID=America/Los_Angeles:20261218T090000
RRULE:FREQ=DAILY
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT30M
END:VALARM
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


def test_alerts():
    cal = icalendar.Calendar.from_ical(clean_ics(ALARM_ICS))
    days = build_days(cal, TODAY, 2, TZ, alert_minutes=15)
    ev = {e["uid"]: e for e in days[0]["events"]}
    assert ev["withalarm"]["alerts"] == ["2026-12-19T13:00:00-08:00", "2026-12-19T15:00:00-08:00"]
    assert ev["plain"]["alerts"] == ["2026-12-19T11:45:00-08:00"]
    assert ev["allday"]["alerts"] == []
    # Repeating event: alarm applies to each occurrence.
    assert ev["weekly"]["alerts"] == ["2026-12-19T07:30:00-08:00"]
    tomorrow = {e["uid"]: e for e in days[1]["events"]}
    assert tomorrow["weekly"]["alerts"] == ["2026-12-20T07:30:00-08:00"]
    # Default off
    days = build_days(cal, TODAY, 1, TZ, alert_minutes=0)
    assert {e["uid"]: e["alerts"] for e in days[0]["events"]}["plain"] == []
