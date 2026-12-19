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
    $("#time").textContent = h + ":" + (m < 10 ? "0" : "") + m;
    var s = d.getSeconds();
    $("#seconds").textContent = (s < 10 ? ":0" : ":") + s;
    $("#ampm").textContent = d.getHours() < 12 ? "AM" : "PM";
    var ds = DATE_FMT.format(d);
    if (ds !== lastDate) {
      if (lastDate) loadCalendar();   // new day: re-lay out the agenda
      lastDate = ds;
      $("#date").textContent = ds;
    }
    // Once a minute is enough to re-dim past events.
    if (s === 0 && calendar) renderAgenda();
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
    var summary = "--";
    if (mode === "heat" && heat != null) summary = "Heat to " + heat.toFixed(0) + "°";
    else if (mode === "cool" && cool != null) summary = "Cool to " + cool.toFixed(0) + "°";
    else if (mode === "auto" && heat != null && cool != null) summary = "Auto " + heat.toFixed(0) + "–" + cool.toFixed(0) + "°";
    else if (mode === "off") summary = "Off";
    else if (mode) summary = text("thermostat_mode");
    $("#setpoint-summary").textContent = summary;
    var hcs = text("heat_cool_state");
    $("#hvac-state").textContent = /idle|off/i.test(hcs) ? "" : hcs;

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
      img.addEventListener("error", function () { this.style.visibility = "hidden"; });
      img.addEventListener("load", function () { this.style.visibility = ""; });
      c.appendChild(img);
      c.appendChild(el("div", "fc-day"));
      c.appendChild(el("div", "fc-temps"));
      c.appendChild(el("div", "fc-rain"));
      box.appendChild(c);
    }
    forecastBuilt = true;
  }

  function renderForecast() {
    if (!forecastBuilt) buildForecast();
    $all("#forecast .fc").forEach(function (c, i) {
      var p = "fc" + i + "_";
      var day = i === 0 ? "Today" : i === 1 ? "Tomorrow" : text(p + "day") || "--";
      c.children[1].textContent = day;
      var hi = num(p + "high"), lo = num(p + "low");
      var t = c.children[2];
      t.textContent = (hi == null ? "--" : Math.round(hi) + "°") + " ";
      t.appendChild(el("span", "lo", "/ " + (lo == null ? "--" : Math.round(lo) + "°")));
      var pop = num(p + "pop");
      c.children[3].textContent = "Rain " + (pop == null ? "--" : Math.round(pop) + "%");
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
  function loadCalendar() {
    fetch("/api/calendar", {cache: "no-store"})
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data.ok && calendar) return;   // keep showing what we had
        calendar = data;
        renderAgenda();
        if (!$("#calendar-view").hidden) renderCalendarGrid();
      })
      .catch(function () { /* try again next time */ });
  }

  function isPast(ev, now) {
    return !ev.all_day && new Date(ev.end) < now;
  }

  function agendaDay(day, now, isToday) {
    var box = el("div", "a-day" + (isToday ? " today" : ""));
    var head = el("div", "a-day-head");
    head.appendChild(el("div", "a-day-label", day.label));
    head.appendChild(el("div", "a-day-date", isToday ? day.short.replace(/^\w+, /, "") : day.short));
    box.appendChild(head);
    var list = el("div", "a-events");
    if (!day.events.length) list.appendChild(el("div", "a-none", "Nothing scheduled"));
    day.events.forEach(function (ev) {
      var row = el("div", "a-ev" + (isPast(ev, now) ? " past" : ""));
      row.appendChild(el("span", "t", ev.time));
      row.appendChild(document.createTextNode(ev.title));
      list.appendChild(row);
    });
    box.appendChild(list);
    return box;
  }

  // Today first, then the next days that have events, filling the left
  // column and then the right one until there is no more room.
  function renderAgenda() {
    var cols = $all(".agenda-col");
    cols.forEach(function (c) { c.textContent = ""; });
    var foot = $("#agenda-foot");
    if (!calendar || !calendar.days || !calendar.days.length) {
      cols[0].appendChild(el("div", "a-none", calendar && calendar.error ? "Calendar unavailable" : "Loading calendar…"));
      foot.textContent = "";
      return;
    }
    var now = new Date();
    var days = calendar.days.filter(function (d, i) { return i === 0 || d.events.length; });
    var col = 0;
    for (var i = 0; i < days.length && col < cols.length; i++) {
      var block = agendaDay(days[i], now, i === 0);
      cols[col].appendChild(block);
      if (cols[col].scrollHeight > cols[col].clientHeight + 1) {
        // Doesn't fit here. Today may be trimmed but is always kept.
        if (cols[col].children.length > 1) {
          cols[col].removeChild(block);
          col++;
          i--;
        } else {
          col++;
        }
      }
    }
    foot.textContent = "Tap for 14 days" + (calendar.updated_text ? " · updated " + calendar.updated_text : "") +
      (calendar.stale ? " · iCloud not reachable" : "");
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
