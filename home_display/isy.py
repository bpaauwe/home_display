"""Connection to the ISY / IoX controller.

One background thread keeps a single websocket subscription open, parses
the XML events, and stores only the values listed in display_config.NODES.
The same class sends thermostat commands through the ISY REST API.
"""

import base64
import logging
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests
import websocket

from . import display_config as cfg

log = logging.getLogger(__name__)

# Insteon thermostat values for CLIMD (mode) and CLIFS (fan).
MODES = {"off": 0, "heat": 1, "cool": 2, "auto": 3}
FANS = {"on": 7, "auto": 8}

# Setpoint limits, in degrees.
SETPOINT_MIN = 45
SETPOINT_MAX = 92

# EPA AQI breakpoints: (upper limit, color)
AQI_COLORS = [
    (50, "#00e400"),
    (100, "#ffff00"),
    (150, "#ff7e00"),
    (200, "#ff0000"),
    (300, "#8f3f97"),
    (float("inf"), "#7e0023"),
]


def aqi_color(aqi):
    for limit, color in AQI_COLORS:
        if aqi <= limit:
            return color
    return None


def make_value(raw, uom="", prec=0, formatted=""):
    """Build the dict stored for one ISY value."""
    try:
        prec = int(prec or 0)
    except ValueError:
        prec = 0
    try:
        number = float(raw)
        if uom == "101":  # half degrees (Insteon thermostat setpoints)
            number /= 2
        elif prec:
            number /= 10 ** prec
    except (TypeError, ValueError):
        number = None
    return {
        "value": number,
        "text": formatted or (str(raw) if raw is not None else ""),
        "raw": raw,
        "uom": uom or "",
        "prec": prec,
    }


