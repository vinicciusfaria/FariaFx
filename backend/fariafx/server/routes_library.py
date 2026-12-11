"""Rotas HTTP da Biblioteca, Árvore de Pastas, Faixas, Importador Legado e Streaming O_RDONLY."""

from __future__ import annotations

import asyncio
from functools import partial
import mimetypes
import os
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import client_exceptions, web

from ..config import REPO_ROOT
from ..library.readonly_io import open_readonly_binary
from ..storage.legacy_importer import import_legacy_jbl_db

if TYPE_CHECKING:
    from .app import FariaFxServer

_AUDIO_MIME_FALLBACK = {
    ".flac": "audio/flac",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
}


def register_library_routes(server: "FariaFxServer", app: web.Application) -> None:
    app.router.add_get("/api/library", partial(_handle_get_library, server))
    app.router.add_get("/api/library/tree", partial(_handle_get_tree, server))
    app.router.add_post("/api/library/sync", partial(_handle_sync_library, server))
    app.router.add_post("/api/library/locate-missing", partial(_handle_locate_missing, server))
    app.router.add_post("/api/library/import-legacy", partial(_handle_import_legacy, server))
    app.router.add_get("/api/tracks/{track_id}", partial(_handle_get_track, server))
    app.router.add_post("/api/tracks/{track_id}/grid", partial(_handle_update_grid, server))
    app.router.add_get("/api/audio/{track_id}", partial(_handle_stream_audio, server))


async def _handle_get_library(server: "FariaFxServer", request: web.Request) -> web.Response:
    search = request.query.get("search", "").strip()
    filter_mode = request.query.get("filter", "all").strip()
    folder_prefix = request.query.get("folder_prefix", "").strip() or None
    playlist_id = request.query.get("playlist_id", "").strip() or None
    include_overview = request.query.get("include_overview", "1").lower() not in ("0", "false", "no")

    if playlist_id:
        tracks = server.library_service.get_tracks_for_playlist(
            playlist_id, include_overview=include_overview
        )
        if search:
            q = search.lower()
            tracks = [
                t
                for t in tracks
                if q in (t.get("title") or "").lower()
                or q in (t.get("artist") or "").lower()
                or q in (t.get("filename") or "").lower()
                or q in (t.get("remix") or "").lower()
            ]
    else:
        tracks = server.db.get_all_tracks_summary(
            search=search,
            filter_mode=filter_mode,
            folder_prefix=folder_prefix,
            include_overview=include_overview,
        )

    return web.json_response(
        {
            "ok": True,
            "tracks": tracks,
            "total": len(tracks),
            "vdj_readonly": True,
        }
    )


async def _handle_get_tree(server: "FariaFxServer", _request: web.Request) -> web.Response:
    tree = server.library_service.get_folder_tree()
    return web.json_response({"ok": True, "tree": tree})


