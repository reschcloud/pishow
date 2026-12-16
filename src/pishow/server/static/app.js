// SPDX-FileCopyrightText: 2026 Michael Resch
// SPDX-License-Identifier: EUPL-1.2
// Progressive enhancement: every page works without JavaScript; this adds live updates,
// buttons without page reloads, confirmations and the theme/update settings.
(function () {
  "use strict";

  // live companion view: reload the live part when the frame reports a change
  var live = document.querySelector("[data-live]");
  function refresh() {
    fetch(live.getAttribute("data-live"), { headers: { "X-Requested-With": "fetch" } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) { if (html !== null) { live.innerHTML = html; } });
  }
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
  var themeSelect = document.querySelector("[data-theme-select]");
  if (themeSelect && window.pishowTheme) {
    themeSelect.value = localStorage.getItem(window.pishowTheme.key) || "auto";
    themeSelect.addEventListener("change", function () {
      localStorage.setItem(window.pishowTheme.key, themeSelect.value);
      window.pishowTheme.apply();
    });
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

  // Esc closes the topmost open details element
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
    var open = document.querySelectorAll("details[open]");
    if (open.length) open[open.length - 1].open = false;
  });
})();
