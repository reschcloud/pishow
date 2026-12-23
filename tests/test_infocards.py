# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Info cards and their queries (ADR 0059)."""

import http.server
import json
import threading
import time
import urllib.error
from datetime import datetime

import pytest

from pishow import config, infocards, queries
from pishow.credentials import CredentialStore
from pishow.server import cards_web

from .test_server import ORIGIN, client, login  # noqa: F401  (fixture)

ALWAYS = {"schedule": "mon-sun 00:00-24:00"}
WEATHER = {"main": {"temp": 21.34}, "weather": [{"description": "sonnig **x**"}],
           "list": [{"t": 1}, {"t": 5}, {"t": 3}]}


def cfg_with(cards=(), qs=()):
    return config.from_dict({"cards": list(cards), "queries": list(qs)})


def answer(body=WEATHER, status=200, content_type="application/json"):
    calls = []

    def opener(url, headers, verify_tls):
        calls.append((url, headers, verify_tls))
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        return status, content_type, data
    opener.calls = calls
    return opener


# ------------------------------------------------------------------ settings
def test_queries_and_cards_load_and_bad_ones_are_skipped():
    cfg = cfg_with(
        [{"id": "w", "name": "W", "text": "x"}, {"id": "w", "name": "again"},
         {"id": "BAD id", "name": "x"}],
        [{"id": "owm", "url": "https://api.example/{{ secret }}"},
         {"id": "value", "url": "https://x"},  # reserved: templates use it
         {"id": "ftp", "url": "ftp://x"},
         {"id": "v", "url": "https://x", "values": "a = 1\na = 2"}])
    assert [c.id for c in cfg.cards] == ["w"]
    assert [q.id for q in cfg.queries] == ["owm"]
    with pytest.raises(config.ConfigError):
        config.from_dict({"queries": [{"id": "value", "url": "https://x"}]}, strict=True)


def test_values_are_lines_of_name_and_template():
    q = config.Query(id="q", values="temp = {{ value_json.a }}\n\n x={{ value }} ")
    assert q.value_lines() == [("temp", "{{ value_json.a }}"), ("x", "{{ value }}")]


# ------------------------------------------------------------------ Markdown
def test_markdown_lines_bold_lists_and_rules():
    lines = infocards.parse("# Wetter\n**21 °C**, *mild*\n- a **b**\n\n\n---\n2*3 snake_case")
    assert [ln.kind for ln in lines] == ["h1", "p", "li", "gap", "hr", "p"]
    assert lines[1].runs == [("21 °C", True), (", mild", False)]
    assert lines[2].runs == [("a ", False), ("b", True)]
    assert lines[5].text == "2*3 snake_case"  # a single marker is text


def test_values_from_an_answer_do_not_format_the_card():
    text = infocards.escape_md("**x**\n# y [z]")
    assert [(ln.kind, ln.text) for ln in infocards.parse(text)] == [("p", "**x** # y [z]")]


def test_html_is_escaped():
    html = str(infocards.to_html("# T\n- <b>a</b>\n- **b**\nok"))
    assert html == ('<p class="h1">T</p><ul><li>&lt;b&gt;a&lt;/b&gt;</li>'
                    "<li><strong>b</strong></li></ul><p>ok</p>")


# ------------------------------------------------------------------ schedule
def test_the_first_card_whose_time_it_is_wins():
    cfg = cfg_with([
        {"id": "morning", "name": "M", "text": "m", "schedule": "mon-fri 06:00-09:00"},
        {"id": "all", "name": "A", "text": "a", **ALWAYS},
        {"id": "off", "name": "O", "text": "o", "enabled": False, **ALWAYS}])
    monday = datetime(2026, 12, 14, 7, 0)
    assert infocards.active_card(cfg, monday).id == "morning"
    assert infocards.active_card(cfg, monday.replace(hour=10)).id == "all"
    assert infocards.active_card(cfg, datetime(2026, 12, 19, 7, 0)).id == "all"  # Saturday
    ahead = [c.id for c in infocards.upcoming_cards(cfg, monday.replace(hour=5, minute=57))]
    assert ahead == ["all", "morning"]  # its values are asked 5 min ahead


def test_display_shows_the_file_only_for_the_card_that_is_on(tmp_path):
    cfg = cfg_with([{"id": "w", "name": "W", "text": "x", **ALWAYS}])
    infocards.write(tmp_path, "w", "# Hi")
    data = infocards.read(tmp_path)
    assert infocards.shown_text(cfg, data) == "# Hi"
    assert infocards.shown_text(cfg, {**data, "card": "other"}) == ""
    old = time.time() + infocards.MAX_AGE_S + 5
    assert infocards.shown_text(cfg, data, wall=old) == ""  # the server is gone
    assert infocards.shown_text(cfg_with(), data) == ""


