"""Demo data so the page can be tried without an ISY or iCloud (DEMO=1)."""

import datetime as dt
import random
import threading
import time

from . import display_config as cfg
from .isy import FANS, MODES, IsyClient, make_value

T = cfg.THERMOSTAT


def _initial_events():
    ev = [
        (T, "ST", make_value("142", "101", 0, "71°")),
        (T, "CLIHUM", make_value("27", "22", 0, "27%")),
        (T, "CLIMD", make_value("1", "98", 0, "Heat")),
        (T, "CLISPH", make_value("136", "101", 0, "68°")),
        (T, "CLISPC", make_value("156", "101", 0, "78°")),
        (T, "CLIFS", make_value("8", "99", 0, "Auto")),
        (T, "CLIHCS", make_value("1", "66", 0, "Heating")),
        ("n002_240018", "CLITEMP", make_value("5364", "17", 2, "53.64°F")),
        ("n002_240018", "CLIHUM", make_value("7383", "22", 2, "73.83%")),
        ("n002_240018", "UV", make_value("123", "71", 2, "1.23")),
        ("n002_240018", "RAINRT", make_value("0", "24", 0, "0 in/hr")),
        ("n022_local_162", "AQI", make_value("104", "56", 0, "104")),
    ]
    forecast = [
        ("Today", 554, 464, 0, 12),
        ("Sunday", 536, 446, 80, 7),
        ("Monday", 428, 356, 40, 1),
        ("Tuesday", 428, 302, 0, 0),
        ("Wednesday", 428, 302, 0, 12),
    ]
    for i, (day, hi, lo, pop, cond) in enumerate(forecast):
        node = f"n002_forecast_{i}"
        ev += [
            (node, "ST", make_value("0", "", 0, day)),
            (node, "GV0", make_value(str(hi), "17", 1, f"{hi / 10:.1f}°F")),
            (node, "GV1", make_value(str(lo), "17", 1, f"{lo / 10:.1f}°F")),
            (node, "POP", make_value(str(pop), "51", 0, f"{pop}%")),
            (node, "GV13", make_value(str(cond), "25", 0, "")),
        ]
    return ev


class DemoIsy(IsyClient):
    def __init__(self, store):
        super().__init__(store, "http://demo")

    def start(self):
        for event in _initial_events():
            self.apply(*event)
        self.store.update({"isy_connected": True})
        threading.Thread(target=self._wiggle, daemon=True).start()

    def _wiggle(self):
        while True:
            time.sleep(5)
            t = 53.5 + random.random()
            self.apply("n002_240018", "CLITEMP", make_value(str(round(t * 100)), "17", 2, f"{t:.2f}°F"))

    def _command(self, control, value):
        names = {
            "CLIMD": {v: k.title() for k, v in MODES.items()},
            "CLIFS": {v: k.title() for k, v in FANS.items()},
        }
        if control in names:
            self.apply(T, control, make_value(str(value), "", 0, names[control][value]))
        else:
            self.apply(T, control, make_value(str(value), "101", 0, f"{value / 2:g}°"))


def sample_ics():
    """A small calendar relative to today, with a repeat and an excluded event."""
    today = dt.date.today()

    def d(offset):
        return (today + dt.timedelta(days=offset)).strftime("%Y%m%d")

    events = [
        ("a1", "Lunch w/Linda", f"{d(0)}T113000", f"{d(0)}T130000", "Cafe Roma"),
        ("a2", "Haircuts", f"{d(0)}T173000", f"{d(0)}T183000", ""),
        ("a3", "Dinner w/Harts", f"{d(0)}T191500", f"{d(0)}T210000", "Their place"),
        ("b1", "Video call: Inez", f"{d(1)}T220000", f"{d(1)}T230000", ""),
        ("c1", "Cecy", f"{d(2)}T093000", f"{d(2)}T103000", ""),
        ("c2", "COVID shot", f"{d(2)}T113000", f"{d(2)}T120000", "CVS"),
        ("e1", "Burger Physical Therapy", f"{d(4)}T105000", f"{d(4)}T115000", ""),
        ("e2", "M&D over", f"{d(4)}T160000", f"{d(4)}T200000", ""),
        ("g1", "Service Center Appointment #2919352", f"{d(6)}T103000", f"{d(6)}T113000", ""),
        ("h1", "Porsche Club: New Year's Day Driving Tour", f"{d(9)}T090000", f"{d(9)}T150000", ""),
    ]
    # Starts in 10 minutes, so its 15-minute alert pops up right away.
    soon = dt.datetime.now().replace(second=0, microsecond=0) + dt.timedelta(minutes=10)
    events.append(("soon", "Call with the plumber", soon.strftime("%Y%m%dT%H%M%S"),
                   (soon + dt.timedelta(minutes=30)).strftime("%Y%m%dT%H%M%S"), "Phone"))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//demo//EN"]
    for uid, title, start, end, loc in events:
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{title}",
                  f"DTSTART:{start}", f"DTEND:{end}"]
        if loc:
            lines.append(f"LOCATION:{loc}")
        lines.append("END:VEVENT")
    lines += [
        "BEGIN:VEVENT", "UID:bday", "SUMMARY:B-day: Earl",
        f"DTSTART;VALUE=DATE:{d(3)}", f"DTEND;VALUE=DATE:{d(4)}", "END:VEVENT",
        "BEGIN:VEVENT", "UID:lupe", "SUMMARY:Lupe",
        f"DTSTART:{d(1)}T080000", f"DTEND:{d(1)}T090000", "RRULE:FREQ=WEEKLY;COUNT=4",
        "END:VEVENT",
        "BEGIN:VEVENT", "UID:meds", "SUMMARY:Meds",
        f"DTSTART:{d(0)}T080000", f"DTEND:{d(0)}T081500", "RRULE:FREQ=DAILY",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"
