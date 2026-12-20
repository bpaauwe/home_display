"""iCloud calendar: download, filter, expand repeats, and serve small JSON.

The browser never sees the 1.5 MB iCal feed. It gets one JSON document
with the next few weeks, repeats already worked out.
"""

import datetime as dt
import logging
import re
import threading
import time

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python 3.8 (Synology DSM 7's python3)
    from backports.zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
import requests

from . import display_config as cfg

log = logging.getLogger(__name__)

MAX_NOTES = 600


def clean_ics(text):
    """Fix the parts of Apple's feed that trip up parsers."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n[ \t]", "", text)  # unfold continuation lines
    text = re.sub(r"(?im)^X-APPLE-STRUCTURED-LOCATION[^\n]*\n?", "", text)
    return text


def filter_events(cal, exclude_uids, exclude_titles):
    """Remove excluded VEVENTs from a parsed calendar, in place."""
    uids = {u.strip() for u in exclude_uids if u.strip()}
    titles = {t.strip().casefold() for t in exclude_titles if t.strip()}
    if not uids and not titles:
        return cal
    keep = []
    for comp in cal.subcomponents:
        if comp.name == "VEVENT":
            uid = str(comp.get("UID", "")).strip()
            title = str(comp.get("SUMMARY", "")).strip().casefold()
            if uid in uids or title in titles:
                continue
        keep.append(comp)
    cal.subcomponents[:] = keep
    return cal


def fmt_time(t):
    """9:30 -> '9:30a', 22:00 -> '10p', 12:00 -> '12p'."""
    hour = t.hour % 12 or 12
    suffix = "a" if t.hour < 12 else "p"
    if t.minute:
        return f"{hour}:{t.minute:02d}{suffix}"
    return f"{hour}{suffix}"


def _to_local(value, tz):
    """Return (datetime in tz, is_all_day) for a DTSTART/DTEND value."""
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=tz), False
        return value.astimezone(tz), False
    # A plain date: all-day event.
    return dt.datetime.combine(value, dt.time(), tzinfo=tz), True


def day_label(day, today):
    delta = (day - today).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Tomorrow"
    return day.strftime("%A")


def alert_times(ev, s, e, all_day, tz, default_minutes):
    """When to pop up an alert for one occurrence, as aware datetimes.

    Uses the event's own VALARMs when the feed has them (a private CalDAV
    feed does; iCloud's public share link strips them). Otherwise timed
    events get one alert `default_minutes` before they start.
    """
    times = []
    for alarm in ev.walk("VALARM"):
        trig = alarm.get("TRIGGER")
        if trig is None:
            continue
        value = trig.dt
        if isinstance(value, dt.timedelta):
            related = str(trig.params.get("RELATED", "START")).upper()
            times.append((e if related == "END" else s) + value)
        elif isinstance(value, dt.datetime):
            times.append(_to_local(value, tz)[0])
    if not times and not all_day and default_minutes:
        times.append(s - dt.timedelta(minutes=default_minutes))
    return sorted({t.isoformat() for t in times})


def build_days(cal, today, num_days, tz, alert_minutes=None):
    """Expand the calendar into a list of days with their events."""
    if alert_minutes is None:
        alert_minutes = cfg.ALERT_MINUTES_BEFORE
    start = dt.datetime.combine(today, dt.time(), tzinfo=tz)
    end = start + dt.timedelta(days=num_days)
    days = {}
    for i in range(num_days):
        d = today + dt.timedelta(days=i)
        days[d] = {
            "date": d.isoformat(),
            "label": day_label(d, today),
            "weekday": d.strftime("%a"),
            "short": f"{d.strftime('%a')}, {d.strftime('%b')} {d.day}",
            "events": [],
        }

    for ev in recurring_ical_events.of(cal).between(start, end):
        dtstart = ev.get("DTSTART")
        if dtstart is None:
            continue
        s, all_day = _to_local(dtstart.dt, tz)
        dtend = ev.get("DTEND")
        if dtend is not None:
            e, _ = _to_local(dtend.dt, tz)
        elif ev.get("DURATION") is not None:
            e = s + ev.get("DURATION").dt
        else:
            e = s + (dt.timedelta(days=1) if all_day else dt.timedelta())

        title = str(ev.get("SUMMARY", "")).strip() or "(no title)"
        location = str(ev.get("LOCATION", "")).strip()
        notes = str(ev.get("DESCRIPTION", "")).strip()[:MAX_NOTES]
        uid = str(ev.get("UID", "")).strip()
        alerts = alert_times(ev, s, e, all_day, tz, alert_minutes)

        # The days this event touches (an end exactly at midnight doesn't count).
        first = max(s.date(), today)
        last_moment = e - dt.timedelta(microseconds=1) if e > s else s
        last = min(last_moment.date(), today + dt.timedelta(days=num_days - 1))
        d = first
        while d <= last:
            if d in days:
                if all_day:
                    time_text = "All day"
                elif d == s.date():
                    time_text = fmt_time(s)
                else:
                    time_text = "cont."
                days[d]["events"].append({
                    "title": title,
                    "time": time_text,
                    "all_day": all_day,
                    "start": s.isoformat(),
                    "end": e.isoformat(),
                    "range": "" if all_day else f"{fmt_time(s)} – {fmt_time(e)}",
                    "location": location,
                    "notes": notes,
                    "uid": uid,
                    # Only the first day of a multi-day event carries alerts.
                    "alerts": alerts if d == first else [],
                    "_sort": (0 if all_day or d != s.date() else 1, s.isoformat(), title.casefold()),
                })
            d += dt.timedelta(days=1)

    out = []
    for d in sorted(days):
        day = days[d]
        day["events"].sort(key=lambda x: x["_sort"])
        for x in day["events"]:
            del x["_sort"]
        out.append(day)
    return out


class CalendarFeed:
    def __init__(self, url, tz_name, refresh=None, num_days=None, fetch=None):
        url = (url or "").strip()
        if url.startswith("webcal://"):
            url = "https://" + url[len("webcal://"):]
        self.url = url
        self.tz = ZoneInfo(tz_name)
        self.refresh = refresh or cfg.CALENDAR_REFRESH_SECONDS
        self.num_days = num_days or cfg.CALENDAR_DAYS
        self._fetch = fetch or self._http_fetch
        self._lock = threading.Lock()
        self._cal = None
        self._fetched_at = None
        self._error = None if url else "ICLOUD_URL is not set in .env"
        self._cache = None  # (date, days)
        self._thread = None

    def _http_fetch(self):
        r = requests.get(
            self.url,
            timeout=30,
            headers={"User-Agent": "home-display/1.0"},
        )
        r.raise_for_status()
        return r.text

    def update(self):
        """Download and parse the calendar now. Keeps old data on failure."""
        started = time.monotonic()
        try:
            text = self._fetch()
            if "BEGIN:VCALENDAR" not in text:
                raise ValueError("not an iCalendar feed")
            cal = icalendar.Calendar.from_ical(clean_ics(text))
            filter_events(cal, cfg.EXCLUDE_EVENT_UIDS, cfg.EXCLUDE_EVENT_TITLES)
        except Exception as e:
            log.warning("Calendar update failed: %s", e)
            with self._lock:
                self._error = str(e)
            return False
        with self._lock:
            self._cal = cal
            self._fetched_at = dt.datetime.now(self.tz)
            self._error = None
            self._cache = None
        log.info("Calendar updated in %.1fs", time.monotonic() - started)
        return True

    def start(self):
        if self._thread or not self.url:
            return
        self._thread = threading.Thread(target=self._run, name="calendar", daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            self.update()
            time.sleep(self.refresh)

    def as_json(self, today=None):
        today = today or dt.datetime.now(self.tz).date()
        with self._lock:
            cal, fetched_at, error, cache = self._cal, self._fetched_at, self._error, self._cache
        if cal is None:
            if error:
                return {"ok": False, "error": error, "days": []}
            return {"ok": False, "loading": True, "days": []}
        if cache and cache[0] == today:
            days = cache[1]
        else:
            days = build_days(cal, today, self.num_days, self.tz)
            with self._lock:
                if self._cal is cal:
                    self._cache = (today, days)
        return {
            "ok": True,
            "updated": fetched_at.isoformat(),
            "updated_text": fmt_time(fetched_at),
            "stale": error is not None,
            "days": days,
        }
