"""
Extração de Waveform HD em 4 canais [peak, low, mid, high] (somente-leitura).

Formato gerado:
- 100 bins por segundo (10 ms por bin), decodificação mono a 22050 Hz.
- Cada bin = 4 bytes uint8 (0..255): pico absoluto e energia RMS de 3 bandas via STFT (janela Hann).
- Bandas: low 20-250 Hz, mid 250-2500 Hz, high 2500-11025 Hz.
- Valores lineares normalizados (pico pelo máximo real; bandas pelo percentil 99.5 para que
  um único estalo não "achate" o restante da música). A curva visual fica a cargo do frontend.

Este módulo é importado dentro do processo worker (ProcessPoolExecutor). Mantenha-o leve e sem
dependências do servidor ou do banco.
"""

from __future__ import annotations

import os
import struct
import zlib
from dataclasses import dataclass
from typing import Any, Dict, Tuple

import numpy as np

from ..library.readonly_io import open_readonly_binary

WAVEFORM_FORMAT_VERSION = 2
CHANNEL_NAMES = ("peak", "low", "mid", "high")
FFT_SIZE = 1024
BAND_LIMITS_HZ: Dict[str, Tuple[float, float]] = {
    "low": (20.0, 250.0),
    "mid": (250.0, 2500.0),
    "high": (2500.0, 11025.0),
}
BAND_NORMALIZATION_PERCENTILE = 99.5
STFT_CHUNK_FRAMES = 2048
MAX_SOURCE_BYTES = 768 * 1024 * 1024  # Proteção de memória para arquivos gigantes (sets longos em WAV)

# Cabeçalho do payload binário servido ao frontend (little-endian, 20 bytes):
# magic(4s) version(B) channels(B) bins_per_sec(H) sample_rate(I) duration_ms(I) bin_count(I)
PAYLOAD_MAGIC = b"FFXW"
PAYLOAD_HEADER = struct.Struct("<4sBBHIII")


class AudioDecodeError(Exception):
    """Falha ao decodificar o arquivo de áudio."""


class UnsupportedAudioFormatError(AudioDecodeError):
    """Formato de áudio não suportado pelo decodificador local (ex.: M4A/AAC)."""


@dataclass(frozen=True)
class WaveformHD:
    """Resultado da análise: matriz HD (bins x 4) e overview compacto (n x 4), ambos uint8."""

    bins_per_sec: int
    sample_rate: int
    duration_ms: int
    data: np.ndarray
    overview: np.ndarray

    @property
    def bin_count(self) -> int:
        return int(self.data.shape[0])


def decode_audio_mono(file_path: str, sample_rate: int) -> np.ndarray:
    """Decodifica o arquivo (aberto com O_RDONLY) para float32 mono na taxa solicitada."""
    import miniaudio

    size = os.path.getsize(file_path)
    if size > MAX_SOURCE_BYTES:
        raise AudioDecodeError(
            f"Arquivo muito grande para análise segura ({size / 1_048_576:.0f} MB > "
            f"{MAX_SOURCE_BYTES / 1_048_576:.0f} MB)."
        )

    with open_readonly_binary(file_path) as handle:
        raw_bytes = handle.read()

    try:
        decoded = miniaudio.decode(
            raw_bytes,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=1,
            sample_rate=int(sample_rate),
        )
    except miniaudio.DecodeError as exc:
        ext = os.path.splitext(file_path)[1].lower() or "(sem extensão)"
        raise UnsupportedAudioFormatError(
            f"Formato {ext} não suportado pelo decodificador local: {exc}"
        ) from exc

    samples = np.frombuffer(decoded.samples, dtype=np.float32)
    if samples.size == 0:
        raise AudioDecodeError("Áudio decodificado está vazio.")
    return samples


def _robust_normalize(values: np.ndarray, percentile: float) -> np.ndarray:
    ref = float(np.percentile(values, percentile)) if values.size else 0.0
    if ref <= 1e-9:
        return np.zeros_like(values, dtype=np.float32)
    return np.clip(values / ref, 0.0, 1.0).astype(np.float32)


