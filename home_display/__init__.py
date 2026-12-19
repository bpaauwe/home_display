"""Home display: a Flask app that serves the wall display page."""

import json
import logging
import os
import queue

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from . import display_config as cfg
from .calendar_feed import CalendarFeed
from .isy import IsyClient
from .state import StateStore

KEEPALIVE_SECONDS = 15


def create_app(env=None):
    load_dotenv()
    env = dict(os.environ if env is None else env)
    logging.basicConfig(
        level=env.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    app = Flask(__name__)
    store = StateStore()
    tz_name = env.get("TIMEZONE", "America/Los_Angeles")
    demo = env.get("DEMO") == "1"

    if demo:
        from . import demo as demo_data
        calendar = CalendarFeed("demo", tz_name, fetch=demo_data.sample_ics)
        isy = demo_data.DemoIsy(store)
    else:
        calendar = CalendarFeed(env.get("ICLOUD_URL", ""), tz_name)
        isy = None
        if env.get("ISY_URL"):
            isy = IsyClient(
                store,
                env["ISY_URL"],
                env.get("ISY_USER", ""),
                env.get("ISY_PASSWORD", ""),
                verify_tls=env.get("ISY_VERIFY_TLS", "1") != "0",
            )

    store.update({"isy_connected": False})
    if not env.get("NO_BACKGROUND"):
        calendar.start()
        if isy:
            isy.start()

    app.extensions["store"] = store
    app.extensions["calendar"] = calendar
    app.extensions["isy"] = isy

    icon_url = env.get("WEATHER_ICON_URL", "/static/weather/")

    @app.get("/")
    def index():
        return render_template("index.html", icon_url=icon_url, forecast_days=cfg.FORECAST_DAYS)

    @app.get("/api/state")
    def api_state():
        return jsonify(store.snapshot())

    @app.get("/api/calendar")
    def api_calendar():
        resp = jsonify(calendar.as_json())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/events")
    def api_events():
        def stream():
            q = store.subscribe()
            try:
                yield "retry: 3000\n\n"
                yield f"event: snapshot\ndata: {json.dumps(store.snapshot())}\n\n"
                while True:
                    try:
                        changes = q.get(timeout=KEEPALIVE_SECONDS)
                    except queue.Empty:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(changes)}\n\n"
            finally:
                store.unsubscribe(q)

        return Response(
            stream_with_context(stream()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/thermostat")
    def api_thermostat():
        if not isy:
            return jsonify({"ok": False, "error": "ISY is not configured"}), 503
        body = request.get_json(silent=True) or {}
        action = body.get("action")
        try:
            if action == "mode":
                isy.set_mode(str(body.get("value")))
            elif action == "fan":
                isy.set_fan(str(body.get("value")))
            elif action in ("heat", "cool"):
                delta = int(body.get("delta", 0))
                if delta not in (-1, 1):
                    raise ValueError("delta must be 1 or -1")
                isy.change_setpoint(action, delta)
            else:
                raise ValueError(f"unknown action {action!r}")
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except Exception as e:
            app.logger.warning("Thermostat command failed: %s", e)
            return jsonify({"ok": False, "error": str(e)}), 502
        return jsonify({"ok": True})

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "isy_connected": bool(store.get("isy_connected"))})

    return app
