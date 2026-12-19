import json

from home_display import create_app


def app(**env):
    base = {"NO_BACKGROUND": "1", "TIMEZONE": "America/Los_Angeles"}
    base.update(env)
    return create_app(base)


def test_index_and_state():
    c = app().test_client()
    r = c.get("/")
    assert r.status_code == 200 and b"Next 14 days" in r.data
    assert c.get("/api/state").get_json() == {"isy_connected": False}


def test_calendar_not_loaded():
    c = app().test_client()
    assert c.get("/api/calendar").get_json()["ok"] is False


def test_thermostat_without_isy():
    c = app().test_client()
    r = c.post("/api/thermostat", json={"action": "mode", "value": "heat"})
    assert r.status_code == 503


def test_thermostat_validation(monkeypatch):
    a = app(ISY_URL="http://isy.local")
    isy = a.extensions["isy"]
    sent = []
    monkeypatch.setattr(isy, "_command", lambda ctl, val: sent.append((ctl, val)))
    c = a.test_client()
    assert c.post("/api/thermostat", json={"action": "mode", "value": "heat"}).get_json()["ok"]
    assert c.post("/api/thermostat", json={"action": "mode", "value": "turbo"}).status_code == 400
    assert c.post("/api/thermostat", json={"action": "heat", "delta": 5}).status_code == 400
    assert c.post("/api/thermostat", json={"action": "heat", "delta": 1}).status_code == 502  # no setpoint yet
    assert sent == [("CLIMD", 1)]


def test_sse_snapshot_then_changes():
    a = app()
    store = a.extensions["store"]
    resp = a.test_client().get("/api/events", buffered=False)
    chunks = resp.response
    assert next(chunks).startswith(b"retry:")
    snap = next(chunks).decode()
    assert snap.startswith("event: snapshot") and '"isy_connected": false' in snap
    store.update({"x": 1})
    assert json.loads(next(chunks).decode()[6:]) == {"x": 1}
    resp.close()


def test_demo_mode():
    a = app(DEMO="1")
    a.extensions["calendar"].update()
    a.extensions["isy"].apply.__self__  # exists
    data = a.test_client().get("/api/calendar").get_json()
    assert data["ok"] and data["days"][0]["label"] == "Today"
    assert not any(e["title"] == "Meds" for d in data["days"] for e in d["events"])
