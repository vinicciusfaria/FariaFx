"""Testes da Waveform HD (STFT 4 bandas, payload binário FFXW, cache SQLite e Worker isolado)."""

from __future__ import annotations

import asyncio
import hashlib
import os
import wave
from pathlib import Path

import numpy as np
import pytest

from fariafx.audio import (
    AnalysisWorkerPool,
    WaveformService,
    build_binary_payload,
    compute_waveform_from_file,
    parse_binary_payload,
)
from fariafx.storage import FariaDB


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_three_band_test_wav(path: Path, sample_rate: int = 22050) -> None:
    """
    Gera um WAV de 3 segundos dividido em 3 faixas puras de frequência:
    - 0.0s..1.0s: 80 Hz (Low / Grave)
    - 1.0s..2.0s: 1000 Hz (Mid / Médio)
    - 2.0s..3.0s: 6000 Hz (High / Agudo)
    """
    t = np.arange(sample_rate, dtype=np.float32) / float(sample_rate)
    seg_low = 0.8 * np.sin(2.0 * np.pi * 80.0 * t)
    seg_mid = 0.8 * np.sin(2.0 * np.pi * 1000.0 * t)
    seg_high = 0.8 * np.sin(2.0 * np.pi * 6000.0 * t)
    full = np.concatenate([seg_low, seg_mid, seg_high])
    pcm16 = np.round(np.clip(full, -1.0, 1.0) * 32767.0).astype("<i2")

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


def test_waveform_hd_4_band_separation_and_readonly_integrity(tmp_path: Path) -> None:
    wav_path = tmp_path / "three_bands.wav"
    _write_three_band_test_wav(wav_path)
    hash_before = _sha256_file(wav_path)
    mtime_before = os.stat(wav_path).st_mtime_ns

    wf = compute_waveform_from_file(str(wav_path), sample_rate=22050, bins_per_sec=100, overview_bins=120)

    # 3 segundos a 100 bins/s = 300 bins x 4 canais [peak, low, mid, high]
    assert wf.bin_count == 300
    assert wf.data.shape == (300, 4)
    assert wf.overview.shape == (120, 4)
    assert wf.duration_ms == 3000

    # Confirma separação espectral real nos miolos de cada segmento (evitando bordas de transição)
    low_seg = wf.data[20:80]
    mid_seg = wf.data[120:180]
    high_seg = wf.data[220:280]

    assert low_seg[:, 1].mean() > low_seg[:, 2].mean() * 4
    assert low_seg[:, 1].mean() > low_seg[:, 3].mean() * 4

    assert mid_seg[:, 2].mean() > mid_seg[:, 1].mean() * 4
    assert mid_seg[:, 2].mean() > mid_seg[:, 3].mean() * 4

    assert high_seg[:, 3].mean() > high_seg[:, 1].mean() * 4
    assert high_seg[:, 3].mean() > high_seg[:, 2].mean() * 4

    # Round-trip do payload binário FFXW enviado ao Canvas
    payload = build_binary_payload(
        bins_per_sec=wf.bins_per_sec,
        sample_rate=wf.sample_rate,
        duration_ms=wf.duration_ms,
        data=wf.data,
    )
    meta, decoded = parse_binary_payload(payload)
    assert meta["bin_count"] == 300
    assert meta["bins_per_sec"] == 100
    assert meta["channels"] == 4
    assert np.array_equal(decoded, wf.data)

    # Arquivo de áudio original intacto (O_RDONLY)
    assert _sha256_file(wav_path) == hash_before
    assert os.stat(wav_path).st_mtime_ns == mtime_before


async def test_waveform_service_worker_isolation_cache_and_dedup(tmp_path: Path) -> None:
    wav_path = tmp_path / "kick_track.wav"
    _write_three_band_test_wav(wav_path)

    db = FariaDB(tmp_path / "wf.db")
    track_id = db.get_or_create_track(
        str(wav_path),
        title="Kick Track",
        file_path=str(wav_path),
        bpm=128.0,
        duration_ms=0,
    )
    offline_id = db.get_or_create_track("missing.mp3", file_path=str(tmp_path / "nao_existe.mp3"))

    pool = AnalysisWorkerPool(max_workers=1)
    service = WaveformService(db, pool, sample_rate=22050, bins_per_sec=100, overview_bins=120)
    try:
        # Chamadas simultâneas para a mesma faixa devem compartilhar 1 único job no worker
        res_a, res_b = await asyncio.gather(
            service.ensure_waveform(track_id),
            service.ensure_waveform(track_id),
        )
        assert res_a["status"] == "ready"
        assert res_b["status"] == "ready"
        assert service.jobs_started == 1

        # Segunda chamada lê direto do cache SQLite sem acionar o worker novamente
        res_cached = await service.ensure_waveform(track_id)
        assert res_cached["status"] == "ready"
        assert service.jobs_started == 1

        # Reescan com force=True força novo processamento no worker e atualiza cache
        res_forced = await service.ensure_waveform(track_id, force=True)
        assert res_forced["status"] == "ready"
        assert service.jobs_started == 2

        # Duração atualizada automaticamente na faixa
        track = db.get_track(track_id)
        assert track is not None and track["duration_ms"] == 3000

        # Payload binário e matriz de ML prontos
        payload = service.get_hd_payload(track_id)
        assert payload is not None
        meta, arr = parse_binary_payload(payload)
        assert meta["bin_count"] == 300
        assert arr.shape == (300, 4)

        ml_peaks = service.load_ml_peaks(track_id)
        assert ml_peaks is not None and ml_peaks.shape == (300, 3)

        # Faixa offline e faixa inexistente tratadas sem erro
        assert (await service.ensure_waveform(offline_id))["status"] == "offline"
        assert (await service.ensure_waveform(99999))["status"] == "not_found"
    finally:
        pool.shutdown(wait=True)