def parse_event(xml_text):
    """Return (node, control, value-dict) from an ISY <Event>, or None."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    if root.tag != "Event":
        return None
    control = (root.findtext("control") or "").strip()
    node = (root.findtext("node") or "").strip()
    if not node or not control or control.startswith("_"):
        return None
    action = root.find("action")
    raw = action.text.strip() if action is not None and action.text else None
    uom = action.get("uom", "") if action is not None else ""
    prec = action.get("prec", 0) if action is not None else 0
    fmt = (root.findtext("fmtAct") or "").strip()
    return node, control, make_value(raw, uom, prec, fmt)


def parse_node_properties(xml_text):
    """Return {control: value-dict} from /rest/nodes/<addr> or /rest/status/<addr>."""
    out = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for prop in root.iter("property"):
        control = prop.get("id")
        if not control:
            continue
        out[control] = make_value(
            prop.get("value"), prop.get("uom", ""), prop.get("prec", 0), prop.get("formatted", "")
        )
    return out


class IsyClient:
    def __init__(self, store, base_url, user="", password="", verify_tls=True):
        self.store = store
        self.base_url = base_url.rstrip("/")
        self.user = user
        self.password = password
        self.verify_tls = verify_tls
        self._lookup = {}
        for node, control, key in cfg.NODES:
            self._lookup.setdefault((node, control), []).append(key)
        self._nodes = sorted({node for node, _, _ in cfg.NODES})
        self._thread = None
        self._stop = threading.Event()
        self._ws = None
        self.session = requests.Session()
        if user:
            self.session.auth = (user, password)
        self.session.verify = verify_tls

    # ---- values -------------------------------------------------------

    def apply(self, node, control, value):
        """Store a value if the display uses it. Returns the keys changed."""
        keys = self._lookup.get((node, control))
        if not keys:
            return {}
        changes = {key: value for key in keys}
        if control == "AQI" and value["value"] is not None:
            changes["aqi_color"] = aqi_color(value["value"])
        if control == "GV13" and value["value"] is not None:
            idx = int(value["value"])
            icons = cfg.CONDITION_ICONS
            for key in keys:
                changes[key + "_icon"] = icons[idx] if 0 <= idx < len(icons) else icons[-1]
        return self.store.update(changes)

    def handle_message(self, text):
        parsed = parse_event(text)
        if parsed:
            self.apply(*parsed)

    def load_initial(self):
        """Read current values over REST so the page is full right away."""
        for node in self._nodes:
            try:
                r = self.session.get(f"{self.base_url}/rest/nodes/{quote(node)}", timeout=10)
                r.raise_for_status()
            except requests.RequestException as e:
                log.warning("ISY: could not read node %s: %s", node, e)
                continue
            for control, value in parse_node_properties(r.text).items():
                self.apply(node, control, value)

    # ---- websocket ----------------------------------------------------

    def ws_url(self):
        url = self.base_url
        if url.startswith("https://"):
            url = "wss://" + url[len("https://"):]
        elif url.startswith("http://"):
            url = "ws://" + url[len("http://"):]
        return url + "/rest/subscribe"

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="isy", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._ws:
            self._ws.close()

    def _run(self):
        attempts = 0
        while not self._stop.is_set():
            try:
                self.load_initial()
            except Exception:  # never let the thread die
                log.exception("ISY: initial load failed")
            started = time.monotonic()
            self._connect_once()
            self.store.update({"isy_connected": False})
            if self._stop.is_set():
                break
            # Reset the backoff after a connection that lasted a while.
            if time.monotonic() - started > 60:
                attempts = 0
            delay = min(2 ** attempts, 60)
            attempts += 1
            log.info("ISY: reconnecting in %ss", delay)
            self._stop.wait(delay)

    def _connect_once(self):
        headers = []
        if self.user:
            token = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
            headers.append(f"Authorization: Basic {token}")

        def on_open(ws):
            log.info("ISY: websocket connected")
            self.store.update({"isy_connected": True})

        def on_message(ws, message):
            try:
                self.handle_message(message)
            except Exception:
                log.exception("ISY: bad event")

        def on_error(ws, error):
            log.warning("ISY: websocket error: %s", error)

        self._ws = websocket.WebSocketApp(
            self.ws_url(),
            header=headers,
            subprotocols=["ISYSUB"],
            on_open=on_open,
            on_message=on_message,
            on_error=on_error,
        )
        sslopt = None if self.verify_tls else {"cert_reqs": 0}
        self._ws.run_forever(
            origin="com.universal-devices.websockets.isy",
            ping_interval=60,
            ping_timeout=20,
            sslopt=sslopt,
        )

    # ---- thermostat commands -------------------------------------------

    def _command(self, control, value):
        url = f"{self.base_url}/rest/nodes/{quote(cfg.THERMOSTAT)}/cmd/{control}/{value}"
        r = self.session.get(url, timeout=10)
        r.raise_for_status()
        # The ISY answers 200 with <RestResponse succeeded="false"> on failure.
        if 'succeeded="false"' in r.text:
            raise RuntimeError(f"ISY refused {control}={value}")

    def set_mode(self, mode):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        self._command("CLIMD", MODES[mode])

    def set_fan(self, fan):
        if fan not in FANS:
            raise ValueError(f"unknown fan setting {fan!r}")
        self._command("CLIFS", FANS[fan])

    def change_setpoint(self, which, delta):
        """Move the heat or cool setpoint by `delta` degrees (usually +1/-1)."""
        if which not in ("heat", "cool"):
            raise ValueError("which must be heat or cool")
        key = f"{which}_setpoint"
        current = self.store.get(key)
        if not current or current.get("raw") is None or current.get("value") is None:
            raise RuntimeError(f"{which} setpoint not known yet")
        target = current["value"] + delta
        if not SETPOINT_MIN <= target <= SETPOINT_MAX:
            raise ValueError(f"setpoint {target} out of range")
        # Send in the same units the ISY reports, so this works whether the
        # thermostat uses whole degrees, tenths, or Insteon half degrees.
        if current.get("uom") == "101":
            step = 2
        else:
            step = 10 ** int(current.get("prec") or 0)
        new_raw = int(round(float(current["raw"]) + delta * step))
        control = "CLISPH" if which == "heat" else "CLISPC"
        self._command(control, new_raw)
        return target