# ------------------------------------------------------------------ queries
def test_query_values_like_rest_sensors():
    q = config.Query(id="owm", url="https://api.example/w?appid={{ secret }}",
                     headers="X-Key: {{ secret }}", values=(
                         "temp = {{ value_json.main.temp | round(1) }}\n"
                         "text = {{ value_json.weather[0].description }}\n"
                         "hot = {{ value_json.main.temp > 20 }}\n"
                         "top = {{ value_json.list | map(attribute='t') | max }}\n"
                         "bad = {{ value_json.nope.x }}"))
    opener = answer()
    r = queries.fetch(q, "K3Y", "de", opener)
    assert r.ok and r.status == 200
    url, headers, verify = opener.calls[0]
    assert url == "https://api.example/w?appid=K3Y" and headers["X-Key"] == "K3Y" and verify
    assert headers["User-Agent"] == "pishow"
    assert r.values == {"temp": 21.3, "text": "sonnig **x**", "hot": True, "top": 5}
    assert "UndefinedError" in r.value_errors["bad"]


def test_a_text_answer_is_value():
    q = config.Query(id="t", url="https://x", values="n = {{ value | int + 1 }}")
    r = queries.fetch(q, "", "en", answer(b"41\n", content_type="text/plain"))
    assert r.ok and not r.is_json and r.values == {"n": 42}


def test_errors_name_the_status_or_kind_never_the_address():
    q = config.Query(id="t", url="https://secret.example/?k={{ secret }}")

    def refused(url, headers, verify_tls):
        raise urllib.error.URLError(ConnectionRefusedError(f"cannot reach {url}"))

    def denied(url, headers, verify_tls):
        raise urllib.error.HTTPError(url, 401, "no", {}, None)

    r = queries.fetch(q, "K3Y", "en", refused)
    assert not r.ok and r.error == "ConnectionRefusedError"
    r = queries.fetch(q, "K3Y", "en", denied)
    assert not r.ok and r.error == "HTTP 401" and "K3Y" not in r.error


def test_templates_run_in_the_sandbox():
    assert queries.render("en", False, "{{ x.__class__.__mro__ }}", 100, x=1) == "–"
    with pytest.raises(Exception):  # noqa: B017  (SecurityError or UndefinedError)
        queries.render("en", True, "{{ x.__class__.__mro__[1].__subclasses__() }}", 100, x=1)
    assert len(queries.render("en", False, "{% for i in range(9000) %}xx{% endfor %}", 50)) == 50


def test_helpers_like_home_assistant():
    ts = datetime(2026, 12, 14, 7, 5).timestamp()
    out = queries.render("de", False, "{{ t | timestamp_custom('%H:%M') }} {{ t | weekday }} "
                         "{{ 3.14159 | number(2) }} {{ iif(t > 0, 'ja', 'nein') }} "
                         "{{ '2026-12-14T07:05:00' | as_timestamp | int == t | int }}", 200, t=ts)
    assert out == "07:05 Montag 3,14 ja True"


def test_card_text_escapes_values_and_marks_missing_ones():
    q = config.Query(id="owm", url="https://x",
                     values="text = {{ value_json.weather[0].description }}")
    r = queries.fetch(q, "", "en", answer())
    text = queries.card_text("**{{ owm.text }}** {{ owm.nothing }} {{ gone.x }} {{ none }}",
                             {"owm": r}, "en")
    assert [ln.runs for ln in infocards.parse(text)] == [[("sonnig **x**", True),
                                                         (" – – –", False)]]
    assert queries.used_names("{{ owm.text }} {% if a.b %}{% endif %}") == {"owm", "a"}


def test_the_thread_asks_only_for_the_card_that_is_on_and_writes_it(tmp_path):
    cfg = cfg_with([{"id": "w", "name": "W", "text": "## {{ owm.temp }} °C", **ALWAYS}],
                   [{"id": "owm", "url": "https://x", "interval_min": 10,
                     "values": "temp = {{ value_json.main.temp }}"},
                    {"id": "unused", "url": "https://y"}])
    events = []
    opener = answer()
    q = queries.Queries(tmp_path, lambda: cfg, lambda: {}, lambda: "en",
                        on_event=lambda *a: events.append(a[0]), opener=opener)
    q.step()
    assert [c[0] for c in opener.calls] == ["https://x"]
    assert infocards.read(tmp_path)["text"] == "## 21.34 °C"
    q.step()
    assert len(opener.calls) == 1  # not again before its interval
    later = datetime.fromtimestamp(time.time() + 11 * 60)
    q.step(later)
    assert len(opener.calls) == 2


