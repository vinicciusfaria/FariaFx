"""Testes do motor real-time (50 Hz), LIVE ARM, Preview Sync, VirtualDJ UDP e ControllerState."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import pytest

from fariafx.ble import BEAM_SUPPORTED_EFFECTS, PartyLight, PartyLightStage, Pattern, STICK_SUPPORTED_EFFECTS
from fariafx.core import ControllerState, FariaEngine, VirtualDJSource
from fariafx.storage import FariaDB


class FakeBleakClient:
    def __init__(self) -> None:
        self.is_connected = True
        self.writes: List[Tuple[str, bytes, bool]] = []

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool = False) -> None:
        self.writes.append((uuid, bytes(data), response))


def _make_stage():
    stick = PartyLight("AA:BB:CC:DD:EE:01", "JBL PartyLight Stick")
    beam = PartyLight("AA:BB:CC:DD:EE:02", "JBL PartyLight Beam")
    sc, bc = FakeBleakClient(), FakeBleakClient()
    stick.client = sc  # type: ignore[assignment]
    beam.client = bc  # type: ignore[assignment]
    stick.supported_patterns = [Pattern[n].value for n in STICK_SUPPORTED_EFFECTS]
    beam.supported_patterns = [Pattern[n].value for n in BEAM_SUPPORTED_EFFECTS]
    return PartyLightStage([stick, beam]), sc, bc


def test_virtualdj_runaway_mock_fix_and_master_deck_bass_swap() -> None:
    vdj = VirtualDJSource()

    # Deck 1 tocando -> Master 1
    vdj.update_from_udp(
        track_path="E:\\Musicas\\track_a.mp3",
        pos_ms=10000,
        playing=True,
        bpm=128.0,
        deck=1,
        vol=1.0,
        vol_1=1.0,
        vol_2=0.0,
        cross_result=0.5,
        eq_low_1=0.6,
        eq_low_2=0.1,
        beat_pos=21.33,
    )
    assert vdj.vdj_live is True
    assert vdj.is_playing() is True
    assert vdj.current_master_deck == 1
    assert vdj.bass_cut is False

    # Deck 2 entra no mix com volume igual e assume o grave (EQ Low Bass-Swap) -> Master 2
    vdj.update_from_udp(
        track_path="E:\\Musicas\\track_b.mp3",
        pos_ms=5000,
        playing=True,
        bpm=128.0,
        deck=2,
        vol=1.0,
        vol_1=1.0,
        vol_2=1.0,
        cross_result=0.5,
        eq_low_1=0.1,
        eq_low_2=0.8,
        beat_pos=10.66,
    )
    assert vdj.current_master_deck == 2
    assert vdj.get_current_track() == "track_b.mp3"

    # Corte de grave no Master Deck (EQ Low + HPF) aciona bass_cut
    vdj.update_from_udp(
        track_path="E:\\Musicas\\track_b.mp3",
        pos_ms=6000,
        playing=True,
        bpm=128.0,
        deck=2,
        vol=1.0,
        vol_1=0.0,
        vol_2=1.0,
        cross_result=0.5,
        eq_low_1=0.0,
        eq_low_2=0.05,
        beat_pos=12.8,
    )
    assert vdj.bass_cut is True

    # Correção do bug Runaway Mock: quando o UDP silencia >2.5s, congela sem disparar no tempo
    vdj._last_udp_mono -= 5.0
    assert vdj.vdj_live is False
    assert vdj.is_playing() is False
    assert vdj.get_position_beats() == 12.8
    assert vdj.get_position_ms() == 6000


async def test_engine_live_arm_preview_sync_latency_and_hot_reload(tmp_path: Path) -> None:
    db = FariaDB(tmp_path / "eng.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)

    tid = db.get_or_create_track("drop_test.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    cue_intro = db.add_timecue(
        tid,
        beat_pos=0.0,
        time_ms=1000,
        anchor_mode="time",
        label="Intro",
        actions={"stick": {"effect": "STATIC", "color": [0, 120, 255]}},
    )
    cue_drop = db.add_timecue(
        tid,
        beat_pos=16.0,
        time_ms=8000,
        anchor_mode="beat",
        label="Drop",
        actions={
            "stick": {"effect": "BOUNCE", "color": [144, 12, 229]},
            "beam": {"effect": "BOUNCE", "color": [144, 12, 229]},
        },
    )

    # 1. Com LIVE ARM = ON, Preview Sync da Preparação é estritamente bloqueado
    assert eng.live_armed is True
    assert await eng.sync_preview_position(tid, position_ms=8200, is_playing=True) is None
    assert len(sc.writes) == 0 and len(bc.writes) == 0

    # 2. Com LIVE ARM = OFF (Modo Preparação), Preview Sync aciona as luzes reais em 1 pacote cada
    eng.set_live_armed(False)
    fired = await eng.sync_preview_position(tid, position_ms=8200, is_playing=True)
    assert fired == cue_drop.id
    assert len(sc.writes) == 1
    assert len(bc.writes) == 1
    assert ctrl.stick_color == (144, 12, 229)

    # 3. Rearma para o Palco e testa disparo com compensação de latência BLE (250ms = 0.5 beat @ 120 BPM)
    sc.writes.clear()
    bc.writes.clear()
    eng.set_live_armed(True)
    eng.set_latency_ms(250)

    # Carga da faixa antes do primeiro cue (pos=200ms, beat=0.4)
    vdj.update_from_udp("drop_test.mp3", pos_ms=200, playing=True, bpm=120.0, beat_pos=0.4)
    await eng.step_once()
    assert eng.current_track_id == tid
    assert len(sc.writes) == 0

    # Cruza trigger do cue_time (1000ms - 250ms = 750ms)
    vdj.update_from_udp("drop_test.mp3", pos_ms=800, playing=True, bpm=120.0, beat_pos=1.6)
    triggered = await eng.step_once()
    assert triggered == cue_intro.id
    assert len(sc.writes) == 1

    # Avança até próximo do Drop (beat 15.0) e cruza trigger (16.0 - 0.5 = 15.5)
    vdj.update_from_udp("drop_test.mp3", pos_ms=7500, playing=True, bpm=120.0, beat_pos=15.0)
    await eng.step_once()
    sc.writes.clear()
    bc.writes.clear()

    vdj.update_from_udp("drop_test.mp3", pos_ms=7800, playing=True, bpm=120.0, beat_pos=15.6)
    triggered = await eng.step_once()
    assert triggered == cue_drop.id
    assert len(sc.writes) == 1
    assert len(bc.writes) == 1

    # 4. Hot-reload instantâneo em memória ao adicionar novo TimeCue
    cue_new = db.add_timecue(
        tid,
        beat_pos=32.0,
        time_ms=16000,
        actions={"stick": {"effect": "NEON", "color": [255, 255, 0]}},
    )
    assert eng.notify_track_updated(tid) is True
    assert any(c.id == cue_new.id for c in eng.timecues)

    # 5. Rewind para pos=1100ms ressincroniza com cue_intro
    vdj.update_from_udp("drop_test.mp3", pos_ms=1100, playing=True, bpm=120.0, beat_pos=2.2)
    rewound = await eng.step_once()
    assert rewound == cue_intro.id


async def test_controller_standardized_keys_and_hardware_toggles() -> None:
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)

    state = ctrl.get_state_dict()
    assert state["is_blackout"] is False
    assert state["backlight_on"] is False
    assert state["sound_reactive_on"] is False
    assert state["hardware_summary"] == {
        "sticks_connected": 1,
        "sticks_total": 1,
        "beam_connected": 1,
        "beam_total": 1,
    }

    await ctrl.toggle_blackout()
    assert ctrl.get_state_dict()["is_blackout"] is True
    await ctrl.toggle_backlight()
    assert ctrl.get_state_dict()["backlight_on"] is True
    await ctrl.toggle_sound_reactive()
    assert ctrl.get_state_dict()["sound_reactive_on"] is True
    assert len(sc.writes) >= 3 and len(bc.writes) >= 2
