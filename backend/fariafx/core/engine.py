"""Motor unificado de sincronização (50 Hz) com proteção LIVE ARM e Preview Sync."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, List, Optional

from .controller import ControllerState
from .models import TimeCue, time_ms_to_beat
from .playback import PlaybackSource

if TYPE_CHECKING:
    from ..storage.database import FariaDB

logger = logging.getLogger(__name__)

STICK_RANDOM_EFFECTS = ("NEON", "LIGHTNING", "GLITCH", "AURORA", "FIREFLY", "SWITCH", "TRIM", "BOUNCE", "LOOP")
BEAM_RANDOM_EFFECTS = ("NEON", "LOOP", "BOUNCE", "TRIM", "SWITCH")
VIBRANT_COLORS = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (255, 255, 0),
    (255, 0, 255),
    (0, 255, 255),
    (255, 60, 0),
    (144, 12, 229),
    (255, 0, 128),
    (0, 255, 128),
)


class FariaEngine:
    """
    Agendador real-time de TimeCues a 50 Hz.

    Garantias de segurança no aplicativo unificado:
    - `live_armed = True`: obedece exclusivamente ao software de DJ (`PlaybackSource`). Qualquer
      reprodução na tela de Preparação é ignorada pelas luminárias físicas.
    - `live_armed = False` (Modo Preparação): permite testar TimeCues nas luzes reais acompanhando
      o playhead do Preview Player.
    - Atualizações de TimeCues salvos na Preparação recarregam em memória na hora (`notify_track_updated`),
      sem polling em SQLite.
    """

    def __init__(
        self,
        db: FariaDB,
        controller: ControllerState,
        playback: PlaybackSource,
        *,
        tick_hz: float = 50.0,
        on_update_callback: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.db = db
        self.controller = controller
        self.playback = playback
        self.tick_interval = 1.0 / max(10.0, float(tick_hz))
        self.on_update_callback = on_update_callback

        self.live_armed: bool = True
        self.follow_cues: bool = True
        self.random_color_on_track_change: bool = False
        self.latency_compensation_ms: int = int(db.get_setting("latency_ms", 0) or 0)

        self.current_track_id: int = -1
        self.current_filename: str = ""
        self.current_config_version: int = 0
        self.timecues: List[TimeCue] = []
        self.last_triggered_cue_id: Optional[int] = None
        self.last_error: str = ""

        # Estado do último tick para detectar cruzamento de gatilho e seeks/rewinds
        self._last_beat: float = 0.0
        self._last_time_ms: int = 0
        self._was_playing: bool = False

        # Estado do Preview Player (ativo somente quando live_armed == False)
        self._preview_track_id: int = -1
        self._preview_last_triggered_id: Optional[int] = None

        self._running: bool = False
        self._task: Optional[asyncio.Task] = None

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if not self._running:
            self._running = True
            self._task = asyncio.create_task(self._scheduler_loop())

    def stop(self) -> None:
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()

    def set_live_armed(self, armed: bool) -> None:
        self.live_armed = bool(armed)
        self._preview_last_triggered_id = None
        if self.live_armed:
            # Ao rearmar no palco, ressincroniza imediatamente na próxima iteração do loop
            self._was_playing = False

    def set_latency_ms(self, latency_ms: int) -> None:
        clamped = max(-500, min(500, int(latency_ms)))
        self.latency_compensation_ms = clamped
        self.db.set_setting("latency_ms", clamped)

    def notify_track_updated(self, track_id: int) -> bool:
        """Hot-reload imediato em memória quando um TimeCue ou grid é alterado na Preparação."""
        if int(track_id) != self.current_track_id:
            return False
        try:
            cues = self.db.get_timecues(self.current_track_id)
            version = self.db.get_track_config_version(self.current_track_id)
            self.timecues = cues
            self.current_config_version = version
            self.last_error = ""
            return True
        except Exception as exc:
            self.last_error = f"Falha ao recarregar TimeCues: {exc}"
            logger.error(self.last_error)
            return False

    async def sync_preview_position(
        self,
        track_id: int,
        position_ms: int,
        is_playing: bool,
    ) -> Optional[int]:
        """
        Sincroniza luzes físicas com o Preview Player do Modo Preparação.
        Estritamente bloqueado quando `live_armed == True` para proteger o palco.
        """
        if self.live_armed or not self.follow_cues or not is_playing:
            return None

        meta = self.db.get_track(int(track_id))
        if not meta:
            return None

        cues = [c for c in self.db.get_timecues(int(track_id)) if c.enabled]
        if not cues:
            return None

        bpm = float(meta.get("bpm") or 0.0)
        first_beat_ms = float(meta.get("first_beat_ms") or 0.0)
        pos_ms = max(0, int(position_ms))
        beat_pos = time_ms_to_beat(pos_ms, bpm, first_beat_ms) if bpm > 0 else 0.0

        active_cue = self._find_latest_cue_at(cues, beat_pos, pos_ms, bpm if bpm > 0 else 120.0)
        if active_cue is None:
            self._preview_track_id = int(track_id)
            self._preview_last_triggered_id = None
            return None

        if self._preview_track_id != int(track_id) or self._preview_last_triggered_id != active_cue.id:
            self._preview_track_id = int(track_id)
            self._preview_last_triggered_id = active_cue.id
            await self._trigger_cue(active_cue)
            return active_cue.id
        return None

    async def _scheduler_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.tick_interval)
            try:
                await self.step_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.last_error = str(exc)
                logger.error("Erro no loop 50Hz do FariaEngine: %s", exc)
                await asyncio.sleep(0.5)

    async def step_once(self) -> Optional[int]:
        """Executa 1 passo determinístico do scheduler (facilita testes precisos sem sleep)."""
        if not self.live_armed:
            return None

        filename = self.playback.get_current_track()
        pos_ms = self.playback.get_position_ms()
        beat_pos = self.playback.get_position_beats()
        is_playing = self.playback.is_playing()
        bpm = self.playback.get_bpm()

        # Troca de faixa no Master Deck
        if filename != self.current_filename:
            self.current_filename = filename
            self.last_triggered_cue_id = None
            if filename:
                self.current_track_id = self.db.get_or_create_track(filename)
                self.timecues = self.db.get_timecues(self.current_track_id)
                self.current_config_version = self.db.get_track_config_version(self.current_track_id)
                if self.random_color_on_track_change:
                    await self._apply_random_on_track_change()
            else:
                self.current_track_id = -1
                self.current_config_version = 0
                self.timecues = []

            self._last_beat = beat_pos
            self._last_time_ms = pos_ms
            self._was_playing = is_playing

            if is_playing and self.follow_cues and self.timecues:
                return await self._sync_to_position(beat_pos, pos_ms, bpm)
            return None

        if not is_playing or not self.follow_cues or not self.timecues:
            self._last_beat = beat_pos
            self._last_time_ms = pos_ms
            self._was_playing = is_playing
            return None

        # Detecta Play após pausa, seek grande ou rewind
        is_seek_or_start = (
            not self._was_playing
            or beat_pos < self._last_beat
            or abs(beat_pos - self._last_beat) > 2.0
            or pos_ms < self._last_time_ms
        )

        triggered_id: Optional[int] = None
        if is_seek_or_start:
            triggered_id = await self._sync_to_position(beat_pos, pos_ms, bpm)
        else:
            beats_per_ms = bpm / 60000.0
            latency_beats = self.latency_compensation_ms * beats_per_ms

            for cue in self.timecues:
                if not cue.enabled:
                    continue
                if cue.anchor_mode == "time":
                    trigger_ms = cue.time_ms - self.latency_compensation_ms
                    crossed = self._last_time_ms <= trigger_ms <= pos_ms
                else:
                    trigger_beat = cue.beat_pos - latency_beats
                    crossed = self._last_beat <= trigger_beat <= beat_pos

                if crossed and self.last_triggered_cue_id != cue.id:
                    self.last_triggered_cue_id = cue.id
                    await self._trigger_cue(cue)
                    triggered_id = cue.id

        self._last_beat = beat_pos
        self._last_time_ms = pos_ms
        self._was_playing = is_playing
        return triggered_id

    def _find_latest_cue_at(
        self,
        cues: List[TimeCue],
        beat_pos: float,
        pos_ms: int,
        bpm: float,
    ) -> Optional[TimeCue]:
        beats_per_ms = bpm / 60000.0
        latency_beats = self.latency_compensation_ms * beats_per_ms
        best: Optional[TimeCue] = None
        best_order_ms: float = -1e12

        for cue in cues:
            if not cue.enabled:
                continue
            if cue.anchor_mode == "time":
                reached = cue.time_ms <= (pos_ms + self.latency_compensation_ms)
                order_key = float(cue.time_ms)
            else:
                reached = cue.beat_pos <= (beat_pos + latency_beats)
                order_key = cue.beat_pos * (60000.0 / max(1.0, bpm))

            if reached and order_key >= best_order_ms:
                best = cue
                best_order_ms = order_key
        return best

    async def _sync_to_position(self, beat_pos: float, pos_ms: int, bpm: float) -> Optional[int]:
        best = self._find_latest_cue_at(self.timecues, beat_pos, pos_ms, bpm)
        if best is None:
            self.last_triggered_cue_id = None
            return None
        if best.id != self.last_triggered_cue_id:
            self.last_triggered_cue_id = best.id
            await self._trigger_cue(best)
            return best.id
        return None

    async def _trigger_cue(self, cue: TimeCue) -> None:
        try:
            await self.controller.apply_timecue_actions(cue.actions)
            self.last_error = ""
        except Exception as exc:
            self.last_error = f"Erro ao disparar TimeCue #{cue.id}: {exc}"
            logger.error(self.last_error)

    async def _apply_random_on_track_change(self) -> None:
        if self.controller.color_queue:
            await self.controller.next_color()
        else:
            r, g, b = random.choice(VIBRANT_COLORS)
            await self.controller.set_color(r, g, b)
        await self.controller.set_stick_effect(random.choice(STICK_RANDOM_EFFECTS))
        await self.controller.set_beam_effect(random.choice(BEAM_RANDOM_EFFECTS))

    def get_state_dict(self) -> Dict[str, Any]:
        return {
            "running": self._running,
            "live_armed": self.live_armed,
            "follow_cues": self.follow_cues,
            "random_on_track_change": self.random_color_on_track_change,
            "latency_ms": self.latency_compensation_ms,
            "current_track_id": self.current_track_id,
            "current_filename": self.current_filename,
            "config_version": self.current_config_version,
            "last_triggered_cue_id": self.last_triggered_cue_id,
            "last_error": self.last_error,
            "active_timecues": [c.to_dict() for c in self.timecues],
        }