def test_a_failing_query_keeps_its_values_for_three_intervals(tmp_path):
    cfg = cfg_with([{"id": "w", "name": "W", "text": "{{ owm.temp }}", **ALWAYS}],
                   [{"id": "owm", "url": "https://x", "interval_min": 10,
                     "values": "temp = {{ value_json.main.temp }}"}])
    events = []
    good = answer()
    q = queries.Queries(tmp_path, lambda: cfg, lambda: {}, lambda: "en",
                        on_event=lambda kind, level, data: events.append(kind), opener=good)
    q.step()

    def down(url, headers, verify_tls):
        raise TimeoutError

    q.opener = down
    assert not q.ask(cfg.queries[0]).ok
    assert q.current(cfg)["owm"].values["temp"] == 21.34
    assert q.current(cfg, time.time() + 31 * 60) == {}
    assert events == ["query_error"]
    q.opener = good
    q.ask(cfg.queries[0])
    assert events == ["query_error", "query_ok"]


def test_get_over_http_with_limits():
    """A real request to a server on this machine: GET only, size limit, redirects."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/big":
                body = b"x" * (queries.MAX_BYTES + 10)
            elif self.path == "/away":
                self.send_response(302)
                self.send_header("Location", "file:///etc/passwd")
                self.end_headers()
                return
            elif self.path == "/hop":  # to another host: the token stays behind
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/")
                self.end_headers()
                return
            else:
                body = json.dumps({"method": self.command,
                                   "auth": self.headers.get("Authorization")}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        q = config.Query(id="t", url=base + "/", headers="Authorization: Bearer {{ secret }}",
                         values="m = {{ value_json.method }}")
        r = queries.fetch(q, "tok", "en")
        assert r.ok and r.data == {"method": "GET", "auth": "Bearer tok"}
        assert not queries.fetch(config.Query(id="t", url=base + "/big"), "", "en").ok
        assert not queries.fetch(config.Query(id="t", url=base + "/away"), "", "en").ok
        q = config.Query(id="t", url=base + "/hop", headers="Authorization: Bearer {{ secret }}")
        r = queries.fetch(q, "tok", "en")
        assert r.ok and r.data == {"method": "GET", "auth": None}
    finally:
        server.shutdown()


# ------------------------------------------------------------------ settings pages
def test_settings_pages_for_queries_and_cards(client, paths):  # noqa: F811
    assert client.get("/settings/cards", follow_redirects=False).status_code == 303
    login(client)
    core = client.app.state.core
    core.queries.opener = answer()
    r = client.post("/settings/queries/new", headers=ORIGIN, follow_redirects=False, data={
        "id": "owm", "url": "https://api.example/w?appid={{ secret }}", "headers": "",
        "password": "my-key", "interval_min": "30", "verify_tls": "on",
        "values": "temp = {{ value_json.main.temp | round(0) | int }}"})
    assert r.status_code == 303 and r.headers["location"] == "/settings/queries/owm?msg=saved"
    assert "my-key" not in paths.config_file.read_text()
    assert CredentialStore(paths.credentials_file).load().query_secrets == {"owm": "my-key"}
    r = client.post("/settings/queries/owm/test", headers=ORIGIN)
    assert r.status_code == 200 and "value_json.main.temp" in r.text and "my-key" not in r.text
    assert core.queries.opener.calls[-1][0] == "https://api.example/w?appid=my-key"
    r = client.post("/settings/queries/new", headers=ORIGIN, data={
        "id": "now", "url": "https://x", "interval_min": "30"})
    assert r.status_code == 422  # a reserved name
    r = client.post("/settings/cards/new", headers=ORIGIN, data={
        "name": "Wetter", "enabled": "on", "text": "{% if %}", **ALWAYS})
    assert r.status_code == 422  # an error in the template
    for name in ("Wetter", "Abend"):
        r = client.post("/settings/cards/new", headers=ORIGIN, follow_redirects=False, data={
            "name": name, "enabled": "on", "text": "## {{ owm.temp }} °C", **ALWAYS})
        assert r.status_code == 303
    page = client.get("/settings/cards/wetter")
    assert page.status_code == 200 and '<p class="h2">21 °C</p>' in page.text
    assert [c.id for c in config.load(paths.config_file).cards] == ["wetter", "abend"]
    client.post("/settings/cards", headers=ORIGIN,
                data={"form": "move", "id": "abend", "dir": "up"})
    assert [c.id for c in config.load(paths.config_file).cards] == ["abend", "wetter"]
    overview = client.get("/settings/cards")
    assert overview.status_code == 200 and "Abend" in overview.text
    # the schedules of all cards: one timeline form on the overview (ADR 0072)
    assert 'data-week="rows"' in overview.text and 'name="schedule-abend"' in overview.text
    assert 'name="schedule' not in client.get("/settings/cards/abend").text
    r = client.post("/settings/cards", headers=ORIGIN, data={
        "form": "schedule", "schedule-abend": "mon 18:00-22:00", "schedule-wetter": "mon 7"})
    assert r.status_code == 422 and 'mon 7</textarea>' in r.text
    assert config.load(paths.config_file).cards[0].schedule == config.Card().schedule
    r = client.post("/settings/cards", headers=ORIGIN, follow_redirects=False, data={
        "form": "schedule", "schedule-abend": "tue 18:00-22:00\nmon 18:00-22:00",
        "schedule-wetter": ""})
    assert r.status_code == 303 and "schedule_saved" in r.headers["location"]
    assert [c.schedule for c in config.load(paths.config_file).cards] == [
        "mon-tue 18:00-22:00", ""]
    client.post("/settings/cards/abend/delete", headers=ORIGIN)
    client.post("/settings/queries/owm/delete", headers=ORIGIN)
    cfg = config.load(paths.config_file)
    assert [c.id for c in cfg.cards] == ["wetter"] and cfg.queries == []
    assert CredentialStore(paths.credentials_file).load().query_secrets == {}


def test_the_card_wraps_long_lines_and_stops_at_the_screen_height():
    from pishow.display.render import card_box

    size = (800, 480)
    short = card_box(infocards.parse("Hi"), size, 30, 3, 50)[0]
    long_text = "- " + "Wort " * 60 + "Donaudampfschifffahrtsgesellschaftskapitän" * 3
    box, (x, y) = card_box(infocards.parse(long_text), size, 30, 3, 50)
    assert short.width < box.width <= 240 and box.height > short.height * 3
    # the same distance from the right and the top edge (ADR 0075)
    assert x == 800 - round(480 * 0.08) - box.width and y == round(480 * 0.08)
    huge, _ = card_box(infocards.parse("\n".join(["line"] * 200)), size, 30, 3, 50)
    assert huge.height <= 480 - 2 * round(480 * 0.08)
    assert card_box([], size, 30, 3, 50) is None


def test_the_api_names_the_card_on_the_screen(client, paths):  # noqa: F811
    assert client.get("/api/v1/cards/active").json() == {
        "id": None, "name": None, "text": "", "html": ""}
    cfg = config.load(paths.config_file)
    cfg.cards = [config.Card(id="w", name="Wetter", text="x", **ALWAYS)]
    config.save(cfg, paths.config_file)
    infocards.write(paths.data_dir, "w", "# 21 °C")
    data = client.get("/api/v1/cards/active").json()
    assert data == {"id": "w", "name": "Wetter", "text": "# 21 °C",
                    "html": '<p class="h1">21 °C</p>'}


def test_query_examples_help_and_text_for_an_ai_model(client):  # noqa: F811
    login(client)
    # a menu item of their own, also on the pages of the queries
    assert 'href="/settings/cards"' in client.get("/settings").text
    assert 'href="/settings/cards" aria-current' in client.get("/settings/cards").text
    assert 'href="/settings/cards" aria-current' in client.get("/settings/queries/new").text
    assert client.get("/settings/overlay").text.count('href="/settings/cards"') == 1  # menu
    assert 'class="back" href="/settings"' in client.get("/settings/cards").text
    new = client.get("/settings/queries/new").text
    assert "/settings/queries/new?example=open_meteo" in new and 'href="/help/queries"' in new
    filled = client.get("/settings/queries/new?example=open_meteo").text
    assert "api.open-meteo.com" in filled and 'value="weather"' in filled
    assert "Tromsø  {{ weather.temp | round(0) | int }}" in filled  # the card text to copy
    assert "weather.rain | number(1)" in filled and "precipitation_sum" in filled
    page = client.get("/help/queries")
    assert page.status_code == 200 and 'id="ai"' in page.text and 'id="ai-prompt"' in page.text
    assert "value_json" in page.text and "openweathermap.org" in page.text
    saved = client.post("/settings/queries/new", headers=ORIGIN, data={
        "id": "weather", "url": "https://api.open-meteo.com/v1/forecast?latitude=1",
        "interval_min": "30", "verify_tls": "on",
        "values": "temp = {{ value_json.current.temperature_2m }}"}, follow_redirects=False)
    assert saved.status_code == 303
    assert 'href="/settings/queries/new#examples"' in client.get("/settings/cards").text


def test_an_example_adds_the_query_and_its_card_in_one_step(client, paths):  # noqa: F811
    login(client)
    filled = client.get("/settings/queries/new?example=open_meteo").text
    assert 'action="/settings/queries/new?example=open_meteo"' in filled
    assert 'data-save="unsaved"' in filled  # filled in, not saved: Save works at once
    assert 'data-save="unsaved"' not in client.get("/settings/queries/new").text
    assert " checked>" in filled.split('name="with_card"')[1].split("<")[0] + ">"
    data = {"id": "wetter", "url": "https://api.open-meteo.com/v1/forecast?latitude=1",
            "interval_min": "30", "verify_tls": "on", "with_card": "on",
            "values": "temp = {{ value_json.current.temperature_2m }}"}
    r = client.post("/settings/queries/new?example=open_meteo", headers=ORIGIN, data=data,
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == (
        "/settings/queries/wetter?msg=saved&card=weather-from-open-meteo")
    cfg = config.load(paths.config_file)
    card = cfg.card("weather-from-open-meteo")
    assert [q.id for q in cfg.queries] == ["wetter"] and card is not None
    # the query got another name: the card uses it
    assert "{{ wetter.temp" in card.text and "weather." not in card.text
    page = client.get(r.headers["location"]).text
    assert 'href="/settings/cards/weather-from-open-meteo"' in page
    # without the switch only the query is added
    r = client.post("/settings/queries/new?example=open_meteo", headers=ORIGIN,
                    data={**data, "id": "weather", "with_card": ""}, follow_redirects=False)
    assert r.headers["location"] == "/settings/queries/weather?msg=saved"
    assert len(config.load(paths.config_file).cards) == 1


def test_geosphere_example_reads_the_nowcast():
    def series(*data):
        return {"name": "x", "unit": "", "data": list(data)}

    answer = {"timestamps": [], "features": [{"properties": {"parameters": {
        "t2m": series(1.0, 2.6, 3.0), "ff": series(9.0, 1.5, 2.0),
        "rr": series(5.0, 0.2, 0.3)}}}]}
    query = cards_web.EXAMPLES["geosphere"]
    values = {name: queries.render("en", True, source, 200, value_json=answer)
              for name, source in query.value_lines()}
    assert (values["temp"], values["wind"], values["rain"]) == ("2.6", "1.5", "0.5")
    card = cards_web.example_card("en", "geosphere", "geosphere")
    text = queries.render("en", False, card.text, 500,
                          geosphere={k: float(v) for k, v in values.items()})
    assert "3 °C" in text and "0.5 mm" in text and "GeoSphere Austria" in text


def test_missing_value_shows_a_dash_through_filters_and_math():
    src = ("{{ w.temp | round(0, 'common') | int }} {{ w.min | round(0, 'common') | int }}"
           " {{ w.min + 1 }} {{ w.min | float | abs }}{% if w.min > 0 %}x{% endif %}")
    assert queries.render("en", False, src, 200, w={"temp": 3.6}) == "4 – – –"
    with pytest.raises(TypeError):  # the values of a query still report the error
        queries.render("en", True, "{{ w.min | round }}", 200, w={})


def test_a_missing_value_through_number_shows_a_dash():
    assert queries.render("en", False, "{{ w.temp | number(1) }}", 200, w={}) == "–"


def test_any_error_of_an_address_template_is_a_result_not_a_crash():
    q = config.Query(id="t", url="https://x/?t={{ now() + 3600 }}")
    r = queries.fetch(q, "", "en", answer())
    assert not r.ok and r.error == "template: TypeError"


def test_card_file_lives_in_memory(tmp_path):
    from pishow import cache

    old = tmp_path / infocards.CARD_FILE
    old.write_text('{"card": "w", "text": "old", "written": 0}')
    infocards.write(tmp_path, "w", "# new")
    ram = cache.ram_folder()
    assert ram is not None and infocards.path(tmp_path) == ram / infocards.CARD_FILE
    assert not old.exists()  # the copy on the card must not answer any more
    assert infocards.read(tmp_path)["text"] == "# new"


def test_too_long_qr_text_draws_no_code():
    pytest.importorskip("segno")
    from pishow.display.render import qr_image

    assert qr_image("x" * 5000, 200) is None
    assert qr_image("https://example.invalid", 200) is not None