def _to_uint8(values: np.ndarray) -> np.ndarray:
    return np.round(np.clip(values, 0.0, 1.0) * 255.0).astype(np.uint8)


def _compute_band_energies(
    samples: np.ndarray,
    sample_rate: int,
    centers: np.ndarray,
) -> np.ndarray:
    """Calcula energia RMS por banda em janelas Hann centradas em cada bin (processado em blocos)."""
    half = FFT_SIZE // 2
    padded = np.pad(samples, (half, half))
    windows_view = np.lib.stride_tricks.sliding_window_view(padded, FFT_SIZE)
    hann = np.hanning(FFT_SIZE).astype(np.float32)
    freqs = np.fft.rfftfreq(FFT_SIZE, d=1.0 / float(sample_rate))
    masks = [
        (freqs >= lo) & (freqs < hi) if name != "high" else (freqs >= lo) & (freqs <= hi)
        for name, (lo, hi) in BAND_LIMITS_HZ.items()
    ]

    energies = np.zeros((centers.size, len(masks)), dtype=np.float32)
    for start in range(0, centers.size, STFT_CHUNK_FRAMES):
        idx = centers[start : start + STFT_CHUNK_FRAMES]
        frames = windows_view[idx] * hann
        power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        for band_i, mask in enumerate(masks):
            if np.any(mask):
                energies[start : start + idx.size, band_i] = np.sqrt(np.mean(power[:, mask], axis=1))
    return energies


def _build_overview(data: np.ndarray, overview_bins: int) -> np.ndarray:
    """Reduz a matriz HD para a mini-waveform da biblioteca (pico = máximo, bandas = média)."""
    total = data.shape[0]
    count = max(1, min(int(overview_bins), total))
    groups = np.array_split(np.arange(total), count)
    overview = np.zeros((count, data.shape[1]), dtype=np.uint8)
    for i, group in enumerate(groups):
        block = data[group]
        overview[i, 0] = block[:, 0].max()
        overview[i, 1:] = np.round(block[:, 1:].mean(axis=0)).astype(np.uint8)
    return overview


