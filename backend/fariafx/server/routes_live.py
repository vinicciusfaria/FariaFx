"""Rotas HTTP e WebSockets do Modo Live (Desktop + Mobile Remote com QR Code e PIN)."""

from __future__ import annotations

import asyncio
from functools import partial
import json
from typing import TYPE_CHECKING, Any, Dict

from aiohttp import web

from .security import build_qr_svg, detect_lan_ip

if TYPE_CHECKING:
    from .app import FariaFxServer

# Comandos permitidos a partir do celular Android (somente palco/manual, nunca biblioteca ou arquivos)
_REMOTE_ALLOWED_ACTIONS = frozenset(
    {
        "set_color",
        "set_stick_color",
        "set_beam_color",
        "set_stick_effect",
        "set_beam_effect",
        "set_brightness",
        "set_speed",
        "apply_look",
        "toggle_blackout",
        "toggle_backlight",
        "toggle_sound_reactive",
        "add_color_queue",
        "remove_color_queue",
        "next_color",
        "start_set",
        "end_set",
        "rescan_devices",
        "set_follow_cues",
        "set_random_on_track_change",
        "set_latency_ms",
    }
)


def register_live_routes(server: "FariaFxServer", app: web.Application) -> None:
    app.router.add_get("/api/diagnostics", partial(_handle_diagnostics, server))
    app.router.add_get("/api/live/state", partial(_handle_live_state, server))

    # Endpoints de pareamento Mobile Remote
    app.router.add_get("/api/remote/info", partial(_handle_remote_info, server))
    app.router.add_post("/api/remote/auth", partial(_handle_remote_auth, server))
    app.router.add_get("/api/remote/qr", partial(_handle_remote_qr, server))
    app.router.add_post("/api/remote/regenerate-pin", partial(_handle_regenerate_pin, server))

    # WebSockets separados: /ws (localhost completo) e /ws/remote (LAN autenticado por PIN/token)
    app.router.add_get("/ws", partial(_handle_desktop_ws, server))
    app.router.add_get("/ws/remote", partial(_handle_remote_ws, server))


async def _handle_diagnostics(server: "FariaFxServer", _request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "diagnostics": server.get_diagnostics()})


async def _handle_live_state(server: "FariaFxServer", _request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "state": server.get_full_state()})


async def _handle_remote_info(_server: "FariaFxServer", _request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "app": "FariaFx Mobile Remote", "requires_pin": True})


