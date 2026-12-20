// Wall display: renders values pushed by the Flask server.
"use strict";

(function () {
  var CONF = window.DISPLAY || {};
  var STAGE_W = 1366, STAGE_H = 768;
  var OVERLAY_TIMEOUT = 90 * 1000;     // back to the main screen after 90 s idle
  var CAL_REFRESH = 5 * 60 * 1000;
  var state = {};
  var calendar = null;
  var lastSseOk = false;

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // Shrink an element's text (and its children's) until it fits its box.
  // Never grows past the CSS sizes.
  function fitText(e) {
    if (!e) return;
    var els = [e].concat(Array.prototype.slice.call(e.querySelectorAll("*")));
    els.forEach(function (x) { x.style.fontSize = ""; });
    if (e.scrollWidth <= e.clientWidth + 1) return;
    var base = els.map(function (x) { return parseFloat(getComputedStyle(x).fontSize); });
    var factor = 1;
    for (var i = 0; i < 30 && e.scrollWidth > e.clientWidth + 1; i++) {
      factor *= 0.95;
      els.forEach(function (x, k) { x.style.fontSize = (base[k] * factor) + "px"; });
    }
  }

  // Muted color for a temperature in °F: blue when cold, soft white when
  // mild, amber to coral when hot.
  var TEMP_COLORS = [
    [32, "#a8c8ff"],
    [50, "#7cc6ff"],
    [62, "#9fe3d0"],
    [78, "#e8ede6"],
    [88, "#ffd27a"],
    [98, "#ffb05c"],
    [Infinity, "#ff8a65"],
  ];
  function tempColor(f) {
    for (var i = 0; i < TEMP_COLORS.length; i++) {
      if (f <= TEMP_COLORS[i][0]) return TEMP_COLORS[i][1];
    }
    return "";
  }

  // ---------------- Scale the 1366 x 768 stage to the screen ----------------
  function fit() {
    var s = Math.min(window.innerWidth / STAGE_W, window.innerHeight / STAGE_H);
    $("#stage").style.transform = "scale(" + s + ")";
  }

  // ---------------- Clock ----------------
  var DATE_FMT = new Intl.DateTimeFormat("en-US", {weekday: "long", month: "long", day: "numeric"});
  var lastDate = "";
  function tick() {
    var d = new Date();
    var h = d.getHours() % 12 || 12;
    var m = d.getMinutes();
    var s = d.getSeconds();
    var t = h + ":" + (m < 10 ? "0" : "") + m;
    if ($("#time").textContent !== t) {
      $("#time").textContent = t;
      $("#ampm").textContent = d.getHours() < 12 ? "AM" : "PM";
      fitText($("#clock-row"));
    }
    var ds = DATE_FMT.format(d);
    if (ds !== lastDate) {
      if (lastDate) loadCalendar();   // new day: re-lay out the agenda
      lastDate = ds;
      $("#date").textContent = ds;
    }
    // Once a minute is enough to re-dim past events.
    if (s === 0 && calendar) renderAgenda();
    if (s % 5 === 0) checkAlerts(d);
    // Nightly reload clears anything a long-running browser accumulates.
    if (d.getHours() === 3 && m === 0 && s === 0) location.reload();
    setTimeout(tick, 1000 - (Date.now() % 1000) + 5);
  }

  // ---------------- ISY values ----------------
  function num(key) {
    var v = state[key];
    return v && typeof v.value === "number" ? v.value : null;
  }
  function text(key) {
    var v = state[key];
    return v && v.text ? v.text : "";
  }

  function render() {
    $all("[data-temp]").forEach(function (e) {
      var v = num(e.dataset.temp);
      e.textContent = v == null ? "--" : v.toFixed(+e.dataset.digits || 0) + "°";
    });
    $all("[data-number]").forEach(function (e) {
      var v = num(e.dataset.number);
      e.textContent = v == null ? "--" : v.toFixed(+e.dataset.digits || 0) + (e.dataset.suffix || "");
    });
    $all("[data-text]").forEach(function (e) {
      e.textContent = text(e.dataset.text) || (e.dataset.text === "heat_cool_state" ? "" : "--");
    });
    var aqiColor = state.aqi_color;
    $("#aqi").style.color = aqiColor || "";

    // Thermostat summary on the main screen
    var mode = modeName();
    var heat = num("heat_setpoint"), cool = num("cool_setpoint");
    var sum = $("#setpoint-summary");
    sum.textContent = "";
    if (mode === "heat" && heat != null) sum.appendChild(el("span", "heat", "Heat to " + heat.toFixed(0) + "°"));
    else if (mode === "cool" && cool != null) sum.appendChild(el("span", "cool", "Cool to " + cool.toFixed(0) + "°"));
    else if (mode === "auto" && heat != null && cool != null) {
      sum.appendChild(document.createTextNode("Auto "));
      sum.appendChild(el("span", "heat", heat.toFixed(0) + "°"));
      sum.appendChild(document.createTextNode("–"));
      sum.appendChild(el("span", "cool", cool.toFixed(0) + "°"));
    }
    else if (mode === "off") sum.textContent = "Off";
    else sum.textContent = mode ? text("thermostat_mode") : "--";
    var out = num("outside_temp");
    $("#outside .big-temp").style.color = out == null ? "" : tempColor(out);
    var rain = num("rain_rate");
    $("#rain-part").textContent = rain ? " · rain " + text("rain_rate") : "";
    $all("#top .fit").forEach(fitText);

    // Thermostat screen
    $all("[data-mode]").forEach(function (b) { b.classList.toggle("on", b.dataset.mode === mode); });
    var fan = /on/i.test(text("fan_mode")) ? "on" : (text("fan_mode") ? "auto" : "");
    $all("[data-fan]").forEach(function (b) { b.classList.toggle("on", b.dataset.fan === fan); });
    $('.setpoint[data-which="heat"]').classList.toggle("off", mode === "cool" || mode === "off");
    $('.setpoint[data-which="cool"]').classList.toggle("off", mode === "heat" || mode === "off");

    renderForecast();
    renderStatus();
  }

  function modeName() {
    var v = state.thermostat_mode;
    if (!v) return "";
    var byNum = {0: "off", 1: "heat", 2: "cool", 3: "auto"};
    if (typeof v.value === "number" && byNum[v.value]) return byNum[v.value];
    return (v.text || "").toLowerCase();
  }

  // ---------------- Forecast ----------------
  var forecastBuilt = false;
  function buildForecast() {
    var box = $("#forecast");
    for (var i = 0; i < (CONF.forecastDays || 5); i++) {
      var c = el("div", "fc");
      var img = el("img");
      img.alt = "";
      img.dataset.day = i;
      img.addEventListener("error", function () { this.classList.add("missing"); });
      img.addEventListener("load", function () { this.classList.remove("missing"); });
      c.appendChild(img);
      var txt = el("div", "fc-text");
      txt.appendChild(el("div", "fc-day"));
      txt.appendChild(el("div", "fc-temps"));
      txt.appendChild(el("div", "fc-rain"));
      c.appendChild(txt);
      box.appendChild(c);
    }
    forecastBuilt = true;
  }

  function renderForecast() {
    if (!forecastBuilt) buildForecast();
    $all("#forecast .fc").forEach(function (c, i) {
      var p = "fc" + i + "_";
      var day = i === 0 ? "Today" : i === 1 ? "Tomorrow" : text(p + "day") || "--";
      c.querySelector(".fc-day").textContent = day;
      var hi = num(p + "high"), lo = num(p + "low");
      var t = c.querySelector(".fc-temps");
      t.textContent = "";
      var hiEl = el("span", null, hi == null ? "--" : Math.round(hi) + "°");
      if (hi != null) hiEl.style.color = tempColor(hi);
      t.appendChild(hiEl);
      t.appendChild(el("span", "lo", " / " + (lo == null ? "--" : Math.round(lo) + "°")));
      var pop = num(p + "pop");
      var rainEl = c.querySelector(".fc-rain");
      rainEl.textContent = "Rain " + (pop == null ? "--" : Math.round(pop) + "%");
      rainEl.classList.toggle("wet", pop != null && pop >= 30);
      var icon = state[p + "cond_icon"];
      var src = icon ? CONF.iconUrl + icon : "";
      if (src && c.children[0].getAttribute("src") !== src) c.children[0].src = src;
    });
  }

  // ---------------- Server-Sent Events ----------------
  function connect() {
    var es = new EventSource("/api/events");
    es.addEventListener("snapshot", function (ev) {
      state = JSON.parse(ev.data);
      lastSseOk = true;
      render();
    });
    es.onmessage = function (ev) {
      var changes = JSON.parse(ev.data);
      for (var k in changes) state[k] = changes[k];
      render();
    };
    es.onerror = function () {
      lastSseOk = false;
      renderStatus();
    };
  }

  function renderStatus() {
    var dot = $("#status-dot");
    dot.className = !lastSseOk ? "bad" : (state.isy_connected ? "ok" : "warn");
    dot.title = !lastSseOk ? "Display server not reachable"
      : (state.isy_connected ? "Connected" : "ISY not connected");
  }

  // ---------------- Calendar ----------------
  var calRetry = null;
  function loadCalendar() {
    clearTimeout(calRetry);
    fetch("/api/calendar", {cache: "no-store"})
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data.ok) {
          // Still loading or failing: ask again soon instead of in 5 minutes.
          calRetry = setTimeout(loadCalendar, data.loading ? 3000 : 30000);
          if (calendar && calendar.ok) return;   // keep showing what we had
        }
        calendar = data;
        renderAgenda();
        if (!$("#calendar-view").hidden) renderCalendarGrid();
        checkAlerts(new Date());
      })
      .catch(function () { calRetry = setTimeout(loadCalendar, 30000); });
  }

  function isPast(ev, now) {
    return !ev.all_day && new Date(ev.end) < now;
  }

  function overflows(box) {
    return box.scrollHeight > box.clientHeight + 1;
  }

  function todayEvent(ev, now) {
    var row = el("div", "t-ev" + (isPast(ev, now) ? " past" : "") + (ev.all_day ? " all-day" : ""));
    row.appendChild(el("div", "t", ev.time));
    var what = el("div", "what");
    what.appendChild(el("div", "title", ev.title));
    if (ev.location) what.appendChild(el("div", "where", ev.location));
    row.appendChild(what);
    return row;
  }

  function nextDay(day) {
    var box = el("div", "n-day");
    var head = el("div", "n-day-head");
    head.appendChild(el("div", "n-day-label", day.label));
    head.appendChild(el("div", "n-day-date", day.short));
    box.appendChild(head);
    var list = el("div", "n-events");
    day.events.forEach(function (ev) {
      var row = el("div", "n-ev" + (ev.all_day ? " all-day" : ""));
      row.appendChild(el("span", "t", ev.time));
      row.appendChild(document.createTextNode(ev.title));
      list.appendChild(row);
    });
    box.appendChild(list);
    return box;
  }

  // Layout A: today in a box on the left, the next days that have events
  // on the right, as many as fit.
  function renderAgenda() {
    var list = $("#today-events");
    var next = $("#next-days");
    list.textContent = "";
    next.textContent = "";
    if (!calendar || !calendar.days || !calendar.days.length) {
      list.appendChild(el("div", "a-none", calendar && calendar.error ? "Calendar unavailable: " + calendar.error : "Loading calendar…"));
      return;
    }
    var now = new Date();
    var today = calendar.days[0];
    $("#today-date").textContent = today.short;

    // Today: if it doesn't all fit, drop finished events first, then the
    // latest ones, and say how many are hidden.
    var events = today.events.slice();
    if (!events.length) list.appendChild(el("div", "a-none", "Nothing scheduled"));
    var hidden = 0;
    function drawToday() {
      list.textContent = "";
      events.forEach(function (ev) { list.appendChild(todayEvent(ev, now)); });
      if (hidden) list.appendChild(el("div", "t-more", "+" + hidden + " more"));
    }
    if (events.length) {
      drawToday();
      while (overflows(list) && events.length > 1) {
        var pastIdx = -1;
        for (var i = 0; i < events.length; i++) {
          if (isPast(events[i], now)) { pastIdx = i; break; }
        }
        if (pastIdx >= 0) events.splice(pastIdx, 1);
        else events.pop();
        hidden++;
        drawToday();
      }
    }

    // Next busy days
    var days = calendar.days.slice(1).filter(function (d) { return d.events.length; });
    var foot = el("div", null);
    foot.id = "next-foot";
    foot.textContent = "Tap for 14 days" + (calendar.updated_text ? " · updated " + calendar.updated_text : "") +
      (calendar.stale ? " · iCloud not reachable" : "");
    next.appendChild(foot);
    if (!days.length) next.insertBefore(el("div", "a-none", "Nothing else in the next two weeks"), foot);
    for (var j = 0; j < days.length; j++) {
      var block = nextDay(days[j]);
      next.insertBefore(block, foot);
      if (overflows(next)) {
        next.removeChild(block);
        break;
      }
    }
  }

  function renderCalendarGrid() {
    var grid = $("#cal-grid");
    grid.textContent = "";
    if (!calendar || !calendar.days) return;
    $("#cal-updated").textContent = calendar.updated_text ? "Updated " + calendar.updated_text : "";
    calendar.days.slice(0, 14).forEach(function (day, i) {
      var dow = new Date(day.date + "T12:00:00").getDay();
      var cell = el("div", "c-day" + (i === 0 ? " today" : "") + (dow === 0 || dow === 6 ? " weekend" : ""));
      var head = el("div", "c-head");
      head.appendChild(el("span", null, i === 0 ? "Today" : day.weekday));
      head.appendChild(el("span", null, day.date.slice(8).replace(/^0/, "")));
      cell.appendChild(head);
      day.events.forEach(function (ev) {
        var b = el("button", "c-ev" + (ev.all_day ? " all-day" : ""));
        b.type = "button";
        if (!ev.all_day) b.appendChild(el("b", null, ev.time));
        b.appendChild(document.createTextNode(ev.title));
        b.addEventListener("click", function (e) { e.stopPropagation(); showEvent(ev); });
        cell.appendChild(b);
      });
      grid.appendChild(cell);
    });
  }

  // ---------------- Event details ----------------
  var popupTimer = null;
  var WHEN_FMT = new Intl.DateTimeFormat("en-US", {weekday: "long", month: "long", day: "numeric"});
  function showEvent(ev) {
    var box = $("#popup-box");
    box.textContent = "";
    box.appendChild(el("h2", null, ev.title));
    var when = WHEN_FMT.format(new Date(ev.start)) + (ev.all_day ? " · All day" : " · " + ev.range);
    box.appendChild(el("div", "when", when));
    if (ev.location) box.appendChild(el("div", null, "Location: " + ev.location));
    if (ev.notes) box.appendChild(el("div", null, "\n" + ev.notes));
    $("#popup").hidden = false;
    clearTimeout(popupTimer);
    popupTimer = setTimeout(hidePopup, 20000);
  }
  function hidePopup() {
    $("#popup").hidden = true;
    clearTimeout(popupTimer);
  }

  // ---------------- Event alerts ----------------
  // Each event carries alert times from the server. At an alert time the
  // event pops up until it's tapped or the event is over. Dismissals are
  // kept in localStorage so the nightly reload doesn't bring them back.
  var MIN_SHOW = 10 * 60 * 1000;
  var alertQueue = [];
  var currentAlert = null;
  var dismissed = loadDismissed();

  function loadDismissed() {
    try { return JSON.parse(localStorage.getItem("dismissedAlerts")) || {}; }
    catch (e) { return {}; }
  }
  function saveDismissed() {
    var now = Date.now();
    for (var k in dismissed) if (dismissed[k] < now) delete dismissed[k];
    try { localStorage.setItem("dismissedAlerts", JSON.stringify(dismissed)); } catch (e) { /* ignore */ }
  }

  function alertUntil(ev, at) {
    return Math.max(new Date(ev.end).getTime(), at + MIN_SHOW);
  }

  function checkAlerts(now) {
    if (calendar && calendar.days) {
      var t = now.getTime();
      calendar.days.slice(0, 2).forEach(function (day) {
        day.events.forEach(function (ev) {
          (ev.alerts || []).forEach(function (iso) {
            var at = new Date(iso).getTime();
            var key = ev.uid + "|" + ev.start + "|" + iso;
            if (at > t || t > alertUntil(ev, at) || dismissed[key]) return;
            if (currentAlert && currentAlert.key === key) return;
            if (alertQueue.some(function (a) { return a.key === key; })) return;
            alertQueue.push({key: key, ev: ev, until: alertUntil(ev, at)});
          });
        });
      });
    }
    // Drop alerts whose event is over.
    if (currentAlert && now.getTime() > currentAlert.until) dismissAlert();
    alertQueue = alertQueue.filter(function (a) { return now.getTime() <= a.until; });
    if (!currentAlert && alertQueue.length) showAlert(alertQueue.shift());
    if (currentAlert) updateAlertWhen(now);
  }

  function updateAlertWhen(now) {
    var ev = currentAlert.ev;
    var text;
    if (ev.all_day) {
      text = "Today";
    } else {
      var ms = new Date(ev.start) - now;
      var mins = ms > 0 ? Math.ceil(ms / 60000) : -Math.floor(-ms / 60000);
      if (mins > 0) text = "Starts in " + (mins >= 60 ? Math.floor(mins / 60) + " h " + (mins % 60) + " min" : mins + " min");
      else if (mins === 0) text = "Starting now";
      else text = "Started " + (-mins) + " min ago";
    }
    $("#alert-when").textContent = text;
  }

  function showAlert(a) {
    currentAlert = a;
    var ev = a.ev;
    $("#alert-title").textContent = ev.title;
    $("#alert-time").textContent = ev.all_day ? "All day" : ev.range;
    $("#alert-where").textContent = ev.location || "";
    updateAlertWhen(new Date());
    $("#alert").hidden = false;
  }

  function dismissAlert() {
    if (!currentAlert) return;
    dismissed[currentAlert.key] = currentAlert.until + 24 * 3600 * 1000;
    saveDismissed();
    currentAlert = null;
    $("#alert").hidden = true;
    // Show the next one, if any, right away.
    if (alertQueue.length) showAlert(alertQueue.shift());
  }

  // ---------------- Overlays ----------------
  var overlayTimer = null;
  function openOverlay(id) {
    closeOverlays();
    $(id).hidden = false;
    bumpOverlayTimer();
  }
  function closeOverlays() {
    $all(".overlay").forEach(function (o) { o.hidden = true; });
    hidePopup();
    clearTimeout(overlayTimer);
  }
  function bumpOverlayTimer() {
    clearTimeout(overlayTimer);
    overlayTimer = setTimeout(closeOverlays, OVERLAY_TIMEOUT);
  }

  // ---------------- Thermostat commands ----------------
  var msgTimer = null;
  function tstatMessage(msg) {
    var m = $("#tstat-msg");
    m.textContent = msg;
    clearTimeout(msgTimer);
    if (msg) msgTimer = setTimeout(function () { m.textContent = ""; }, 6000);
  }

  function send(body, button) {
    if (button) button.disabled = true;
    tstatMessage("Sending…");
    return fetch("/api/thermostat", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    }).then(function (r) { return r.json(); })
      .then(function (res) { tstatMessage(res.ok ? "" : "Not changed: " + res.error); })
      .catch(function () { tstatMessage("Not changed: display server not reachable"); })
      .then(function () { if (button) button.disabled = false; });
  }

  // ---------------- Wiring ----------------
  window.addEventListener("resize", fit);
  document.addEventListener("DOMContentLoaded", function () {
    fit();
    tick();
    render();
    renderAgenda();
    connect();
    loadCalendar();
    setInterval(loadCalendar, CAL_REFRESH);

    $("#agenda").addEventListener("click", function () {
      renderCalendarGrid();
      openOverlay("#calendar-view");
    });
    $("#inside").addEventListener("click", function () { openOverlay("#thermostat-view"); });
    $all("[data-close]").forEach(function (b) { b.addEventListener("click", closeOverlays); });
    $("#popup").addEventListener("click", hidePopup);
    $("#alert").addEventListener("click", dismissAlert);
    $all(".overlay").forEach(function (o) {
      o.addEventListener("pointerdown", bumpOverlayTimer);
    });

    $all("[data-sp]").forEach(function (b) {
      b.addEventListener("click", function () {
        send({action: b.dataset.sp, delta: +b.dataset.delta}, b);
      });
    });
    $all("[data-mode]").forEach(function (b) {
      b.addEventListener("click", function () { send({action: "mode", value: b.dataset.mode}, b); });
    });
    $all("[data-fan]").forEach(function (b) {
      b.addEventListener("click", function () { send({action: "fan", value: b.dataset.fan}, b); });
    });
  });
})();