async def _handle_sync_library(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    custom_xml = str(body.get("xml_path") or "").strip() or None
    try:
        result = await server.library_service.sync_virtualdj(
            custom_xml_path=custom_xml, raise_on_error=bool(custom_xml)
        )
        return web.json_response({"ok": True, **result})
    except FileNotFoundError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


async def _handle_locate_missing(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    extra_dirs = body.get("extra_dirs")
    if isinstance(extra_dirs, str):
        extra_dirs = [extra_dirs]
    include_external = bool(body.get("include_external_drives", True))
    res = await server.library_service.locate_missing_audio(
        extra_dirs=extra_dirs,
        include_external_drives=include_external,
    )
    return web.json_response({"ok": True, **res})


async def _handle_import_legacy(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    legacy_path = str(body.get("legacy_db_path") or os.environ.get("FARIAFX_LEGACY_DB") or "").strip()
    if not legacy_path:
        for candidate in (
            REPO_ROOT.parent / "JBLController" / "faria_fx.db",
            REPO_ROOT.parent.parent / "JBLController" / "faria_fx.db",
        ):
            if candidate.is_file():
                legacy_path = str(candidate)
                break
    if not legacy_path:
        return web.json_response(
            {"ok": False, "error": "Informe legacy_db_path no corpo da requisição ou defina FARIAFX_LEGACY_DB."},
            status=400,
        )
    only_with_cues = bool(body.get("only_tracks_with_cues", False))
    try:
        report = await asyncio.to_thread(
            import_legacy_jbl_db,
            Path(legacy_path),
            server.db,
            only_tracks_with_cues=only_with_cues,
        )
        return web.json_response(
            {
                "ok": True,
                "source_path": report.source_path,
                "tracks_imported": report.tracks_imported,
                "tracks_matched": report.tracks_matched,
                "aliases_imported": report.aliases_imported,
                "timecues_imported": report.timecues_imported,
                "timecues_skipped_duplicate": report.timecues_skipped_duplicate,
                "timecues_invalid": report.timecues_invalid,
                "feedbacks_imported": report.feedbacks_imported,
            }
        )
    except FileNotFoundError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


async def _handle_get_track(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)

    track = server.db.get_track(track_id)
    if not track:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    timecues = [c.to_dict() for c in server.db.get_timecues(track_id)]
    scenes = [s.to_dict() for s in server.db.get_track_scenes(track_id)]
    suggestions = server.db.get_suggestions(track_id, include_resolved=False)
    structure = server.analysis_service.get_cached_structure(track_id)
    vdj_pois = server.library_service.get_vdj_pois(track["filename"])
    wf_status = server.waveform_service.get_cached_status(track_id)

    track["timecues"] = timecues
    track["scenes"] = scenes
    track["suggestions"] = suggestions
    track["structure"] = structure
    track["vdj_pois"] = vdj_pois
    track["waveform_status"] = wf_status
    return web.json_response({"ok": True, "track": track})


async def _handle_update_grid(server: "FariaFxServer", request: web.Request) -> web.Response:
    try:
        track_id = int(request.match_info["track_id"])
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Requisição inválida"}, status=400)

    bpm = float(data["bpm"]) if data.get("bpm") is not None else None
    first_beat_ms = float(data["first_beat_ms"]) if data.get("first_beat_ms") is not None else None
    duration_ms = int(data["duration_ms"]) if data.get("duration_ms") is not None else None
    beatgrid = data.get("beatgrid") if "beatgrid" in data else None
    preserve_cue_time = bool(data.get("preserve_cue_time", False))

    if bpm is not None and bpm <= 0:
        return web.json_response({"ok": False, "error": "BPM deve ser maior que zero"}, status=400)
    if beatgrid is not None and not isinstance(beatgrid, list):
        return web.json_response({"ok": False, "error": "beatgrid deve ser uma lista"}, status=400)

    try:
        updated = server.db.update_track_grid(
            track_id,
            bpm=bpm,
            first_beat_ms=first_beat_ms,
            duration_ms=duration_ms,
            beatgrid=beatgrid,
            preserve_cue_time=preserve_cue_time,
        )
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    if not updated:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    server.engine.notify_track_updated(track_id)
    await server.broadcast_state()
    updated["timecues"] = [c.to_dict() for c in server.db.get_timecues(track_id)]
    updated["scenes"] = [s.to_dict() for s in server.db.get_track_scenes(track_id)]
    return web.json_response({"ok": True, "track": updated})


async def _handle_stream_audio(server: "FariaFxServer", request: web.Request) -> web.StreamResponse:
    """Faz streaming de áudio em modo estritamente O_RDONLY com suporte completo a HTTP Range (206)."""
    try:
        track_id = int(request.match_info["track_id"])
    except ValueError:
        return web.json_response({"ok": False, "error": "track_id inválido"}, status=400)

    track = server.db.get_track(track_id)
    if not track:
        return web.json_response({"ok": False, "error": "Faixa não encontrada"}, status=404)

    file_path = track.get("file_path") or ""
    if not file_path or not os.path.isfile(file_path):
        return web.json_response({"ok": False, "error": "Arquivo de áudio não localizado no disco"}, status=404)

    ext = os.path.splitext(file_path)[1].lower()
    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type:
        mime_type = _AUDIO_MIME_FALLBACK.get(ext, "application/octet-stream")

    file_size = os.path.getsize(file_path)
    start = 0
    end = max(0, file_size - 1)
    status_code = 200

    range_header = request.headers.get("Range", "")
    if range_header.startswith("bytes=") and file_size > 0:
        spec = range_header[6:].split(",")[0].strip()
        parts = spec.split("-")
        try:
            if len(parts) == 2:
                if parts[0] == "" and parts[1]:
                    suffix = int(parts[1])
                    start = max(0, file_size - suffix)
                    end = file_size - 1
                    status_code = 206
                else:
                    if parts[0]:
                        start = int(parts[0])
                    if parts[1]:
                        end = min(file_size - 1, int(parts[1]))
                    if 0 <= start <= end < file_size:
                        status_code = 206
                    else:
                        return web.Response(
                            status=416,
                            headers={"Content-Range": f"bytes */{file_size}"},
                        )
        except ValueError:
            pass

    content_length = (end - start + 1) if file_size > 0 else 0
    headers = {
        "Content-Type": mime_type,
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Cache-Control": "no-store",
    }
    if status_code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    response = web.StreamResponse(status=status_code, headers=headers)
    try:
        await response.prepare(request)

        if content_length > 0:
            chunk_size = 64 * 1024
            with open_readonly_binary(file_path) as handle:
                handle.seek(start)
                remaining = content_length
                while remaining > 0:
                    chunk = await asyncio.to_thread(handle.read, min(chunk_size, remaining))
                    if not chunk:
                        break
                    await response.write(chunk)
                    remaining -= len(chunk)

        await response.write_eof()
    except (client_exceptions.ClientConnectionResetError, ConnectionResetError, BrokenPipeError):
        # Cliente abortou range request durante seek/pause no player HTML5 (comportamento normal)
        return response
    return response
