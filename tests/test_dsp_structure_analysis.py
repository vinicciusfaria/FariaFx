"""Testes do pipeline DSP de análise estrutural, edição de sugestões pendentes e segurança LAN."""

from __future__ import annotations

import hashlib
import os
import wave
from pathlib import Path

import numpy as np
from aiohttp.test_utils import TestClient, TestServer

from fariafx.analysis import (
    ANALYSIS_VERSION,
    analyze_structure_from_views,
    load_and_validate_audio,
    make_audio_views,
    match_events_within_tolerance,
)
from fariafx.config import FariaFxConfig
from fariafx.server import FariaFxServer


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _write_stereo_wav(path: Path, samples_lr: np.ndarray, sample_rate: int = 22050) -> None:
    clipped = np.clip(samples_lr, -0.98, 0.98)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


def _synthesize_edm_track(bpm: float = 128.0, sr: int = 22050) -> np.ndarray:
    """
    Sintetiza uma faixa EDM realista de 48 compassos (90 s a 128 BPM):
    - Bars 0..7   (0..15s):   Intro percussiva leve (kick suave + hat)
    - Bars 8..15  (15..30s):  Breakdown (sem kick/sub, pad harmônico estéreo largo)
    - Bars 16..23 (30..45s):  Buildup (riser ascendente + snare roll acelerando + cut no beat 95)
    - Bars 24..39 (45..75s):  Core / Drop (sub 48 Hz + kick forte 4-on-the-floor + lead)
    - Bars 40..47 (75..90s):  Outro (energia caindo gradualmente)
    """
    beat_sec = 60.0 / bpm
    bar_sec = 4.0 * beat_sec
    total_bars = 48
    total_sec = total_bars * bar_sec
    n = int(round(total_sec * sr))
    rng = np.random.default_rng(42)

    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    def add_kick(t_s: float, amp: float) -> None:
        i0 = int(round(t_s * sr))
        k_len = int(round(0.14 * sr))
        if i0 >= n:
            return
        k_len = min(k_len, n - i0)
        tt = np.arange(k_len, dtype=np.float32) / float(sr)
        # Pitch sweep de 135 Hz -> 48 Hz típico de kick EDM
        freq = 48.0 + 87.0 * np.exp(-tt / 0.025)
        phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
        env = np.exp(-tt / 0.045)
        sig = amp * np.sin(phase) * env
        left[i0 : i0 + k_len] += sig
        right[i0 : i0 + k_len] += sig

    def add_snare(t_s: float, amp: float) -> None:
        i0 = int(round(t_s * sr))
        s_len = int(round(0.08 * sr))
        if i0 >= n:
            return
        s_len = min(s_len, n - i0)
        tt = np.arange(s_len, dtype=np.float32) / float(sr)
        noise = rng.normal(0.0, 1.0, s_len).astype(np.float32)
        # Enfatiza agudos com diferença de 1ª ordem
        hi = np.diff(noise, prepend=0.0)
        body = np.sin(2.0 * np.pi * 220.0 * tt)
        env = np.exp(-tt / 0.022)
        sig = amp * (0.7 * hi + 0.3 * body) * env
        left[i0 : i0 + s_len] += sig
        right[i0 : i0 + s_len] += sig

    # 1. Intro (Bars 0..7): kick moderado + hat offbeat
    for b in range(0, 32):
        add_kick(b * beat_sec, 0.36)
        add_snare((b + 0.5) * beat_sec, 0.08)

    # 2. Breakdown (Bars 8..15): sem kick, pad melódico estéreo largo
    i_bd0 = int(round(8 * bar_sec * sr))
    i_bd1 = int(round(16 * bar_sec * sr))
    t_bd = np.arange(i_bd1 - i_bd0, dtype=np.float32) / float(sr)
    pad_l = 0.16 * np.sin(2.0 * np.pi * 220.0 * t_bd) + 0.10 * np.sin(2.0 * np.pi * 330.0 * t_bd)
    pad_r = 0.16 * np.sin(2.0 * np.pi * 220.0 * t_bd + 1.1) + 0.10 * np.sin(2.0 * np.pi * 440.0 * t_bd)
    left[i_bd0:i_bd1] += pad_l
    right[i_bd0:i_bd1] += pad_r

    # 3. Buildup (Bars 16..23): riser ascendente + snare roll acelerando + pre-drop cut no último beat
    i_bu0 = int(round(16 * bar_sec * sr))
    i_bu1 = int(round((24 * bar_sec - beat_sec) * sr))  # 1 beat de corte antes do drop (Bar 25.1)
    t_bu = np.arange(i_bu1 - i_bu0, dtype=np.float32) / float(sr)
    prog = t_bu / max(float(t_bu[-1]), 1e-6)
    riser_freq = 400.0 + 4800.0 * (prog ** 1.6)
    riser_phase = 2.0 * np.pi * np.cumsum(riser_freq) / float(sr)
    noise_bu = np.diff(rng.normal(0.0, 1.0, t_bu.size).astype(np.float32), prepend=0.0)
    riser = (0.14 + 0.20 * prog) * np.sin(riser_phase) + (0.04 + 0.22 * prog) * noise_bu
    left[i_bu0:i_bu1] += riser
    right[i_bu0:i_bu1] += riser

    # Snare roll acelerando (1/1 -> 1/2 -> 1/4 de beat)
    for b in range(64, 95):
        local = b - 64
        subdiv = 1 if local < 16 else (2 if local < 24 else 4)
        for s in range(subdiv):
            add_snare((b + s / float(subdiv)) * beat_sec, 0.15 + 0.25 * (local / 31.0))

    # 4. Core / Drop (Bars 24..39 = 45.0s..75.0s): sub-bass + kick pesado + lead + hats
    i_c0 = int(round(24 * bar_sec * sr))
    i_c1 = int(round(40 * bar_sec * sr))
    t_c = np.arange(i_c1 - i_c0, dtype=np.float32) / float(sr)
    sub_bass = 0.44 * np.sin(2.0 * np.pi * 48.0 * t_c) + 0.22 * np.sin(2.0 * np.pi * 96.0 * t_c)
    lead = 0.24 * np.sin(2.0 * np.pi * 660.0 * t_c) + 0.16 * np.sin(2.0 * np.pi * 1320.0 * t_c)
    left[i_c0:i_c1] += sub_bass + lead
    right[i_c0:i_c1] += sub_bass + lead
    for b in range(96, 160):
        add_kick(b * beat_sec, 0.72)
        add_snare((b + 0.5) * beat_sec, 0.22)

    # 5. Outro (Bars 40..47 = 75.0s..90.0s): saída com queda gradual
    for b in range(160, 192):
        fade = max(0.10, 1.0 - (b - 160) / 34.0)
        add_kick(b * beat_sec, 0.30 * fade)

    return np.column_stack([left, right])


