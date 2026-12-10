"""Rotas HTTP de TimeCues, Snap, Waveform HD binária, Sugestões ML e Configurações."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any, Dict

from aiohttp import web

from ..core.models import (
    beat_to_time_ms,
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

    app.router.add_get("/api/waveform/{track_id}/status", partial(_handle_waveform_status, server))
    app.router.add_post("/api/waveform/{track_id}/ensure", partial(_handle_waveform_ensure, server))
    app.router.add_get("/api/waveform/{track_id}/hd", partial(_handle_waveform_hd, server))

    app.router.add_get("/api/ml/status", partial(_handle_ml_status, server))
    app.router.add_post("/api/ml/train", partial(_handle_ml_train, server))
    app.router.add_get("/api/tracks/{track_id}/suggestions", partial(_handle_get_suggestions, server))
    app.router.add_post(
        "/api/tracks/{track_id}/suggestions/generate",
        partial(_handle_generate_suggestions, server),
    )
    app.router.add_post(
        "/api/suggestions/{suggestion_id}/feedback",
        partial(_handle_suggestion_feedback, server),
    )

    app.router.add_get("/api/settings", partial(_handle_get_settings, server))
    app.router.add_put("/api/settings", partial(_handle_put_settings, server))


def _resolve_position_from_payload(data: Dict[str, Any], bpm: float, first_beat_ms: float):
    """Resolve (beat_pos, time_ms) a partir de beat_pos, bar_str ou click_time_ms."""
    eff_bpm = bpm if bpm > 0 else 120.0
    if data.get("beat_pos") is not None:
        beat_pos = float(data["beat_pos"])
    elif data.get("bar_str"):
        beat_pos = parse_bars_to_beat(str(data["bar_str"]))
    elif data.get("click_time_ms") is not None:
        sub = float(data.get("snap_step", 1.0))
        beat_pos, _ = click_time_to_snapped_beat(
            float(data["click_time_ms"]), bpm=eff_bpm, first_beat_ms=first_beat_ms, subdivision=sub
        )
    else:
        raise ValueError("Informe beat_pos, bar_str ou click_time_ms.")

    if data.get("time_ms") is not None:
        time_ms = max(0, int(data["time_ms"]))
    else:
        time_ms = max(0, beat_to_time_ms(beat_pos, bpm=eff_bpm, first_beat_ms=first_beat_ms))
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
    snapped_beat, snapped_ms = click_time_to_snapped_beat(
        click_ms, bpm=bpm, first_beat_ms=first_beat_ms, subdivision=snap_step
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
            data, float(track["bpm"] or 0.0), float(track["first_beat_ms"] or 0.0)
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


# --- Recomendações ML ---


async def _handle_ml_status(server: "FariaFxServer", _request: web.Request) -> web.Response:
    saved = server.db.get_latest_ml_model()
    data_summary = await asyncio.to_thread(server.ml_recommender.collect_training_dataset)
    return web.json_response(
        {
            "ok": True,
            "has_model": saved is not None,
            "model_version": saved["version"] if saved else server.ml_recommender.MODEL_VERSION,
            "trained_tracks_count": saved["trained_tracks_count"] if saved else 0,
            "trained_cues_count": saved["trained_cues_count"] if saved else 0,
            "metrics": saved["metrics"] if saved else {},
            "dataset": {
                "tracks_count": data_summary["tracks_count"],
                "cues_count": data_summary["cues_count"],
                "audio_tracks_count": data_summary["audio_tracks_count"],
                "feedback_count": data_summary["feedback_count"],
                "role_counts": data_summary["role_counts"],
            },
        }
    )


async def _handle_ml_train(server: "FariaFxServer", _request: web.Request) -> web.Response:
    res = await asyncio.to_thread(server.ml_recommender.train_and_evaluate)
    return web.json_response({"ok": True, **res})


async def _handle_get_suggestions(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    include_resolved = request.query.get("include_resolved", "0").lower() in ("1", "true")
    suggestions = server.db.get_suggestions(track_id, include_resolved=include_resolved)
    return web.json_response({"ok": True, "suggestions": suggestions})


async def _handle_generate_suggestions(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)
    try:
        res = await asyncio.to_thread(server.ml_recommender.recommend_for_track, track_id, True)
        return web.json_response({"ok": True, **res})
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)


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

    allowed = {"waveform_color_mode", "snap_step", "latency_ms", "accent_color"}
    for key, val in data.items():
        if key not in allowed:
            continue
        if key == "waveform_color_mode" and val not in ("rgb", "mono"):
            return web.json_response(
                {"ok": False, "error": "waveform_color_mode deve ser 'rgb' ou 'mono'"}, status=400
            )
        if key == "latency_ms":
            server.engine.set_latency_ms(int(val))
        else:
            server.db.set_setting(key, val)

    await server.broadcast_state()
    return web.json_response({"ok": True, "settings": server.db.get_all_settings()})
