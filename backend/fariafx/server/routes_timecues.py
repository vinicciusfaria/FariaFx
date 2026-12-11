"""Rotas HTTP de TimeCues, Snap, Waveform HD binária, Análise Estrutural DSP e Configurações."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any, Dict, List

from aiohttp import web

from ..audio.waveform_dsp import AudioDecodeError, UnsupportedAudioFormatError
from ..core.models import (
    beat_to_time_ms_track,
    click_time_to_snapped_beat,
    format_beat_to_bars,
    parse_bars_to_beat,
)

if TYPE_CHECKING:
    from .app import FariaFxServer


def register_timecue_routes(server: "FariaFxServer", app: web.Application) -> None:
    app.router.add_post("/api/tracks/{track_id}/snap", partial(_handle_snap, server))
    app.router.add_get("/api/tracks/{track_id}/timecues", partial(_handle_list_timecues, server))
    app.router.add_post("/api/tracks/{track_id}/timecues", partial(_handle_add_timecue, server))
    app.router.add_put("/api/timecues/{cue_id}", partial(_handle_update_timecue, server))
    app.router.add_delete("/api/timecues/{cue_id}", partial(_handle_delete_timecue, server))
    app.router.add_put("/api/tracks/{track_id}/timecues/batch", partial(_handle_batch_update_timecues, server))
    app.router.add_post("/api/tracks/{track_id}/timecues/batch-delete", partial(_handle_batch_delete_timecues, server))
    app.router.add_post("/api/tracks/{track_id}/timecues/batch-add", partial(_handle_batch_add_timecues, server))

    app.router.add_get("/api/tracks/{track_id}/scenes", partial(_handle_list_scenes, server))
    app.router.add_post("/api/tracks/{track_id}/scenes", partial(_handle_add_scene, server))
    app.router.add_put("/api/scenes/{scene_id}", partial(_handle_update_scene, server))
    app.router.add_delete("/api/scenes/{scene_id}", partial(_handle_delete_scene, server))
    app.router.add_put(
        "/api/tracks/{track_id}/automation",
        partial(_handle_update_brightness_automation, server),
    )
    app.router.add_post(
        "/api/tracks/{track_id}/studio-snapshot",
        partial(_handle_restore_studio_snapshot, server),
    )

    app.router.add_get("/api/waveform/{track_id}/status", partial(_handle_waveform_status, server))
    app.router.add_post("/api/waveform/{track_id}/ensure", partial(_handle_waveform_ensure, server))
    app.router.add_get("/api/waveform/{track_id}/hd", partial(_handle_waveform_hd, server))

    app.router.add_get("/api/tracks/{track_id}/structure", partial(_handle_get_structure, server))
    app.router.add_post("/api/tracks/{track_id}/analyze", partial(_handle_analyze_structure, server))
    app.router.add_get("/api/tracks/{track_id}/suggestions", partial(_handle_get_suggestions, server))
    app.router.add_post(
        "/api/tracks/{track_id}/suggestions/generate",
        partial(_handle_analyze_structure, server),
    )
    app.router.add_put(
        "/api/suggestions/{suggestion_id}",
        partial(_handle_update_suggestion, server),
    )
    app.router.add_post(
        "/api/suggestions/{suggestion_id}/feedback",
        partial(_handle_suggestion_feedback, server),
    )

    app.router.add_get("/api/settings", partial(_handle_get_settings, server))
    app.router.add_put("/api/settings", partial(_handle_put_settings, server))


def _resolve_position_from_payload(
    data: Dict[str, Any],
    bpm: float,
    first_beat_ms: float,
    beatgrid: Optional[List[Dict[str, Any]]] = None,
):
    """Resolve (beat_pos, time_ms) a partir de beat_pos, bar_str ou click_time_ms."""
    eff_bpm = bpm if bpm > 0 else 120.0
    if data.get("beat_pos") is not None:
        beat_pos = float(data["beat_pos"])
    elif data.get("bar_str"):
        beat_pos = parse_bars_to_beat(str(data["bar_str"]))
    elif data.get("click_time_ms") is not None:
        sub = float(data.get("snap_step", 1.0))
        beat_pos, _ = click_time_to_snapped_beat(
            float(data["click_time_ms"]),
            bpm=eff_bpm,
            first_beat_ms=first_beat_ms,
            subdivision=sub,
            beatgrid=beatgrid,
        )
    else:
        raise ValueError("Informe beat_pos, bar_str ou click_time_ms.")

    if data.get("time_ms") is not None:
        time_ms = max(0, int(data["time_ms"]))
    else:
        time_ms = max(
            0,
            beat_to_time_ms_track(
                beat_pos, bpm=eff_bpm, first_beat_ms=first_beat_ms, beatgrid=beatgrid
            ),
        )
    return beat_pos, time_ms


async def _handle_snap(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
        click_ms = float(data.get("time_ms", 0.0))
        snap_step = float(data.get("snap_step", 1.0))
    except Exception:
        return web.json_response({"ok": False, "error": "Parâmetros inválidos"}, status=400)

    track = server.db.get_track(track_id)
    if not track:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    bpm = float(track["bpm"]) if float(track["bpm"]) > 0 else 120.0
    first_beat_ms = float(track["first_beat_ms"] or 0.0)
    beatgrid = track.get("beatgrid") or []
    snapped_beat, snapped_ms = click_time_to_snapped_beat(
        click_ms, bpm=bpm, first_beat_ms=first_beat_ms, subdivision=snap_step, beatgrid=beatgrid
    )
    return web.json_response(
        {
            "ok": True,
            "snapped_beat": snapped_beat,
            "snapped_time_ms": snapped_ms,
            "bar_label": format_beat_to_bars(snapped_beat),
        }
    )


async def _handle_list_timecues(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    cues = [c.to_dict() for c in server.db.get_timecues(track_id)]
    return web.json_response({"ok": True, "timecues": cues})


async def _handle_add_timecue(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    track = server.db.get_track(track_id)
    if not track:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    try:
        beat_pos, time_ms = _resolve_position_from_payload(
            data,
            float(track["bpm"] or 0.0),
            float(track["first_beat_ms"] or 0.0),
            track.get("beatgrid") or [],
        )
        actions = data.get("actions") if data.get("actions") is not None else data.get("preset")
        created = server.db.add_timecue(
            track_id,
            beat_pos=beat_pos,
            time_ms=time_ms,
            actions=actions,
            anchor_mode=str(data.get("anchor_mode", "beat")),
            label=str(data.get("label", "")),
            cue_type=str(data.get("cue_type", "")),
            enabled=bool(data.get("enabled", True)),
            source=str(data.get("source", "manual")),
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "timecue": created.to_dict(),
            "timecues": [c.to_dict() for c in server.db.get_timecues(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_update_timecue(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        cue_id = int(request.match_info["cue_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    try:
        beat_pos = float(data["beat_pos"]) if data.get("beat_pos") is not None else None
        if beat_pos is None and data.get("bar_str"):
            beat_pos = parse_bars_to_beat(str(data["bar_str"]))
        time_ms = int(data["time_ms"]) if data.get("time_ms") is not None else None
        actions = data["actions"] if "actions" in data else data.get("preset")

        updated = server.db.update_timecue(
            cue_id,
            beat_pos=beat_pos,
            time_ms=time_ms,
            actions=actions,
            anchor_mode=data.get("anchor_mode"),
            label=data.get("label"),
            cue_type=data.get("cue_type"),
            enabled=bool(data["enabled"]) if "enabled" in data else None,
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if not updated:
        return web.json_response({"ok": False, "error": "TimeCue não encontrado"}, status=404)

    server.engine.notify_track_updated(updated.track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "timecue": updated.to_dict(),
            "timecues": [c.to_dict() for c in server.db.get_timecues(updated.track_id)],
            "config_version": server.db.get_track_config_version(updated.track_id),
        }
    )


async def _handle_delete_timecue(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        cue_id = int(request.match_info["cue_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "cue_id inválido"}, status=400)

    track_id = server.db.delete_timecue(cue_id)
    if track_id is None:
        return web.json_response({"ok": False, "error": "TimeCue não encontrado"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "deleted_id": cue_id,
            "track_id": track_id,
            "timecues": [c.to_dict() for c in server.db.get_timecues(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_batch_update_timecues(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Requisição inválida"}, status=400)

    raw_ids = data.get("cue_ids")
    patch = data.get("patch")
    if not isinstance(raw_ids, list) or not raw_ids or not isinstance(patch, dict):
        return web.json_response({"ok": False, "error": "Informe cue_ids e patch válidos."}, status=400)

    try:
        cue_ids = [int(cid) for cid in raw_ids]
        updated_count = server.db.batch_update_timecues(track_id, cue_ids, patch)
    except (ValueError, TypeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if updated_count == 0:
        return web.json_response({"ok": False, "error": "Nenhum TimeCue encontrado"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "updated_count": updated_count,
            "timecues": [c.to_dict() for c in server.db.get_timecues(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_batch_delete_timecues(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Requisição inválida"}, status=400)

    raw_ids = data.get("cue_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return web.json_response({"ok": False, "error": "Informe cue_ids válidos."}, status=400)

    try:
        cue_ids = [int(cid) for cid in raw_ids]
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": "cue_ids inválidos."}, status=400)

    deleted_count = server.db.batch_delete_timecues(track_id, cue_ids)
    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "deleted_count": deleted_count,
            "timecues": [c.to_dict() for c in server.db.get_timecues(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_batch_add_timecues(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Requisição inválida"}, status=400)

    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        return web.json_response({"ok": False, "error": "Informe items válidos."}, status=400)
    if not server.db.get_track(track_id):
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    try:
        created = server.db.batch_add_timecues(track_id, items)
    except (ValueError, TypeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "created": [c.to_dict() for c in created],
            "timecues": [c.to_dict() for c in server.db.get_timecues(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


def _resolve_scene_beat_bound(data: Dict[str, Any], beat_key: str, bar_key: str) -> float:
    if data.get(beat_key) is not None:
        return float(data[beat_key])
    if data.get(bar_key):
        return parse_bars_to_beat(str(data[bar_key]))
    raise ValueError(f"Informe {beat_key} ou {bar_key}.")


async def _handle_list_scenes(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    scenes = [s.to_dict() for s in server.db.get_track_scenes(track_id)]
    return web.json_response({"ok": True, "scenes": scenes})


async def _handle_add_scene(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    track = server.db.get_track(track_id)
    if not track:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    try:
        bpm = float(track["bpm"]) if float(track["bpm"] or 0.0) > 0 else 120.0
        fb_ms = float(track["first_beat_ms"] or 0.0)
        beatgrid = track.get("beatgrid") or []
        start_beat = _resolve_scene_beat_bound(data, "start_beat", "start_bar_str")
        if data.get("end_beat") is not None or data.get("end_bar_str"):
            end_beat = _resolve_scene_beat_bound(data, "end_beat", "end_bar_str")
        else:
            end_beat = start_beat + 16.0
        start_ms = max(0, beat_to_time_ms_track(start_beat, bpm=bpm, first_beat_ms=fb_ms, beatgrid=beatgrid))
        end_ms = max(start_ms, beat_to_time_ms_track(end_beat, bpm=bpm, first_beat_ms=fb_ms, beatgrid=beatgrid))
        created = server.db.add_track_scene(
            track_id,
            start_beat=start_beat,
            end_beat=end_beat,
            start_ms=start_ms,
            end_ms=end_ms,
            label=str(data.get("label", "")),
            scene_mode=str(data.get("scene_mode", "stick_campfire_pulse")),
            step_beats=data.get("step_beats", 4.0),
            exit_mode=str(data.get("exit_mode", "restore")),
            enabled=bool(data.get("enabled", True)),
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "scene": created.to_dict(),
            "scenes": [s.to_dict() for s in server.db.get_track_scenes(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_update_scene(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        scene_id = int(request.match_info["scene_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    existing = server.db.get_track_scene(scene_id)
    if not existing:
        return web.json_response({"ok": False, "error": "Cena não encontrada"}, status=404)

    track = server.db.get_track(existing.track_id) or {}
    bpm = float(track.get("bpm") or 0.0)
    eff_bpm = bpm if bpm > 0 else 120.0
    fb_ms = float(track.get("first_beat_ms") or 0.0)
    beatgrid = track.get("beatgrid") or []

    try:
        start_beat = (
            _resolve_scene_beat_bound(data, "start_beat", "start_bar_str")
            if ("start_beat" in data or "start_bar_str" in data)
            else existing.start_beat
        )
        end_beat = (
            _resolve_scene_beat_bound(data, "end_beat", "end_bar_str")
            if ("end_beat" in data or "end_bar_str" in data)
            else existing.end_beat
        )
        start_ms = max(0, beat_to_time_ms_track(start_beat, bpm=eff_bpm, first_beat_ms=fb_ms, beatgrid=beatgrid))
        end_ms = max(start_ms, beat_to_time_ms_track(end_beat, bpm=eff_bpm, first_beat_ms=fb_ms, beatgrid=beatgrid))
        updated = server.db.update_track_scene(
            scene_id,
            start_beat=start_beat,
            end_beat=end_beat,
            start_ms=start_ms,
            end_ms=end_ms,
            label=data.get("label"),
            scene_mode=data.get("scene_mode"),
            step_beats=data.get("step_beats"),
            exit_mode=data.get("exit_mode"),
            enabled=bool(data["enabled"]) if "enabled" in data else None,
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if not updated:
        return web.json_response({"ok": False, "error": "Cena não encontrada"}, status=404)

    server.engine.notify_track_updated(updated.track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "scene": updated.to_dict(),
            "scenes": [s.to_dict() for s in server.db.get_track_scenes(updated.track_id)],
            "config_version": server.db.get_track_config_version(updated.track_id),
        }
    )


async def _handle_delete_scene(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        scene_id = int(request.match_info["scene_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "scene_id inválido"}, status=400)

    track_id = server.db.delete_track_scene(scene_id)
    if track_id is None:
        return web.json_response({"ok": False, "error": "Cena não encontrada"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "deleted_id": scene_id,
            "track_id": track_id,
            "scenes": [s.to_dict() for s in server.db.get_track_scenes(track_id)],
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_update_brightness_automation(
    server: "FariaFxServer", request: web.Request
) -> web.Response:
    """Atualiza a linha de automação de brilho em 3 camadas (Global, Stick, Beam) da faixa."""
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Objeto JSON esperado")
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    try:
        if "lanes" in data:
            saved = server.db.set_brightness_automation(track_id, data["lanes"])
        elif "lane" in data:
            points = data.get("points")
            if not isinstance(points, list):
                return web.json_response({"ok": False, "error": "Informe points como uma lista."}, status=400)
            saved = server.db.set_brightness_automation(track_id, points, lane=str(data["lane"]))
        elif "points" in data:
            points = data.get("points")
            if not isinstance(points, list):
                return web.json_response({"ok": False, "error": "Informe points como uma lista."}, status=400)
            saved = server.db.set_brightness_automation(track_id, points, lane="global")
        elif any(k in data for k in ("global", "stick", "beam")):
            saved = server.db.set_brightness_automation(track_id, data)
        else:
            return web.json_response(
                {"ok": False, "error": "Informe lanes ({global, stick, beam}) ou lane + points."},
                status=400,
            )
    except (ValueError, TypeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if saved is None:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            "track_id": track_id,
            "brightness_automation": saved,
            "config_version": server.db.get_track_config_version(track_id),
        }
    )


async def _handle_restore_studio_snapshot(server: "FariaFxServer", request: web.Request) -> web.Response:
    """Restaura atomicamente TimeCues, Cenas, automação de brilho e sugestões DSP da faixa (Undo/Redo do Modo Studio)."""
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Objeto JSON esperado")
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    timecues = data.get("timecues")
    scenes = data.get("scenes", [])
    pending_suggestions = data.get("pending_suggestions")
    resolved_suggestions = data.get("resolved_suggestions")
    brightness_automation = data.get("brightness_automation")
    if not isinstance(timecues, list) or not isinstance(scenes, list):
        return web.json_response({"ok": False, "error": "Informe listas válidas de timecues e scenes."}, status=400)
    if pending_suggestions is not None and not isinstance(pending_suggestions, list):
        return web.json_response({"ok": False, "error": "pending_suggestions deve ser uma lista."}, status=400)
    if resolved_suggestions is not None and not isinstance(resolved_suggestions, list):
        return web.json_response({"ok": False, "error": "resolved_suggestions deve ser uma lista."}, status=400)
    if brightness_automation is not None and not isinstance(brightness_automation, (dict, list)):
        return web.json_response(
            {"ok": False, "error": "brightness_automation deve ser {global, stick, beam} ou lista."},
            status=400,
        )

    try:
        restored = server.db.restore_track_studio_snapshot(
            track_id,
            timecues=timecues,
            scenes=scenes,
            pending_suggestions=pending_suggestions,
            resolved_suggestions=resolved_suggestions,
            brightness_automation=brightness_automation,
        )
    except (ValueError, TypeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if not restored:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    return web.json_response({"ok": True, **restored})


# --- Waveform HD ---


async def _handle_waveform_status(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    return web.json_response({"ok": True, **server.waveform_service.get_cached_status(track_id)})


async def _handle_waveform_ensure(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    try:
        body = await request.json()
    except Exception:
        body = {}
    force = bool(body.get("force", False))
    result = await server.waveform_service.ensure_waveform(track_id, force=force)
    status_code = 404 if result["status"] == "not_found" else 200
    return web.json_response({"ok": result["status"] == "ready", **result}, status=status_code)


async def _handle_waveform_hd(server: "FariaFxServer", request: web.Request) -> web.Response:
    """Serve o payload binário FFXW (4 canais uint8) diretamente para o Canvas HiDPI."""
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)

    payload = server.waveform_service.get_hd_payload(track_id)
    if payload is None:
        res = await server.waveform_service.ensure_waveform(track_id)
        if res["status"] != "ready":
            return web.json_response({"ok": False, **res}, status=404)
        payload = server.waveform_service.get_hd_payload(track_id)
        if payload is None:
            return web.json_response({"ok": False, "error": "Waveform indisponível"}, status=404)

    return web.Response(
        body=payload,
        content_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


# --- Análise Estrutural DSP & Sugestões Editáveis (Modo Studio) ---


async def _handle_get_structure(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    structure = server.analysis_service.get_cached_structure(track_id)
    return web.json_response({"ok": True, "structure": structure})


async def _handle_analyze_structure(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    force = bool(body.get("force", False))
    gen_sugs = bool(body.get("generate_suggestions", True))
    max_sugs = max(1, min(20, int(body.get("max_suggestions", 10))))

    try:
        res = await server.analysis_service.analyze_track(
            track_id,
            force=force,
            generate_suggestions=gen_sugs,
            max_suggestions=max_sugs,
        )
        return web.json_response({"ok": True, **res})
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except FileNotFoundError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except (UnsupportedAudioFormatError, AudioDecodeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=422)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


async def _handle_get_suggestions(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    include_resolved = request.query.get("include_resolved", "0").lower() in ("1", "true")
    suggestions = server.db.get_suggestions(track_id, include_resolved=include_resolved)
    return web.json_response({"ok": True, "suggestions": suggestions})


async def _handle_update_suggestion(server: "FariaFxServer", request: web.Request) -> web.Response:
    """Edita uma sugestão ainda pendente (cores, efeitos, posição e rótulo) sem convertê-la em TimeCue."""
    try:
        sug_id = int(request.match_info["suggestion_id"])
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Objeto JSON esperado")
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    existing = server.db.get_suggestion_by_id(sug_id)
    if not existing:
        return web.json_response({"ok": False, "error": "Sugestão não encontrada"}, status=404)

    track = server.db.get_track(int(existing["track_id"])) or {}
    bpm = float(track.get("bpm") or 120.0)
    fb_ms = float(track.get("first_beat_ms") or 0.0)
    beatgrid = track.get("beatgrid") or []

    beat_pos = None
    time_ms = None
    if any(k in data for k in ("beat_pos", "bar_str", "click_time_ms")):
        try:
            beat_pos, time_ms = _resolve_position_from_payload(data, bpm, fb_ms, beatgrid)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
    elif data.get("time_ms") is not None:
        time_ms = max(0, int(data["time_ms"]))

    try:
        updated = server.db.update_suggestion(
            sug_id,
            beat_pos=beat_pos,
            time_ms=time_ms,
            label=str(data["label"]) if "label" in data else None,
            cue_type=str(data["cue_type"]) if "cue_type" in data else None,
            actions=data.get("actions"),
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if not updated:
        return web.json_response({"ok": False, "error": "Sugestão não encontrada"}, status=404)

    track_id = int(updated["track_id"])
    return web.json_response(
        {
            "ok": True,
            "suggestion": updated,
            "suggestions": server.db.get_suggestions(track_id, include_resolved=False),
        }
    )


async def _handle_suggestion_feedback(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        sug_id = int(request.match_info["suggestion_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    decision = str(data.get("decision", "rejected")).lower().strip()
    if decision not in ("accepted", "edited", "rejected"):
        return web.json_response({"ok": False, "error": "decision inválido"}, status=400)

    try:
        res = server.db.record_suggestion_feedback(
            sug_id,
            decision,
            accepted_beat_pos=float(data["beat_pos"]) if data.get("beat_pos") is not None else None,
            accepted_time_ms=int(data["time_ms"]) if data.get("time_ms") is not None else None,
            accepted_label=str(data["label"]) if "label" in data and data.get("label") is not None else None,
            accepted_actions=data.get("actions"),
            accepted_cue_type=data.get("cue_type"),
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    if not res:
        return web.json_response({"ok": False, "error": "Sugestão não encontrada"}, status=404)

    server.engine.notify_track_updated(res["track_id"])
    await server.broadcast_state()
    return web.json_response(
        {
            "ok": True,
            **res,
            "timecues": [c.to_dict() for c in server.db.get_timecues(res["track_id"])],
            "suggestions": server.db.get_suggestions(res["track_id"], include_resolved=False),
        }
    )


# --- Configurações Persistidas (ex.: Waveform Colorida vs Neutra, Destaque #900CE5) ---


async def _handle_get_settings(server: "FariaFxServer", _request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "settings": server.db.get_all_settings()})


async def _handle_put_settings(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Objeto JSON esperado")
    except Exception:
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

    allowed = {
        "waveform_color_mode",
        "snap_step",
        "latency_ms",
        "accent_color",
        "show_structure_strip",
        "confirm_timecue_delete",
        "studio_custom_colors",
    }
    for key, val in data.items():
        if key not in allowed:
            continue
        if key == "waveform_color_mode" and val not in ("rgb", "mono"):
            return web.json_response(
                {"ok": False, "error": "waveform_color_mode deve ser 'rgb' ou 'mono'"}, status=400
            )
        if key == "studio_custom_colors":
            if not isinstance(val, list):
                return web.json_response(
                    {"ok": False, "error": "studio_custom_colors deve ser uma lista de cores RGB."},
                    status=400,
                )
            cleaned_colors = []
            seen_colors = set()
            for item in val[:16]:
                if not isinstance(item, (list, tuple)) or len(item) != 3:
                    return web.json_response(
                        {"ok": False, "error": "Cada cor personalizada deve ter [R, G, B]."},
                        status=400,
                    )
                rgb = (
                    max(0, min(255, int(item[0]))),
                    max(0, min(255, int(item[1]))),
                    max(0, min(255, int(item[2]))),
                )
                if rgb not in seen_colors:
                    seen_colors.add(rgb)
                    cleaned_colors.append(list(rgb))
            server.db.set_setting(key, cleaned_colors)
            continue
        if key == "latency_ms":
            server.engine.set_latency_ms(int(val))
        elif key in ("show_structure_strip", "confirm_timecue_delete"):
            server.db.set_setting(key, bool(val))
        else:
            server.db.set_setting(key, val)

    await server.broadcast_state()
    return web.json_response({"ok": True, "settings": server.db.get_all_settings()})