def test_stereo_phase_cancellation_protection() -> None:
    """Sinal estéreo fora de fase (R = -L) não pode zerar a energia na conversão para análise."""
    sr = 22050
    t = np.arange(sr * 2, dtype=np.float32) / float(sr)
    sig = 0.6 * np.sin(2.0 * np.pi * 100.0 * t)
    anti_phase = np.column_stack([sig, -sig])

    views = make_audio_views(anti_phase, sr, original_channels=2)
    assert views.phase_cancellation_warning is True
    assert views.lr_correlation < -0.95
    assert float(np.sqrt(np.mean(views.mid ** 2))) < 1e-5
    # mono_safe preserva energia completa em vez de cancelar
    assert float(np.sqrt(np.mean(views.mono_safe ** 2))) > 0.35


def test_synthetic_edm_track_detects_drop_core_and_preserves_file_readonly(tmp_path: Path) -> None:
    """Valida pipeline DSP completo em faixa sintética EDM de 48 compassos (128 BPM)."""
    wav_path = tmp_path / "edm_structure_test.wav"
    stereo = _synthesize_edm_track(bpm=128.0, sr=22050)
    _write_stereo_wav(wav_path, stereo, sample_rate=22050)

    hash_before = _sha256_file(wav_path)
    mtime_before = os.stat(wav_path).st_mtime_ns

    views = load_and_validate_audio(str(wav_path))
    result = analyze_structure_from_views(views, prior_bpm=128.0, prior_first_beat_ms=0.0)

    assert result.analysis_version == ANALYSIS_VERSION
    assert result.tempo.bpm == 128.0
    assert result.tempo.source == "virtualdj_prior"

    # Sem flicker: segmentos coerentes com duração >= 2 compassos
    assert 3 <= len(result.segments) <= 10
    for seg in result.segments:
        assert seg.end_beat - seg.start_beat >= 8.0

    # Distinção explícita drop_onset (evento) vs core (segmento com source_label="drop")
    core_segs = [s for s in result.segments if s.label == "core"]
    assert len(core_segs) >= 1
    assert all(s.source_label == "drop" for s in core_segs)
    # O drop real está em 45.0 s (Bar 25.1 / Beat 96) e o Core cobre 45..75 s
    assert any(s.start_s <= 47.0 and s.end_s >= 70.0 for s in core_segs)

    drop_events = [e for e in result.events if e.event_type == "drop_onset"]
    assert len(drop_events) >= 1
    # Tolerância rigorosa <= 1 beat (~469 ms) em torno do drop real em 45000 ms
    best_err_ms = min(abs(e.time_ms - 45000) for e in drop_events)
    assert best_err_ms <= 500, f"drop_onset distante demais do drop real: {drop_events}"

    # Fallback de estimativa de BPM sem prior do VirtualDJ
    res_no_prior = analyze_structure_from_views(views, prior_bpm=0.0, prior_first_beat_ms=0.0)
    assert res_no_prior.tempo.source == "dsp_estimated"
    assert abs(res_no_prior.tempo.bpm - 128.0) <= 2.5

    # Garantia absoluta O_RDONLY
    assert _sha256_file(wav_path) == hash_before
    assert os.stat(wav_path).st_mtime_ns == mtime_before


