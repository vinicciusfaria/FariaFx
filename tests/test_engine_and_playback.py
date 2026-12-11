"""Testes do motor real-time (50 Hz), LIVE ARM, Preview Sync, VirtualDJ UDP e ControllerState."""

from __future__ import annotations

import asyncio
from pathlib import Path
import time
from typing import List, Tuple

import pytest

from fariafx.ble import BEAM_SUPPORTED_EFFECTS, PartyLight, PartyLightStage, Pattern, STICK_SUPPORTED_EFFECTS, protocol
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
    assert state["backlight_on"] is True
    assert state["sound_reactive_on"] is True
    assert state["hardware_summary"] == {
        "sticks_connected": 1,
        "sticks_total": 1,
        "beam_connected": 1,
        "beam_total": 1,
    }

    # Trocar efeito deve sempre enviar junto a cor ativa com 0x36=0x01 (STATIC_COLOR)
    await ctrl.set_stick_color(12, 200, 255)
    await ctrl.set_stick_effect("GLITCH")
    cmd_id, fields = protocol.parse_notification(sc.writes[-1][1])
    assert cmd_id == protocol.CMD_SET_LIGHT_INFO
    assert fields[protocol.FIELD_PATTERN] == bytes([Pattern.GLITCH.value])
    assert fields[protocol.FIELD_COLOR] == bytes([12, 200, 255])
    assert fields[protocol.FIELD_LOOPING] == bytes([0x01])

    # FREEZE ("Congelar") na Stick envia FREEZE nativo (0x0D) + RGB + 0x36=0x01
    await ctrl.set_stick_effect("FREEZE")
    assert ctrl.get_state_dict()["stick_effect"] == "FREEZE"
    _, f_freeze = protocol.parse_notification(sc.writes[-1][1])
    assert f_freeze[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_freeze[protocol.FIELD_COLOR] == bytes([12, 200, 255])
    assert f_freeze[protocol.FIELD_LOOPING] == bytes([0x01])

    # Restaura GLITCH para validar sincronia pós-conexão
    await ctrl.set_stick_effect("GLITCH")

    # Sincronia pós-conexão aplica sound_reactive_on=True e estado completo na luminária
    sc.writes.clear()
    await ctrl._sync_connected_device(stage.devices[0])
    dev_cmd, dev_fields = protocol.parse_notification(sc.writes[0][1])
    assert dev_cmd == protocol.CMD_SET_DEV_INFO
    assert dev_fields[protocol.FIELD_SOUND_DETECTION] == b"\x01"
    light_cmd, light_fields = protocol.parse_notification(sc.writes[1][1])
    assert light_cmd == protocol.CMD_SET_LIGHT_INFO
    assert light_fields[protocol.FIELD_PATTERN] == bytes([Pattern.GLITCH.value])
    assert light_fields[protocol.FIELD_BACKLIGHT] == b"\x01"

    await ctrl.toggle_blackout()
    assert ctrl.get_state_dict()["is_blackout"] is True
    await ctrl.toggle_backlight()
    assert ctrl.get_state_dict()["backlight_on"] is False
    await ctrl.toggle_backlight()
    assert ctrl.get_state_dict()["backlight_on"] is True
    await ctrl.toggle_sound_reactive()
    assert ctrl.get_state_dict()["sound_reactive_on"] is False
    assert len(sc.writes) >= 3 and len(bc.writes) >= 1


async def test_engine_pitch_invariant_timing_and_udp_jitter_resilience(tmp_path: Path) -> None:
    """Mesmo com pitch alterado no VirtualDJ ou micro-jitter UDP, TimeCues disparam no tempo exato da música."""
    db = FariaDB(tmp_path / "pitch_jitter.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)

    # Faixa nativa 128 BPM -> Beat 64 fica exatamente em 30.000 ms
    tid = db.get_or_create_track("pitched_track.wav", bpm=128.0, first_beat_ms=0.0, duration_ms=180000)
    cue = db.add_timecue(
        tid,
        beat_pos=64.0,
        time_ms=30000,
        anchor_mode="beat",
        label="Drop",
        actions={
            "stick": {"effect": "GLITCH", "color": [144, 12, 229]},
            "beam": {"effect": "BOUNCE", "color": [144, 12, 229]},
        },
    )

    # DJ está tocando a faixa com pitch alterado para 132 BPM (+3.125%)
    # Antes de 30.000 ms (ex: 29.700ms): beat_pos bruto do VDJ seria ~65.34, mas no áudio ainda é 63.36!
    vdj.update_from_udp("pitched_track.wav", pos_ms=29700, playing=True, bpm=132.0, beat_pos=65.34)
    assert await eng.step_once() is None
    assert len(sc.writes) == 0

    # Micro-jitter de -4ms antes de cruzar o cue não deve resetar nem falhar o próximo cruzamento
    vdj.update_from_udp("pitched_track.wav", pos_ms=29696, playing=True, bpm=132.0, beat_pos=65.33)
    assert await eng.step_once() is None

    # Avança exatamente sobre 30.020 ms (beat real 64.04) -> dispara exatamente no drop real!
    vdj.update_from_udp("pitched_track.wav", pos_ms=30020, playing=True, bpm=132.0, beat_pos=66.04)
    triggered = await eng.step_once()
    assert triggered == cue.id
    assert len(sc.writes) == 1 and len(bc.writes) == 1


def test_playback_deck_zero_never_clobbers_active_deck() -> None:
    """Pacote ambíguo com deck=0 vindo do deck pausado não pode sobrescrever o deck que está tocando."""
    vdj = VirtualDJSource()
    vdj.update_from_udp("track_live.wav", pos_ms=25000, playing=True, bpm=128.0, deck=1, vol=1.0, vol_1=1.0, vol_2=1.0)
    vdj.update_from_udp("track_paused.wav", pos_ms=0, playing=False, bpm=130.0, deck=0, vol=1.0, vol_1=1.0, vol_2=1.0, master_deck=1)
    assert vdj.get_current_track() == "track_live.wav"
    assert vdj.is_playing() is True
    assert vdj.get_position_ms() == 25000


async def test_off_mode_sends_zero_brightness_and_restores_saved_brightness() -> None:
    """OFF envia Pattern=0x00 + Brightness=0x00, preserva brilho salvo no eco 0% e restaura ao religar."""
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    await ctrl.set_brightness(75)
    sc.writes.clear()
    bc.writes.clear()

    # Desliga Stick -> precisa mandar Pattern=OFF + brilho=0 sem alterar backlight independente
    await ctrl.set_stick_effect("OFF")
    _, f_off = protocol.parse_notification(sc.writes[-1][1])
    assert f_off[protocol.FIELD_PATTERN] == bytes([Pattern.OFF.value])
    assert f_off[protocol.FIELD_BRIGHTNESS] == b"\x00"
    assert protocol.FIELD_BACKLIGHT not in f_off

    # Eco 0% vindo da luminária desligada não pode destruir brilho salvo (75%)
    ctrl._on_device_notification(stage.devices[0], {protocol.FIELD_BRIGHTNESS: b"\x00"})
    assert ctrl.brightness == 75

    # Ajustar brilho geral ou cor não deve acionar luminária enquanto ela estiver OFF
    sc.writes.clear()
    bc.writes.clear()
    await ctrl.set_brightness(60)
    assert len(sc.writes) == 0
    assert len(bc.writes) == 1
    _, f_beam_b = protocol.parse_notification(bc.writes[-1][1])
    assert f_beam_b[protocol.FIELD_BRIGHTNESS] == bytes([60])

    # Religar Stick (manual ou TimeCue) restaura o brilho mestre (60%)
    await ctrl.set_stick_effect("FREEZE")
    _, f_on = protocol.parse_notification(sc.writes[-1][1])
    assert f_on[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_on[protocol.FIELD_BRIGHTNESS] == bytes([60])

    # Ciclo completo na Beam via TimeCue: OFF -> NEON restaura brilho salvo (60%)
    await ctrl.apply_timecue_actions(
        {
            "beam": {"effect": "OFF", "color": [144, 12, 229]},
        }
    )
    _, f_beam_off = protocol.parse_notification(bc.writes[-1][1])
    assert f_beam_off[protocol.FIELD_PATTERN] == bytes([Pattern.OFF.value])
    assert f_beam_off[protocol.FIELD_BRIGHTNESS] == b"\x00"

    await ctrl.apply_timecue_actions(
        {
            "beam": {"effect": "NEON", "color": [0, 255, 128]},
        }
    )
    _, f_beam_on = protocol.parse_notification(bc.writes[-1][1])
    assert f_beam_on[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])
    assert f_beam_on[protocol.FIELD_BRIGHTNESS] == bytes([60])


async def test_playback_sync_callback_is_responsive_for_live_and_paused_seeks() -> None:
    """Telemetria do VirtualDJ dispara em ~12.5 FPS tocando e imediatamente ao pular ponto pausado."""
    sync_calls = 0

    async def on_sync() -> None:
        nonlocal sync_calls
        sync_calls += 1

    vdj = VirtualDJSource()
    vdj.on_sync_callback = on_sync

    vdj.update_from_udp("sync_track.wav", pos_ms=1000, playing=True, bpm=128.0)
    await asyncio.sleep(0)
    assert sync_calls == 1

    # Menos de 80ms -> throttled
    vdj._last_sync_mono = time.monotonic() - 0.03
    vdj.update_from_udp("sync_track.wav", pos_ms=1030, playing=True, bpm=128.0)
    await asyncio.sleep(0)
    assert sync_calls == 1

    # Mais de 80ms tocando -> libera novo frame suave (~12.5 FPS)
    vdj._last_sync_mono = time.monotonic() - 0.09
    vdj.update_from_udp("sync_track.wav", pos_ms=1120, playing=True, bpm=128.0)
    await asyncio.sleep(0)
    assert sync_calls == 2

    # Pausou e pulou cue >= 40ms -> libera sincronia imediata
    vdj.update_from_udp("sync_track.wav", pos_ms=1120, playing=False, bpm=128.0)
    await asyncio.sleep(0)
    calls_before_seek = sync_calls
    vdj._last_sync_mono = time.monotonic()
    vdj.update_from_udp("sync_track.wav", pos_ms=8000, playing=False, bpm=128.0)
    await asyncio.sleep(0)
    assert sync_calls == calls_before_seek + 1


async def test_engine_track_scene_campfire_pulses_and_restores(tmp_path: Path) -> None:
    """
    Valida a sequência Fire com limpeza 100 ms antes do próximo disparo:
    Dispara CAMPFIRE + brilho mestre no início de cada ciclo (1/2, 1, 2 ou 4 Bars), mantém acesa
    até -100 ms do próximo ciclo, limpa com brilho 0% (protegendo ctrl.brightness) e religa no ciclo seguinte.
    """
    db = FariaDB(tmp_path / "scene_engine.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    await ctrl.set_brightness(80)
    await ctrl.set_stick_effect("FREEZE")
    await ctrl.set_stick_color(0, 120, 255)
    await ctrl.set_beam_effect("NEON")
    sc.writes.clear()
    bc.writes.clear()

    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    # 1. Faixa com 0 TimeCues e Cena de 2 Bars (7.1 = 24.0 até 9.1 = 32.0) em ciclos de 1 Bar (4.0 beats @ 120 BPM)
    tid = db.get_or_create_track("scene_only.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    scene = db.add_track_scene(
        tid,
        start_beat=24.0,
        end_beat=32.0,
        start_ms=12000,
        end_ms=16000,
        label="Fire Drop",
        step_beats=4.0,
        enabled=True,
    )

    # Antes da Cena -> nada dispara
    vdj.update_from_udp("scene_only.mp3", pos_ms=11500, playing=True, bpm=120.0, beat_pos=23.0)
    await eng.step_once()
    assert len(sc.writes) == 0 and len(bc.writes) == 0
    assert eng.get_state_dict()["active_scene_id"] is None

    # Bar 7.1 (24.0 = 12000ms): dispara CAMPFIRE com brilho mestre (80), 0 writes na Beam
    vdj.update_from_udp("scene_only.mp3", pos_ms=12000, playing=True, bpm=120.0, beat_pos=24.0)
    await eng.step_once()
    assert len(sc.writes) == 1 and len(bc.writes) == 0
    _, f_b1 = protocol.parse_notification(sc.writes[-1][1])
    assert f_b1[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_b1[protocol.FIELD_BRIGHTNESS] == bytes([80])
    assert eng.get_state_dict()["active_scene_id"] == scene.id

    # Beats 7.2, 7.3 e até -100ms antes do 8.1 (27.8 = 13900ms): mantém Fogueira acesa sem interromper!
    for beat_val, ms_val in ((25.0, 12500), (26.0, 13000), (27.8, 13900)):
        vdj.update_from_udp("scene_only.mp3", pos_ms=ms_val, playing=True, bpm=120.0, beat_pos=beat_val)
        await eng.step_once()
    assert len(sc.writes) == 1
    assert ctrl.stick_effect == "CAMPFIRE"

    # ~60 ms antes do Bar 8.1 (beat 27.88 = 13940ms): prepara em vermelho (255, 0, 0) a 15% de brilho
    vdj.update_from_udp("scene_only.mp3", pos_ms=13940, playing=True, bpm=120.0, beat_pos=27.88)
    await eng.step_once()
    assert len(sc.writes) == 2
    _, f_prime = protocol.parse_notification(sc.writes[-1][1])
    assert f_prime[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_prime[protocol.FIELD_COLOR] == bytes([255, 0, 0])
    assert f_prime[protocol.FIELD_BRIGHTNESS] == bytes([15])
    assert ctrl.stick_color == (0, 120, 255)  # Não sobrescreve a cor salva da faixa

    # Dentro da mesma janela (-30ms = 13970ms) não duplica pacote; BLE echo 15% não altera ctrl.brightness
    vdj.update_from_udp("scene_only.mp3", pos_ms=13970, playing=True, bpm=120.0, beat_pos=27.94)
    await eng.step_once()
    assert len(sc.writes) == 2
    ctrl._on_device_notification(stage.devices[0], {protocol.FIELD_BRIGHTNESS: bytes([15])})
    assert ctrl.brightness == 80

    # Bar 8.1 (28.0 = 14000ms): religa brilho=80 + CAMPFIRE juntos em 1 pacote
    vdj.update_from_udp("scene_only.mp3", pos_ms=14000, playing=True, bpm=120.0, beat_pos=28.0)
    await eng.step_once()
    assert len(sc.writes) == 3
    _, f_r1 = protocol.parse_notification(sc.writes[-1][1])
    assert f_r1[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_r1[protocol.FIELD_BRIGHTNESS] == bytes([80])

    # Último Bar antes de sair (31.88 = -60ms do end_beat 32.0): sem próximo ciclo Fire, fica acesa até 32.0 e restaura
    for beat_val, ms_val in ((29.0, 14500), (31.88, 15940)):
        vdj.update_from_udp("scene_only.mp3", pos_ms=ms_val, playing=True, bpm=120.0, beat_pos=beat_val)
        await eng.step_once()
    assert len(sc.writes) == 3

    vdj.update_from_udp("scene_only.mp3", pos_ms=16000, playing=True, bpm=120.0, beat_pos=32.0)
    await eng.step_once()
    assert eng.get_state_dict()["active_scene_id"] is None
    assert ctrl.stick_effect == "FREEZE"
    assert ctrl.stick_color == (0, 120, 255)
    assert ctrl.brightness == 80
    _, f_exit = protocol.parse_notification(sc.writes[-1][1])
    assert f_exit[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_exit[protocol.FIELD_COLOR] == bytes([0, 120, 255])
    assert f_exit[protocol.FIELD_BRIGHTNESS] == bytes([80])
    assert len(bc.writes) == 0

    # 2. Sair diretamente da brasa 15% (-60ms) para um Drop TimeCue deve religar o brilho mestre (80)
    db.add_timecue(
        tid,
        beat_pos=32.0,
        time_ms=16000,
        anchor_mode="beat",
        label="Drop pós-Fire",
        actions={
            "stick": {"effect": "GLITCH", "color": [255, 0, 128]},
            "beam": {"effect": "BOUNCE", "color": [0, 255, 128]},
        },
    )
    assert eng.notify_track_updated(tid) is True
    sc.writes.clear()
    bc.writes.clear()
    vdj.update_from_udp("scene_only.mp3", pos_ms=13950, playing=True, bpm=120.0, beat_pos=27.9)  # brasa 15%
    await eng.step_once()
    assert ctrl._stick_scene_temp_brightness is True
    # Seek direto para Drop em 32.0 (fora da cena)
    vdj.update_from_udp("scene_only.mp3", pos_ms=16050, playing=True, bpm=120.0, beat_pos=32.1)
    await eng.step_once()
    assert ctrl.stick_effect == "GLITCH"
    assert ctrl.beam_effect == "BOUNCE"
    _, f_drop_stick = protocol.parse_notification(sc.writes[-1][1])
    assert f_drop_stick[protocol.FIELD_PATTERN] == bytes([Pattern.GLITCH.value])
    assert f_drop_stick[protocol.FIELD_BRIGHTNESS] == bytes([80])

    # 3. Modo 1/2 Bar (step_beats=2.0) no Studio Preview:
    #    12000ms (24.0) Fogueira -> 12900ms mantém -> 12945ms (-55ms) brasa vermelha 15% -> 13000ms (26.0) religa Fogueira
    db.update_track_scene(scene.id, step_beats=2.0, end_beat=28.0, end_ms=14000)
    eng.set_live_armed(False)
    sc.writes.clear()
    for pos_ms in (12000, 12900, 12945, 13000):
        await eng.sync_preview_position(tid, position_ms=pos_ms, is_playing=True)
    assert len(sc.writes) == 3
    expected_cycle = (
        (Pattern.CAMPFIRE.value, 80, None),
        (Pattern.FREEZE.value, 15, [255, 0, 0]),
        (Pattern.CAMPFIRE.value, 80, None),
    )
    for idx, (exp_pat, exp_bright, exp_rgb) in enumerate(expected_cycle):
        _, f_half = protocol.parse_notification(sc.writes[idx][1])
        assert f_half[protocol.FIELD_PATTERN] == bytes([exp_pat])
        assert f_half[protocol.FIELD_BRIGHTNESS] == bytes([exp_bright])
        if exp_rgb is not None:
            assert f_half[protocol.FIELD_COLOR] == bytes(exp_rgb)
    await eng.sync_preview_position(tid, position_ms=13000, is_playing=False)
    assert protocol.parse_notification(sc.writes[-1][1])[1][protocol.FIELD_BRIGHTNESS] == bytes([80])


async def test_engine_auto_rearms_live_on_virtualdj_start(tmp_path: Path) -> None:
    """Ao dar Play no Modo Studio com auto_rearm=True, o motor reativa LIVE ARM assim que o VDJ tocar."""
    db = FariaDB(tmp_path / "rearm.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    tid = db.get_or_create_track("live_rearm.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.add_timecue(
        tid,
        beat_pos=0.0,
        time_ms=0,
        anchor_mode="beat",
        actions={"stick": {"effect": "NEON", "color": [144, 12, 229]}},
    )

    # Studio Play destrava para Preview com auto_rearm=True quando VDJ está parado
    eng.set_live_armed(False, auto_rearm=True)
    await eng.step_once()
    assert eng.live_armed is False

    # No Preview do Studio, a PartyLight reage ao play do Studio
    fired_preview = await eng.sync_preview_position(tid, position_ms=100, is_playing=True)
    assert fired_preview is not None
    assert len(sc.writes) == 1
    sc.writes.clear()

    # VirtualDJ inicia reprodução ao vivo -> motor reativa LIVE ARM e assume na hora
    vdj.update_from_udp("live_rearm.mp3", pos_ms=50, playing=True, bpm=120.0, beat_pos=0.1)
    triggered_live = await eng.step_once()
    assert eng.live_armed is True
    assert triggered_live == fired_preview
    assert len(sc.writes) == 1


async def test_engine_track_scene_hold_until_cue_exit_mode(tmp_path: Path) -> None:
    """Modo hold_until_cue mantém Fogueira ativa ao sair da cena (mesmo após Cue só de Beam) até o próximo Cue do Stick."""
    db = FariaDB(tmp_path / "scene_hold_cue.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    tid = db.get_or_create_track("hold_fire.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.add_timecue(
        tid,
        beat_pos=0.0,
        time_ms=0,
        anchor_mode="beat",
        actions={"stick": {"effect": "NEON", "color": [0, 255, 0]}},
    )
    # TimeCue somente Beam entre o fim da cena (beat 8.0) e o próximo cue de Stick (beat 12.0)
    db.add_timecue(
        tid,
        beat_pos=10.0,
        time_ms=5000,
        anchor_mode="beat",
        actions={"beam": {"effect": "BOUNCE", "color": [0, 100, 255]}},
    )
    db.add_timecue(
        tid,
        beat_pos=12.0,
        time_ms=6000,
        anchor_mode="beat",
        actions={"stick": {"effect": "GLITCH", "color": [144, 12, 229]}},
    )
    db.add_track_scene(
        tid,
        start_beat=4.0,
        end_beat=8.0,
        start_ms=2000,
        end_ms=4000,
        step_beats=4.0,
        exit_mode="hold_until_cue",
    )

    # 1) Live: Cue inicial coloca Stick em NEON
    vdj.update_from_udp("hold_fire.mp3", pos_ms=100, playing=True, bpm=120.0, beat_pos=0.2)
    await eng.step_once()
    _, f0 = protocol.parse_notification(sc.writes[-1][1])
    assert f0[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])

    # 2) Entra na Cena Fire (beat 4.1 -> pos_ms=2050) -> dispara CAMPFIRE
    vdj.update_from_udp("hold_fire.mp3", pos_ms=2050, playing=True, bpm=120.0, beat_pos=4.1)
    await eng.step_once()
    _, f_in = protocol.parse_notification(sc.writes[-1][1])
    assert f_in[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_in[protocol.FIELD_BRIGHTNESS] == bytes([80])

    # 3) Sai da Cena Fire (beat 8.2 -> pos_ms=4100): NÃO restaura NEON, permanece CAMPFIRE
    writes_before_exit = len(sc.writes)
    vdj.update_from_udp("hold_fire.mp3", pos_ms=4100, playing=True, bpm=120.0, beat_pos=8.2)
    await eng.step_once()
    assert len(sc.writes) == writes_before_exit
    assert ctrl.stick_effect == "CAMPFIRE"
    assert ctrl.brightness == 80

    # 4) Atravessa Cue somente de Beam (beat 10.2 -> pos_ms=5100): Beam muda, Stick segue CAMPFIRE
    beam_before = len(bc.writes)
    vdj.update_from_udp("hold_fire.mp3", pos_ms=5100, playing=True, bpm=120.0, beat_pos=10.2)
    await eng.step_once()
    assert len(bc.writes) == beam_before + 1
    assert len(sc.writes) == writes_before_exit
    assert ctrl.stick_effect == "CAMPFIRE"

    # 5) Atravessa o próximo TimeCue com Stick (beat 12.2 -> pos_ms=6100): Stick assume GLITCH
    vdj.update_from_udp("hold_fire.mp3", pos_ms=6100, playing=True, bpm=120.0, beat_pos=12.2)
    await eng.step_once()
    assert len(sc.writes) == writes_before_exit + 1
    _, f_next = protocol.parse_notification(sc.writes[-1][1])
    assert f_next[protocol.FIELD_PATTERN] == bytes([Pattern.GLITCH.value])

    # 6) Studio Preview: pausar dentro da cena restaura estado anterior; sair em hold_until_cue mantém CAMPFIRE
    stage2, sc2, _ = _make_stage()
    ctrl2 = ControllerState(stage2)
    eng2 = FariaEngine(db, ctrl2, VirtualDJSource())
    eng2.set_latency_ms(0)
    eng2.set_live_armed(False, auto_rearm=False)
    await eng2.sync_preview_position(tid, position_ms=100, is_playing=True)  # NEON inicial (beat 0.0)
    assert ctrl2.stick_effect == "NEON"
    await eng2.sync_preview_position(tid, position_ms=2050, is_playing=True)  # Entra na cena -> CAMPFIRE
    assert ctrl2.stick_effect == "CAMPFIRE"
    await eng2.sync_preview_position(tid, position_ms=2150, is_playing=False)  # Pausar restaura NEON
    _, f_paused = protocol.parse_notification(sc2.writes[-1][1])
    assert f_paused[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])

    await eng2.sync_preview_position(tid, position_ms=2200, is_playing=True)  # Retoma dentro da cena -> CAMPFIRE
    assert ctrl2.stick_effect == "CAMPFIRE"
    preview_writes = len(sc2.writes)
    await eng2.sync_preview_position(tid, position_ms=4100, is_playing=True)  # Sai segurando Fogueira
    assert len(sc2.writes) == preview_writes
    assert ctrl2.stick_effect == "CAMPFIRE"


async def test_engine_fire_scene_pre_primes_and_hits_on_n2_start_beat(tmp_path: Path) -> None:
    """
    Cena da Fogueira começando em Bar 7.2 (beat 25.0) deve pré-preparar ~60ms antes do início,
    disparar CAMPFIRE exatamente no 7.2 e repetir em 8.2 (n.2 seguinte).
    """
    db = FariaDB(tmp_path / "scene_n2.db")
    stage, sc, _ = _make_stage()
    ctrl = ControllerState(stage)
    await ctrl.set_brightness(85)
    await ctrl.set_stick_effect("NEON")
    await ctrl.set_stick_color(0, 200, 255)
    sc.writes.clear()

    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    # 120 BPM => 500ms/beat => beat 25.0 (Bar 7.2) = 12500ms | beat 29.0 (Bar 8.2) = 14500ms
    tid = db.get_or_create_track("scene_n2.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.add_track_scene(
        tid,
        start_beat=25.0,
        end_beat=37.0,
        start_ms=12500,
        end_ms=18500,
        label="Fire 7.2",
        step_beats=4.0,
    )

    # -45ms antes de 7.2 (12455ms): envia brasa vermelha 15% para engatilhar o 1º beat exato
    vdj.update_from_udp("scene_n2.mp3", pos_ms=12455, playing=True, bpm=120.0, beat_pos=24.91)
    await eng.step_once()
    assert len(sc.writes) == 1
    _, f_pre0 = protocol.parse_notification(sc.writes[-1][1])
    assert f_pre0[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_pre0[protocol.FIELD_BRIGHTNESS] == bytes([15])
    assert f_pre0[protocol.FIELD_COLOR] == bytes([255, 0, 0])

    # Exatamente em 7.2 (beat 25.0 = 12500ms): dispara CAMPFIRE com brilho mestre (85)
    vdj.update_from_udp("scene_n2.mp3", pos_ms=12500, playing=True, bpm=120.0, beat_pos=25.0)
    await eng.step_once()
    assert len(sc.writes) == 2
    _, f_start = protocol.parse_notification(sc.writes[-1][1])
    assert f_start[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_start[protocol.FIELD_BRIGHTNESS] == bytes([85])

    # Repete no próximo n.2 (8.2 = beat 29.0 = 14500ms): -50ms pre-prime -> 14500 CAMPFIRE
    vdj.update_from_udp("scene_n2.mp3", pos_ms=14450, playing=True, bpm=120.0, beat_pos=28.9)
    await eng.step_once()
    _, f_pre1 = protocol.parse_notification(sc.writes[-1][1])
    assert f_pre1[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_pre1[protocol.FIELD_BRIGHTNESS] == bytes([15])

    vdj.update_from_udp("scene_n2.mp3", pos_ms=14500, playing=True, bpm=120.0, beat_pos=29.0)
    await eng.step_once()
    _, f_rep = protocol.parse_notification(sc.writes[-1][1])
    assert f_rep[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_rep[protocol.FIELD_BRIGHTNESS] == bytes([85])

    # Sai da cena no Live -> restaura NEON original
    vdj.update_from_udp("scene_n2.mp3", pos_ms=18600, playing=True, bpm=120.0, beat_pos=37.2)
    await eng.step_once()
    assert ctrl.stick_effect == "NEON"

    # Studio Preview: pausar durante o preparo -60ms antes do início deve restaurar o estado original
    eng.set_live_armed(False, auto_rearm=False)
    await eng.sync_preview_position(tid, position_ms=12455, is_playing=True)
    assert ctrl.stick_effect == "FREEZE"
    await eng.sync_preview_position(tid, position_ms=12455, is_playing=False)
    assert ctrl.stick_effect == "NEON"
    assert ctrl.stick_color == (0, 200, 255)


async def test_engine_dynamic_bpm_playback_and_preview_sync(tmp_path: Path) -> None:
    """Live engine e Studio Preview calculam beat_pos respeitando múltiplos trechos de BPM dinâmico."""
    db = FariaDB(tmp_path / "dyn_engine.db")
    stage, sc, _ = _make_stage()
    ctrl = ControllerState(stage)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    tid = db.get_or_create_track("dyn_live.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    # Trecho 0: 0..10000ms @ 120 BPM (beat 0..20). Trecho 1: 10000ms+ @ 150 BPM (400ms/beat => beat 24 = 11600ms)
    db.update_track_grid(
        tid,
        bpm=120.0,
        first_beat_ms=0.0,
        beatgrid=[
            {"time_ms": 0.0, "bpm": 120.0, "source": "manual"},
            {"time_ms": 10000.0, "bpm": 150.0, "source": "manual"},
        ],
    )
    cue = db.add_timecue(
        tid,
        beat_pos=24.0,
        time_ms=11600,
        anchor_mode="beat",
        label="Drop 150",
        actions={"stick": {"effect": "GLITCH", "color": [255, 0, 128]}},
    )

    # Em 11300ms (beat 23.25 @ 150 BPM), ainda não atingiu beat 24.0
    vdj.update_from_udp("dyn_live.mp3", pos_ms=11300, playing=True, bpm=150.0, beat_pos=0.0)
    await eng.step_once()
    assert eng.last_triggered_cue_id is None

    # Em 11620ms (já passou 11600ms!), dispara o Cue da batida 24.0 (em BPM fixo 120 seria 12000ms!)
    vdj.update_from_udp("dyn_live.mp3", pos_ms=11620, playing=True, bpm=150.0, beat_pos=0.0)
    triggered = await eng.step_once()
    assert triggered == cue.id
    assert ctrl.stick_effect == "GLITCH"

    # Studio Preview em faixa dinâmica também dispara na batida real (11620ms)
    stage2, _, _ = _make_stage()
    ctrl2 = ControllerState(stage2)
    eng2 = FariaEngine(db, ctrl2, VirtualDJSource())
    eng2.set_latency_ms(0)
    eng2.set_live_armed(False, auto_rearm=False)
    assert await eng2.sync_preview_position(tid, position_ms=11300, is_playing=True) is None
    assert await eng2.sync_preview_position(tid, position_ms=11620, is_playing=True) == cue.id


async def test_brightness_automation_live_and_preview_scaling_and_ratelimit(tmp_path: Path) -> None:
    """Automação em 3 camadas (Global x Stick / Beam) escala independentemente no BLE com proteção de eco."""
    db = FariaDB(tmp_path / "auto_engine.db")
    stage, sc, bc = _make_stage()
    ctrl = ControllerState(stage)
    await ctrl.set_brightness(80)
    sc.writes.clear()
    bc.writes.clear()

    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    tid = db.get_or_create_track("auto_track.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.set_brightness_automation(
        tid,
        {
            "global": [
                {"beat_pos": 0.0, "value": 100.0, "curve": 0.0},
                {"beat_pos": 4.0, "value": 0.0, "curve": 0.0},
            ],
            "stick": [{"beat_pos": 0.0, "value": 50.0, "curve": 0.0}],
            "beam": [{"beat_pos": 0.0, "value": 100.0, "curve": 0.0}],
        },
    )
    cue = db.add_timecue(
        tid,
        beat_pos=2.0,
        time_ms=1000,
        actions={
            "stick": {"effect": "NEON", "color": [255, 0, 0]},
            "beam": {"effect": "BOUNCE", "color": [0, 200, 255]},
        },
    )

    # Beat 0.0 -> Global 100% * Stick 50% => Stick=40; Global 100% * Beam 100% => Beam=80
    vdj.update_from_udp("auto_track.mp3", pos_ms=0, playing=True, bpm=120.0, beat_pos=0.0)
    await eng.step_once()
    assert ctrl.automation_scales["stick"] == pytest.approx(0.50)
    assert ctrl.automation_scales["beam"] == pytest.approx(1.00)
    assert ctrl.brightness == 80
    _, f_s0 = protocol.parse_notification(sc.writes[-1][1])
    _, f_b0 = protocol.parse_notification(bc.writes[-1][1])
    assert f_s0[protocol.FIELD_BRIGHTNESS] == bytes([40])
    assert f_b0[protocol.FIELD_BRIGHTNESS] == bytes([80])

    # Beat 1.0 (500ms) -> Global 75% => Stick 0.375 (30), Beam 0.75 (60)
    await asyncio.sleep(0.075)
    vdj.update_from_udp("auto_track.mp3", pos_ms=500, playing=True, bpm=120.0, beat_pos=1.0)
    await eng.step_once()
    _, f_s1 = protocol.parse_notification(sc.writes[-1][1])
    _, f_b1 = protocol.parse_notification(bc.writes[-1][1])
    assert f_s1[protocol.FIELD_BRIGHTNESS] == bytes([30])
    assert f_b1[protocol.FIELD_BRIGHTNESS] == bytes([60])
    assert ctrl.brightness == 80  # Brilho mestre preservado intacto!

    # Guarda contra eco BLE em ambos dispositivos
    ctrl._on_device_notification(stage.devices[0], {protocol.FIELD_BRIGHTNESS: bytes([30])})
    ctrl._on_device_notification(stage.devices[1], {protocol.FIELD_BRIGHTNESS: bytes([60])})
    assert ctrl.brightness == 80

    # Beat 2.0 (1000ms) -> Global 50% => Stick 0.25 (20) e Beam 0.50 (40) coalescidos com TimeCue
    await asyncio.sleep(0.075)
    vdj.update_from_udp("auto_track.mp3", pos_ms=1000, playing=True, bpm=120.0, beat_pos=2.0)
    triggered = await eng.step_once()
    assert triggered == cue.id
    _, f_scue = protocol.parse_notification(sc.writes[-1][1])
    _, f_bcue = protocol.parse_notification(bc.writes[-1][1])
    assert f_scue[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])
    assert f_scue[protocol.FIELD_BRIGHTNESS] == bytes([20])
    assert f_bcue[protocol.FIELD_PATTERN] == bytes([Pattern.BOUNCE.value])
    assert f_bcue[protocol.FIELD_BRIGHTNESS] == bytes([40])

    # Beat 3.92 -> depois IMEDIATAMENTE Beat 4.0 -> 0% extremo flush imediato
    await asyncio.sleep(0.075)
    vdj.update_from_udp("auto_track.mp3", pos_ms=1960, playing=True, bpm=120.0, beat_pos=3.92)
    await eng.step_once()
    sc_before_zero = len(sc.writes)
    vdj.update_from_udp("auto_track.mp3", pos_ms=2000, playing=True, bpm=120.0, beat_pos=4.0)
    await eng.step_once()
    assert len(sc.writes) == sc_before_zero + 1
    _, f_zero = protocol.parse_notification(sc.writes[-1][1])
    assert f_zero[protocol.FIELD_BRIGHTNESS] == bytes([0])
    assert ctrl.brightness == 80

    # Ao mudar para faixa com automação exclusiva na Beam, Stick restaura 1x para master (80) e depois fica em 0 pacotes extras
    eng.set_live_armed(False, auto_rearm=False)
    tid_beam_only = db.get_or_create_track("beam_only.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.set_brightness_automation(
        tid_beam_only,
        {
            "global": [],
            "stick": [],
            "beam": [
                {"beat_pos": 0.0, "value": 25.0, "curve": 0.0},
                {"beat_pos": 4.0, "value": 75.0, "curve": 0.0},
            ],
        },
    )
    sc.writes.clear()
    bc.writes.clear()
    await eng.sync_preview_position(tid_beam_only, position_ms=0, is_playing=True)
    assert ctrl.automation_scales == {"stick": None, "beam": pytest.approx(0.25)}
    assert len(sc.writes) == 1
    assert protocol.parse_notification(sc.writes[-1][1])[1][protocol.FIELD_BRIGHTNESS] == bytes([80])
    assert protocol.parse_notification(bc.writes[-1][1])[1][protocol.FIELD_BRIGHTNESS] == bytes([20])

    # Próximos ticks da rampa da Beam não enviam nenhum pacote BLE para a Stick
    sc.writes.clear()
    bc.writes.clear()
    await asyncio.sleep(0.075)
    await eng.sync_preview_position(tid_beam_only, position_ms=2000, is_playing=True)
    assert ctrl.automation_scales == {"stick": None, "beam": pytest.approx(0.75)}
    assert len(sc.writes) == 0
    assert protocol.parse_notification(bc.writes[-1][1])[1][protocol.FIELD_BRIGHTNESS] == bytes([60])

    # Ao parar Studio Preview, reseta escala para None e restaura brilho mestre (80)
    await eng.sync_preview_position(tid_beam_only, position_ms=1000, is_playing=False)
    assert not ctrl.has_active_automation
    _, f_restore = protocol.parse_notification(bc.writes[-1][1])
    assert f_restore[protocol.FIELD_BRIGHTNESS] == bytes([80])


async def test_engine_fire_scene_quarter_bar_cadence(tmp_path: Path) -> None:
    """Cadência 1/4 Bar (step_beats=1.0) na Fogueira dispara a cada batida com brasa ~60ms antes."""
    db = FariaDB(tmp_path / "fire_quarter.db")
    stage, sc, _ = _make_stage()
    ctrl = ControllerState(stage)
    await ctrl.set_brightness(90)
    vdj = VirtualDJSource()
    eng = FariaEngine(db, ctrl, vdj)
    eng.set_latency_ms(0)

    tid = db.get_or_create_track("fire_q.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    db.add_track_scene(
        tid,
        start_beat=4.0,
        end_beat=8.0,
        start_ms=2000,
        end_ms=4000,
        label="Fire 1/4",
        step_beats=1.0,
    )

    # Beat 4.0 (2000ms): 1º disparo CAMPFIRE
    vdj.update_from_udp("fire_q.mp3", pos_ms=2000, playing=True, bpm=120.0, beat_pos=4.0)
    await eng.step_once()
    _, p0 = protocol.parse_notification(sc.writes[-1][1])
    assert p0[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert p0[protocol.FIELD_BRIGHTNESS] == bytes([90])

    # 2450ms (50ms antes de Beat 5.0 = 2500ms): pré-brasa vermelha 15%
    vdj.update_from_udp("fire_q.mp3", pos_ms=2450, playing=True, bpm=120.0, beat_pos=4.9)
    await eng.step_once()
    _, p_prime = protocol.parse_notification(sc.writes[-1][1])
    assert p_prime[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert p_prime[protocol.FIELD_BRIGHTNESS] == bytes([15])

    # 2500ms (Beat 5.0): 2º disparo exato 1/4 Bar depois!
    vdj.update_from_udp("fire_q.mp3", pos_ms=2500, playing=True, bpm=120.0, beat_pos=5.0)
    await eng.step_once()
    _, p1 = protocol.parse_notification(sc.writes[-1][1])
    assert p1[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert p1[protocol.FIELD_BRIGHTNESS] == bytes([90])
