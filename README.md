# My Home Display

A small Flask app that drives the wall display. The browser only shows
values that the server has already prepared:

- **ISY:** the server keeps one websocket to the ISY/IoX, tracks only the
  values listed in `home_display/display_config.py`, and pushes changes to
  the page with Server-Sent Events. Current values are read over REST at
  startup, so the page is full as soon as it loads.
- **Calendar:** the server downloads the iCloud feed every 5 minutes, drops
  excluded events (by UID or exact title), expands repeating events, and
  serves the next 14 days as a few KB of JSON. No FullCalendar or ical.js.
- **Thermostat:** mode, fan and setpoint changes go through the server to
  the ISY REST API, so the browser never needs ISY credentials.

## Screens

- **Main:** inside temperature, humidity and setpoint (tap for thermostat
  controls), clock and date, outside conditions, today plus the next busy
  days (tap for 14 days), and the 5-day forecast.
- **14 days:** a two-week grid starting today. Tap an event for details.
- **Thermostat:** heat/cool setpoints with +/-, mode and fan.

- **Event alerts:** at an event's alert time a pop-up shows the event and
  a countdown until it's tapped or the event ends. iCloud's share link
  doesn't include the alerts set on events, so timed events alert
  `ALERT_MINUTES_BEFORE` minutes ahead (15 by default, 0 turns it off) in
  `display_config.py`. Events that do carry alerts use those instead.

Both full-screen views go back to the main screen after 90 seconds idle.
The page is drawn at 1366 x 768 and scaled to fit the screen. A small dot in
the bottom-right corner is green when connected, orange when the ISY is
down, and red when the display can't reach this server. The page reloads
itself at 3 AM.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then fill in ISY and iCloud settings
.venv/bin/python3 main.py      # same as: .venv/bin/gunicorn -c gunicorn.conf.py wsgi:app
```

Open `http://<server>:8000/` on the display.

Copy the weather icons (`sunny.png`, `rain.png`, ...) from the old
`weather_icons/WeatherIcons/` folder into `home_display/static/weather/`, or
set `WEATHER_ICON_URL` in `.env` to where they are served now.

To try the page without an ISY or iCloud, run with sample data:

```sh
DEMO=1 .venv/bin/gunicorn -c gunicorn.conf.py wsgi:app
```

### Synology NAS (Task Scheduler)

1. Enable SSH. The built-in `python3` (3.8 on DSM 7) works, as does the
   Python 3.9+ package from Package Center.
2. Copy or clone this repo to the NAS, for example
   `/volume1/apps/home_display`, then over SSH:
   ```sh
   cd /volume1/apps/home_display
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env   # fill in ISY and iCloud settings
   .venv/bin/python3 main.py   # test, then Ctrl+C
   ```
3. Control Panel › Task Scheduler › Create › Triggered Task › User-defined
   script. Event: **Boot-up**. User: your account (not root). Script:
   ```sh
   cd /volume1/apps/home_display && .venv/bin/python3 main.py >> display.log 2>&1
   ```
4. Run the task once, then open `http://<nas>:8000/` on the display. Set
   `PORT=` in `.env` if 8000 is taken.

To update: `git pull`, then stop the old process
(`pkill -f home_display/main.py`) and run the task again.

### Running as a service

- **systemd:** see `deploy/home-display.service`.
- **Docker:** `docker build -t home-display .` then
  `docker run -d --restart unless-stopped --env-file .env -p 8000:8000 home-display`.

Keep gunicorn at **one worker** (the default in `gunicorn.conf.py`). Each
worker would open its own ISY websocket. Threads handle the page and the
SSE streams.

## Configuration

- `.env` (not committed): `ISY_URL`, `ISY_USER`, `ISY_PASSWORD`,
  `ICLOUD_URL`, `TIMEZONE`. See `.env.example`.
- `home_display/display_config.py`: which ISY node/control feeds each value,
  weather icon names, calendar exclusions, refresh interval, days shown.

## API

| Path | What it returns |
| --- | --- |
| `GET /api/state` | All tracked values as JSON |
| `GET /api/events` | SSE stream: a `snapshot` event, then changed values |
| `GET /api/calendar` | The next 14 days with events, each with its alert times |
| `POST /api/thermostat` | `{"action":"mode","value":"heat"}`, `{"action":"fan","value":"auto"}`, `{"action":"heat","delta":1}` |
| `GET /healthz` | Liveness and ISY connection state |

## Tests

```sh
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```
