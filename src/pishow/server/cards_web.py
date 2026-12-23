# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Settings › Info cards: the cards, their order, the box in the corner, and the queries
that give them values (ADR 0059)."""

from __future__ import annotations

import json
import re
from dataclasses import fields, replace
from datetime import datetime
from functools import partial
from typing import Any
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from pishow import config as config_mod
from pishow import i18n, infocards, queries
from pishow.config import Card, InfoCard, Query
from pishow.server import forms
from pishow.server.common import core, language, need, redirect, render, require, slugify

CARD_FIELDS = ["name", "enabled", "text"]  # the schedules are on /settings/cards (ADR 0072)
QUERY_FIELDS = ["url", "headers", "password", "interval_min", "verify_tls", "values"]
CORNER_FIELDS = ["bold", "margin_pct", "width_pct", "opacity_pct", "background_pct"]
MAX_PATHS = 150  # lines of the answer shown under a query
LIST_ITEMS = 3  # items of a list in the answer that are shown
MESSAGES = {"saved", "order_saved", "card_deleted", "query_deleted", "schedule_saved"}

# ready queries for /settings/queries/new?example=… and the help page; the card text of
# each is the locale key qx_<example>_card
EXAMPLES: dict[str, Query] = {
    "open_meteo": Query(
        id="weather",
        url="https://api.open-meteo.com/v1/forecast?latitude=69.65&longitude=18.96"
            "&current=temperature_2m"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum"
            "&timezone=auto&forecast_days=1",
        values="temp = {{ value_json.current.temperature_2m }}\n"
               "max = {{ value_json.daily.temperature_2m_max[0] }}\n"
               "min = {{ value_json.daily.temperature_2m_min[0] }}\n"
               "rain = {{ value_json.daily.precipitation_sum[0] }}"),
    # nowcast in steps of 15 minutes for the next 3 hours; the first step is the time of the
    # model run, which is about 15 to 30 minutes old: the second one is closest to now
    "geosphere": Query(
        id="geosphere",
        url="https://dataset.api.hub.geosphere.at/v1/timeseries/forecast/nowcast-v1-15min-1km"
            "?parameters=t2m,ff,rr&lat_lon=47.26,11.39",
        values="temp = {{ value_json.features[0].properties.parameters.t2m.data[1] }}\n"
               "wind = {{ value_json.features[0].properties.parameters.ff.data[1] }}\n"
               "rain = {{ value_json.features[0].properties.parameters.rr.data[1:] | sum }}"),
    "openweather": Query(
        id="openweather",
        url="https://api.openweathermap.org/data/2.5/weather?lat=69.65&lon=18.96&units=metric"
            "&appid={{ secret }}",
        values="temp = {{ value_json.main.temp }}\n"
               "sky = {{ value_json.weather[0].description }}\n"
               "wind = {{ value_json.wind.speed }}"),
    "home_assistant": Query(
        id="ha",
        url="https://homeassistant.local:8123/api/states/sensor.outdoor_temperature",
        headers="Authorization: Bearer {{ secret }}",
        values="temp = {{ value_json.state }}\n"
               "unit = {{ value_json.attributes.unit_of_measurement }}"),
}


def example_card(lang: str, example: str, query_id: str) -> Card:
    """The card of an example, its values renamed when the query got another name."""
    text = i18n.t(lang, f"qx_{example}_card")
    old = EXAMPLES[example].id
    if query_id != old:
        text = re.sub(r"(\{\{\s*)" + re.escape(old) + r"\.", rf"\g<1>{query_id}.", text)
    return Card(name=i18n.t(lang, f"qx_{example}_title")[:40], text=text)


def answer_paths(data: Any, prefix: str = "value_json") -> tuple[list[tuple[str, str]], bool]:
    """The values in a JSON answer as (template path, value), and whether some were left
    out (long lists: their first items only)."""
    out: list[tuple[str, str]] = []
    cut = False

    def walk(value: Any, path: str) -> None:
        nonlocal cut
        if len(out) >= MAX_PATHS:
            cut = True
            return
        if isinstance(value, dict) and value:
            for key, item in value.items():
                key = str(key)
                walk(item, f"{path}.{key}" if key.isidentifier() else f"{path}[{json.dumps(key)}]")
        elif isinstance(value, list) and value:
            for i, item in enumerate(value[:LIST_ITEMS]):
                walk(item, f"{path}[{i}]")
            cut = cut or len(value) > LIST_ITEMS
        else:
            out.append((path, json.dumps(value, ensure_ascii=False)[:80]))

    walk(data, prefix)
    return out, cut


def _values(c: Any, cfg: Any) -> list[dict[str, Any]]:
    """What a card can use: the values of every query with their current content."""
    fresh = c.queries.current(cfg)
    rows = []
    for q in cfg.queries:
        result = fresh.get(q.id)
        rows.append({"query": q, "values": [
            (f"{q.id}.{name}", "" if result is None else str(result.values.get(name, "")))
            for name, _source in q.value_lines()]})
    return rows


def _preview(c: Any, cfg: Any, text: str) -> tuple[Any, str]:
    shown, error = c.queries.preview(cfg, text)
    return infocards.to_html(shown), error


async def cards_page(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    errors: dict[str, str] = {}
    schedule_errors: dict[str, str] = {}
    corner = cfg.infocard
    cards = cfg.cards
    if request.method == "POST":
        form = await request.form()
        what = form.get("form")
        if what == "corner":
            corner, errors = forms.parse(form, InfoCard, CORNER_FIELDS, cfg.infocard)
            if not errors:
                await run_in_threadpool(c.save_config, replace(cfg, infocard=corner), base=cfg)
                return redirect("/settings/cards?msg=saved#corner")
        elif what == "schedule":  # the schedules of all cards in one form (ADR 0072)
            field = next(f for f in fields(Card) if f.name == "schedule")
            cards = []
            for card in cfg.cards:
                name = f"schedule-{card.id}"
                if name not in form:  # a card added since the page loaded
                    cards.append(card)
                    continue
                try:
                    week = config_mod.coerce(field, str(form[name]), name)
                except config_mod.ConfigError as exc:
                    schedule_errors[name] = exc.message
                    week = str(form[name])
                cards.append(replace(card, schedule=week))
            if not schedule_errors:
                await run_in_threadpool(c.save_config, replace(cfg, cards=cards), base=cfg)
                return redirect("/settings/cards?msg=schedule_saved#schedule")
        elif what == "move":
            cards = list(cfg.cards)
            index = next((i for i, x in enumerate(cards) if x.id == form.get("id")), None)
            if index is None:
                raise HTTPException(404)
            other = index - 1 if form.get("dir") == "up" else index + 1
            if 0 <= other < len(cards):
                cards[index], cards[other] = cards[other], cards[index]
                await run_in_threadpool(c.save_config, replace(cfg, cards=cards), base=cfg)
            return redirect("/settings/cards?msg=order_saved")
        else:
            raise HTTPException(400)
    active = infocards.active_card(cfg)
    preview, preview_error = (None, "")
    if active is not None:
        preview, preview_error = await run_in_threadpool(_preview, c, cfg, active.text)
    corner_fields = forms.section_fields(corner, CORNER_FIELDS)
    for f in corner_fields:
        f.error = errors.get(f.name, "")
    query_rows = []
    for q in cfg.queries:
        last = c.queries.last.get(q.id)
        query_rows.append({"query": q, "host": urlsplit(q.url).hostname or "", "last": last})
    schedule_rows = [(f"schedule-{x.id}", x.name, x.schedule, x.enabled) for x in cards]
    return render(request, "cards.html", cards=cfg.cards, active=active,
                  schedule_rows=schedule_rows, schedule_errors=schedule_errors,
                  preview=preview, preview_error=preview_error,
                  corner_fields=corner_fields, query_rows=query_rows,
                  msg=msg if (msg := request.query_params.get("msg", "")) in MESSAGES else "",
                  status_code=422 if errors or schedule_errors else 200)


async def card_edit(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    card_id = request.path_params.get("card_id")
    card = cfg.card(card_id) if card_id else Card()
    if card is None:
        raise HTTPException(404)
    errors: dict[str, str] = {}
    template_error = ""
    if request.method == "POST":
        form = await request.form()
        updated, errors = forms.parse(form, Card, CARD_FIELDS, card)
        if not updated.name.strip():
            errors["name"] = "required"
        template_error = queries.check_template(updated.text)
        if template_error:
            errors["text"] = "invalid_template"
        if not errors:
            others = {x.id for x in cfg.cards if x.id != card.id}
            if not card_id:
                updated.id = slugify(updated.name, others)
            try:
                config_mod.validate_card(updated, others)
            except config_mod.ConfigError as exc:
                errors[exc.field] = exc.message
        if not errors:
            cards = [updated if x.id == card.id else x for x in cfg.cards]
            if not card_id:
                cards.append(updated)
            await run_in_threadpool(c.save_config, replace(cfg, cards=cards), base=cfg)
            return redirect(f"/settings/cards/{updated.id}?msg=saved")
        card = updated
    fields_ = forms.section_fields(card, CARD_FIELDS)
    for f in fields_:
        f.error = errors.get(f.name, "")
    preview, preview_error = (None, "")
    if card_id and not errors:
        preview, preview_error = await run_in_threadpool(_preview, c, cfg, card.text)
    active = infocards.active_card(cfg)
    return render(request, "card.html", card=card, fields=fields_, is_new=not card_id,
                  saved=request.query_params.get("msg") == "saved",
                  template_error=template_error, preview=preview,
                  preview_error=preview_error, values=_values(c, cfg),
                  on_now=bool(card_id) and active is not None and active.id == card.id,
                  status_code=422 if errors else 200)


async def card_delete(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    cfg = c.config()
    card = cfg.card(request.path_params["card_id"])
    if card is None:
        raise HTTPException(404)
    await run_in_threadpool(
        c.save_config, replace(cfg, cards=[x for x in cfg.cards if x.id != card.id]), base=cfg)
    return redirect("/settings/cards?msg=card_deleted")


async def queries_help(request: Request) -> Response:
    """The long help for queries and cards, with examples and a text for an AI model.
    It holds nothing about this frame, like /help."""
    return render(request, "help_queries.html", examples=EXAMPLES)


async def query_edit(request: Request) -> Response:
    if (r := need(request, "admin")) is not None:
        return r
    c = core(request)
    cfg = c.config()
    query_id = request.path_params.get("query_id")
    example = request.query_params.get("example", "")
    example = example if example in EXAMPLES and not query_id else ""
    query = cfg.query(query_id) if query_id else replace(EXAMPLES.get(example, Query()))
    if query is None:
        raise HTTPException(404)
    names = QUERY_FIELDS if query_id else ["id", *QUERY_FIELDS]
    errors: dict[str, str] = {}
    with_card = True
    if request.method == "POST":
        form = await request.form()
        with_card = bool(form.get("with_card"))
        updated, errors = forms.parse(form, Query, names, query)
        if not errors:
            try:
                config_mod.validate_query(updated, {q.id for q in cfg.queries
                                                    if q.id != query.id})
            except config_mod.ConfigError as exc:
                errors[exc.field] = exc.message
        checks = (("url", [updated.url]), ("headers", updated.headers.splitlines()),
                  ("values", [source for _name, source in updated.value_lines()]))
        for name, sources in checks:
            if name not in errors and any(queries.check_template(x) for x in sources):
                errors[name] = "invalid_template"
        if not errors:
            secret = str(form.get("password", ""))
            new_queries = [updated if q.id == query.id else q for q in cfg.queries]
            if not query_id:
                new_queries.append(updated)
            cards, card_id = cfg.cards, ""
            if example and with_card:  # the query and its card in one step
                card = example_card(language(request), example, updated.id)
                card.id = card_id = slugify(card.name, {x.id for x in cfg.cards})
                cards = [*cfg.cards, card]
            store = partial(c.credentials.set_query_secret, updated.id, secret)
            await run_in_threadpool(c.save_config,
                                    replace(cfg, queries=new_queries, cards=cards), base=cfg,
                                    after_write=store if secret else None)
            return redirect(f"/settings/queries/{updated.id}?msg=saved"
                             + (f"&card={card_id}" if card_id else ""))
        query = updated
    fields_ = forms.section_fields(query, names)
    for f in fields_:
        f.error = errors.get(f.name, "")
    last = c.queries.last.get(query.id) if query_id else None
    paths, cut = answer_paths(last.data) if last is not None and last.is_json else ([], False)
    used_by = [x for x in cfg.cards if query.id in queries.used_names(x.text)] if query_id \
        else []
    return render(request, "query.html", query=query, fields=fields_, is_new=not query_id,
                  saved=request.query_params.get("msg") == "saved",
                  tested=request.query_params.get("tested") == "1",
                  has_secret=bool(query_id) and query.id in c.credentials.load().query_secrets,
                  last=last, paths=paths, cut=cut, used_by=used_by, examples=EXAMPLES,
                  example=example, example_card=example_card(
                      language(request), example, query.id or EXAMPLES[example].id)
                  if example else None,
                  with_card=with_card,
                  new_card=cfg.card(request.query_params.get("card", "")) if query_id else None,
                  last_at=datetime.fromtimestamp(last.at).isoformat(timespec="seconds")
                  if last else "", text_excerpt=(last.text[:2000] if last else ""),
                  status_code=422 if errors else 200)


async def query_action(request: Request) -> Response:
    require(request, "admin")
    c = core(request)
    cfg = c.config()
    query = cfg.query(request.path_params["query_id"])
    if query is None:
        raise HTTPException(404)
    action = request.path_params["action"]
    if action == "test":
        await run_in_threadpool(c.queries.ask, query)
        return redirect(f"/settings/queries/{query.id}?tested=1#answer")
    if action == "delete":
        await run_in_threadpool(
            c.save_config, replace(cfg, queries=[q for q in cfg.queries if q.id != query.id]),
            base=cfg, after_write=partial(c.credentials.set_query_secret, query.id, None))
        c.queries.forget(query.id)
        return redirect("/settings/cards?msg=query_deleted#queries")
    raise HTTPException(404)


routes = [
    Route("/settings/cards", cards_page, methods=["GET", "POST"]),
    Route("/settings/cards/new", card_edit, methods=["GET", "POST"]),
    Route("/settings/cards/{card_id}", card_edit, methods=["GET", "POST"]),
    Route("/settings/cards/{card_id}/delete", card_delete, methods=["POST"]),
    Route("/settings/queries/new", query_edit, methods=["GET", "POST"]),
    Route("/help/queries", queries_help),
    Route("/settings/queries/{query_id}", query_edit, methods=["GET", "POST"]),
    Route("/settings/queries/{query_id}/{action}", query_action, methods=["POST"]),
]
