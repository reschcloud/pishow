// SPDX-FileCopyrightText: 2026 Michael Resch
// SPDX-License-Identifier: EUPL-1.2
// Progressive enhancement: every page works without JavaScript; this adds live updates,
// buttons without page reloads, confirmations and the theme/update settings.
(function () {
  "use strict";

  // live companion view: reload the live part when the frame reports a change. The new
  // picture is loaded and decoded first and the part is swapped in one step, so there is
  // no empty frame in between; the frame's next picture is loaded ahead of time.
  var live = document.querySelector("[data-live]");
  var ahead = null;  // keeps the preloaded next picture in the browser's memory
  var generation = 0;
  function loaded(url) {
    return new Promise(function (resolve) {
      var img = new Image();
      var done = function () { resolve(); };
      img.onload = function () { if (img.decode) img.decode().then(done, done); else done(); };
      img.onerror = done;
      setTimeout(done, 8000);  // a slow network must not freeze the view
      img.src = url;
    });
  }
  function preloadNext() {
    var holder = live.querySelector("[data-next]");
    var url = holder && holder.getAttribute("data-next");
    if (url && (!ahead || ahead.getAttribute("src") !== url)) {
      ahead = new Image();
      ahead.src = url;
    }
  }
  function refresh() {
    var mine = ++generation;
    fetch(live.getAttribute("data-live"), { headers: { "X-Requested-With": "fetch" } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) {
        if (html === null || mine !== generation) return;
        var next = document.createElement("template");
        next.innerHTML = html;
        var img = next.content.querySelector(".frame img");
        var old = live.querySelector(".frame img");
        var url = img && img.getAttribute("src");
        var wait = url && (!old || old.getAttribute("src") !== url) ? loaded(url) : Promise.resolve();
        return wait.then(function () {
          if (mine !== generation) return;
          live.replaceChildren(next.content);
          preloadNext();
        });
      });
  }
  if (live) preloadNext();
  if (live && window.EventSource) {
    var first = true;
    var source = new EventSource("/api/v1/events");
    source.addEventListener("status", function () {
      if (first) { first = false; return; }  // the page is already current
      refresh();
    });
  }

  // forms with data-fetch: POST without leaving the page
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var question = form.getAttribute("data-confirm");
    if (question && !window.confirm(question)) {
      event.preventDefault();
      return;
    }
    if (!form.hasAttribute("data-fetch")) return;
    event.preventDefault();
    fetch(form.action, {
      method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch" },
    }).then(function () { if (live) refresh(); });
  });

  // language select submits itself
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // theme setting
  // theme setting: stored in the browser, so it needs JavaScript and is hidden without it
  var themeChoice = document.querySelector("[data-theme-select]");
  if (themeChoice && window.pishowTheme) {
    var saved = localStorage.getItem(window.pishowTheme.key) || "auto";
    themeChoice.querySelectorAll("input").forEach(function (input) {
      input.checked = input.value === saved;
      input.addEventListener("change", function () {
        localStorage.setItem(window.pishowTheme.key, input.value);
        window.pishowTheme.apply();
      });
    });
    themeChoice.hidden = false;
  }

  // pishow's own update: poll until it is done, then load the page again (GET, so that
  // the form is not sent twice). The server restarts meanwhile; failed requests retry.
  var updating = document.querySelector("[data-update-running]");
  if (updating) {
    var poll = function () {
      fetch(updating.getAttribute("data-update-running"), { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (s && !s.running) window.location.assign(window.location.pathname + "?updated=" + Date.now() + "#update");
          else setTimeout(poll, 5000);
        })
        .catch(function () { setTimeout(poll, 5000); });
    };
    setTimeout(poll, 5000);
  }

  // upload: pictures dropped anywhere on the form go into its file field
  document.querySelectorAll("[data-dropzone]").forEach(function (form) {
    var input = form.querySelector("input[type=file]");
    if (!input || !window.DataTransfer) return;
    ["dragenter", "dragover"].forEach(function (name) {
      form.addEventListener(name, function (event) {
        event.preventDefault();
        form.classList.add("dropping");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      form.addEventListener(name, function () { form.classList.remove("dropping"); });
    });
    form.addEventListener("drop", function (event) {
      event.preventDefault();
      if (!event.dataTransfer || !event.dataTransfer.files.length) return;
      input.files = event.dataTransfer.files;
      form.submit();
    });
  });

  // secrets are blurred until clicked
  document.querySelectorAll("[data-secret]").forEach(function (el) {
    el.addEventListener("click", function () { el.classList.add("shown"); });
  });

  // update hint: dismissed per version (STANDARD.md, section 4)
  var DISMISS = "pishow.update-dismissed";
  document.querySelectorAll("[data-update]").forEach(function (el) {
    if (localStorage.getItem(DISMISS) === el.getAttribute("data-update")) el.hidden = true;
  });
  document.querySelectorAll("[data-dismiss-update]").forEach(function (button) {
    button.addEventListener("click", function () {
      localStorage.setItem(DISMISS, button.getAttribute("data-dismiss-update"));
      document.querySelectorAll("[data-update]").forEach(function (el) { el.hidden = true; });
    });
  });

  // times from the server are UTC: show them in the viewer's time zone
  document.querySelectorAll("time[data-local]").forEach(function (el) {
    var d = new Date(el.getAttribute("data-local"));
    if (!isNaN(d)) el.textContent = d.toLocaleString(document.documentElement.lang);
  });

  // overlay settings: the diagram follows position and distances while they change
  var diagram = document.querySelector("[data-overlay-diagram]");
  if (diagram) {
    var W = 160, H = 90, BW = 52, BH = 17;
    var field = function (name) { return document.getElementById("f-" + name); };
    var pct = function (name) {
      var n = parseFloat((field(name) || {}).value);
      return isNaN(n) ? 0 : Math.min(25, Math.max(0, n));
    };
    var draw = function () {
      var pos = (field("position") || {}).value || "bottom-left";
      var right = /right$/.test(pos), top = /^top/.test(pos);
      var mx = pct("margin_x_pct") * W / 100, my = pct("margin_y_pct") * H / 100;
      var bx = right ? W - mx - BW : mx, by = top ? my : H - my - BH;
      var set = function (el, attrs) {
        Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
      };
      set(diagram.querySelector("[data-box]"), { transform: "translate(" + bx + " " + by + ")" });
      set(diagram.querySelector("[data-dim-x]"), {
        x1: right ? W : 0, x2: right ? bx + BW : bx, y1: by + BH / 2, y2: by + BH / 2 });
      set(diagram.querySelector("[data-dim-y]"), {
        x1: bx + BW / 2, x2: bx + BW / 2, y1: top ? 0 : H, y2: top ? by : by + BH });
    };
    ["position", "margin_x_pct", "margin_y_pct"].forEach(function (name) {
      var el = field(name);
      if (el) { el.addEventListener("input", draw); el.addEventListener("change", draw); }
    });
  }

  // Settings › Slideshow: share of each source while weights and selection change
  document.querySelectorAll("[data-mix]").forEach(function (list) {
    var form = list.closest("form");
    var rows = Array.prototype.slice.call(list.querySelectorAll("li"));
    var update = function () {
      var order = form.querySelector("[name=order]"), mix = form.querySelector("[name=mix]");
      var weighted = order && mix && order.value === "shuffle" && mix.value === "weights";
      var anyChecked = rows.some(function (r) { return r.querySelector("[name=sources]").checked; });
      var active = rows.filter(function (r) {
        var n = +r.getAttribute("data-count");
        if (n <= 0) return false;
        return anyChecked ? r.querySelector("[name=sources]").checked : r.hasAttribute("data-enabled");
      });
      var every = active.filter(function (r) { return +r.querySelector("[data-every]").value > 0; });
      var pool = active.filter(function (r) { return every.indexOf(r) < 0; });
      if (!pool.length) { pool = active; every = []; }
      var base = function (r) {
        if (!weighted) return +r.getAttribute("data-count");
        var sel = r.querySelector("[data-weight]");
        return +sel.options[sel.selectedIndex].getAttribute("data-value");
      };
      var total = pool.reduce(function (s, r) { return s + base(r); }, 0) || 1;
      var extra = every.reduce(function (s, r) { return s + 1 / +r.querySelector("[data-every]").value; }, 0);
      rows.forEach(function (r) {
        var share = null;
        if (pool.indexOf(r) >= 0) share = base(r) / total / (1 + extra);
        else if (every.indexOf(r) >= 0) share = (1 / +r.querySelector("[data-every]").value) / (1 + extra);
        r.querySelector("[data-share]").textContent = share === null ? "–" :
          (share < 0.01 && share > 0 ? "< 1 %" : Math.round(share * 100) + " %");
      });
    };
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    update();
  });

  // Esc closes the topmost open details element
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    var open = document.querySelectorAll("details[open]");
    if (open.length) open[open.length - 1].open = false;
  });
})();