async def test_studio_analyze_api_editable_pending_suggestions_and_lan_block(tmp_path: Path) -> None:
    """Testa /analyze no worker pool, edição de sugestão pendente (cores/efeitos) e bloqueio LAN."""
    wav_path = tmp_path / "studio_track.wav"
    _write_stereo_wav(wav_path, _synthesize_edm_track(bpm=128.0, sr=22050), sample_rate=22050)

    cfg = FariaFxConfig(
        db_path=tmp_path / "studio_dsp.db",
        frontend_dist_dir=tmp_path / "empty_dist",
        worker_max_processes=1,
    )
    server = FariaFxServer(
        cfg,
        remote_pin="123456",
        start_udp=False,
        start_engine=False,
        ip_resolver=lambda req: req.headers.get("X-Test-Client-IP", "127.0.0.1"),
        library_xml_paths=[],
        library_search_roots=[],
        library_playlist_roots=[],
    )

    async with TestClient(TestServer(server.app)) as client:
        tid = server.db.get_or_create_track(
            str(wav_path),
            title="Synthetic EDM",
            artist="FariaLab",
            file_path=str(wav_path),
            bpm=128.0,
            first_beat_ms=0.0,
        )

        # 1. Análise DSP no Modo Studio (worker isolado)
        resp = await client.post(f"/api/tracks/{tid}/analyze", json={"force": True})
        assert resp.status == 200
        data = await resp.json()
        assert data["ok"] is True
        assert data["mode"] == "dsp"
        assert data["from_cache"] is False
        assert len(data["structure"]["segments"]) >= 3
        assert len(data["suggestions"]) >= 1

        # 2. Segunda chamada sem force reaproveita o cache versionado no SQLite
        resp_cached = await client.post(f"/api/tracks/{tid}/analyze", json={"force": False})
        assert resp_cached.status == 200
        cached_data = await resp_cached.json()
        assert cached_data["from_cache"] is True

        # 3. GET /api/tracks/{tid} já inclui a estrutura analisada e sugestões pendentes
        track_resp = await (await client.get(f"/api/tracks/{tid}")).json()
        assert track_resp["track"]["structure"]["analysis_version"] == ANALYSIS_VERSION
        sug = track_resp["track"]["suggestions"][0]
        sug_id = sug["id"]

        # 4. Edita a sugestão AINDA COMO SUGESTÃO (troca cores, efeitos, rótulo e posição)
        edited_actions = {
            "stick": {"enabled": True, "effect": "GLITCH", "color": [255, 80, 0]},
            "beam": {"enabled": True, "effect": "TRIM", "color": [0, 229, 255]},
        }
        put_resp = await client.put(
            f"/api/suggestions/{sug_id}",
            json={
                "beat_pos": sug["beat_pos"] + 1.0,
                "label": "Drop Customizado",
                "cue_type": "DROP",
                "actions": edited_actions,
            },
        )
        assert put_resp.status == 200
        put_data = await put_resp.json()
        assert put_data["suggestion"]["status"] == "pending"
        assert put_data["suggestion"]["label"] == "Drop Customizado"
        assert put_data["suggestion"]["actions"]["stick"]["effect"] == "GLITCH"
        assert put_data["suggestion"]["actions"]["stick"]["color"] == [255, 80, 0]
        assert put_data["suggestion"]["actions"]["beam"]["effect"] == "TRIM"
        assert put_data["suggestion"]["actions"]["beam"]["color"] == [0, 229, 255]
        # Ainda não virou TimeCue oficial
        assert server.db.get_timecues(tid) == []

        # 5. Aceita a sugestão editada -> cria TimeCue oficial preservando cores, efeitos e rótulo
        acc_resp = await client.post(
            f"/api/suggestions/{sug_id}/feedback",
            json={"decision": "accepted"},
        )
        assert acc_resp.status == 200
        acc_data = await acc_resp.json()
        assert len(acc_data["timecues"]) == 1
        tc = acc_data["timecues"][0]
        assert tc["label"] == "Drop Customizado"
        assert tc["actions"]["stick"]["effect"] == "GLITCH"
        assert tc["actions"]["stick"]["color"] == [255, 80, 0]
        assert tc["actions"]["beam"]["effect"] == "TRIM"
        assert tc["actions"]["beam"]["color"] == [0, 229, 255]

        # 6. Segurança LAN: todas as rotas DSP e edição de sugestões bloqueadas (403)
        lan = {"X-Test-Client-IP": "192.168.1.42"}
        assert (await client.get(f"/api/tracks/{tid}/structure", headers=lan)).status == 403
        assert (await client.post(f"/api/tracks/{tid}/analyze", json={}, headers=lan)).status == 403
        assert (await client.put(f"/api/suggestions/{sug_id}", json={}, headers=lan)).status == 403


