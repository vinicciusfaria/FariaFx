"""Aplicação aiohttp unificada do FariaFx (Modo Studio + Live + Mobile Remote)."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Set

from aiohttp import web

from ..analysis import StructureAnalysisService
from ..audio import AnalysisWorkerPool, WaveformService
from ..ble import PartyLightStage
from ..config import FariaFxConfig
from ..core import ControllerState, FariaEngine, VirtualDJSource
from ..library import LibraryService
from ..storage import FariaDB
from .routes_library import register_library_routes
from .routes_live import register_live_routes
from .routes_timecues import register_timecue_routes
from .security import RemoteIPResolver, RemoteSessionAuth, create_lan_security_middleware

logger = logging.getLogger(__name__)


class FariaFxServer:
    """Agrega todos os serviços do FariaFx em um único servidor aiohttp."""

    def __init__(
        self,
        config: Optional[FariaFxConfig] = None,
        *,
        stage: Optional[PartyLightStage] = None,
        remote_pin: Optional[str] = None,
        start_udp: bool = True,
        start_engine: bool = True,
        ip_resolver: Optional[RemoteIPResolver] = None,
        library_xml_paths=None,
        library_search_roots=None,
        library_playlist_roots=None,
    ) -> None:
        self.config = config or FariaFxConfig()
        self.config.ensure_data_dir()

        self.db = FariaDB(self.config.db_path)
        self.worker_pool = AnalysisWorkerPool(max_workers=self.config.worker_max_processes)
        self.waveform_service = WaveformService(
            self.db,
            self.worker_pool,
            sample_rate=self.config.waveform_sample_rate,
            bins_per_sec=self.config.waveform_bins_per_sec,
            overview_bins=self.config.waveform_overview_bins,
        )
        self.library_service = LibraryService(
            self.db,
            self.worker_pool,
            xml_paths=library_xml_paths,
            search_roots=library_search_roots,
            playlist_roots=library_playlist_roots,
        )
        self.analysis_service = StructureAnalysisService(
            self.db,
            self.worker_pool,
            sample_rate=self.config.waveform_sample_rate,
        )

        self.stage = stage if stage is not None else PartyLightStage([])
        self.controller = ControllerState(self.stage)
        self.playback = VirtualDJSource()
        self.engine = FariaEngine(
            self.db,
            self.controller,
            self.playback,
            tick_hz=self.config.engine_tick_hz,
        )
        self.remote_auth = RemoteSessionAuth(initial_pin=remote_pin)

        self.desktop_websockets: Set[web.WebSocketResponse] = set()
        self.remote_websockets: Set[web.WebSocketResponse] = set()
        self._last_remote_sync_mono: float = 0.0
        self._last_remote_sig: Optional[tuple] = None
        self._start_udp = start_udp
        self._start_engine = start_engine

        self.controller.on_update_callback = self.broadcast_state
        self.playback.on_sync_callback = self.broadcast_playback_state

        self.app = web.Application(
            client_max_size=16 * 1024 * 1024,
            middlewares=[create_lan_security_middleware(ip_resolver=ip_resolver)],
        )
        self._setup_routes()
        self.app.on_startup.append(self._on_startup)
        self.app.on_cleanup.append(self._on_cleanup)

    def _setup_routes(self) -> None:
        register_library_routes(self, self.app)
        register_timecue_routes(self, self.app)
        register_live_routes(self, self.app)

        self.app.router.add_get("/manifest.json", self._handle_manifest)
        self.app.router.add_get("/", self._handle_spa_index)
        self.app.router.add_get("/remote", self._handle_spa_index)
        self.app.router.add_get("/remote/{tail:.*}", self._handle_spa_index)

        dist_dir = Path(self.config.frontend_dist_dir)
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            self.app.router.add_static("/assets", str(assets_dir))

    async def _on_startup(self, _app: web.Application) -> None:
        if self._start_engine:
            self.engine.start()
        if self._start_udp:
            try:
                await self.playback.start_udp_server(self.config.udp_host, self.config.udp_port)
            except OSError as exc:
                logger.warning(
                    "Porta UDP %s:%s já em uso (%s). Telemetria VirtualDJ indisponível nesta instância.",
                    self.config.udp_host,
                    self.config.udp_port,
                    exc,
                )

    async def _on_cleanup(self, _app: web.Application) -> None:
        self.engine.stop()
        self.playback.stop_udp_server()
        for ws in list(self.desktop_websockets | self.remote_websockets):
            try:
                await ws.close()
            except Exception:
                pass
        self.desktop_websockets.clear()
        self.remote_websockets.clear()
        await self.stage.disconnect_all()
        self.worker_pool.shutdown(wait=True)

    async def _handle_manifest(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "name": "FariaFx — Live Lighting Controller",
                "short_name": "FariaFx",
                "start_url": "/remote",
                "display": "standalone",
                "background_color": "#141518",
                "theme_color": "#141518",
                "orientation": "portrait-primary",
            }
        )

    async def _handle_spa_index(self, _request: web.Request) -> web.StreamResponse:
        index_file = Path(self.config.frontend_dist_dir) / "index.html"
        if index_file.is_file():
            return web.FileResponse(
                index_file,
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )
        return web.Response(
            text="FariaFx backend ativo. Compile o frontend (Marco 4) em frontend/dist/index.html.",
            content_type="text/plain",
            status=200,
        )

    def get_diagnostics(self) -> Dict[str, Any]:
        ctrl_state = self.controller.get_state_dict()
        hw = ctrl_state["hardware_summary"]
        db_health = self.db.check_health()

        sticks_conn, sticks_tot = hw["sticks_connected"], hw["sticks_total"]
        if sticks_conn >= 2:
            sticks_diag = {"status": "connected", "label": "Conectado", "detail": f"{sticks_conn} Sticks online"}
        elif sticks_conn == 1:
            sticks_diag = {
                "status": "limited",
                "label": "Parcial",
                "detail": f"1 de {max(2, sticks_tot)} Sticks conectado",
            }
        else:
            sticks_diag = {"status": "disconnected", "label": "Desconectado", "detail": "Nenhum Stick conectado"}

        beam_conn = hw["beam_connected"]
        beam_diag = (
            {"status": "connected", "label": "Conectado", "detail": f"{beam_conn} Beam online"}
            if beam_conn >= 1
            else {"status": "disconnected", "label": "Desconectado", "detail": "Beam desconectado"}
        )

        vdj_diag = (
            {
                "status": "connected",
                "label": "Conectado",
                "detail": f"UDP :{self.config.udp_port} ativo (Master Deck {self.playback.current_master_deck})",
            }
            if self.playback.vdj_live
            else {
                "status": "waiting",
                "label": "Aguardando",
                "detail": f"Sem telemetria recente em UDP :{self.config.udp_port}",
            }
        )

        if self.engine.last_error:
            eng_diag = {"status": "limited", "label": "Alerta", "detail": self.engine.last_error}
        elif self.engine.is_running:
            mode_str = "LIVE ARMED" if self.engine.live_armed else "PREPARAÇÃO"
            eng_diag = {"status": "connected", "label": "Ativo", "detail": f"50Hz ({mode_str})"}
        else:
            eng_diag = {"status": "waiting", "label": "Parado", "detail": "Motor aguardando início"}

        return {
            "backend": {"status": "connected", "label": "Online", "detail": "FariaFx Core Unificado"},
            "database": (
                {
                    "status": "connected",
                    "label": "Ativo",
                    "detail": f"{db_health['tracks_count']} faixas, {db_health['timecues_count']} TimeCues",
                }
                if db_health["ok"]
                else {"status": "error", "label": "Erro", "detail": db_health.get("error", "")}
            ),
            "sticks": sticks_diag,
            "beam": beam_diag,
            "vdj_udp": vdj_diag,
            "engine": eng_diag,
            "worker_pool": {
                "status": "connected" if self.worker_pool.is_running else "waiting",
                "label": "Isolado",
                "detail": f"ProcessPool ({self.worker_pool.max_workers} worker(s) baixa prioridade)",
            },
        }

    def get_full_state(self) -> Dict[str, Any]:
        return {
            "controller": self.controller.get_state_dict(),
            "engine": self.engine.get_state_dict(),
            "playback": self.playback.get_telemetry(),
            "settings": self.db.get_all_settings(),
            "diagnostics": self.get_diagnostics(),
            "remote_clients_count": len(self.remote_websockets),
        }

    def get_remote_state(self) -> Dict[str, Any]:
        """Subconjunto de estado enviado ao celular (sem dados sensíveis da biblioteca local)."""
        pb = self.playback.get_telemetry()
        return {
            "controller": self.controller.get_state_dict(),
            "engine": {
                "live_armed": self.engine.live_armed,
                "follow_cues": self.engine.follow_cues,
                "random_on_track_change": self.engine.random_color_on_track_change,
                "latency_ms": self.engine.latency_compensation_ms,
                "last_triggered_cue_id": self.engine.last_triggered_cue_id,
            },
            "playback": {
                "vdj_live": pb["vdj_live"],
                "track": pb["track"],
                "bar_label": pb["bar_label"],
                "is_playing": pb["is_playing"],
                "bpm": pb["bpm"],
                "master_deck": pb["master_deck"],
                "bass_cut": pb["bass_cut"],
            },
            "settings": {
                "accent_color": self.db.get_setting("accent_color", "#900CE5"),
            },
        }

    async def broadcast_desktop_state(self) -> None:
        if self.desktop_websockets:
            desktop_msg = json.dumps({"type": "state", "state": self.get_full_state()})
            for ws in list(self.desktop_websockets):
                try:
                    await ws.send_str(desktop_msg)
                except Exception:
                    self.desktop_websockets.discard(ws)

    async def broadcast_state(self) -> None:
        await self.broadcast_desktop_state()

        if self.remote_websockets:
            self._last_remote_sync_mono = time.monotonic()
            remote_msg = json.dumps({"type": "state", "state": self.get_remote_state()})
            for ws in list(self.remote_websockets):
                try:
                    await ws.send_str(remote_msg)
                except Exception:
                    self.remote_websockets.discard(ws)

    async def broadcast_playback_state(self) -> None:
        """Envia telemetria fluida (~12.5 FPS) para Desktop e limita updates rotineiros no Remote."""
        await self.broadcast_desktop_state()
        if not self.remote_websockets:
            return
        now = time.monotonic()
        pb = self.playback
        sig = (pb.vdj_live, pb.get_current_track(), pb.is_playing(), pb.current_master_deck, pb.bass_cut)
        if sig != self._last_remote_sig or (now - self._last_remote_sync_mono) >= 0.45:
            self._last_remote_sig = sig
            self._last_remote_sync_mono = now
            remote_msg = json.dumps({"type": "state", "state": self.get_remote_state()})
            for ws in list(self.remote_websockets):
                try:
                    await ws.send_str(remote_msg)
                except Exception:
                    self.remote_websockets.discard(ws)
