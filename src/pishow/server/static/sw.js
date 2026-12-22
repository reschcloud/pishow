/* SPDX-FileCopyrightText: 2026 Michael Resch */
/* SPDX-License-Identifier: EUPL-1.2 */
/* Service worker of the web app (ADR 0066), served as /sw.js with the version filled in.
   It keeps only the files of this version and the offline page. Pages, pictures, the API
   and the live stream always come from the frame: nothing private is stored, and a
   page never shows an old state. */
"use strict";

var VERSION = "__VERSION__";
var CACHE = "pishow-" + VERSION;
var FILES = [
  "/offline",
  "/static/app.css?v=" + VERSION,
  "/static/theme.js?v=" + VERSION,
  "/static/app.js?v=" + VERSION,
  "/static/favicon.svg",
  "/static/icons/icon-192.png?v=" + VERSION
];

self.addEventListener("install", function (event) {
  event.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.addAll(FILES);
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (event) {
  // files of older versions go
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) {
      return k.indexOf("pishow-") === 0 && k !== CACHE;
    }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (event) {
  var request = event.request;
  if (request.method !== "GET") return;
  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === "navigate") {
    // always the frame; the offline page only when it cannot be reached
    event.respondWith(fetch(request).catch(function () {
      return caches.match("/offline");
    }));
    return;
  }
  if (url.pathname.indexOf("/static/") === 0) {
    // versioned files: from the cache when there, else from the frame
    event.respondWith(caches.match(request).then(function (hit) {
      return hit || fetch(request);
    }));
  }
  // everything else (API, pictures, events): the browser asks the frame as usual
});