def analyze_samples(
    samples: np.ndarray,
    sample_rate: int,
    bins_per_sec: int = 100,
    overview_bins: int = 320,
) -> WaveformHD:
    """Converte amostras mono float32 em matriz HD [peak, low, mid, high] + overview."""
    if samples.ndim != 1:
        raise ValueError("A análise espera áudio mono (vetor 1D).")
    total = int(samples.size)
    if total == 0:
        raise AudioDecodeError("Nenhuma amostra para analisar.")
    if bins_per_sec <= 0 or sample_rate <= 0:
        raise ValueError("bins_per_sec e sample_rate devem ser positivos.")

    samples = np.nan_to_num(samples.astype(np.float32, copy=False))
    samples_per_bin = float(sample_rate) / float(bins_per_sec)
    bin_count = max(1, int(np.ceil(total / samples_per_bin)))
    boundaries = np.round(np.arange(bin_count + 1) * samples_per_bin).astype(np.int64)
    boundaries = np.clip(boundaries, 0, total)
    boundaries[-1] = total

    starts = boundaries[:-1]
    valid = starts < total
    peak = np.zeros(bin_count, dtype=np.float32)
    if np.any(valid):
        peak[valid] = np.maximum.reduceat(np.abs(samples), starts[valid])

    centers = np.minimum((boundaries[:-1] + boundaries[1:]) // 2, total)
    energies = _compute_band_energies(samples, sample_rate, centers)

    max_peak = float(peak.max())
    peak_norm = peak / max_peak if max_peak > 1e-9 else peak

    data = np.empty((bin_count, 4), dtype=np.uint8)
    data[:, 0] = _to_uint8(peak_norm)
    for band_i in range(3):
        data[:, band_i + 1] = _to_uint8(
            _robust_normalize(energies[:, band_i], BAND_NORMALIZATION_PERCENTILE)
        )

    duration_ms = int(round(total / float(sample_rate) * 1000.0))
    return WaveformHD(
        bins_per_sec=int(bins_per_sec),
        sample_rate=int(sample_rate),
        duration_ms=duration_ms,
        data=data,
        overview=_build_overview(data, overview_bins),
    )


def compute_waveform_from_file(
    file_path: str,
    sample_rate: int = 22050,
    bins_per_sec: int = 100,
    overview_bins: int = 320,
) -> WaveformHD:
    samples = decode_audio_mono(file_path, sample_rate)
    return analyze_samples(samples, sample_rate, bins_per_sec, overview_bins)


def pack_hd_blob(data: np.ndarray) -> bytes:
    """Compacta a matriz HD (bins x 4 uint8) com zlib para armazenamento em BLOB."""
    return zlib.compress(np.ascontiguousarray(data, dtype=np.uint8).tobytes(), level=6)


def unpack_hd_blob(blob: bytes, bin_count: int, channels: int = 4) -> np.ndarray:
    raw = zlib.decompress(blob)
    expected = int(bin_count) * int(channels)
    if len(raw) != expected:
        raise ValueError(f"BLOB de waveform corrompido: {len(raw)} bytes (esperado {expected}).")
    return np.frombuffer(raw, dtype=np.uint8).reshape((int(bin_count), int(channels)))


def build_binary_payload(
    *,
    bins_per_sec: int,
    sample_rate: int,
    duration_ms: int,
    data: np.ndarray,
    version: int = WAVEFORM_FORMAT_VERSION,
) -> bytes:
    """Monta o payload binário (cabeçalho de 20 bytes + uint8 intercalado) para o Canvas do frontend."""
    contiguous = np.ascontiguousarray(data, dtype=np.uint8)
    header = PAYLOAD_HEADER.pack(
        PAYLOAD_MAGIC,
        int(version),
        int(contiguous.shape[1]),
        int(bins_per_sec),
        int(sample_rate),
        int(duration_ms),
        int(contiguous.shape[0]),
    )
    return header + contiguous.tobytes()


def parse_binary_payload(payload: bytes) -> Tuple[Dict[str, Any], np.ndarray]:
    if len(payload) < PAYLOAD_HEADER.size:
        raise ValueError("Payload de waveform muito curto.")
    magic, version, channels, bps, sr, dur, count = PAYLOAD_HEADER.unpack_from(payload, 0)
    if magic != PAYLOAD_MAGIC:
        raise ValueError("Assinatura de payload de waveform inválida.")
    body = payload[PAYLOAD_HEADER.size :]
    if len(body) != count * channels:
        raise ValueError("Tamanho do corpo do payload não confere com o cabeçalho.")
    meta = {
        "version": version,
        "channels": channels,
        "bins_per_sec": bps,
        "sample_rate": sr,
        "duration_ms": dur,
        "bin_count": count,
    }
    return meta, np.frombuffer(body, dtype=np.uint8).reshape((count, channels))


def compute_waveform_job(
    file_path: str,
    sample_rate: int,
    bins_per_sec: int,
    overview_bins: int,
) -> Dict[str, Any]:
    """
    Ponto de entrada executado DENTRO do processo worker.
    Retorna apenas tipos simples/bytes (baratos de serializar entre processos).
    """
    wf = compute_waveform_from_file(file_path, sample_rate, bins_per_sec, overview_bins)
    return {
        "version": WAVEFORM_FORMAT_VERSION,
        "bins_per_sec": wf.bins_per_sec,
        "sample_rate": wf.sample_rate,
        "duration_ms": wf.duration_ms,
        "bin_count": wf.bin_count,
        "hd_zlib_blob": pack_hd_blob(wf.data),
        "overview_blob": np.ascontiguousarray(wf.overview, dtype=np.uint8).tobytes(),
    }