async def _handle_remote_auth(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    pin = str(data.get("pin", "")).strip()
    if not server.remote_auth.verify_pin(pin):
        return web.json_response({"ok": False, "error": "PIN inválido"}, status=401)
    return web.json_response({"ok": True, "token": server.remote_auth.token})


async def _handle_remote_qr(server: "FariaFxServer", _request: web.Request) -> web.Response:
    lan_ip = detect_lan_ip()
    port = server.config.port
    url = f"http://{lan_ip}:{port}/remote?pin={server.remote_auth.pin}"
    svg = build_qr_svg(url)
    return web.json_response(
        {
            "ok": True,
            "lan_ip": lan_ip,
            "port": port,
            "pin": server.remote_auth.pin,
            "url": url,
            "qr_svg": svg,
            "connected_remotes": len(server.remote_websockets),
        }
    )


async def _handle_regenerate_pin(server: "FariaFxServer", _request: web.Request) -> web.Response:
    new_pin = server.remote_auth.regenerate()
    # Encerra sessões mobile antigas imediatamente após rotacionar o PIN
    for ws in list(server.remote_websockets):
        try:
            await ws.close(code=4001, message=b"PIN rotacionado")
        except Exception:
            pass
    server.remote_websockets.clear()
    return await _handle_remote_qr(server, _request)


async def _dispatch_stage_command(
    server: "FariaFxServer",
    data: Dict[str, Any],
    *,
    allow_desktop_only: bool,
) -> None:
    action = str(data.get("action", "")).strip()
    if not action:
        return
    if not allow_desktop_only and action not in _REMOTE_ALLOWED_ACTIONS:
        return

    ctrl = server.controller
    eng = server.engine

    if action == "set_color":
        c = data.get("color")
        if isinstance(c, list) and len(c) == 3:
            await ctrl.set_color(int(c[0]), int(c[1]), int(c[2]))
    elif action == "set_stick_color":
        c = data.get("color")
        if isinstance(c, list) and len(c) == 3:
            await ctrl.set_stick_color(int(c[0]), int(c[1]), int(c[2]))
    elif action == "set_beam_color":
        c = data.get("color")
        if isinstance(c, list) and len(c) == 3:
            await ctrl.set_beam_color(int(c[0]), int(c[1]), int(c[2]))
    elif action == "set_stick_effect":
        await ctrl.set_stick_effect(str(data.get("effect", "NEON")))
    elif action == "set_beam_effect":
        await ctrl.set_beam_effect(str(data.get("effect", "NEON")))
    elif action == "set_brightness":
        await ctrl.set_brightness(int(data.get("level", 80)))
    elif action == "set_speed":
        await ctrl.set_speed(int(data.get("level", 50)))
    elif action == "apply_look":
        await ctrl.apply_look(str(data.get("look", "")))
    elif action == "toggle_blackout":
        force = data.get("value")
        await ctrl.toggle_blackout(force=bool(force) if force is not None else None)
    elif action == "toggle_backlight":
        force = data.get("value")
        await ctrl.toggle_backlight(force=bool(force) if force is not None else None)
    elif action == "toggle_sound_reactive":
        force = data.get("value")
        await ctrl.toggle_sound_reactive(force=bool(force) if force is not None else None)
    elif action == "add_color_queue":
        c = data.get("color")
        if isinstance(c, list) and len(c) == 3:
            ctrl.add_color_to_queue(int(c[0]), int(c[1]), int(c[2]))
            await server.broadcast_state()
    elif action == "remove_color_queue":
        ctrl.remove_color_at_index(int(data.get("index", -1)))
        await server.broadcast_state()
    elif action == "next_color":
        await ctrl.next_color()
    elif action == "start_set":
        await ctrl.start_set()
    elif action == "end_set":
        await ctrl.end_set()
    elif action == "rescan_devices":
        asyncio.create_task(ctrl.rescan_devices())
    elif action == "set_follow_cues":
        eng.follow_cues = bool(data.get("value", True))
        await server.broadcast_state()
    elif action == "set_random_on_track_change":
        eng.random_color_on_track_change = bool(data.get("value", False))
        await server.broadcast_state()
    elif action == "set_latency_ms":
        eng.set_latency_ms(int(data.get("value", 0)))
        await server.broadcast_state()
    # --- Comandos exclusivos do Desktop local ---
    elif allow_desktop_only and action == "set_live_armed":
        eng.set_live_armed(
            bool(data.get("value", True)),
            auto_rearm=bool(data.get("auto_rearm", False)),
        )
        await server.broadcast_state()
    elif allow_desktop_only and action == "preview_sync":
        track_id = int(data.get("track_id", -1))
        pos_ms = int(data.get("position_ms", 0))
        playing = bool(data.get("is_playing", False))
        if track_id > 0:
            await eng.sync_preview_position(track_id, pos_ms, playing)
    elif allow_desktop_only and action == "apply_timecue_actions":
        if not eng.live_armed and data.get("actions"):
            await ctrl.apply_timecue_actions(data["actions"])
    elif allow_desktop_only and action == "trigger_scene_pulse":
        if not eng.live_armed:
            await ctrl.trigger_stick_effect_pulse(str(data.get("effect", "CAMPFIRE")))
    elif allow_desktop_only and action == "simulator_load":
        server.playback.simulator_load(
            str(data.get("track", "")),
            bpm=float(data.get("bpm", 128.0)),
            length_ms=int(data.get("length_ms", 240000)),
        )
        await server.broadcast_state()
    elif allow_desktop_only and action == "simulator_seek":
        server.playback.simulator_seek(int(data.get("position_ms", 0)))
        await server.broadcast_state()
    elif allow_desktop_only and action == "simulator_play_pause":
        server.playback.simulator_set_playing(not server.playback.is_playing())
        await server.broadcast_state()


async def _handle_desktop_ws(server: "FariaFxServer", request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=25.0)
    await ws.prepare(request)
    server.desktop_websockets.add(ws)
    await ws.send_str(json.dumps({"type": "state", "state": server.get_full_state()}))
    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                    if isinstance(data, dict):
                        await _dispatch_stage_command(server, data, allow_desktop_only=True)
                except (json.JSONDecodeError, ValueError, TypeError, KeyError):
                    continue
    finally:
        server.desktop_websockets.discard(ws)
    return ws


async def _handle_remote_ws(server: "FariaFxServer", request: web.Request) -> web.StreamResponse:
    if not server.remote_auth.verify_request_credentials(request):
        return web.json_response({"ok": False, "error": "PIN ou token remoto inválido"}, status=401)

    ws = web.WebSocketResponse(heartbeat=25.0)
    await ws.prepare(request)
    server.remote_websockets.add(ws)
    await ws.send_str(json.dumps({"type": "state", "state": server.get_remote_state()}))
    await server.broadcast_desktop_state()
    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                    if isinstance(data, dict):
                        await _dispatch_stage_command(server, data, allow_desktop_only=False)
                except (json.JSONDecodeError, ValueError, TypeError, KeyError):
                    continue
    finally:
        server.remote_websockets.discard(ws)
        await server.broadcast_desktop_state()
    return ws
