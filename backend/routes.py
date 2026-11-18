"""Authenticated external AppRoute endpoints, relative to the app API root."""
from __future__ import annotations

import json

from aiohttp import web
from kiro_crew.apps.route_registry import AppRoute

from .contracts import safe_error
from .hooks import manager
from .service import BusyError, dependency_health


def _authenticate(request) -> None:
    if request.get("user") is None:
        raise web.HTTPUnauthorized(text='{"ok":false,"error":"Sign in to use Working Engineer"}', content_type="application/json")


async def _body(request, *, max_size=25_000) -> dict:
    if getattr(request, "content_length", 0) and request.content_length > max_size:
        raise web.HTTPRequestEntityTooLarge(max_size=max_size, actual_size=request.content_length)
    try:
        raw = await request.read()
        if len(raw) > max_size:
            raise web.HTTPRequestEntityTooLarge(max_size=max_size, actual_size=len(raw))
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Invalid JSON body") from None
    if not isinstance(value, dict):
        raise ValueError("Request body must be a JSON object")
    return value


async def get_overview(request, ctx):
    _authenticate(request)
    return web.json_response(await (await manager(ctx)).overview())


async def get_diagnostics(request, ctx):
    _authenticate(request)
    result = await dependency_health()
    return web.json_response(result, status=200 if result["ok"] else 503)


async def save_settings(request, ctx):
    _authenticate(request)
    try:
        settings = await (await manager(ctx)).save_settings(await _body(request))
        return web.json_response({"ok": True, "settings": settings})
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def start_run(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start(await _body(request))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def cleanup_email(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start_cleanup(await _body(request))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def email_action(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start_email_action(await _body(request))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def remove_email_preference(request, ctx):
    _authenticate(request)
    try:
        prefs = await (await manager(ctx)).remove_email_preference(await _body(request))
        return web.json_response({"ok": True, "email_preferences": prefs})
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def meeting_response(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start_meeting_response(await _body(request))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def apply_meeting_decisions(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start_meeting_batch(await _body(request, max_size=64_000))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def leave_chat(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).start_chat_leave(await _body(request))
        return web.json_response({"ok": True, "job": job}, status=202)
    except BusyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "active_job_id": exc.job_id}, status=409)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


async def get_run(request, ctx):
    _authenticate(request)
    try:
        job = await (await manager(ctx)).get(request.match_info.get("id", ""))
        return web.json_response({"ok": True, "job": job}) if job else web.json_response({"ok": False, "error": "Run not found"}, status=404)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": safe_error(exc)}, status=400)


def register_routes(ctx):
    return [AppRoute("GET", "/overview", get_overview),
            AppRoute("GET", "/diagnostics", get_diagnostics),
            AppRoute("POST", "/settings", save_settings),
            AppRoute("POST", "/runs", start_run),
            AppRoute("POST", "/email/cleanup", cleanup_email),
            AppRoute("POST", "/email/action", email_action),
            AppRoute("POST", "/email/preferences", remove_email_preference),
            AppRoute("POST", "/meetings/respond", meeting_response),
            AppRoute("POST", "/meetings/apply", apply_meeting_decisions),
            AppRoute("POST", "/chats/leave", leave_chat),
            AppRoute("GET", "/runs/{id}", get_run)]
