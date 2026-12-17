# 0031 – Live status by long polling the display; one shared poller in the server

- Status: accepted
- Date: 2026-12-17

## Context

The live view follows the frame through `GET /api/v1/events` (server-sent events). Each
open stream polled the display over the Unix socket every 0.4 s and looked up the current
picture in the database on every poll. With several browser tabs or devices this load
grew linearly, and a change reached the browser up to 0.4 s late. ADR 0008 keeps the
display a pure answerer: the server asks, the display answers, and the display runs
without a server.

## Decision

- The server has one `StatusHub`. While at least one event stream listens, it keeps one
  `status` request with `wait=<seq>` and `wait_s=15` open to the display. Without a
  listener it asks nothing.
- The display answers such a request when the state that the live view shows changed
  (a new `seq`) or after `wait_s` (at most 25 s). It waits in its IPC thread, never in
  its main loop. Every status answer carries `seq`; the server removes it before the API
  sees the status.
- State that only the server knows (the running sync) is checked every 0.4 s without
  asking the display. An event, with its database lookup, is built only when the state
  changed.
- A display that answers without `seq` (an older version during an update) is asked
  every 0.4 s as before.
- Each SSE event has an `id` that names its state; the page carries the same name in
  `data-key`, so a page that shows the state already does not load the live part again.

## Consequences

- A change reaches the browser within milliseconds; an idle frame answers one request
  every 15 s instead of 2.5 per second.
- The direction of ADR 0008 stays: the display does not know the server. A restart of
  either side ends a waiting request; the next request gets the current state.
- One IPC thread of the display is busy while the request waits.
- Time-based state (the countdown of the screen button) changes the `seq` only when it
  starts or ends, as the live view needs it.

## Alternatives considered

- **The display pushes changes to the server** – reverses ADR 0008: the display would
  need reconnects, buffering and protection against a slow server, and a message lost
  during a restart would leave the browser behind until the next change.
- **WebSocket to the browser** – no gain over SSE in this direction; commands already go
  as short POSTs that also work without JavaScript, and uvicorn needs another package
  for WebSocket.
- **Keep polling per stream** – simple, but the load grows with every open tab.
