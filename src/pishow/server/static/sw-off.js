/* SPDX-FileCopyrightText: 2026 Michael Resch */
/* SPDX-License-Identifier: EUPL-1.2 */
/* Served as /sw.js where the frame's certificate is not trusted (ADR 0070). It replaces
   a service worker of 0.20.0 whose requests fail on such phones: it loads nothing,
   removes the caches and itself, and reloads the open pages from the frame. It has no
   fetch handler, so every request goes to the frame directly. */
"use strict";

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.map(function (k) { return caches.delete(k); }));
  }).then(function () {
    return self.clients.claim();  // the open pages, so that they can be reloaded
  }).then(function () {
    return self.registration.unregister();
  }).then(function () {
    return self.clients.matchAll({ type: "window" });
  }).then(function (clients) {
    clients.forEach(function (client) { client.navigate(client.url); });
  }));
});
