"""What the display shows.

Edit this file to change which ISY nodes feed the display or which
calendar events are hidden. Secrets (ISY password, iCloud link) live in
.env instead, see .env.example.
"""

# ---------------------------------------------------------------------------
# ISY values
# ---------------------------------------------------------------------------
# Each entry maps an ISY (node address, control) pair to a key the page
# uses. Several entries may share a key; the latest update wins (this is
# how the Tempest and the older Sky/Air stations both feed "outside_temp").
#
# Only these values are tracked. Every other ISY event is ignored.

THERMOSTAT = "14 84 68 1"

NODES = [
    # Thermostat
    (THERMOSTAT, "ST", "inside_temp"),
    (THERMOSTAT, "CLIHUM", "inside_humidity"),
    (THERMOSTAT, "CLIMD", "thermostat_mode"),
    (THERMOSTAT, "CLISPH", "heat_setpoint"),
    (THERMOSTAT, "CLISPC", "cool_setpoint"),
    (THERMOSTAT, "CLIFS", "fan_mode"),
    (THERMOSTAT, "CLIHCS", "heat_cool_state"),

    # WeatherFlow: 240018 = Tempest
    ("n002_240018", "CLITEMP", "outside_temp"),
    ("n002_240018", "CLIHUM", "outside_humidity"),
    ("n002_240018", "UV", "uv"),
    ("n002_240018", "RAINRT", "rain_rate"),
    # WeatherFlow: 13113 = Sky, 20320 = Air
    ("n002_13113", "UV", "uv"),
    ("n002_13113", "RAINRT", "rain_rate"),
    ("n002_20320", "CLITEMP", "outside_temp"),
    ("n002_20320", "CLIHUM", "outside_humidity"),

    # PurpleAir
    ("n022_local_162", "AQI", "aqi"),
]

# WeatherFlow forecast nodes: day 0 = today ... day 4.
FORECAST_DAYS = 5
for _day in range(FORECAST_DAYS):
    _node = f"n002_forecast_{_day}"
    NODES += [
        (_node, "ST", f"fc{_day}_day"),
        (_node, "GV0", f"fc{_day}_high"),
        (_node, "GV1", f"fc{_day}_low"),
        (_node, "POP", f"fc{_day}_pop"),
        (_node, "GV13", f"fc{_day}_cond"),
    ]

# Weather condition icons, indexed by the forecast GV13 value.
CONDITION_ICONS = [
    "sunny.png",
    "rain.png",
    "chancerain.png",
    "snow.png",
    "chancesnow.png",
    "sleet.png",
    "chancesleat.png",
    "tstorms.png",
    "chancetstorm.png",
    "wind.png",
    "hazy.png",
    "cloudy.png",
    "partly-cloudy.png",
    "chancerain.png",
    "unknown.png",
]

# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
# Events are removed if their UID is listed (this also removes every
# occurrence of a repeating event) or their title matches exactly,
# ignoring upper/lower case and surrounding spaces.

EXCLUDE_EVENT_UIDS = [
]

EXCLUDE_EVENT_TITLES = [
    "Meds",
]

# How often to re-download the iCloud calendar, in seconds.
CALENDAR_REFRESH_SECONDS = 300

# How many days ahead (including today) the calendar API covers.
CALENDAR_DAYS = 14

# Event alerts: a pop-up on the display at the alert time; tap to dismiss.
# iCloud's public share link doesn't include the alerts you set on events,
# so timed events get one alert this many minutes before they start.
# Set to 0 to turn default alerts off (events that carry their own alerts
# still pop up). All-day events only alert if they carry their own alert.
ALERT_MINUTES_BEFORE = 15
