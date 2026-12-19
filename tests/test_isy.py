from home_display.isy import IsyClient, aqi_color, make_value, parse_event, parse_node_properties
from home_display.state import StateStore

T = "14 84 68 1"


def event(node, control, raw, uom="17", prec="0", fmt=""):
    return (f'<?xml version="1.0"?><Event seqnum="1" sid="uuid:1"><control>{control}</control>'
            f'<action uom="{uom}" prec="{prec}">{raw}</action><node>{node}</node>'
            f'<eventInfo></eventInfo><fmtAct>{fmt}</fmtAct></Event>')


def client():
    return IsyClient(StateStore(), "http://isy.local:8080", "admin", "pw")


def test_parse_event_and_precision():
    node, control, v = parse_event(event("n002_240018", "CLITEMP", "5364", prec="2", fmt="53.64°F"))
    assert (node, control) == ("n002_240018", "CLITEMP")
    assert v["value"] == 53.64 and v["text"] == "53.64°F"


def test_half_degree_setpoint():
    _, _, v = parse_event(event(T, "CLISPH", "136", uom="101", fmt="68°"))
    assert v["value"] == 68


def test_ignores_system_and_unknown():
    assert parse_event("<Event><control>_1</control><node></node></Event>") is None
    assert parse_event("not xml") is None
    c = client()
    c.handle_message(event("n999", "ST", "1"))
    assert c.store.snapshot() == {}


def test_only_changes_are_published():
    c = client()
    q = c.store.subscribe()
    c.handle_message(event(T, "ST", "710", prec="1", fmt="71.0°"))
    assert q.get_nowait()["inside_temp"]["value"] == 71.0
    c.handle_message(event(T, "ST", "710", prec="1", fmt="71.0°"))
    assert q.empty()


def test_shared_key_and_extras():
    c = client()
    c.handle_message(event("n002_20320", "CLITEMP", "500", prec="1"))
    c.handle_message(event("n022_local_162", "AQI", "104", fmt="104"))
    c.handle_message(event("n002_forecast_2", "GV13", "7"))
    s = c.store.snapshot()
    assert s["outside_temp"]["value"] == 50.0
    assert s["aqi_color"] == "#ff7e00"
    assert s["fc2_cond_icon"] == "tstorms.png"


def test_aqi_color():
    assert aqi_color(12) == "#00e400"
    assert aqi_color(73) == "#ffff00"
    assert aqi_color(350) == "#7e0023"


def test_node_properties():
    xml = ('<nodeInfo><node><address>14 84 68 1</address>'
           '<property id="ST" value="142" formatted="71°" uom="101"/></node>'
           '<properties><property id="CLIHUM" value="27" formatted="27%" uom="22"/></properties></nodeInfo>')
    props = parse_node_properties(xml)
    assert props["ST"]["value"] == 71 and props["CLIHUM"]["text"] == "27%"


def test_ws_url():
    assert client().ws_url() == "ws://isy.local:8080/rest/subscribe"
    assert IsyClient(StateStore(), "https://x/").ws_url() == "wss://x/rest/subscribe"


def test_setpoint_commands(monkeypatch):
    c = client()
    sent = []
    monkeypatch.setattr(c, "_command", lambda ctl, val: sent.append((ctl, val)))
    c.handle_message(event(T, "CLISPH", "136", uom="101"))   # 68° in half degrees
    c.handle_message(event(T, "CLISPC", "780", prec="1"))    # 78.0° in tenths
    assert c.change_setpoint("heat", 1) == 69
    assert c.change_setpoint("cool", -1) == 77
    c.set_mode("cool")
    c.set_fan("on")
    assert sent == [("CLISPH", 138), ("CLISPC", 770), ("CLIMD", 2), ("CLIFS", 7)]


def test_setpoint_limits(monkeypatch):
    c = client()
    monkeypatch.setattr(c, "_command", lambda *a: None)
    import pytest
    with pytest.raises(RuntimeError):
        c.change_setpoint("heat", 1)          # not known yet
    c.handle_message(event(T, "CLISPH", "92"))
    with pytest.raises(ValueError):
        c.change_setpoint("heat", 1)
