"""Motor unificado de sincronização (50 Hz) com proteção LIVE ARM e Preview Sync."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import math
import random
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, List, Optional

from .controller import ControllerState
from .models import (
    TimeCue,
    TrackScene,
    beat_to_time_ms_track,
    empty_automation_lanes,
    evaluate_device_automation_scales,
    get_bpm_at_time_ms,
    has_any_automation_points,
    time_ms_to_beat_track,
)
from .playback import PlaybackSource

if TYPE_CHECKING:
    from ..storage.database import FariaDB

logger = logging.getLogger(__name__)

STICK_RANDOM_EFFECTS = ("NEON", "LIGHTNING", "GLITCH", "GRAVITY", "BOUNCE", "TRIM", "LOOP", "SWITCH")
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


@dataclass
class _SceneTracker:
    """Rastreia disparos por ciclo e pré-limpeza (-60ms) de uma Cena sem duplicar pacotes UDP."""

    active_scene_id: Optional[int] = None
    active_scene_exit_mode: str = "restore"
    pre_prime_scene_id: Optional[int] = None
    last_step_idx: Optional[int] = None
    last_primed_cycle: Optional[int] = None
    stick_restore: Optional[Dict[str, Any]] = None
    track_id: int = -1

    def reset(self) -> None:
        self.active_scene_id = None
        self.active_scene_exit_mode = "restore"
        self.pre_prime_scene_id = None
        self.last_step_idx = None
        self.last_primed_cycle = None
        self.stick_restore = None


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
        self._auto_rearm_on_vdj_play: bool = False
        self._was_vdj_playing: bool = False
        self.follow_cues: bool = True
        self.random_color_on_track_change: bool = False
        self.latency_compensation_ms: int = int(db.get_setting("latency_ms", 0) or 0)

        self.current_track_id: int = -1
        self.current_filename: str = ""
        self.current_config_version: int = 0
        self._track_bpm: float = 0.0
        self._track_first_beat_ms: float = 0.0
        self._track_beatgrid: List[Dict[str, Any]] = []
        self._track_automation: Dict[str, List[Dict[str, float]]] = empty_automation_lanes()
        self.timecues: List[TimeCue] = []
        self.track_scenes: List[TrackScene] = []
        self.last_triggered_cue_id: Optional[int] = None
        self.last_error: str = ""

        # Estado do último tick para detectar cruzamento de gatilho e seeks/rewinds
        self._last_beat: float = 0.0
        self._last_time_ms: int = 0
        self._was_playing: bool = False
        self._live_scene = _SceneTracker()

        # Estado do Preview Player (ativo somente quando live_armed == False)
        self._preview_track_id: int = -1
        self._preview_last_triggered_id: Optional[int] = None
        self._preview_scene = _SceneTracker()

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

    def set_live_armed(self, armed: bool, *, auto_rearm: bool = False) -> None:
        self.live_armed = bool(armed)
        self._auto_rearm_on_vdj_play = bool(auto_rearm) if not self.live_armed else False
        self._preview_last_triggered_id = None
        self._preview_scene.reset()
        if self.live_armed:
            # Ao rearmar no palco, ressincroniza imediatamente na próxima iteração do loop
            self._was_playing = False

    def set_latency_ms(self, latency_ms: int) -> None:
        clamped = max(-500, min(500, int(latency_ms)))
        self.latency_compensation_ms = clamped
        self.db.set_setting("latency_ms", clamped)

    def _load_track_context(self, track_id: int) -> None:
        track = self.db.get_track(int(track_id))
        self._track_bpm = float(track.get("bpm") or 0.0) if track else 0.0
        self._track_first_beat_ms = float(track.get("first_beat_ms") or 0.0) if track else 0.0
        self._track_beatgrid = list(track.get("beatgrid") or []) if track else []
        self._track_automation = (
            dict(track.get("brightness_automation") or empty_automation_lanes())
            if track
            else empty_automation_lanes()
        )
        self.timecues = self.db.get_timecues(int(track_id))
        self.track_scenes = self.db.get_track_scenes(int(track_id))
        self.current_config_version = self.db.get_track_config_version(int(track_id))

    def notify_track_updated(self, track_id: int) -> bool:
        """Hot-reload imediato em memória quando um TimeCue ou grid é alterado no Modo Studio."""
        if int(track_id) != self.current_track_id:
            return False
        try:
            self._load_track_context(self.current_track_id)
            self.last_error = ""
            return True
        except Exception as exc:
            self.last_error = f"Falha ao recarregar TimeCues: {exc}"
            logger.error(self.last_error)
            return False

    def _find_active_scene(self, scenes: List[TrackScene], beat_pos: float, bpm: float) -> Optional[TrackScene]:
        beats_per_ms = max(1.0, bpm) / 60000.0
        eff_beat = beat_pos + self.latency_compensation_ms * beats_per_ms
        active: Optional[TrackScene] = None
        for scene in scenes:
            if not scene.enabled:
                continue
            if (scene.start_beat - 1e-6) <= eff_beat < (scene.end_beat - 1e-6):
                active = scene
        return active

    def _find_upcoming_scene(self, scenes: List[TrackScene], beat_pos: float, bpm: float) -> Optional[TrackScene]:
        """Identifica uma Cena que inicia nos próximos ~60 ms para preparar o disparo do 1º beat exato."""
        beats_per_ms = max(1.0, bpm) / 60000.0
        eff_beat = beat_pos + self.latency_compensation_ms * beats_per_ms
        upcoming: Optional[TrackScene] = None
        for scene in scenes:
            if not scene.enabled:
                continue
            step = max(2.0, float(scene.step_beats))
            prime_beats = min(step * 0.45, 60.0 * beats_per_ms)
            if (scene.start_beat - prime_beats - 1e-6) <= eff_beat < (scene.start_beat - 1e-6):
                upcoming = scene
        return upcoming

    @staticmethod
    def _update_restore_from_cue(tracker: _SceneTracker, cue: TimeCue, current_ctrl: ControllerState) -> None:
        stick_act = cue.actions.get("stick")
        if not stick_act or not stick_act.get("enabled", True):
            return
        if tracker.stick_restore is None:
            tracker.stick_restore = current_ctrl.snapshot_stick_state()
        tracker.stick_restore["stick_effect"] = stick_act["effect"]
        tracker.stick_restore["stick_color"] = list(stick_act["color"])
        tracker.stick_restore["active_look"] = "TIMECUE"

    @staticmethod
    def _cue_controls_stick(cue: Optional[TimeCue]) -> bool:
        if not cue:
            return False
        stick_act = cue.actions.get("stick")
        return bool(stick_act and stick_act.get("enabled", True))

    async def _step_scenes(
        self,
        tracker: _SceneTracker,
        scenes: List[TrackScene],
        beat_pos: float,
        bpm: float,
        *,
        reset_step: bool = False,
        skip_restore: bool = False,
    ) -> Optional[int]:
        beats_per_ms = max(1.0, bpm) / 60000.0
        eff_beat = beat_pos + self.latency_compensation_ms * beats_per_ms
        active_scene = self._find_active_scene(scenes, beat_pos, bpm)

        if active_scene is None:
            upcoming_scene = self._find_upcoming_scene(scenes, beat_pos, bpm)
            if tracker.active_scene_id is not None:
                snap = tracker.stick_restore
                exiting_hold = tracker.active_scene_exit_mode == "hold_until_cue"
                tracker.reset()
                if upcoming_scene is not None:
                    tracker.stick_restore = (
                        snap if not exiting_hold else self.controller.snapshot_stick_state()
                    )
                elif not skip_restore:
                    if exiting_hold:
                        if self.controller.stick_effect != "CAMPFIRE" or self.controller._stick_scene_temp_brightness:
                            await self.controller.trigger_stick_effect_pulse("CAMPFIRE")
                    elif snap is not None:
                        await self.controller.restore_stick_state(snap)

            if upcoming_scene is not None:
                if tracker.pre_prime_scene_id != upcoming_scene.id:
                    if tracker.stick_restore is None:
                        tracker.stick_restore = self.controller.snapshot_stick_state()
                    tracker.pre_prime_scene_id = upcoming_scene.id
                    await self.controller.trigger_stick_scene_ember_prime((255, 0, 0), 15, "FREEZE")
                return None

            if tracker.pre_prime_scene_id is not None:
                snap = tracker.stick_restore
                tracker.reset()
                if not skip_restore and snap is not None:
                    await self.controller.restore_stick_state(snap)
            return None

        step = max(1.0, float(active_scene.step_beats))
        cycle_idx = max(0, int(math.floor((eff_beat - active_scene.start_beat + 1e-6) / step)))
        next_fire_beat = active_scene.start_beat + (cycle_idx + 1) * step
        # Envia a brasa vermelha (15%) o mais próximo possível (~60 ms antes) do próximo disparo
        prime_beats = min(step * 0.45, 60.0 * beats_per_ms)
        has_next_cycle = next_fire_beat < (active_scene.end_beat - 1e-6)
        in_pre_prime_window = has_next_cycle and (eff_beat >= (next_fire_beat - prime_beats - 1e-6))

        if tracker.active_scene_id != active_scene.id:
            if tracker.stick_restore is None:
                tracker.stick_restore = self.controller.snapshot_stick_state()
            tracker.active_scene_id = active_scene.id
            tracker.active_scene_exit_mode = str(getattr(active_scene, "exit_mode", "restore") or "restore")
            tracker.pre_prime_scene_id = None
            tracker.last_step_idx = None
            tracker.last_primed_cycle = None
        else:
            tracker.active_scene_exit_mode = str(getattr(active_scene, "exit_mode", "restore") or "restore")
            if reset_step and tracker.last_step_idx is not None and cycle_idx < tracker.last_step_idx:
                tracker.last_step_idx = None
                tracker.last_primed_cycle = None

        if in_pre_prime_window:
            if tracker.last_primed_cycle != cycle_idx:
                tracker.last_primed_cycle = cycle_idx
                await self.controller.trigger_stick_scene_ember_prime((255, 0, 0), 15, "FREEZE")
        elif (
            tracker.last_step_idx is None
            or cycle_idx > tracker.last_step_idx
            or self.controller._stick_scene_temp_brightness
            or (reset_step and self.controller.stick_effect != "CAMPFIRE")
        ):
            tracker.last_step_idx = cycle_idx
            if tracker.last_primed_cycle == cycle_idx:
                tracker.last_primed_cycle = None
            await self.controller.trigger_stick_effect_pulse("CAMPFIRE")

        return active_scene.id

    async def sync_preview_position(
        self,
        track_id: int,
        position_ms: int,
        is_playing: bool,
    ) -> Optional[int]:
        """
        Sincroniza luzes físicas com o Preview Player do Modo Studio.
        Estritamente bloqueado quando `live_armed == True` para proteger o palco.
        """
        if not is_playing:
            self._preview_last_triggered_id = None
            if (
                self._preview_scene.active_scene_id is not None
                or self._preview_scene.pre_prime_scene_id is not None
            ):
                snap = self._preview_scene.stick_restore
                self._preview_scene.reset()
                if not self.live_armed and snap is not None:
                    await self.controller.restore_stick_state(snap)
            if not self.live_armed and self.controller.has_active_automation:
                await self.controller.apply_automation_scales(None, force=True)
            return None
        if self.live_armed or not self.follow_cues:
            if not self.live_armed and not self.follow_cues and self.controller.has_active_automation:
                await self.controller.apply_automation_scales(None, force=True)
            return None

        meta = self.db.get_track(int(track_id))
        if not meta:
            return None

        cues = [c for c in self.db.get_timecues(int(track_id)) if c.enabled]
        scenes = [s for s in self.db.get_track_scenes(int(track_id)) if s.enabled]
        automation = dict(meta.get("brightness_automation") or empty_automation_lanes())
        if not cues and not scenes and not has_any_automation_points(automation):
            if self.controller.has_active_automation:
                await self.controller.apply_automation_scales(None, force=True)
            return None

        bpm = float(meta.get("bpm") or 0.0)
        first_beat_ms = float(meta.get("first_beat_ms") or 0.0)
        beatgrid = list(meta.get("beatgrid") or [])
        base_bpm = bpm if bpm > 0 else 120.0
        pos_ms = max(0, int(position_ms))
        beat_pos = (
            time_ms_to_beat_track(pos_ms, bpm, first_beat_ms, beatgrid=beatgrid)
            if (bpm > 0 or beatgrid)
            else 0.0
        )
        eff_bpm = get_bpm_at_time_ms(pos_ms, base_bpm, beatgrid=beatgrid) or base_bpm

        scales = evaluate_device_automation_scales(automation, beat_pos)
        changed_presence = self.controller.stage_automation_scales(scales)

        active_scene = self._find_active_scene(scenes, beat_pos, eff_bpm)
        active_cue = (
            self._find_latest_cue_at(
                cues, beat_pos, pos_ms, eff_bpm, first_beat_ms=first_beat_ms, beatgrid=beatgrid
            )
            if cues
            else None
        )
        triggered_id: Optional[int] = None

        if self._preview_track_id != int(track_id):
            self._preview_track_id = int(track_id)
            self._preview_last_triggered_id = None
            self._preview_scene.reset()

        cue_changed = active_cue is not None and self._preview_last_triggered_id != active_cue.id
        if active_cue is None:
            self._preview_last_triggered_id = None
        elif cue_changed:
            self._preview_last_triggered_id = active_cue.id
            if active_scene is not None:
                self._update_restore_from_cue(self._preview_scene, active_cue, self.controller)
                await self._trigger_cue(active_cue, apply_stick=False, apply_beam=True)
            else:
                await self._trigger_cue(active_cue)
            triggered_id = active_cue.id

        await self._step_scenes(
            self._preview_scene,
            scenes,
            beat_pos,
            eff_bpm,
            reset_step=True,
            skip_restore=(active_scene is None and cue_changed and self._cue_controls_stick(active_cue)),
        )
        await self.controller.flush_automation_brightness(
            force=changed_presence,
            emit_state=changed_presence,
        )
        return triggered_id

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
        vdj_now_playing = (
            getattr(self.playback, "mode", "vdj_live") == "vdj_live"
            and self.playback.is_playing()
        )
        if not self.live_armed:
            if self._auto_rearm_on_vdj_play and vdj_now_playing and not self._was_vdj_playing:
                self.set_live_armed(True)
                await self.controller._emit_update()
            else:
                self._was_vdj_playing = vdj_now_playing
                return None
        self._was_vdj_playing = vdj_now_playing

        filename = self.playback.get_current_track()
        pos_ms = self.playback.get_position_ms()
        raw_beat_pos = self.playback.get_position_beats()
        is_playing = self.playback.is_playing()
        raw_bpm = self.playback.get_bpm()

        # Troca de faixa no Master Deck
        if filename != self.current_filename:
            if (
                self._live_scene.active_scene_id is not None
                or self._live_scene.pre_prime_scene_id is not None
            ):
                prev_snap = self._live_scene.stick_restore
                self._live_scene.reset()
                if prev_snap is not None and not self.random_color_on_track_change:
                    await self.controller.restore_stick_state(prev_snap)

            self.current_filename = filename
            self.last_triggered_cue_id = None
            if filename:
                self.current_track_id = self.db.get_or_create_track(filename)
                self._load_track_context(self.current_track_id)
                if self.random_color_on_track_change:
                    await self._apply_random_on_track_change()
            else:
                self.current_track_id = -1
                self.current_config_version = 0
                self._track_bpm = 0.0
                self._track_first_beat_ms = 0.0
                self._track_beatgrid = []
                self._track_automation = empty_automation_lanes()
                self.timecues = []
                self.track_scenes = []

            has_grid = self._track_bpm > 0 or bool(self._track_beatgrid)
            base_bpm = self._track_bpm if self._track_bpm > 0 else raw_bpm
            eff_bpm = get_bpm_at_time_ms(pos_ms, base_bpm, beatgrid=self._track_beatgrid) or base_bpm
            beat_pos = (
                time_ms_to_beat_track(pos_ms, self._track_bpm, self._track_first_beat_ms, beatgrid=self._track_beatgrid)
                if (has_grid and getattr(self.playback, "mode", "vdj_live") == "vdj_live")
                else raw_beat_pos
            )
            self._last_beat = beat_pos
            self._last_time_ms = pos_ms
            self._was_playing = is_playing

            if is_playing and self.follow_cues and (self.timecues or self.track_scenes or has_any_automation_points(self._track_automation)):
                scales = evaluate_device_automation_scales(self._track_automation, beat_pos)
                changed_presence = self.controller.stage_automation_scales(scales)

                active_scene = self._find_active_scene(self.track_scenes, beat_pos, eff_bpm)
                trig_cue = await self._sync_to_position(
                    beat_pos,
                    pos_ms,
                    eff_bpm,
                    inside_stick_scene=active_scene is not None,
                    beatgrid=self._track_beatgrid,
                )
                trig_id = trig_cue.id if trig_cue else None
                await self._step_scenes(
                    self._live_scene,
                    self.track_scenes,
                    beat_pos,
                    eff_bpm,
                    reset_step=True,
                    skip_restore=(active_scene is None and self._cue_controls_stick(trig_cue)),
                )
                has_any_scale = scales["stick"] is not None or scales["beam"] is not None
                await self.controller.flush_automation_brightness(
                    force=changed_presence or has_any_scale,
                    emit_state=changed_presence,
                )
                return trig_id
            if self.controller.has_active_automation:
                await self.controller.apply_automation_scales(None, force=True)
            return None

        has_grid = self._track_bpm > 0 or bool(self._track_beatgrid)
        base_bpm = self._track_bpm if self._track_bpm > 0 else raw_bpm
        eff_bpm = get_bpm_at_time_ms(pos_ms, base_bpm, beatgrid=self._track_beatgrid) or base_bpm
        beat_pos = (
            time_ms_to_beat_track(pos_ms, self._track_bpm, self._track_first_beat_ms, beatgrid=self._track_beatgrid)
            if (has_grid and getattr(self.playback, "mode", "vdj_live") == "vdj_live")
            else raw_beat_pos
        )

        if not is_playing or not self.follow_cues or (not self.timecues and not self.track_scenes and not has_any_automation_points(self._track_automation)):
            if self.controller.has_active_automation:
                await self.controller.apply_automation_scales(None, force=True)
            self._last_beat = beat_pos
            self._last_time_ms = pos_ms
            self._was_playing = is_playing
            return None

        scales = evaluate_device_automation_scales(self._track_automation, beat_pos)
        changed_presence = self.controller.stage_automation_scales(scales)

        # Tolerância leve contra micro-jitter UDP antes de tratar como seek/rewind real
        is_seek_or_start = (
            not self._was_playing
            or beat_pos < (self._last_beat - 0.15)
            or abs(beat_pos - self._last_beat) > 2.5
            or pos_ms < (self._last_time_ms - 80)
        )

        active_scene = self._find_active_scene(self.track_scenes, beat_pos, eff_bpm)
        inside_stick_scene = active_scene is not None

        triggered_cue: Optional[TimeCue] = None
        if is_seek_or_start:
            triggered_cue = await self._sync_to_position(
                beat_pos,
                pos_ms,
                eff_bpm,
                inside_stick_scene=inside_stick_scene,
                beatgrid=self._track_beatgrid,
            )
        else:
            beats_per_ms = eff_bpm / 60000.0
            latency_beats = self.latency_compensation_ms * beats_per_ms
            ms_per_beat = 60000.0 / max(1.0, eff_bpm)
            crossed_cues: List[tuple[float, TimeCue]] = []

            for cue in self.timecues:
                if not cue.enabled:
                    continue
                if cue.anchor_mode == "time":
                    trigger_ms = cue.time_ms - self.latency_compensation_ms
                    crossed = self._last_time_ms <= trigger_ms <= pos_ms
                    order_key = float(cue.time_ms)
                else:
                    trigger_beat = cue.beat_pos - latency_beats
                    crossed = (self._last_beat - 1e-6) <= trigger_beat <= (beat_pos + 1e-6)
                    order_key = (
                        float(
                            beat_to_time_ms_track(
                                cue.beat_pos, base_bpm, self._track_first_beat_ms, beatgrid=self._track_beatgrid
                            )
                        )
                        if (has_grid and base_bpm > 0)
                        else cue.beat_pos * ms_per_beat
                    )

                if crossed and self.last_triggered_cue_id != cue.id:
                    crossed_cues.append((order_key, cue))

            if crossed_cues:
                crossed_cues.sort(key=lambda item: item[0])
                latest_cue = crossed_cues[-1][1]
                self.last_triggered_cue_id = latest_cue.id
                if inside_stick_scene:
                    self._update_restore_from_cue(self._live_scene, latest_cue, self.controller)
                    await self._trigger_cue(latest_cue, apply_stick=False, apply_beam=True)
                else:
                    await self._trigger_cue(latest_cue)
                triggered_cue = latest_cue

        triggered_id = triggered_cue.id if triggered_cue else None
        await self._step_scenes(
            self._live_scene,
            self.track_scenes,
            beat_pos,
            eff_bpm,
            reset_step=is_seek_or_start,
            skip_restore=(not inside_stick_scene and self._cue_controls_stick(triggered_cue)),
        )
        has_any_scale = scales["stick"] is not None or scales["beam"] is not None
        await self.controller.flush_automation_brightness(
            force=changed_presence or (is_seek_or_start and has_any_scale),
            emit_state=changed_presence,
        )

        if is_seek_or_start:
            self._last_beat = beat_pos
            self._last_time_ms = pos_ms
        else:
            self._last_beat = max(self._last_beat, beat_pos)
            self._last_time_ms = max(self._last_time_ms, pos_ms)
        self._was_playing = is_playing
        return triggered_id

    def _find_latest_cue_at(
        self,
        cues: List[TimeCue],
        beat_pos: float,
        pos_ms: int,
        bpm: float,
        *,
        first_beat_ms: Optional[float] = None,
        beatgrid: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[TimeCue]:
        beats_per_ms = bpm / 60000.0
        latency_beats = self.latency_compensation_ms * beats_per_ms
        best: Optional[TimeCue] = None
        best_order_ms: float = -1e12
        fb_ms = self._track_first_beat_ms if first_beat_ms is None else float(first_beat_ms)

        for cue in cues:
            if not cue.enabled:
                continue
            if cue.anchor_mode == "time":
                reached = cue.time_ms <= (pos_ms + self.latency_compensation_ms)
                order_key = float(cue.time_ms)
            else:
                reached = cue.beat_pos <= (beat_pos + latency_beats)
                if bpm > 0 or beatgrid:
                    order_key = float(
                        beat_to_time_ms_track(
                            cue.beat_pos, bpm, fb_ms, beatgrid=beatgrid
                        )
                    )
                else:
                    order_key = cue.beat_pos * (60000.0 / max(1.0, bpm))

            if reached and order_key >= best_order_ms:
                best = cue
                best_order_ms = order_key
        return best

    async def _sync_to_position(
        self,
        beat_pos: float,
        pos_ms: int,
        bpm: float,
        *,
        inside_stick_scene: bool = False,
        beatgrid: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[TimeCue]:
        best = self._find_latest_cue_at(self.timecues, beat_pos, pos_ms, bpm, beatgrid=beatgrid)
        if best is None:
            self.last_triggered_cue_id = None
            return None
        if best.id != self.last_triggered_cue_id:
            self.last_triggered_cue_id = best.id
            if inside_stick_scene:
                self._update_restore_from_cue(self._live_scene, best, self.controller)
                await self._trigger_cue(best, apply_stick=False, apply_beam=True)
            else:
                await self._trigger_cue(best)
            return best
        return None

    async def _trigger_cue(
        self,
        cue: TimeCue,
        *,
        apply_stick: bool = True,
        apply_beam: bool = True,
    ) -> None:
        try:
            await self.controller.apply_timecue_actions(
                cue.actions,
                apply_stick=apply_stick,
                apply_beam=apply_beam,
            )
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
            "active_scene_id": self._live_scene.active_scene_id,
            "last_error": self.last_error,
            "active_timecues": [c.to_dict() for c in self.timecues],
            "active_scenes": [s.to_dict() for s in self.track_scenes],
            "active_brightness_automation": dict(self._track_automation),
        }