def test_event_evaluator_matching_and_metrics() -> None:
    """Valida cálculo de Precision, Recall, F1 e MAE em tolerâncias explícitas."""
    preds = [15100, 44920, 80000]
    truth = [15000, 45000]
    m = match_events_within_tolerance(preds, truth, tolerance_ms=500.0)
    assert m["tp"] == 2
    assert m["fp"] == 1
    assert m["fn"] == 0
    assert m["precision"] == round(2 / 3, 4)
    assert m["recall"] == 1.0
    assert m["mae_ms"] == 90.0
    assert m["false_positive_ms"] == [80000]


def test_dsp_suggester_uses_jbl_hardware_context() -> None:
    """Verifica seleção coerente de Stick + Beam baseada no comportamento real das luminárias."""
    from fariafx.analysis.rhythm import TempoInfo
    from fariafx.analysis.structure import StructuralEvent, StructuralSegment, StructureAnalysisResult
    from fariafx.analysis.suggester import generate_suggestions_from_structure

    tempo = TempoInfo(
        bpm=128.0,
        first_beat_ms=0.0,
        meter="4/4",
        confidence=0.95,
        source="test",
        candidates_bpm=[128.0],
        half_double_warning=False,
    )
    segments = [
        StructuralSegment(0, "breakdown", None, 0.0, 15.0, 0.0, 32.0, 0, 8, 0.9, False, 0.28, 0.25),
        StructuralSegment(1, "buildup", None, 15.0, 30.0, 32.0, 64.0, 8, 16, 0.9, False, 0.58, 0.72),
        StructuralSegment(2, "core", None, 30.0, 45.0, 64.0, 96.0, 16, 24, 0.92, False, 0.92, 0.55),
        StructuralSegment(3, "core", None, 45.0, 60.0, 96.0, 128.0, 24, 32, 0.88, False, 0.76, 0.45),
    ]
    events = [
        StructuralEvent("breakdown_start", 0.0, 0, 0, 0.0, "1.1", 0.0, 0.85, False, 0, "Queda de grave", {"mean_energy": 0.28}),
        StructuralEvent("buildup_start", 15.0, 15000, 15000, 32.0, "9.1", 0.0, 0.86, False, 1, "Crescente", {"mean_tension": 0.72}),
        StructuralEvent("pre_drop_break", 29.5, 29531, 29531, 63.0, "16.4", 0.0, 0.84, False, 1, "Corte pré-drop", {"pre_bar_dip": 0.42}),
        StructuralEvent("drop_onset", 30.0, 30000, 30000, 64.0, "17.1", 0.0, 0.95, False, 2, "Drop pesado", {"delta_low_db": 8.0, "delta_kick_4b": 0.36}),
        StructuralEvent("drop_onset", 45.0, 45000, 45000, 96.0, "25.1", 0.0, 0.88, False, 3, "Drop melódico", {"delta_low_db": 3.0, "delta_kick_4b": 0.15}),
    ]
    struct = StructureAnalysisResult("v1", tempo, 60000, segments, events, {})
    sugs = generate_suggestions_from_structure(struct)
    by_label = {s["label"]: s for s in sugs}

    assert by_label["Breakdown 1"]["actions"]["stick"]["effect"] == "FREEZE"
    assert by_label["Buildup 1"]["actions"]["stick"]["effect"] == "GRAVITY"
    assert by_label["Buildup 1"]["actions"]["beam"]["effect"] == "TRIM"
    assert by_label["Virada Pré-Drop"]["actions"]["beam"]["effect"] == "SWITCH"
    assert by_label["Drop 1"]["actions"]["stick"]["effect"] == "GLITCH"
    assert by_label["Drop 1"]["actions"]["beam"]["effect"] == "BOUNCE"
    assert by_label["Drop 2"]["actions"]["stick"]["effect"] == "NEON"
    assert by_label["Drop 2"]["actions"]["beam"]["effect"] == "NEON"

    for s in sugs:
        for dev in s["actions"].values():
            assert dev["effect"] not in ("RANDOM", "STATIC", "FLASH", "ROCK")
