// SPDX-FileCopyrightText: 2026 Michael Resch
// SPDX-License-Identifier: EUPL-1.2
// Progressive enhancement: every page works without JavaScript; this adds live updates,
// buttons without page reloads, confirmations and the theme/update settings.
(function () {
  "use strict";

  // feedback for the user: a short message at the bottom of the screen
  var toastBox = document.querySelector("[data-toast]");
  var toastTimer = null;
  // The box stays in the page (empty = invisible), so screen readers announce new text.
  function toast(text, sticky) {
    if (!toastBox) return;
    clearTimeout(toastTimer);
    toastBox.textContent = text || "";
    if (text && !sticky) toastTimer = setTimeout(function () { toastBox.textContent = ""; }, 8000);
  }
  var T = document.documentElement.lang === "de" ? {
    noAnswer: "Der Bilderrahmen antwortet nicht. Später erneut versuchen.",
    lost: "Verbindung zum Bilderrahmen unterbrochen. Neuer Versuch läuft.",
    failed: "Das hat nicht funktioniert. Erneut versuchen.",
    unsaved: "Andere Abschnitte haben ungespeicherte Änderungen. Sie gehen verloren, wenn die Seite neu lädt. Fortfahren?",
    updated: "Das Update ist fertig. Die Seite neu laden.",
    nothing: "Keine Änderungen zu speichern",
    chooseFile: "Datei wählen",
    chooseFiles: "Dateien wählen",
    noFile: "Keine Datei",
    noFiles: "Keine Dateien",
    copied: "Kopiert.",
  } : {
    noAnswer: "The frame does not answer. Try again later.",
    lost: "Connection to the frame lost. Trying again.",
    failed: "That did not work. Try again.",
    nothing: "No changes to save",
    unsaved: "Other sections have changes that are not saved. They are lost when the page loads again. Continue?",
    updated: "The update is complete. Load the page again.",
    chooseFile: "Choose file",
    chooseFiles: "Choose files",
    noFile: "No file",
    noFiles: "No files",
    copied: "Copied.",
  };

  // leaving a page with changes that are not saved: the browser asks first. Picking
  // pictures for a bulk action and settings that save themselves do not count.
  var dirty = [];
  function counts(el) {
    var form = el && el.form;
    return !!(form && el.name && form.method === "post" &&
      !form.hasAttribute("data-needs-selection") && !form.hasAttribute("data-download") &&
      !el.hasAttribute("data-autosubmit") &&
      ["hidden", "submit", "button", "reset"].indexOf(el.type) < 0);
  }
  function markDirty(event) {
    if (counts(event.target) && dirty.indexOf(event.target.form) < 0) dirty.push(event.target.form);
    // keep what the user picked in a form of the live view across a picture change
    var form = event.target && event.target.closest ? event.target.closest("form") : null;
    if (form && live && live.contains(form)) form.setAttribute("data-edited", "1");
  }
  document.addEventListener("input", markDirty, true);
  document.addEventListener("change", markDirty, true);
  window.addEventListener("beforeunload", function (event) {
    if (!dirty.length) return;
    event.preventDefault();
    event.returnValue = "";  // older browsers need a value to ask
  });

  // live view: it follows the frame in real time. The server sends an event when the
  // picture, pause, screen or sync state changes; the live part is then loaded again. The
  // new picture is loaded and decoded first and the part is swapped in one step, so there
  // is no empty frame in between; the frame's next picture is loaded ahead of time.
  var live = document.querySelector("[data-live]");
  var ahead = null;  // keeps the preloaded next picture in the browser's memory
  var behind = null;  // the same for the picture that "previous" brings back
  var generation = 0;
  var waiting = null;  // {kind, state, timer} after a button press, until the frame reacts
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
    holder = live.querySelector("[data-previous]");
    url = holder && holder.getAttribute("data-previous");
    if (url && (!behind || behind.getAttribute("src") !== url)) {
      behind = new Image();
      behind.src = url;
    }
  }
  // the line under the picture fills until the next picture comes
  var progressTimer = null;
  function startProgress() {
    clearInterval(progressTimer);
    var bar = live.querySelector("[data-progress]");
    if (!bar) return;
    var total = +bar.getAttribute("data-total") || 1;
    var end = Date.now() + (+bar.getAttribute("data-left") || 0) * 1000;
    var fill = bar.querySelector("span");
    var said = null;
    var tick = function () {
      var left = Math.max(0, (end - Date.now()) / 1000);
      // transform: no layout work four times a second
      fill.style.transform = "scaleX(" + (1 - left / total).toFixed(4) + ")";
      var whole = Math.ceil(left);  // the value is the time left, as the label says
      if (whole !== said) {
        said = whole;
        bar.setAttribute("aria-valuenow", whole);
        bar.setAttribute("aria-valuetext", whole + " s");
      }
    };
    tick();
    progressTimer = setInterval(tick, 250);
  }
  // a button that waits for the end of the screen's dead time fills up from left to
  // right (and counts down, if it has room for it), then comes back
  var waitTimer = null;
  function startWait() {
    clearInterval(waitTimer);
    var buttons = Array.prototype.slice.call(live.querySelectorAll("[data-wait]"));
    if (!buttons.length) return;
    var seconds = Math.max.apply(null, buttons.map(function (b) { return +b.getAttribute("data-wait") || 0; }));
    buttons.forEach(function (button) {
      var of = +button.getAttribute("data-wait-of") || 0;
      if (seconds <= 0 || !of || !button.animate) {
        busy(button, true);  // the switch is pending: the server's event comes back
        return;
      }
      var fill = document.createElement("span");
      fill.className = "fill";
      fill.setAttribute("aria-hidden", "true");
      button.appendChild(fill);
      button.classList.add("waiting");
      fill.animate([{ transform: "scaleX(" + Math.max(0, 1 - seconds / of).toFixed(3) + ")" },
                    { transform: "scaleX(1)" }],
                   { duration: seconds * 1000, easing: "linear", fill: "forwards" });
    });
    if (seconds <= 0) return;
    var end = Date.now() + seconds * 1000;
    var tick = function () {
      var left = Math.ceil((end - Date.now()) / 1000);
      buttons.forEach(function (button) {
        var count = button.querySelector("[data-count]");
        if (count) count.textContent = left > 0 ? String(left) : "";
      });
      if (left <= 0) { clearInterval(waitTimer); refresh(); }
    };
    tick();
    waitTimer = setInterval(tick, 1000);
  }
  function stateOf(root, image) {
    var now = root.querySelector("[data-state]");
    return now ? now.dataset.state + (image ? "|" + now.dataset.shownAt : "") : "";
  }
  // a refresh replaces the live part: the element that had the focus gets it back, so
  // keyboard users do not land at the top of the page with every new picture
  function focusKey(el) {
    if (!el || !live.contains(el)) return null;
    if (el.dataset.focusKey) return el.dataset.focusKey;
    var form = el.closest("form");
    if (form) {
      if (form.dataset.focusKey) return form.dataset.focusKey;
      // the screen button changes its action (on/off), the marks their value
      return "form:" + form.getAttribute("action").replace(/\/(on|off)$/, "/power") + "|" + (el.name || "");
    }
    if (el.getAttribute("href")) return "href:" + el.getAttribute("href");
    return null;
  }
  var FOCUSABLE = "a[href], button, input:not([type=hidden]), select, textarea";
  function findFocus(key, index) {
    var all = Array.prototype.slice.call(live.querySelectorAll(FOCUSABLE));
    var match = key && all.find(function (el) { return !el.disabled && focusKey(el) === key; });
    return match || (key && key.indexOf("picture:") === 0 ?
      live.querySelector(".frame, .controls button:not(:disabled)") :
      all[Math.min(index, all.length - 1)]) || null;
  }
  function settle() {
    if (!waiting) return;
    clearTimeout(waiting.timer);
    waiting = null;
  }
  // a refresh replaces the live part, but not what the user chose in a form there (for
  // example the duration of an ad-hoc mode): values of edited forms are put back
  function snapshotForms() {
    var saved = [];
    live.querySelectorAll("form[data-edited]").forEach(function (form) {
      var values = [];
      form.querySelectorAll("input, select, textarea").forEach(function (el) {
        if (!el.name || el.type === "hidden") return;
        if (el.type === "radio" || el.type === "checkbox") {
          if (el.checked) values.push([el.name, el.value]);
        } else {
          values.push([el.name, el.value]);
        }
      });
      saved.push({ action: form.getAttribute("action"), values: values,
                   dirty: dirty.indexOf(form) >= 0 });
    });
    return saved;
  }
  function restoreForms(saved) {
    saved.forEach(function (item) {
      var form = null;
      Array.prototype.some.call(live.querySelectorAll("form[data-fetch]"), function (f) {
        if (f.getAttribute("action") === item.action) { form = f; return true; }
        return false;
      });
      if (!form) return;
      form.setAttribute("data-edited", "1");
      var names = [];
      item.values.forEach(function (v) {
        if (names.indexOf(v[0]) < 0) names.push(v[0]);
      });
      names.forEach(function (name) {
        form.querySelectorAll("[name='" + name + "']").forEach(function (el) {
          if (el.type === "radio" || el.type === "checkbox") el.checked = false;
        });
      });
      item.values.forEach(function (v) {
        var els = form.querySelectorAll("[name='" + v[0] + "']");
        for (var i = 0; i < els.length; i++) {
          var el = els[i];
          if (el.type === "radio" || el.type === "checkbox") {
            if (el.value === v[1]) el.checked = true;
          } else {
            el.value = v[1];
            break;
          }
        }
      });
      if (item.dirty && dirty.indexOf(form) < 0) dirty.push(form);
    });
  }
  function refresh() {
    var mine = ++generation;
    return fetch(live.getAttribute("data-live"),
                 { headers: { "X-Requested-With": "fetch" }, redirect: "manual" })
      .then(function (r) {
        // signed out or access changed: the server sends the sign-in page instead
        if (r.type === "opaqueredirect" || r.redirected || r.status === 401 || r.status === 403) {
          location.assign("/login?next=/");
          return null;
        }
        return r.ok ? r.text() : null;
      })
      .then(function (html) {
        if (html === null || mine !== generation) return;
        var next = document.createElement("template");
        next.innerHTML = html;
        // after a button press keep the busy look until the frame has really reacted
        if (waiting && stateOf(next.content, waiting.image) === waiting.state) return;
        var img = next.content.querySelector(".frame img");
        var old = live.querySelector(".frame img");
        var url = img && img.getAttribute("src");
        var wait = url && (!old || old.getAttribute("src") !== url) ? loaded(url) : Promise.resolve();
        return wait.then(function () {
          if (mine !== generation) return;
          settle();
          var had = document.activeElement;
          var key = focusKey(had);
          var index = key ? Array.prototype.indexOf.call(live.querySelectorAll(FOCUSABLE), had) : -1;
          var savedForms = snapshotForms();
          live.replaceChildren(next.content);
          dirty = dirty.filter(function (f) { return document.contains(f); });
          restoreForms(savedForms);
          formatLocalTimes(live);
          if (key) {
            var again = findFocus(key, index);
            if (again) again.focus({ preventScroll: true });
          }
          preloadNext();
          startProgress();
          startWait();
        });
      })
      .catch(function () {});
  }
  if (live) { preloadNext(); startProgress(); startWait(); }
  var dot = document.querySelector("[data-live-dot]");
  if ((live || dot) && window.EventSource) {
    var source = null, retry = 2000, retryTimer = null, lostTimer = null;
    var setDot = function (data) {
      if (!dot) return;
      var d = data && data.display;
      // the dot at "Live" alone says that the slideshow is running
      dot.hidden = !(d && d.ok !== false && d.display_on && !d.paused && (d.image_count || 0) > 0);
    };
    var connect = function () {
      clearTimeout(retryTimer);
      source = new EventSource("/api/v1/events");
      source.addEventListener("open", function () {
        retry = 2000;
        clearTimeout(lostTimer);
        if (toastBox && toastBox.getAttribute("data-lost")) {
          toastBox.removeAttribute("data-lost");
          toast("");
        }
      });
      source.addEventListener("error", function (event) {
        if (event.target !== source) return;  // an old stream, closed on purpose
        if (dot) dot.hidden = true;
        // a page change also ends the stream: tell only when it stays away
        clearTimeout(lostTimer);
        lostTimer = setTimeout(function () {
          if (toastBox) toastBox.setAttribute("data-lost", "1");
          toast(T.lost, true);
        }, 3000);
        if (event.target.readyState === EventSource.CLOSED) {  // the browser gave up: retry
          retryTimer = setTimeout(connect, retry);
          retry = Math.min(retry * 2, 30000);
        }
      });
      // also the first event: the picture may have changed since the page was made. The
      // event id names the state; a page that shows it already needs no new load.
      source.addEventListener("status", function (event) {
        var data = null;
        try { data = event.data ? JSON.parse(event.data) : null; } catch (e) { data = null; }
        setDot(data);
        if (!live) return;
        var shown = live.querySelector("[data-key]");
        if (!waiting && event.lastEventId && shown &&
            shown.getAttribute("data-key") === event.lastEventId) return;
        refresh();
      });
    };
    connect();
    // a hidden page does not need the stream; the Pi polls the frame for each one
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        clearTimeout(retryTimer);
        clearTimeout(lostTimer);
        if (source) source.close();
        source = null;
      } else if (!source) {
        connect();
      }
    });
  }

  // a pressed button shows at once that it works: it turns busy and blocks a second press;
  // in the live view the picture dims (or shows the preloaded next picture) until the
  // frame reports the change
  function busy(button, on) {
    if (!button) return;
    button.classList.toggle("busy", on);
    if (on) button.setAttribute("aria-busy", "true"); else button.removeAttribute("aria-busy");
  }
  // only buttons that a submit blocked; the server may disable others on purpose
  function unbusyAll() {
    // back to this page: an update button counts down again before it sends
    document.querySelectorAll("form[data-go]").forEach(function (f) { f.removeAttribute("data-go"); });
    document.querySelectorAll("[data-sent]").forEach(function (b) {
      busy(b, false);
      b.disabled = false;
      b.removeAttribute("aria-disabled");
      b.removeAttribute("data-sent");
    });
  }
  // a countdown instead of a question: the button fills up in 10 s and cancels until then
  function startCountdown(form, button) {
    var info = document.getElementById(form.getAttribute("data-countdown"));
    var label = button && button.querySelector("span");
    if (!button) return;
    form.label = label ? label.textContent : "";
    if (label) label.textContent = button.getAttribute("data-cancel");
    button.classList.add("counting");
    if (info) info.hidden = false;
    form.counting = setTimeout(function () {
      form.counting = null;
      button.classList.remove("counting");
      if (info) info.hidden = true;
      if (label) label.textContent = form.label;
      form.setAttribute("data-go", "");
      dirty = [];  // the question about unsaved changes came before the countdown
      if (form.requestSubmit) form.requestSubmit(button); else form.submit();
    }, 10000);
  }
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var button = event.submitter || form.querySelector("[type=submit]");
    var countdown = form.getAttribute("data-countdown");
    if (countdown && form.counting) {
      event.preventDefault();
      clearTimeout(form.counting);
      form.counting = null;
      var info = document.getElementById(countdown);
      var label = button && button.querySelector("span");
      if (button) button.classList.remove("counting");
      if (label) label.textContent = form.label;
      if (info) info.hidden = true;
      return;
    }
    var needs = form.getAttribute("data-needs-selection");
    if (needs && !form.querySelector("input[type=checkbox]:checked")) {
      event.preventDefault();
      toast(needs);
      return;
    }
    // a normal form loads the page again: changes in the other sections would go
    var reloads = !form.hasAttribute("data-fetch") && !form.hasAttribute("data-download");
    var others = dirty.filter(function (f) { return f !== form && document.contains(f); });
    if (reloads && others.length && !window.confirm(T.unsaved)) {
      event.preventDefault();
      return;
    }
    if (countdown && !form.hasAttribute("data-go")) {
      event.preventDefault();
      if (!button) return;
      startCountdown(form, button);
      return;
    }
    var question = form.getAttribute("data-confirm") ||
      (button && button.getAttribute("data-confirm-button"));
    if (question && !window.confirm(question)) {
      event.preventDefault();
      return;
    }
    // a download form answers with a file: the page stays, so leave its buttons alone;
    // a settings backup allows the factory reset (the server checks it again, ADR 0074)
    if (form.hasAttribute("data-download")) {
      document.querySelectorAll("[data-needs-backup]").forEach(function (b) { b.disabled = false; });
      document.querySelectorAll("[data-backup-hint]").forEach(function (p) { p.hidden = true; });
      return;
    }
    if (reloads) {
      dirty = [];  // sent, or given up above
      keepPlace();
      // the spinner at once: a phone may not draw again once the page begins to load
      busy(button, true);
      // block a second press of any of its buttons while the page loads again (later:
      // a disabled button would not be sent)
      setTimeout(function () {
        Array.prototype.forEach.call(form.querySelectorAll("[type=submit]"), function (b) {
          b.disabled = true;
          b.setAttribute("data-sent", "");
        });
      }, 0);
      return;
    }
    dirty = dirty.filter(function (f) { return f !== form; });
    event.preventDefault();
    // blocked with aria-disabled, not disabled: a disabled button loses the focus
    if (button && (button.disabled || button.getAttribute("aria-disabled") === "true")) return;
    busy(button, true);
    if (button) { button.setAttribute("aria-disabled", "true"); button.setAttribute("data-sent", ""); }
    var shownImg = null, shownSrc = "";
    if (live && form.hasAttribute("data-expect")) {
      ++generation;  // a refresh that started before this press must not end its wait
      var frame = live.querySelector(".frame");
      var img = live.querySelector(".frame img");
      // the frame shows this picture next: show it at once
      var guess = form.getAttribute("data-optimistic") === "previous" ? behind : ahead;
      if (form.hasAttribute("data-optimistic") && img && guess && guess.complete &&
          guess.naturalWidth) {
        shownImg = img;
        shownSrc = img.src;
        img.src = guess.src;
        var side = live.querySelector(".now-side");
        if (side) side.classList.add("changing");
      } else if (frame && !frame.contains(button)) {  // a button in the frame spins itself
        frame.classList.add("changing");
      }
      settle();
      var image = form.getAttribute("data-expect") === "image";
      waiting = { image: image, state: stateOf(live, image), timer: setTimeout(function () {
        waiting = null;
        toast(T.noAnswer);
        refresh();
      }, image ? 8000 : 20000) };
    }
    var body = new FormData(form);
    // the pressed submit button is not part of FormData(form): its name/value is the mark
    if (button && button.name) body.append(button.name, button.value);
    var done = button && button.getAttribute("data-toast");
    fetch(form.getAttribute("action"), {
      method: "POST", body: body, headers: { "X-Requested-With": "fetch" },
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      if (done) toast(done);
      // sent: from now on the live view shows what the frame does (for example the
      // duration of the running mode), not the choice of this tab
      form.removeAttribute("data-edited");
      if (live) refresh();
    }).catch(function () {
      settle();
      toast(T.failed);
      busy(button, false);
      if (button) { button.removeAttribute("aria-disabled"); button.removeAttribute("data-sent"); }
      if (shownImg) shownImg.src = shownSrc;  // the press did not reach the frame
      if (live) {
        live.querySelectorAll(".changing").forEach(function (el) { el.classList.remove("changing"); });
        refresh();
      }
    });
  });

  // "Check for updates" found a due update: start the same countdown at once, so that
  // the button cancels the update during the 10 s before it starts
  document.querySelectorAll("form[data-countdown-auto]").forEach(function (form) {
    var button = form.querySelector("[type=submit]");
    if (button) startCountdown(form, button);
  });

  // back/forward cache: a page that comes back must not keep its buttons blocked
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    unbusyAll();
    if (live) startWait();
  });

  // a link to a card that is folded (Settings › System): open it
  function openTarget() {
    var id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { return; }
    var el = id && document.getElementById(id);
    var fold = el && el.closest("details");
    if (fold && !fold.open) { fold.open = true; el.scrollIntoView(); }
  }
  openTarget();
  window.addEventListener("hashchange", openTarget);

  // fields that only matter for some choices: data-show-when="name=value&other=a|b".
  // Without JavaScript all fields stay visible and the server ignores what does not apply.
  function valueOf(form, name) {
    var els = form.querySelectorAll("[name='" + name + "']");
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.type === "checkbox") { if (el.checked) return el.value || "on"; continue; }
      if (el.type === "radio") { if (el.checked) return el.value; continue; }
      if (el.type !== "hidden" || els.length === 1) return el.value;
    }
    return "";
  }
  function applyShowWhen(form) {
    form.querySelectorAll("[data-show-when]").forEach(function (el) {
      var show = el.getAttribute("data-show-when").split("&").every(function (cond) {
        var parts = cond.split("=");
        return parts[1].split("|").indexOf(valueOf(form, parts[0])) >= 0;
      });
      el.hidden = !show;
      if (!show) {  // a hidden field must not block the form with an invalid value
        el.querySelectorAll("input, select, textarea").forEach(function (input) {
          if (input.checkValidity && !input.checkValidity() && "defaultValue" in input) {
            input.value = input.defaultValue;
          }
        });
      }
    });
  }
  document.querySelectorAll("form").forEach(function (form) {
    if (!form.querySelector("[data-show-when]")) return;
    applyShowWhen(form);
    form.addEventListener("change", function () { applyShowWhen(form); });
  });

  // language: a click submits at once; arrow keys only select (the button saves), so
  // keyboard users can move through the choices without a page load each time
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    var pointer = false;
    var save = el.form.querySelector(".lang-save");
    if (save) save.hidden = true;  // shown only after a choice by keyboard
    el.closest("label").addEventListener("pointerdown", function () { pointer = true; });
    el.addEventListener("keydown", function () { pointer = false; });
    el.addEventListener("change", function () {
      if (pointer) el.form.submit();
      else if (save) save.hidden = false;
      pointer = false;
    });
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

  // the update log follows its newest line; scrolled up by the user, it stays where it
  // is, and scrolled back to the end, it follows again
  var followLog = function (box) {
    var held = false;
    var toEnd = function () { if (!held) box.scrollTop = box.scrollHeight; };
    box.addEventListener("scroll", function () {
      held = box.scrollTop + box.clientHeight < box.scrollHeight - 8;
    }, { passive: true });
    var details = box.closest("details");
    if (details) details.addEventListener("toggle", function () { if (details.open) toEnd(); });
    toEnd();
    return toEnd;
  };
  document.querySelectorAll("[data-update-log]").forEach(function (box) {
    box.pishowFollow = followLog(box);
  });

  // pishow's own update: poll until it is done, then load the page again (GET, so that
  // the form is not sent twice). The server restarts meanwhile; failed requests retry.
  // self-update: the log follows while it runs; the page reloads when it has ended.
  // The server restarts during the update, so failed requests are simply tried again.
  var updating = document.querySelector("[data-update-running]");
  if (updating) {
    var logBox = updating.querySelector("[data-update-log]");
    var doneOnce = false;
    // "due" starts the update a little later: an end counts only after it ran, or 60 s
    var seenRunning = false, since = Date.now();
    // the page loads again only when the server answers for sure: the update restarts
    // it, and a browser that loads the page in that moment shows its own error page
    var reloadWhenUp = function () {
      var target = window.location.pathname + "?updated=" + Date.now() + "#update";
      fetch(window.location.pathname, { method: "HEAD", cache: "no-store" })
        .then(function (r) {
          if (!r.ok) { setTimeout(poll, 2000); return; }
          // unsaved changes: the browser would ask, and "Stay" would end the polling
          if (dirty.length) toast(T.updated, true);
          else window.location.assign(target);
        })
        .catch(function () { setTimeout(poll, 3000); });
    };
    var poll = function () {
      fetch(updating.getAttribute("data-update-running"), { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (s && logBox && s.log) {
            var text = s.log.join("\n");
            if (logBox.textContent !== text) {
              logBox.textContent = text;
              if (logBox.pishowFollow) logBox.pishowFollow();  // the newest line in view
            }
          }
          if (s && s.running) seenRunning = true;
          if (s && !s.running && (seenRunning || Date.now() - since > 60000)) {
            // finished: the log has its result, or "not running" twice in a row
            if (s.last_result || doneOnce) { reloadWhenUp(); return; }
            doneOnce = true;
          } else {
            doneOnce = false;
          }
          setTimeout(poll, 2000);
        })
        .catch(function () { setTimeout(poll, 3000); });
    };
    if (logBox) logBox.scrollTop = logBox.scrollHeight;
    setTimeout(poll, 2000);
  }

  // page of a picture source: the log follows a running sync. When a run starts or ends,
  // only this part of the page is loaded again, so that changes in the form above stay.
  var followSync = function (part) {
    var url = part.getAttribute("data-sync-running");
    if (!url) return;
    var known = Number(part.getAttribute("data-sync-run"));
    var refresh = function () {
      fetch(window.location.pathname, { cache: "no-store" })
        .then(function (r) { return r.ok ? r.text() : Promise.reject(); })
        .then(function (html) {
          var fresh = new DOMParser().parseFromString(html, "text/html").querySelector("[data-sync]");
          if (!fresh) return;
          var was = part.querySelector("details"), now = fresh.querySelector("details");
          if (was && now) now.open = was.open;
          fresh = document.importNode(fresh, true);
          part.replaceWith(fresh);
          formatLocalTimes(fresh);
          var box = fresh.querySelector("[data-update-log]");
          if (box) box.pishowFollow = followLog(box);
          followSync(fresh);
        })
        .catch(function () { setTimeout(poll, 3000); });
    };
    var poll = function () {
      if (document.hidden) { setTimeout(poll, 2000); return; }
      fetch(url, { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
        .then(function (s) {
          var run = s.last_sync ? s.last_sync.id : 0;
          if (!s.syncing || run !== known) { refresh(); return; }
          var box = part.querySelector("[data-update-log]"), text = s.log.join("\n");
          if (box && box.textContent !== text) {
            box.textContent = text;
            if (box.pishowFollow) box.pishowFollow();
          }
          setTimeout(poll, 2000);
        })
        .catch(function () { setTimeout(poll, 5000); });
    };
    setTimeout(poll, 1000);
  };
  document.querySelectorAll("[data-sync]").forEach(followSync);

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
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    // progress "3 of 10 uploaded": the form goes in one request; the bytes sent tell
    // which files are through. The server answers with a redirect to the result.
    var progress = form.querySelector("[data-upload-progress]");
    if (!progress || !window.FormData) return;
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented || !input.files.length) return;
      event.preventDefault();
      var files = Array.prototype.slice.call(input.files), sum = 0;
      var ends = files.map(function (f) { sum += f.size; return sum; });
      var show = function (done) {
        progress.textContent = progress.getAttribute("data-upload-progress")
          .replace("{n}", done).replace("{total}", files.length);
        progress.hidden = false;
      };
      var failed = function () {
        progress.hidden = true;
        unbusyAll();
        toast(T.failed);
      };
      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action);
      xhr.upload.addEventListener("progress", function (e) {
        if (!e.lengthComputable) return;
        var sent = e.loaded / e.total * sum;  // the form adds a little to each file
        show(ends.filter(function (end) { return end <= sent; }).length);
      });
      xhr.upload.addEventListener("load", function () { show(files.length); });
      xhr.addEventListener("load", function () {
        if (xhr.status < 400 && xhr.responseURL && xhr.responseURL !== form.action) {
          location.assign(xhr.responseURL);
        } else {
          failed();
        }
      });
      xhr.addEventListener("error", failed);
      show(0);
      xhr.send(new FormData(form));
    });
  });

  // secrets are blurred until clicked (or focused: CSS, also without JavaScript)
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
  function formatLocalTimes(root) {
    root.querySelectorAll("time[data-local]").forEach(function (el) {
      var d = new Date(el.getAttribute("data-local"));
      if (!isNaN(d)) el.textContent = d.toLocaleString(document.documentElement.lang);
    });
  }
  formatLocalTimes(document);

  // overlay settings: the drawing follows the fields while they change. The box holds the
  // template filled with an invented picture; the server fills it in (same rules as on the
  // frame), the browser measures the text. Geometry as in _overlay_diagram.html.
  var diagram = document.querySelector("[data-overlay-diagram]");
  if (diagram) {
    var W = 160, H = 90;
    var NS = "http://www.w3.org/2000/svg";
    var field = function (name) { return document.getElementById("f-" + name); };
    var num = function (name, lo, hi, dflt) {
      var n = parseFloat((field(name) || {}).value);
      return isNaN(n) ? dflt : Math.min(hi, Math.max(lo, n));
    };
    var set = function (el, attrs) {
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    };
    var box = diagram.querySelector("[data-box]");
    var editMode = "text";
    var lines = Array.prototype.map.call(box.querySelectorAll("text"), function (t) { return t.textContent; });
    var fontOf = function () {  // the font and weight of the settings, for the text
      var fontEl = field("font");  // none here: the saved one of Settings › Display
      var name = fontEl ? fontEl.value : diagram.getAttribute("data-font") || "";
      var boldEl = diagram.closest("form").querySelector("[name=bold]");
      var bold = boldEl ? boldEl.checked : diagram.hasAttribute("data-bold");
      diagram.setAttribute("data-font", name);
      if (bold) diagram.setAttribute("data-bold", ""); else diagram.removeAttribute("data-bold");
      return name ? (bold ? "700 " : "400 ") + "10px pishow-" + name : "";
    };
    var draw = function () {
      var wanted = fontOf();
      if (wanted && document.fonts && !document.fonts.check(wanted)) {
        document.fonts.load(wanted).then(draw, function () {});  // measure once it is there
      }
      var kindEl = field("corner");
      var kind = kindEl ? kindEl.value : "map";
      var switchEl = diagram.closest("form").querySelector("[name=enabled]");
      var enabled = switchEl ? switchEl.checked : true;
      // font and text size come from Settings › Display (ADR 0075)
      var size = parseFloat(diagram.getAttribute("data-size"));
      var fs = Math.max(3.6, H * (isNaN(size) ? 3 : size) / 100), fs2 = fs * 0.8;
      // one distance from both edges, in % of the shorter side (H)
      var mx = num("margin_pct", 0, 25, 0) * H / 100, my = mx;
      var Q = H * num("corner_size_pct", 8, 30, 18) / 100;
      var label = kind === "qr" && !((field("qr_text") || {}).value || "").trim();  // "Live-Info"
      var LH = label ? Q * 0.2 : 0;
      var QH = kind === "map" ? Q * 0.75 : Q + LH;
      var qmx = num("corner_margin_pct", 0, 25, 0) * H / 100, qmy = qmx;
      // the dark box behind the map or the code is a little larger (render.boxed)
      var qbg = num("corner_background_pct", 0, 100, 0);
      var QP = qbg > 0 ? (kind === "map" ? Q : Q + LH) * 0.08 : 0;
      // the text stays left of the map or the code, as on the frame: cut with …
      var keep = kind === "off" ? mx : Math.max(mx, qmx + Q + 2 * QP + Q * 0.1);
      var maxW = Math.max(10, W - mx - keep - 1.6 * fs);
      var boxText = box.querySelector("[data-box-text]");
      boxText.querySelectorAll("text").forEach(function (t) { t.remove(); });
      var y = fs * 0.5, width = 0;
      lines.forEach(function (line, i) {
        var size = i ? fs2 : fs;
        var t = document.createElementNS(NS, "text");
        t.setAttribute("class", i ? "more" : "first");
        t.setAttribute("font-size", size.toFixed(2));
        t.setAttribute("y", (y + size).toFixed(1));
        t.setAttribute("x", (0.8 * fs).toFixed(1));
        t.textContent = line;
        boxText.appendChild(t);
        var w = t.getComputedTextLength ? t.getComputedTextLength() : 0;
        var cut = line;
        while (w > maxW && cut.length > 1) {
          cut = cut.slice(0, -1);
          t.textContent = cut.replace(/\s+$/, "") + "…";
          w = t.getComputedTextLength();
        }
        width = Math.max(width, w || line.length * size * 0.55);
        y += size * 1.38;
      });
      var BW = width + 1.6 * fs, BH = y - fs * 0.38 + fs * 0.5;
      var bx = mx, by = H - my - BH;
      box.toggleAttribute("hidden", !lines.length || !enabled);
      set(box, { transform: "translate(" + bx.toFixed(1) + " " + by.toFixed(1) + ")" });
      set(box.querySelector("[data-box-bg]"), {
        width: BW.toFixed(1), height: BH.toFixed(1), rx: (fs * 0.6).toFixed(1),
        "fill-opacity": (num("background_pct", 0, 100, 45) / 100).toFixed(2) });
      set(boxText, { opacity: (num("opacity_pct", 20, 100, 100) / 100).toFixed(2) });
      var qr = diagram.querySelector("[data-qr]");
      var gx = W - qmx - Q - QP, gy = H - qmy - QH - QP;
      qr.toggleAttribute("hidden", kind === "off");
      qr.querySelector("[data-map]").toggleAttribute("hidden", kind !== "map");
      qr.querySelector("[data-code]").toggleAttribute("hidden", kind !== "qr");
      set(qr, { transform: "translate(" + gx.toFixed(1) + " " + gy.toFixed(1) + ")" });
      set(qr.querySelector("[data-qr-fg]"), { opacity: (num("corner_opacity_pct", 20, 100, 100) / 100).toFixed(2) });
      set(qr.querySelector("[data-qr-bg]"), {
        x: (-QP).toFixed(2), y: (-QP).toFixed(2), width: (Q + 2 * QP).toFixed(1),
        height: (QH + 2 * QP).toFixed(1), rx: (QP * 1.2).toFixed(2),
        "fill-opacity": (qbg / 100).toFixed(2) });
      set(qr.querySelector("[data-map]"), { transform: "scale(" + (Q / 12.6).toFixed(3) + ")" });
      set(qr.querySelector("[data-qr-paper]"), { width: Q.toFixed(1), height: (Q + LH).toFixed(1) });
      var qrLabel = qr.querySelector("[data-qr-label]");
      qrLabel.toggleAttribute("hidden", !label);
      set(qrLabel, { x: (Q / 2).toFixed(1), y: (LH * 0.8).toFixed(2), "font-size": (Q * 0.13).toFixed(2) });
      set(qr.querySelector("[data-qr-ink]"), {
        transform: "translate(0 " + LH.toFixed(2) + ") scale(" + (Q / 12.6).toFixed(3) + ")" });
      var dimX = diagram.querySelector("[data-dim-x]");
      var dimY = diagram.querySelector("[data-dim-y]");
      if (editMode === "corner") {
        // the lines follow the map or the code, not the text, while its fields are edited
        set(dimX, { x1: W, x2: gx + Q + QP, y1: gy + QH / 2, y2: gy + QH / 2 });
        set(dimY, { x1: gx + Q / 2, x2: gx + Q / 2, y1: H, y2: gy + QH + QP });
      } else {
        set(dimX, { x1: 0, x2: bx, y1: by + BH / 2, y2: by + BH / 2 });
        set(dimY, { x1: bx + BW / 2, x2: bx + BW / 2, y1: H, y2: by + BH });
      }
    };
    var timer = null, asked = 0;
    var resample = function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        var mine = ++asked;
        fetch(diagram.getAttribute("data-sample") + "?template=" +
              encodeURIComponent(field("template").value), { headers: { "X-Requested-With": "fetch" } })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (d) { if (d && mine === asked) { lines = d.lines; draw(); } })
          .catch(function () {});
      }, 250);
    };
    var form = diagram.closest("form");
    var reset = form.querySelector("[data-overlay-reset]");
    var resetValues = reset ? JSON.parse(reset.getAttribute("data-overlay-reset")) : null;
    var syncReset = function () {
      if (!reset || !resetValues) return;
      reset.hidden = Object.keys(resetValues).every(function (k) {
        var el = field(k);
        return !el || el.value === String(resetValues[k]);
      });
    };
    form.addEventListener("input", function (e) {
      if (e.target.name === "template") resample(); else draw();
      syncReset();
    });
    form.addEventListener("change", function () { draw(); syncReset(); });
    draw();
    syncReset();

    // drag the text box or the map/QR code: their places are fixed (text bottom left, map
    // or code bottom right, ADR 0056); dragging sets their distances from the edges
    var svg = diagram.querySelector("svg");
    var toSvg = function (e) {
      var m = svg.getScreenCTM();
      if (!m) return null;
      var p = svg.createSVGPoint();
      p.x = e.clientX; p.y = e.clientY;
      return p.matrixTransform(m.inverse());
    };
    var put = function (name, val) {
      var el = field(name);
      if (!el || el.value === String(val)) return;
      el.value = String(val);
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    };
    var drag = null;
    [[box, "", false], [diagram.querySelector("[data-qr]"), "corner_", true]].forEach(function (pair) {
      var el = pair[0], prefix = pair[1], right = pair[2];
      if (!field(prefix + "margin_pct")) return;
      el.classList.add("draggable");
      el.addEventListener("pointerdown", function (e) {
        var p = toSvg(e), r = el.getBBox(), t = el.transform.baseVal.consolidate();
        if (!p || !t) return;
        e.preventDefault();
        el.setPointerCapture(e.pointerId);
        // the box behind the map or the code reaches beyond the place the group is at
        drag = { el: el, dx: p.x - t.matrix.e - r.x, dy: p.y - t.matrix.f - r.y, w: r.width, h: r.height };
        el.classList.add("dragging");
        editing(prefix ? "corner" : "text");  // the fields of what is moved
      });
      el.addEventListener("pointermove", function (e) {
        if (!drag || drag.el !== el) return;
        var p = toSvg(e);
        if (!p) return;
        var x = p.x - drag.dx, y = p.y - drag.dy;
        // one distance for both edges: the mean of the two gaps, in % of the shorter side
        var gapX = right ? W - x - drag.w : x, gapY = H - y - drag.h;
        put(prefix + "margin_pct", Math.round(Math.min(25, Math.max(0, (gapX + gapY) / 2 * 100 / H))));
      });
      var stop = function () {
        if (drag && drag.el === el) { el.classList.remove("dragging"); drag = null; }
      };
      el.addEventListener("pointerup", stop);
      el.addEventListener("pointercancel", stop);
    });
    var hint = diagram.querySelector("[data-drag-hint]");
    if (hint) hint.hidden = false;

    // which fields show: those of the picture info or those of the QR code
    var groups = form.querySelectorAll("[data-group]");
    var toggle = form.querySelector("[data-edit-toggle]");
    function editing(which) {
      editMode = which;
      if (toggle) {
        groups.forEach(function (g) { g.hidden = g.getAttribute("data-group") !== which; });
        toggle.querySelectorAll("input").forEach(function (i) { i.checked = i.value === which; });
      }
      draw();
    }
    if (toggle) {
      toggle.hidden = false;
      toggle.querySelectorAll("input").forEach(function (i) {
        i.addEventListener("change", function () { if (i.checked) editing(i.value); });
      });
      // a field with an error decides; else the picture info
      var wrong = form.querySelector("[data-group] .has-error");
      editing(wrong ? wrong.closest("[data-group]").getAttribute("data-group") : "text");
      form.addEventListener("invalid", function (event) {
        var group = event.target.closest("[data-group]");
        // Focus the first invalid field in document order, even if it was initially hidden.
        if (group && event.target === form.querySelector(":is(input, select, textarea):invalid")) {
          editing(group.getAttribute("data-group"));
        }
      }, true);
    }
    // distances back to the defaults, no box behind the text
    if (reset) {
      reset.addEventListener("click", function () {
        Object.keys(resetValues).forEach(function (k) { put(k, resetValues[k]); });
      });
    }
  }

  // word filter of the slideshow: a compact searchable list, an add field and matches
  // while typing. Only a page of entries is in the DOM, so hundreds of words stay fast.
  document.querySelectorAll("[data-exclude]").forEach(function (root) {
    var ui = root.querySelector("[data-exclude-ui]");
    var source = root.querySelector("textarea[name=exclude]");
    var input = root.querySelector("#f-exclude-add");
    if (!ui || !source || !input) return;
    var addBtn = root.querySelector("[data-exclude-add]");
    var list = root.querySelector("[data-exclude-list]");
    var empty = root.querySelector("[data-exclude-empty]");
    var search = root.querySelector("[data-exclude-search]");
    var countLabel = root.querySelector("[data-exclude-count]");
    var noMatch = root.querySelector("[data-exclude-no-match]");
    var moreWrap = root.querySelector("[data-exclude-more-wrap]");
    var moreBtn = root.querySelector("[data-exclude-more]");
    var shownLabel = root.querySelector("[data-exclude-shown]");
    var suggestions = root.querySelector("[data-exclude-suggestions]");
    var suggestionList = root.querySelector("[data-exclude-suggestions-list]");
    var hint = root.querySelector("[data-exclude-hint]");
    var editHint = root.querySelector("[data-exclude-edit-hint]");
    var existsText = root.getAttribute("data-exists-text") || "{term}";
    var removeLabel = root.getAttribute("data-remove-label") || "Remove";
    var editLabel = root.getAttribute("data-edit-label") || "Edit";
    var doneLabel = root.getAttribute("data-done-label") || "OK";
    var cancelLabel = root.getAttribute("data-cancel-label") || "Cancel";
    var countOne = root.getAttribute("data-count-one") || "{n}";
    var countMany = root.getAttribute("data-count-many") || "{n}";
    var shownText = root.getAttribute("data-shown-text") || "{shown} / {n}";
    var terms = source.value.split(/\r?\n/).map(function (line) {
      return line.trim();
    }).filter(function (line) { return line.length > 0; });
    var lowerTerms = [];
    var PAGE = 100;
    var limit = PAGE;
    var editing = -1;
    var draft = "";
    var editInput = null;

    function reindex() {
      lowerTerms = terms.map(function (term) { return term.toLowerCase(); });
    }
    function sync() {
      // the entry in the editor counts already while typing, so that Save works at once
      var value = draft.replace(/\s*[\r\n]+\s*/g, "").trim();
      var live = editing >= 0 && value && clashIndex(editing, value) < 0;
      source.value = terms.map(function (term, i) {
        return live && i === editing ? value : term;
      }).join("\n");
      source.dispatchEvent(new Event("input", { bubbles: true }));
      source.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function countText(n) {
      return (n === 1 ? countOne : countMany).replace("{n}", n);
    }
    function shownTextFor(shown, n) {
      return shownText.replace("{shown}", shown).replace("{n}", n);
    }
    function duplicateIndex(term) {
      var key = term.toLowerCase();
      return lowerTerms.indexOf(key);
    }
    function clashIndex(index, term) {
      if (!term) return -1;
      var key = term.toLowerCase();
      for (var i = 0; i < lowerTerms.length; i++) {
        if (i !== index && lowerTerms[i] === key) return i;
      }
      return -1;
    }
    function showEditDuplicate(term) {
      if (!editHint) return;
      editHint.hidden = !term;
      if (term) editHint.textContent = existsText.replace("{term}", term);
    }
    function fitEdit(field) {
      field.style.height = "auto";
      field.style.height = field.scrollHeight + "px";
    }
    function renderList() {
      list.textContent = "";
      editInput = null;
      var query = search ? search.value.trim().toLowerCase() : "";
      var indices = [];
      for (var i = terms.length - 1; i >= 0; i--) {  // new entries are at the end: newest first
        if (!query || i === editing || lowerTerms[i].indexOf(query) >= 0) indices.push(i);
      }
      var visible = indices.slice(0, limit);
      var fragment = document.createDocumentFragment();
      visible.forEach(function (index) {
        var term = terms[index];
        var li = document.createElement("li");
        li.className = "exclude-item";
        if (index === editing) {
          li.classList.add("editing");
          // several lines, so that a long path is visible as a whole and its parts are
          // easy to delete; the entry itself stays one line
          var edit = document.createElement("textarea");
          edit.rows = 1;
          edit.className = "exclude-edit keeper-ignore";
          edit.value = draft;
          edit.autocomplete = "off";
          edit.spellcheck = false;
          edit.setAttribute("data-lpignore", "true");
          edit.setAttribute("data-1p-ignore", "true");
          edit.setAttribute("data-bwignore", "true");
          edit.setAttribute("data-protonpass-ignore", "true");
          edit.setAttribute("data-form-type", "other");
          edit.setAttribute("aria-label", editLabel + ": " + term);
          edit.addEventListener("input", function () {
            if (/[\r\n]/.test(edit.value)) {  // pasted, or Enter on some phones
              edit.value = edit.value.replace(/\s*[\r\n]+\s*/g, "");
            }
            draft = edit.value;
            fitEdit(edit);
            sync();
            var value = draft.trim();
            var clash = clashIndex(editing, value);
            edit.classList.toggle("invalid", !value || clash >= 0);
            showEditDuplicate(clash >= 0 ? terms[clash] : "");
          });
          edit.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
              event.preventDefault();
              commitEdit(true);
            } else if (event.key === "Escape") {
              event.preventDefault();
              cancelEdit();
            }
          });
          edit.addEventListener("blur", function () { commitEdit(false); });
          li.appendChild(edit);
          var buttons = document.createElement("div");
          buttons.className = "actions";
          [[doneLabel, function () { commitEdit(true); }, ""],
            [cancelLabel, cancelEdit, "ghost"]].forEach(function (spec) {
            var b = document.createElement("button");
            b.type = "button";
            b.className = spec[2];
            b.textContent = spec[0];
            // the text field keeps the focus: leaving it would take the entry over first
            b.addEventListener("pointerdown", function (event) { event.preventDefault(); });
            b.addEventListener("mousedown", function (event) { event.preventDefault(); });
            b.addEventListener("click", spec[1]);
            buttons.appendChild(b);
          });
          li.appendChild(buttons);
          editInput = edit;
        } else {
          var text = document.createElement("button");
          text.type = "button";
          text.className = "exclude-item-text";
          text.textContent = term;
          text.title = editLabel + ": " + term;
          text.setAttribute("aria-label", editLabel + ": " + term);
          text.addEventListener("click", function () { startEdit(index); });
          var remove = document.createElement("button");
          remove.type = "button";
          remove.className = "pill-btn";
          remove.title = removeLabel;
          remove.setAttribute("aria-label", removeLabel + ": " + term);
          var removeIcon = root.querySelector("template[data-remove-icon]");
          if (removeIcon) remove.appendChild(removeIcon.content.cloneNode(true));
          else remove.textContent = "×";
          remove.addEventListener("click", function () {
            terms.splice(index, 1);
            reindex();
            if (editing > index) editing--;
            sync();
            renderAll();
            input.focus();
          });
          li.appendChild(text);
          li.appendChild(remove);
        }
        fragment.appendChild(li);
      });
      list.appendChild(fragment);
      if (countLabel) {
        countLabel.textContent = query && search
          ? shownTextFor(indices.length, terms.length)
          : countText(terms.length);
      }
      if (noMatch) noMatch.hidden = !(query && terms.length > 0 && indices.length === 0);
      if (moreWrap) moreWrap.hidden = indices.length <= visible.length;
      if (shownLabel && indices.length > visible.length) {
        shownLabel.textContent = shownTextFor(visible.length, indices.length);
      }
      if (empty) empty.hidden = terms.length > 0;
    }
    function renderSuggestions() {
      var query = input.value.trim();
      var lower = query.toLowerCase();
      var duplicate = query ? duplicateIndex(query) : -1;
      var matches = [];
      var seen = {};
      if (query) {
        for (var i = terms.length - 1; i >= 0 && matches.length < 8; i--) {
          var key = lowerTerms[i];
          if (key.indexOf(lower) >= 0 && !seen[key]) {
            seen[key] = true;
            matches.push(terms[i]);
          }
        }
      }
      suggestionList.textContent = "";
      matches.forEach(function (term) {
        var li = document.createElement("li");
        var button = document.createElement("button");
        button.type = "button";
        button.className = "exclude-suggestion";
        button.textContent = term;
        button.addEventListener("click", function () {
          input.value = term;
          renderSuggestions();
          input.focus();
        });
        li.appendChild(button);
        suggestionList.appendChild(li);
      });
      suggestions.hidden = matches.length === 0;
      addBtn.disabled = !query || duplicate >= 0;
      hint.hidden = duplicate < 0;
      if (duplicate >= 0) {
        hint.textContent = existsText.replace("{term}", terms[duplicate]);
      }
    }
    function renderAll() {
      renderList();
      renderSuggestions();
      if (editing < 0) showEditDuplicate("");
    }
    function startEdit(index) {
      editing = index;
      draft = terms[index];
      input.value = "";
      showEditDuplicate("");
      renderAll();
      if (editInput) {
        fitEdit(editInput);
        editInput.focus();
        editInput.setSelectionRange(draft.length, draft.length);
      }
    }
    function cancelEdit() {
      if (editing < 0) return;
      editing = -1;
      draft = "";
      showEditDuplicate("");
      sync();
      renderAll();
    }
    function commitEdit(keepOnError) {
      if (editing < 0) return;
      var index = editing;
      var value = draft.trim();
      var clash = clashIndex(index, value);
      if (!value) {
        if (keepOnError) {
          if (editInput) { editInput.classList.add("invalid"); editInput.focus(); }
          return;
        }
        cancelEdit();
        return;
      }
      if (clash >= 0) {
        if (keepOnError) {
          if (editInput) { editInput.classList.add("invalid"); editInput.focus(); }
          showEditDuplicate(terms[clash]);
          return;
        }
        cancelEdit();
        return;
      }
      editing = -1;
      terms[index] = value;
      reindex();
      draft = "";
      showEditDuplicate("");
      sync();
      renderAll();
    }
    function addTerm() {
      var term = input.value.trim();
      if (!term) return;
      var duplicate = duplicateIndex(term);
      if (duplicate >= 0) {
        input.value = terms[duplicate];
        renderSuggestions();
        input.focus();
        return;
      }
      terms.push(term);
      reindex();
      sync();
      input.value = "";
      limit = PAGE;
      renderAll();
      input.focus();
    }

    reindex();
    ui.hidden = false;
    source.hidden = true;
    var label = root.closest(".field");
    label = label && label.querySelector("[data-exclude-label]");
    if (label) label.htmlFor = input.id;
    input.addEventListener("input", renderSuggestions);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        addTerm();
      } else if (event.key === "Escape") {
        input.value = "";
        renderSuggestions();
      }
    });
    addBtn.addEventListener("click", addTerm);
    if (search) {
      search.addEventListener("input", function () { limit = PAGE; renderList(); });
      search.addEventListener("keydown", function (event) {
        if (event.key === "Enter") event.preventDefault();  // a search does not save the list
      });
    }
    if (moreBtn) {
      moreBtn.addEventListener("click", function () { limit += PAGE; renderList(); });
    }
    renderAll();
  });

  // placeholder chips: a click puts the placeholder into the template where the cursor is
  document.querySelectorAll("[data-placeholders]").forEach(function (box) {
    var area = document.getElementById(box.getAttribute("data-placeholders"));
    if (!area) return;
    box.addEventListener("click", function (event) {
      var chip = event.target.closest("[data-insert]");
      if (!chip) return;
      var text = chip.getAttribute("data-insert");
      var start = area.selectionStart, end = area.selectionEnd;
      area.value = area.value.slice(0, start) + text + area.value.slice(end);
      area.focus();
      area.selectionStart = area.selectionEnd = start + text.length;
      area.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });

  // covered edges: the drawing follows the fields, and the frame shows its test picture
  var edges = document.querySelector("[data-edges]");
  if (edges) {
    var sides = ["top", "right", "bottom", "left"];
    var value = function (side) {
      var n = parseFloat((document.getElementById("f-edge_" + side + "_pct") || {}).value);
      return isNaN(n) ? 0 : Math.round(Math.min(20, Math.max(0, n)) * 10) / 10;
    };
    var pending = null;
    var reset = edges.querySelector("[data-edges-reset]");
    var syncReset = function () {
      if (reset) reset.hidden = !sides.some(function (s) { return value(s) > 0; });
    };
    var update = function () {
      var v = {};
      sides.forEach(function (s) { v[s] = value(s); });
      edges.querySelectorAll("[data-edges-visible]").forEach(function (rect) {
        rect.setAttribute("x", (160 * v.left / 100).toFixed(1));
        rect.setAttribute("y", (90 * v.top / 100).toFixed(1));
        rect.setAttribute("width", (160 * (100 - v.left - v.right) / 100).toFixed(1));
        rect.setAttribute("height", (90 * (100 - v.top - v.bottom) / 100).toFixed(1));
      });
      syncReset();
      clearTimeout(pending);
      pending = setTimeout(function () {
        var body = new FormData();
        sides.forEach(function (s) { body.append("edge_" + s + "_pct", v[s]); });
        fetch(edges.getAttribute("data-edges"), {
          method: "POST", body: body, headers: { "X-Requested-With": "fetch" } })
          .then(function (r) {
            var hint = edges.querySelector("[data-edges-live]");
            hint.hidden = !r.ok;
            clearTimeout(hintTimer);  // the frame ends its test picture after 2 minutes
            hintTimer = setTimeout(function () { hint.hidden = true; }, 120000);
          })
          .catch(function () {});
      }, 200);
    };
    var hintTimer = null;
    edges.addEventListener("input", update);
    // − and + beside each field: typing numbers on a phone is slow. Steps of 0.1 %
    // (1 to 2 px on Full HD, ADR 0062); holding a button repeats it, faster after 1 s.
    var percent = function (n) {
      var text = n.toFixed(1);
      return (document.documentElement.lang === "de" ? text.replace(".", ",") : text) + " %";
    };
    edges.querySelectorAll(".unit-input").forEach(function (wrap) {
      var input = wrap.querySelector("input");
      var step = function (d) {
        var n = Math.round(((parseFloat(input.value) || 0) + d) * 10) / 10;
        input.value = Math.min(+input.max || 20, Math.max(+input.min || 0, n)).toFixed(1);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      };
      wrap.querySelectorAll("[data-step]").forEach(function (button) {
        var d = +button.getAttribute("data-step");
        var hold = null, repeat = null, started = 0, held = false;
        var stop = function () {
          clearTimeout(hold); clearInterval(repeat); hold = repeat = null;
          if (held) input.dispatchEvent(new Event("change", { bubbles: true }));
        };
        button.hidden = false;
        button.addEventListener("pointerdown", function (event) {
          if (event.button) return;
          held = false;
          started = Date.now();
          hold = setTimeout(function () {
            held = true;
            repeat = setInterval(function () { step(Date.now() - started > 1400 ? d * 5 : d); }, 80);
          }, 400);
        });
        ["pointerup", "pointerleave", "pointercancel"].forEach(function (name) {
          button.addEventListener(name, stop);
        });
        // a click is one step; after holding, the click that ends it adds nothing
        button.addEventListener("click", function () { if (held) { held = false; return; } step(d); });
      });
      // with the buttons the value is shown as text; the field stays for forms without script
      var shown = document.createElement("output");
      shown.setAttribute("for", input.id);
      shown.setAttribute("aria-live", "polite");
      var show = function () { shown.textContent = percent(parseFloat(input.value) || 0); };
      show();
      input.addEventListener("input", show);
      input.insertAdjacentElement("afterend", shown);
      wrap.classList.add("stepped");
    });
    syncReset();
    if (reset) {
      reset.addEventListener("click", function () {
        sides.forEach(function (s) {
          var input = document.getElementById("f-edge_" + s + "_pct");
          if (input && input.value !== "0") {
            input.value = "0";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
      });
    }
  }

  // Settings › Slideshow: share of each source while weights and selection change
  document.querySelectorAll("[data-mix]").forEach(function (list) {
    var form = list.closest("form");
    var rows = Array.prototype.slice.call(list.querySelectorAll("li"));
    var reset = form.querySelector("[data-mix-reset]");
    var defaults = reset ? JSON.parse(reset.getAttribute("data-mix-reset")) : null;
    var syncReset = function () {
      if (!reset || !defaults) return;
      var same = ["weighted", "favorites", "new_pictures"].every(function (name) {
        var el = form.querySelector("[name='" + name + "']");
        return !el || el.checked === !!defaults[name];
      });
      if (same) {
        same = rows.every(function (r) {
          var slider = r.querySelector("[data-weight]"), every = r.querySelector("[data-every]");
          return (!slider || slider.value === String(defaults.weight_step)) &&
            (!every || every.value === String(defaults.every_n));
        });
      }
      reset.hidden = same;
    };
    var update = function () {
      var switchEl = form.querySelector("[name=weighted]");
      var weighted = !!(switchEl && switchEl.checked);
      rows.forEach(function (r) {  // a source that is not ticked is grey
        r.classList.toggle("off", !r.querySelector("[name=sources]").checked);
      });
      var active = rows.filter(function (r) {
        return +r.getAttribute("data-count") > 0 && r.querySelector("[name=sources]").checked;
      });
      var bar0 = form.querySelector("[data-mix-bar]");
      if (bar0) bar0.toggleAttribute("hidden", !active.length);  // no share to draw
      var every = active.filter(function (r) {
        var input = r.querySelector("[data-every]");
        return input && +input.value > 0;
      });
      var pool = active.filter(function (r) { return every.indexOf(r) < 0; });
      var fallback = !pool.length;  // only "every N" sources: they mix like the others
      if (fallback) { pool = active; every = []; }
      // only one of weight and "every N" counts for a source: the other one is grey
      // (a disabled slider is not sent; the server keeps its weight)
      rows.forEach(function (r) {
        var slider = r.querySelector("[data-weight]"), input = r.querySelector("[data-every]");
        var everyOn = !!input && +input.value > 0;
        slider.disabled = everyOn && !fallback;
        slider.closest("label").classList.toggle("inactive", everyOn && !fallback);
        if (input) input.closest("label").classList.toggle("inactive", everyOn && fallback);
      });
      var base = function (r) {
        if (!weighted) return +r.getAttribute("data-count");
        var slider = r.querySelector("[data-weight]");
        return +slider.getAttribute("data-values").split(",")[+slider.value];
      };
      var total = pool.reduce(function (s, r) { return s + base(r); }, 0) || 1;
      var extra = every.reduce(function (s, r) { return s + 1 / +r.querySelector("[data-every]").value; }, 0);
      var bar = form.querySelector("[data-mix-bar]"), x = 0;
      rows.forEach(function (r) {
        var share = null;
        if (pool.indexOf(r) >= 0) share = base(r) / total / (1 + extra);
        else if (every.indexOf(r) >= 0) share = (1 / +r.querySelector("[data-every]").value) / (1 + extra);
        r.querySelector("[data-share]").textContent = share === null ? "–" :
          (share < 0.01 && share > 0 ? "< 1 %" : Math.round(share * 100) + " %");
        var slider = r.querySelector("[data-weight]");
        var word = slider.getAttribute("data-labels").split("|")[+slider.value];
        r.querySelector("[data-weight-label]").textContent = word;
        slider.setAttribute("aria-valuetext", word);  // the word, not the number 0–4
        var rect = bar && bar.querySelector('[data-bar="' + r.getAttribute("data-source") + '"]');
        if (rect) {
          rect.setAttribute("x", x.toFixed(2));
          rect.setAttribute("width", ((share || 0) * 100).toFixed(2));
          x += (share || 0) * 100;
        }
      });
      syncReset();
    };
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    update();
    if (reset) {
      reset.addEventListener("click", function () {
        var setValue = function (name, value) {
          var el = form.querySelector("[name='" + name + "']");
          if (!el || el.checked === !!value) return;
          el.checked = !!value;
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
        };
        setValue("weighted", defaults.weighted);
        setValue("favorites", defaults.favorites);
        setValue("new_pictures", defaults.new_pictures);
        rows.forEach(function (r) {
          var slider = r.querySelector("[data-weight]");
          if (slider && slider.value !== String(defaults.weight_step)) {
            slider.value = String(defaults.weight_step);
            slider.dispatchEvent(new Event("input", { bubbles: true }));
            slider.dispatchEvent(new Event("change", { bubbles: true }));
          }
          var every = r.querySelector("[data-every]");
          if (every && every.value !== String(defaults.every_n)) {
            every.value = String(defaults.every_n);
            every.dispatchEvent(new Event("input", { bubbles: true }));
            every.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
        update();
      });
    }
  });

  // Weekly schedules (ADR 0072): a timeline over text fields like "mon-fri 07:00-23:00".
  // data-week="days": one schedule, a row per day. data-week="rows": several schedules
  // (the info cards), a row per schedule for the day of the chosen tab; a card higher in
  // the list covers the ones below it. Without JavaScript, or when a text does not fit,
  // the text fields stay.
  var WEEK_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  var DAY_MIN = 1440, SNAP = 15;
  function weekMerge(list) {
    var out = [];
    list.slice().sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; }).forEach(function (w) {
      var last = out[out.length - 1];
      if (last && w[0] <= last[1]) last[1] = Math.max(last[1], w[1]);
      else out.push([w[0], w[1]]);
    });
    return out;
  }
  function weekParse(text) {
    var week = [[], [], [], [], [], [], []];
    var lines = text.split("\n");
    for (var i = 0; i < lines.length; i++) {
      var parts = lines[i].trim().split(/\s+/);
      if (!parts[0]) continue;
      var days = [];
      var specs = parts[0].toLowerCase().split(",");
      for (var j = 0; j < specs.length; j++) {
        var ab = specs[j].split("-");
        var a = WEEK_KEYS.indexOf(ab[0]), b = WEEK_KEYS.indexOf(ab.length > 1 ? ab[1] : ab[0]);
        if (ab.length > 2 || a < 0 || b < a) return null;
        for (var d = a; d <= b; d++) days.push(d);
      }
      for (var k = 1; k < parts.length; k++) {
        var m = /^(\d\d):(\d\d)-(\d\d):(\d\d)$/.exec(parts[k]);
        if (!m || +m[1] > 23 || +m[2] > 59 || +m[4] > 59) return null;
        var s = +m[1] * 60 + +m[2], e = +m[3] * 60 + +m[4];
        if (e > DAY_MIN || s >= e) return null;
        days.forEach(function (day) { week[day].push([s, e]); });
      }
    }
    return week.map(weekMerge);
  }
  function hhmm(min) {
    return ("0" + Math.floor(min / 60)).slice(-2) + ":" + ("0" + (min % 60)).slice(-2);
  }
  function span(w) { return hhmm(w[0]) + "–" + hhmm(w[1]); }
  function weekFormat(week) {  // the same text as schedule.format_week on the server
    var lines = [];
    var same = function (a, b) { return JSON.stringify(a) === JSON.stringify(b); };
    for (var d = 0; d < 7;) {
      var last = d;
      while (last < 6 && same(week[last + 1], week[d])) last++;
      if (week[d].length) {
        lines.push([d === last ? WEEK_KEYS[d] : WEEK_KEYS[d] + "-" + WEEK_KEYS[last]].concat(
          week[d].map(function (w) { return hhmm(w[0]) + "-" + hhmm(w[1]); })).join(" "));
      }
      d = last + 1;
    }
    return lines.join("\n");
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;
    return node;
  }
  document.querySelectorAll("[data-week]").forEach(function (root, rootIndex) {
    var W = JSON.parse(root.getAttribute("data-week-text"));
    var byRows = root.getAttribute("data-week") === "rows";
    var inputs = Array.prototype.slice.call(root.querySelectorAll("textarea[data-week-input]"));
    var weeks = inputs.map(function (input) { return weekParse(input.value); });
    if (!inputs.length || weeks.indexOf(null) >= 0) return;
    var dayNames = W.days.split(","), dayLong = W.daysLong.split(",");
    var now = new Date();
    var today = (now.getDay() + 6) % 7, nowMin = now.getHours() * 60 + now.getMinutes();
    var shownDay = today;
    var sel = null;  // the chosen window: {i: schedule, d: day, w: index}
    function iconOf(name) {
      var tpl = root.querySelector("template[data-week-icon='" + name + "']");
      return tpl ? tpl.content.cloneNode(true) : document.createTextNode("");
    }
    function iconButton(name, label, cls) {  // icon-only buttons name it in aria-label
      var b = el("button", cls || "");
      b.type = "button";
      b.appendChild(iconOf(name));
      if (/icon-only/.test(cls || "")) b.setAttribute("aria-label", label);
      else b.appendChild(el("span", "", label));
      return b;
    }
    function commit(i) {
      inputs[i].value = weekFormat(weeks[i]);
      inputs[i].dispatchEvent(new Event("input", { bubbles: true }));
    }
    function off(i) { return inputs[i].hasAttribute("data-week-off"); }
    function rowName(i, d) {
      return byRows ? inputs[i].getAttribute("data-week-label") + ", " + dayLong[d] : dayLong[d];
    }
    function select(i, d, start) {  // the window of day d that holds minute start
      var list = weeks[i][d];
      for (var w = 0; w < list.length; w++) {
        if (list[w][0] <= start && start < list[w][1]) { sel = { i: i, d: d, w: w }; return; }
      }
      sel = null;
    }

    // the parts that stay: tabs (rows only), the axis, the rows, a hint and the panel
    var ui = el("div", "week-ui");
    var tabs = null;
    if (byRows) {
      tabs = el("fieldset", "segmented week-tabs");
      tabs.appendChild(el("legend", "", W.day));
      var track = el("div", "segmented-track");
      dayNames.forEach(function (name, d) {
        var label = el("label");
        var radio = el("input");
        radio.type = "radio";
        radio.name = "week-day-" + rootIndex;
        radio.setAttribute("form", "week-none");  // not part of the form, not sent
        radio.checked = d === shownDay;
        radio.setAttribute("aria-label", dayLong[d]);
        radio.addEventListener("change", function () { shownDay = d; sel = null; draw(); });
        label.appendChild(radio);
        label.appendChild(el("span", "", name));
        track.appendChild(label);
      });
      tabs.appendChild(track);
      ui.appendChild(tabs);
    }
    var grid = el("div", "week-grid");
    grid.setAttribute("role", "group");
    var axis = el("div", "week-axis");
    axis.setAttribute("aria-hidden", "true");
    [0, 6, 12, 18, 24].forEach(function (h) {
      var tick = el("span", "", String(h));
      tick.style.left = (h / 24 * 100) + "%";
      axis.appendChild(tick);
    });
    ui.appendChild(axis);
    ui.appendChild(grid);
    ui.appendChild(el("p", "help", W.hint));
    var panel = el("div", "week-panel");
    ui.appendChild(panel);
    root.appendChild(ui);
    inputs.forEach(function (input) {
      (byRows ? input.closest(".week-source") : input).hidden = true;
    });
    var label = byRows ? null : document.querySelector("label[for='" + inputs[0].id + "']");
    if (label) {
      label.id = label.id || "l-" + inputs[0].id;
      grid.setAttribute("aria-labelledby", label.id);
      label.removeAttribute("for");
    }

    function covered(i, d) {  // what the enabled cards above i show on day d
      var above = [];
      for (var k = 0; k < i; k++) if (!off(k)) above = above.concat(weeks[k][d]);
      return weekMerge(above);
    }
    function place(node, a, b) {
      node.style.left = (a / DAY_MIN * 100) + "%";
      node.style.width = ((b - a) / DAY_MIN * 100) + "%";
    }
    function drawRow(i, d) {
      var row = el("div", "week-row" + (byRows && off(i) ? " off" : ""));
      var name = byRows ? inputs[i].getAttribute("data-week-label") : dayNames[d];
      var head = el("span", "week-label", name);
      if (byRows && off(i)) head.appendChild(el("span", "muted", " · " + W.off));
      row.appendChild(head);
      var lane = el("div", "week-track");
      lane.setAttribute("role", "group");
      lane.setAttribute("aria-label", rowName(i, d));
      var list = weeks[i][d];
      list.forEach(function (w, index) {
        var bar = el("button", "week-bar");
        bar.type = "button";
        bar.setAttribute("data-w", index);
        bar.setAttribute("aria-label", rowName(i, d) + ": " + span(w));
        bar.title = span(w);
        bar.setAttribute("aria-pressed", String(!!sel && sel.i === i && sel.d === d && sel.w === index));
        bar.appendChild(el("span", "week-handle start"));
        bar.appendChild(el("span", "week-time", span(w)));
        bar.appendChild(el("span", "week-handle end"));
        place(bar, w[0], w[1]);
        lane.appendChild(bar);
      });
      if (byRows && !off(i)) {
        covered(i, d).forEach(function (c) {
          list.forEach(function (w) {
            var a = Math.max(c[0], w[0]), b = Math.min(c[1], w[1]);
            if (a >= b) return;
            var part = el("span", "week-covered");
            part.title = W.covered;
            place(part, a, b);
            lane.appendChild(part);
          });
        });
      }
      if (!list.length) lane.appendChild(el("span", "week-empty", W.none));
      if (d === today) {
        var line = el("span", "week-now");
        line.style.left = (nowMin / DAY_MIN * 100) + "%";
        lane.appendChild(line);
      }
      attach(lane, i, d);
      row.appendChild(lane);
      var add = iconButton("add", W.add, "ghost icon-only week-add");
      add.title = W.add;
      add.setAttribute("aria-label", W.add + ": " + rowName(i, d));
      add.addEventListener("click", function () { addWindow(i, d); });
      row.appendChild(add);
      return row;
    }
    function draw() {
      grid.textContent = "";
      if (byRows) inputs.forEach(function (_input, i) { grid.appendChild(drawRow(i, shownDay)); });
      else for (var d = 0; d < 7; d++) grid.appendChild(drawRow(0, d));
      fitTimes();
      drawPanel();
    }
    function fitTimes() {  // a window too narrow for its times shows none (title has them)
      grid.querySelectorAll(".week-time").forEach(function (text) {
        text.hidden = false;
        text.hidden = text.scrollWidth > text.parentNode.clientWidth;
      });
    }
    window.addEventListener("resize", fitTimes);
    function addWindow(i, d) {  // into the largest free time of the day
      var list = weeks[i][d];
      var start = list.length ? 0 : 8 * 60, end = list.length ? 0 : 20 * 60;
      if (list.length) {
        var from = 0;
        list.concat([[DAY_MIN, DAY_MIN]]).forEach(function (w) {
          if (w[0] - from > end - start) { start = from; end = w[0]; }
          from = w[1];
        });
        if (end - start < SNAP) return;
        if (end - start > 120) { var mid = Math.round((start + end) / 2 / SNAP) * SNAP; start = mid - 60; end = mid + 60; }
      }
      list.push([start, end]);
      weeks[i][d] = weekMerge(list);
      select(i, d, start);
      commit(i);
      draw();
      focusSelected();
    }
    function focusSelected() {
      var bar = grid.querySelector(".week-bar[aria-pressed='true']");
      if (bar) bar.focus();
    }

    // drag on a free part: a new window; drag a window: move it; drag its edge: resize
    function attach(lane, i, d) {
      lane.addEventListener("pointerdown", function (ev) {
        if (ev.button !== 0) return;
        var rect = lane.getBoundingClientRect();
        var at = function (x, round) {
          var m = (x - rect.left) / rect.width * DAY_MIN / SNAP;
          return Math.min(DAY_MIN, Math.max(0, (round ? Math.round(m) : Math.floor(m)) * SNAP));
        };
        var before = weeks[i][d].map(function (w) { return w.slice(); });
        var bar = ev.target.closest(".week-bar");
        var handle = ev.target.closest(".week-handle");
        var drag;
        if (bar) {
          var index = +bar.getAttribute("data-w");
          var w = weeks[i][d][index];
          drag = { w: index, kind: handle ? (handle.classList.contains("start") ? "start" : "end") : "move",
                   origin: at(ev.clientX, true), s: w[0], e: w[1] };
        } else {
          var m0 = at(ev.clientX, false);
          weeks[i][d].push([m0, m0]);
          drag = { w: weeks[i][d].length - 1, kind: "create", origin: m0, s: m0, e: m0 };
        }
        var live = bar;  // the bar that follows the pointer; drawn anew at the end
        if (!live) {
          live = el("span", "week-bar");
          live.appendChild(el("span", "week-time"));
          lane.appendChild(live);
        }
        var startX = ev.clientX, moved = false;
        lane.setPointerCapture(ev.pointerId);
        ev.preventDefault();
        function onMove(e) {
          if (Math.abs(e.clientX - startX) > 4) moved = true;
          if (!moved) return;
          var m = at(e.clientX, true), delta = m - drag.origin, list = weeks[i][d], w;
          if (drag.kind === "move") {
            var len = drag.e - drag.s, s = Math.min(DAY_MIN - len, Math.max(0, drag.s + delta));
            w = [s, s + len];
          } else if (drag.kind === "start") {
            w = [Math.max(0, Math.min(drag.e - SNAP, drag.s + delta)), drag.e];
          } else if (drag.kind === "end") {
            w = [drag.s, Math.min(DAY_MIN, Math.max(drag.s + SNAP, drag.e + delta))];
          } else {
            w = [Math.min(drag.origin, m), Math.max(drag.origin, m)];
          }
          list[drag.w] = w;
          place(live, w[0], w[1]);
          var text = live.querySelector(".week-time");
          text.textContent = span(w);
          text.hidden = false;
          text.hidden = text.scrollWidth > live.clientWidth;
        }
        function finish(cancel) {
          lane.removeEventListener("pointermove", onMove);
          lane.removeEventListener("pointerup", onUp);
          lane.removeEventListener("pointercancel", onCancel);
          var list = weeks[i][d];
          if (cancel) {
            weeks[i][d] = before;
            draw();
            return;
          }
          if (!moved && drag.kind !== "create") {  // a click chooses the window
            var chosen = sel && sel.i === i && sel.d === d && sel.w === drag.w;
            sel = chosen ? null : { i: i, d: d, w: drag.w };
            draw();
            focusSelected();
            return;
          }
          var w = list[drag.w];
          if (drag.kind === "create") {  // a click: one hour; a short drag: 15 min
            if (!moved) w = [Math.min(drag.origin, DAY_MIN - 60), Math.min(drag.origin, DAY_MIN - 60) + 60];
            else if (w[1] - w[0] < SNAP) w = [Math.min(w[0], DAY_MIN - SNAP), Math.min(w[0], DAY_MIN - SNAP) + SNAP];
            list[drag.w] = w;
          }
          weeks[i][d] = weekMerge(list);
          select(i, d, w[0]);
          commit(i);
          draw();
          focusSelected();
        }
        function onUp() { finish(false); }
        function onCancel() { finish(true); }
        lane.addEventListener("pointermove", onMove);
        lane.addEventListener("pointerup", onUp);
        lane.addEventListener("pointercancel", onCancel);
      });
      lane.addEventListener("click", function (ev) {  // Enter or Space chooses a window
        var bar = ev.target.closest(".week-bar");
        if (!bar || ev.detail !== 0) return;
        var index = +bar.getAttribute("data-w");
        var chosen = sel && sel.i === i && sel.d === d && sel.w === index;
        sel = chosen ? null : { i: i, d: d, w: index };
        draw();
        focusSelected();
        if (chosen) grid.querySelectorAll(".week-track")[byRows ? i : d].querySelectorAll(".week-bar")[index].focus();
      });
      // keys on a chosen window: arrows move it by 15 min, with Shift they move its end
      lane.addEventListener("keydown", function (ev) {
        var bar = ev.target.closest(".week-bar");
        if (!bar || (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight")) return;
        var index = +bar.getAttribute("data-w"), list = weeks[i][d], w = list[index];
        var step = ev.key === "ArrowLeft" ? -SNAP : SNAP;
        if (ev.shiftKey) w = [w[0], Math.min(DAY_MIN, Math.max(w[0] + SNAP, w[1] + step))];
        else if (w[0] + step >= 0 && w[1] + step <= DAY_MIN) w = [w[0] + step, w[1] + step];
        list[index] = w;
        weeks[i][d] = weekMerge(list);
        select(i, d, w[0]);
        commit(i);
        draw();
        focusSelected();
        ev.preventDefault();
      });
    }

    // the chosen window: its times as fields, copy it to other days, delete it
    function drawPanel() {
      panel.textContent = "";
      var w = sel && weeks[sel.i][sel.d][sel.w];
      panel.hidden = !w;
      if (!w) return;
      var i = sel.i, d = sel.d;
      panel.appendChild(el("strong", "", rowName(i, d)));
      var times = el("div", "week-times");
      var fields = [W.start, W.end].map(function (text, k) {
        var lab = el("label", "", text);
        var input = el("input");
        input.type = "time";
        input.value = hhmm(k && w[1] === DAY_MIN ? 0 : w[k]);
        input.setAttribute("autocomplete", "off");
        lab.appendChild(input);
        times.appendChild(lab);
        return input;
      });
      panel.appendChild(times);
      var change = function () {
        var parts = fields.map(function (input) { return input.value.split(":"); });
        var s = +parts[0][0] * 60 + +parts[0][1], e = +parts[1][0] * 60 + +parts[1][1];
        if (e === 0) e = DAY_MIN;  // 00:00 as the end: midnight
        var ok = fields[0].value && fields[1].value && s < e;
        fields[1].setCustomValidity(ok ? "" : W.end);
        if (!ok) return;
        var list = weeks[i][d];
        list[sel.w] = [s, e];
        weeks[i][d] = weekMerge(list);
        select(i, d, s);
        commit(i);
        draw();
      };
      fields.forEach(function (input) { input.addEventListener("change", change); });
      var actions = el("div", "actions");
      [[W.workdays, [0, 1, 2, 3, 4]], [W.all, [0, 1, 2, 3, 4, 5, 6]]].forEach(function (copy) {
        var b = iconButton("copy", copy[0]);
        b.addEventListener("click", function () {
          // the days get exactly the windows of this day: merging into what they had
          // would swallow a changed window in an earlier copy
          var win = weeks[i][d][sel.w];
          copy[1].forEach(function (day) {
            if (day !== d) weeks[i][day] = weeks[i][d].map(function (w) { return w.slice(); });
          });
          select(i, d, win[0]);
          commit(i);
          draw();
        });
        actions.appendChild(b);
      });
      var del = iconButton("delete", W.remove, "ghost");
      del.addEventListener("click", function () {
        weeks[i][d].splice(sel.w, 1);
        sel = null;
        commit(i);
        draw();
      });
      actions.appendChild(del);
      panel.appendChild(actions);
    }
    draw();
  });

  // Save buttons work only when the form has changes. A form that came back with errors
  // holds values that are not saved yet, so its button stays on.
  function snapshot(form) {
    var parts = [];
    new FormData(form).forEach(function (v, k) {
      parts.push(k + "=" + (typeof v === "string" ? v : "file:" + v.name + ":" + v.size));
    });
    return parts.join("&");
  }
  // with unsaved changes the row of the button stays at the bottom of the window as long
  // as its form is in view (.save-dock is sticky), so that nobody has to scroll to it
  function dock(button, on) {
    var row = button.closest(".actions");
    if (row) row.classList.toggle("save-dock", on);
  }
  document.querySelectorAll("button[data-save]").forEach(function (button) {
    var form = button.form;
    if (!form) return;
    // errors, or filled in but not saved yet (an example): saving is possible at once
    if (form.querySelector(".has-error, .error") || button.getAttribute("data-save") === "unsaved") {
      dock(button, true);
      return;
    }
    var initial = snapshot(form);
    var check = function () {
      var same = snapshot(form) === initial;
      button.disabled = same;
      dock(button, !same);
      if (same) button.title = T.nothing; else button.removeAttribute("title");
    };
    check();
    form.addEventListener("input", check);
    form.addEventListener("change", check);
    form.addEventListener("reset", function () { setTimeout(check, 0); });
  });

  // After a save the page loads again at the same place; its message comes as a toast
  // instead of a banner that would move the page.
  function keepPlace() {
    try {
      sessionStorage.setItem("pishow-place", JSON.stringify(
        { path: location.pathname, y: window.scrollY, at: Date.now() }));
    } catch (e) { /* private mode: the page starts at the top */ }
  }
  var flashes = Array.prototype.slice.call(document.querySelectorAll("[data-flash]"));
  if (flashes.length) {
    toast(flashes.map(function (b) { return b.textContent.trim(); }).join(" "));
    flashes.forEach(function (b) { b.remove(); });
    // a reload must not show the message again
    if (window.URLSearchParams && location.search) {
      var params = new URLSearchParams(location.search);
      ["msg", "at", "ssid", "deleted", "shown", "uploaded", "limit", "updated", "tested"].forEach(function (k) { params.delete(k); });
      var rest = params.toString();
      history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + location.hash);
    }
  }
  var place = null;
  try {
    place = JSON.parse(sessionStorage.getItem("pishow-place") || "null");
    sessionStorage.removeItem("pishow-place");
  } catch (e) { place = null; }
  if (place && place.path === location.pathname && Date.now() - place.at < 60000) {
    var problem = document.querySelector(".banner.err[role=alert]");
    if (problem && !flashes.length) toast(problem.textContent.trim());
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    var back = function () { window.scrollTo(0, place.y); };
    back();
    requestAnimationFrame(back);
    window.addEventListener("load", back, { once: true });
  }

  // wide screens show the sections beside each settings page: open the first one at once
  if (window.matchMedia) {
    var wide = window.matchMedia("(min-width: 900px)");
    var settingsLinks = document.querySelectorAll('.top nav a[href="/settings"]');
    var settingsNav = function () {
      settingsLinks.forEach(function (a) {
        a.setAttribute("href", wide.matches ? "/settings/slideshow" : "/settings");
      });
    };
    if (wide.matches && location.pathname === "/settings") location.replace("/settings/slideshow");
    settingsNav();
    wide.addEventListener("change", settingsNav);
  }

  // Esc closes the topmost open details element
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    var tip = document.activeElement.closest("a.info") || document.querySelector("a.info:hover");
    if (tip && !tip.hasAttribute("data-dismissed")) {
      tip.setAttribute("data-dismissed", "");
      event.preventDefault();
      return;
    }
    var open = document.querySelectorAll("details[open]");
    if (open.length) open[open.length - 1].open = false;
  });
  // the text stays on the screen: shifted left when the "i" is near the right edge (a
  // phone), and below the "i" when there is no room above it
  function placeTip(link) {
    var text = link.querySelector(".tip");
    if (!text) return;
    text.style.left = "";
    link.classList.remove("tip-below");
    var room = document.documentElement.clientWidth - 8;
    var r = text.getBoundingClientRect();
    var shift = Math.max(0, r.right - room);
    if (r.left - shift < 8) shift = r.left - 8;
    if (shift) text.style.left = (text.offsetLeft - shift) + "px";
    if (r.top < 8) link.classList.add("tip-below");
  }
  document.querySelectorAll("a.info").forEach(function (tip) {
    ["pointerenter", "focus"].forEach(function (name) {
      tip.addEventListener(name, function () { placeTip(tip); });
    });
    ["blur", "pointerleave"].forEach(function (name) {
      tip.addEventListener(name, function () { tip.removeAttribute("data-dismissed"); });
    });
    // touch has no hover: the first tap shows the text, a second tap opens the help
    tip.addEventListener("click", function (event) {
      if (!window.matchMedia("(hover: none)").matches || tip.hasAttribute("data-open")) return;
      event.preventDefault();
      document.querySelectorAll("a.info[data-open]").forEach(function (other) { other.removeAttribute("data-open"); });
      tip.removeAttribute("data-dismissed");
      placeTip(tip);
      tip.setAttribute("data-open", "");
    });
  });
  document.addEventListener("click", function (event) {
    if (event.target.closest("a.info")) return;
    document.querySelectorAll("a.info[data-open]").forEach(function (tip) { tip.removeAttribute("data-open"); });
  });

  // file fields: the browser's own control as a button in the language of the page
  document.querySelectorAll("input[type=file]").forEach(function (input) {
    var wrap = document.createElement("span");
    wrap.className = "file-input";
    var button = document.createElement("span");
    button.className = "button file-button";
    button.setAttribute("aria-hidden", "true");
    button.textContent = input.multiple ? T.chooseFiles : T.chooseFile;
    var name = document.createElement("span");
    name.className = "file-name";
    var show = function () {
      var names = Array.prototype.map.call(input.files || [], function (f) { return f.name; });
      name.textContent = names.length ? names.join(", ") : (input.multiple ? T.noFiles : T.noFile);
      name.title = names.join(", ");
    };
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(button);
    wrap.appendChild(name);
    input.classList.add("file-native");
    input.addEventListener("change", show);
    show();
  });

  // copy buttons (help for queries: the text for an AI model); without script the text
  // area can be selected by hand
  document.querySelectorAll("[data-copy]").forEach(function (button) {
    var field = document.getElementById(button.getAttribute("data-copy"));
    if (!field) return;
    button.hidden = false;
    button.addEventListener("click", function () {
      var done = function () { toast(T.copied); };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(field.value).then(done, function () { toast(T.failed); });
      } else {
        field.select();
        try { document.execCommand("copy"); done(); } catch (e) { toast(T.failed); }
      }
    });
  });

  // Installable web app (ADR 0066): the service worker keeps the files of this version
  // and an offline page. Browsers allow it only in a secure context: HTTPS with a
  // certificate they trust, or localhost. Over plain HTTP or with the self-signed
  // certificate the page works as before, without it.
  // The service worker only with a trusted certificate (ADR 0068); otherwise remove one
  // that an older version registered, so that it cannot show the offline page.
  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", function () {
      if (document.documentElement.dataset.sw === "on") {
        navigator.serviceWorker.register("/sw.js").catch(function () { /* not allowed */ });
      } else {
        navigator.serviceWorker.getRegistrations().then(function (list) {
          list.forEach(function (r) { r.unregister(); });
        }).catch(function () { /* nothing to remove */ });
        if (window.caches) {  // the files the old worker kept
          caches.keys().then(function (keys) {
            keys.forEach(function (k) { if (k.indexOf("pishow-") === 0) caches.delete(k); });
          }).catch(function () { /* nothing to remove */ });
        }
      }
    });
  }

  // No zoom on phones (ADR 0067). iOS Safari ignores user-scalable=no in the viewport
  // tag; its own gesture events stop the pinch. Other browsers follow the viewport tag
  // and touch-action in app.css.
  ["gesturestart", "gesturechange"].forEach(function (name) {
    document.addEventListener(name, function (event) { event.preventDefault(); }, { passive: false });
  });
})();
