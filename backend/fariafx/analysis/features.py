"""
Extração de características DSP multi-resolução em NumPy puro.

Implementa as trilhas descritas na Seção 3.4 e Capítulo 4 da pesquisa:
- STFT longa (N=4096, Δf≈5.38 Hz) para separação fina de Subgrave/Grave, Contraste, MFCC e Chroma.
- STFT curta (N=1024, Δf≈21.5 Hz) alinhada nos mesmos frames (hop=512 ≈ 23.2 ms) para
  RMS, Spectral Flux e Onset Strength (global, grave e médio-agudo).
- 6 bandas de energia (sub, bass, low_mid, mid, high_mid, high) em potência dB e razões relativas.
- Centroid, Bandwidth, Rolloff (85%), Spectral Flatness, Spectral Contrast (6 sub-bandas),
  13 MFCCs (Mel filterbank + log + DCT-II) e 12 classes Chroma.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

import numpy as np

from .ingest import AudioViews

LONG_FFT_SIZE = 4096
SHORT_FFT_SIZE = 1024
HOP_LENGTH = 512
CHUNK_FRAMES = 512
_EPS = 1e-10

SIX_BANDS_HZ: Tuple[Tuple[str, float, float], ...] = (
    ("sub", 20.0, 60.0),
    ("bass", 60.0, 150.0),
    ("low_mid", 150.0, 500.0),
    ("mid", 500.0, 2000.0),
    ("high_mid", 2000.0, 6000.0),
    ("high", 6000.0, 11025.0),
)
BAND_NAMES: Tuple[str, ...] = tuple(b[0] for b in SIX_BANDS_HZ)

_CONTRAST_EDGES_HZ: Tuple[float, ...] = (20.0, 150.0, 400.0, 1000.0, 2500.0, 6000.0, 11025.0)


@dataclass(frozen=True)
class FrameFeatures:
    """Matriz temporal de descritores por frame (cada frame ≈ 23,2 ms a 22050 Hz)."""

    sample_rate: int
    hop_length: int
    times_s: np.ndarray  # (F,)
    rms: np.ndarray  # (F,)
    rms_db: np.ndarray  # (F,)
    side_ratio: np.ndarray  # (F,) largura estéreo relativa
    band_power: np.ndarray  # (F, 6) potência linear somada por banda
    band_db: np.ndarray  # (F, 6) 10*log10(P + eps)
    band_ratios: np.ndarray  # (F, 6) proporção relativa E_b / E_total
    low_ratio: np.ndarray  # (F,) (sub + bass) / total
    high_ratio: np.ndarray  # (F,) (high_mid + high) / total
    log_low_to_high: np.ndarray  # (F,) log10((sub+bass)/(high_mid+high))
    flux_full: np.ndarray  # (F,) Spectral Flux global
    onset_low: np.ndarray  # (F,) Onset Strength na banda grave (20-180 Hz)
    onset_high: np.ndarray  # (F,) Onset Strength médio-aguda (1800-11025 Hz)
    onset_peaks: np.ndarray  # (F,) 1.0 nos picos locais de onset, 0.0 fora
    centroid_hz: np.ndarray  # (F,)
    bandwidth_hz: np.ndarray  # (F,)
    rolloff_hz: np.ndarray  # (F,)
    flatness: np.ndarray  # (F,) 0..1
    contrast: np.ndarray  # (F, 6)
    mfcc: np.ndarray  # (F, 13)
    chroma: np.ndarray  # (F, 12)

    @property
    def n_frames(self) -> int:
        return int(self.times_s.size)

    @property
    def frame_rate(self) -> float:
        return float(self.sample_rate) / float(self.hop_length)


def _hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _build_mel_filterbank(
    sample_rate: int,
    n_fft: int,
    n_mels: int = 40,
    fmin: float = 20.0,
    fmax: float | None = None,
) -> np.ndarray:
    """Banco de filtros triangulares Mel normalizados por área (NumPy puro)."""
    nyq = sample_rate * 0.5
    hi = min(nyq, fmax if fmax is not None else nyq)
    mel_pts = np.linspace(_hz_to_mel(np.array([fmin]))[0], _hz_to_mel(np.array([hi]))[0], n_mels + 2)
    hz_pts = _mel_to_hz(mel_pts)
    fft_freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sample_rate))

    fb = np.zeros((n_mels, fft_freqs.size), dtype=np.float32)
    for m in range(n_mels):
        left, center, right = hz_pts[m], hz_pts[m + 1], hz_pts[m + 2]
        if right <= left:
            continue
        up = (fft_freqs - left) / max(center - left, 1e-6)
        down = (right - fft_freqs) / max(right - center, 1e-6)
        tri = np.maximum(0.0, np.minimum(up, down))
        # Normalização Slaney por largura da banda
        norm = 2.0 / max(right - left, 1e-6)
        fb[m] = (tri * norm).astype(np.float32)
    return fb


def _build_dct_matrix(n_inputs: int, n_outputs: int) -> np.ndarray:
    """Matriz ortonormal DCT-II (n_outputs, n_inputs) para cálculo de MFCC."""
    n = np.arange(n_inputs, dtype=np.float64)[None, :]
    k = np.arange(n_outputs, dtype=np.float64)[:, None]
    mat = np.cos(np.pi * k * (2.0 * n + 1.0) / (2.0 * n_inputs))
    mat *= np.sqrt(2.0 / n_inputs)
    mat[0, :] /= np.sqrt(2.0)
    return mat.astype(np.float32)


def _build_chroma_filterbank(sample_rate: int, n_fft: int) -> np.ndarray:
    """Mapeia bins FFT (65 Hz..2100 Hz) para as 12 classes de altura (C..B) com ponderação suave."""
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sample_rate))
    fb = np.zeros((12, freqs.size), dtype=np.float32)
    valid = (freqs >= 65.0) & (freqs <= 2100.0)
    if not np.any(valid):
        return fb

    idx = np.where(valid)[0]
    midi = 69.0 + 12.0 * np.log2(freqs[idx] / 440.0)
    for pc in range(12):
        # Distância circular em semitons para a classe de altura pc (C=0, C#=1, ..., B=11)
        dist = ((midi - pc + 6.0) % 12.0) - 6.0
        weights = np.exp(-0.5 * (dist / 0.38) ** 2)
        fb[pc, idx] = weights.astype(np.float32)

    row_sum = np.sum(fb, axis=1, keepdims=True)
    fb = np.divide(fb, np.maximum(row_sum, 1e-6))
    return fb


def _detect_onset_peaks(onset_env: np.ndarray, hop_sec: float) -> np.ndarray:
    """Localiza picos locais significativos de onset usando média móvel adaptativa."""
    n = onset_env.size
    if n < 5:
        return np.zeros(n, dtype=np.float32)

    # Janela local de ~0.35 s para limiar adaptativo
    radius = max(3, int(round(0.18 / max(hop_sec, 1e-4))))
    kernel = np.ones(2 * radius + 1, dtype=np.float32) / float(2 * radius + 1)
    local_mean = np.convolve(onset_env, kernel, mode="same")
    global_thresh = float(np.percentile(onset_env, 65)) * 0.5 + 1e-4

    peaks = np.zeros(n, dtype=np.float32)
    min_gap = max(2, int(round(0.06 / max(hop_sec, 1e-4))))  # refratário de 60 ms
    last_idx = -min_gap
    for i in range(1, n - 1):
        val = float(onset_env[i])
        if (
            val > float(onset_env[i - 1])
            and val >= float(onset_env[i + 1])
            and val > float(local_mean[i]) * 1.28 + global_thresh
            and (i - last_idx) >= min_gap
        ):
            peaks[i] = 1.0
            last_idx = i
    return peaks


def extract_multiresolution_features(
    views: AudioViews,
    *,
    long_fft: int = LONG_FFT_SIZE,
    short_fft: int = SHORT_FFT_SIZE,
    hop_length: int = HOP_LENGTH,
) -> FrameFeatures:
    """
    Extrai o conjunto completo de features por frame em NumPy puro (processamento em blocos).
    """
    y = views.mono_safe
    sr = int(views.sample_rate)
    n_samples = int(y.size)
    if n_samples < 64:
        raise ValueError("Sinal muito curto para extração espectral.")

    n_frames = max(1, 1 + (n_samples - 1) // hop_length)
    centers = np.arange(n_frames, dtype=np.int64) * hop_length
    times_s = centers.astype(np.float64) / float(sr)

    # --- 1. STFT Curta (transientes, RMS, Spectral Flux, Onsets) ---
    half_s = short_fft // 2
    y_pad_s = np.pad(y, (half_s, half_s))
    mid_pad_s = np.pad(views.mid, (half_s, half_s))
    side_pad_s = np.pad(views.side, (half_s, half_s))
    win_view_s = np.lib.stride_tricks.sliding_window_view(y_pad_s, short_fft)
    mid_view_s = np.lib.stride_tricks.sliding_window_view(mid_pad_s, short_fft)
    side_view_s = np.lib.stride_tricks.sliding_window_view(side_pad_s, short_fft)
    hann_s = np.hanning(short_fft).astype(np.float32)

    freqs_s = np.fft.rfftfreq(short_fft, d=1.0 / float(sr))
    mask_low_s = (freqs_s >= 20.0) & (freqs_s <= 180.0)
    mask_high_s = (freqs_s >= 1800.0) & (freqs_s <= sr * 0.5)

    rms = np.zeros(n_frames, dtype=np.float32)
    side_ratio = np.zeros(n_frames, dtype=np.float32)
    flux_full = np.zeros(n_frames, dtype=np.float32)
    onset_low = np.zeros(n_frames, dtype=np.float32)
    onset_high = np.zeros(n_frames, dtype=np.float32)

    prev_log_mag: np.ndarray | None = None
    for start in range(0, n_frames, CHUNK_FRAMES):
        end = min(n_frames, start + CHUNK_FRAMES)
        idx = centers[start:end]
        raw_frames = win_view_s[idx]
        rms[start:end] = np.sqrt(np.mean(raw_frames * raw_frames, axis=1))

        mid_rms = np.sqrt(np.mean(mid_view_s[idx] ** 2, axis=1))
        side_rms = np.sqrt(np.mean(side_view_s[idx] ** 2, axis=1))
        side_ratio[start:end] = side_rms / (mid_rms + side_rms + 1e-9)

        mag_s = np.abs(np.fft.rfft(raw_frames * hann_s, axis=1))
        log_mag = np.log1p(10.0 * mag_s)

        if prev_log_mag is None:
            shifted = np.vstack([log_mag[0:1], log_mag[:-1]])
        else:
            shifted = np.vstack([prev_log_mag[None, :], log_mag[:-1]])
        prev_log_mag = log_mag[-1].copy()

        diff = np.maximum(0.0, log_mag - shifted)
        flux_full[start:end] = np.mean(diff, axis=1)
        if np.any(mask_low_s):
            onset_low[start:end] = np.mean(diff[:, mask_low_s], axis=1)
        if np.any(mask_high_s):
            onset_high[start:end] = np.mean(diff[:, mask_high_s], axis=1)

    rms_db = (20.0 * np.log10(rms + 1e-9)).astype(np.float32)
    onset_peaks = _detect_onset_peaks(flux_full, float(hop_length) / float(sr))

    # --- 2. STFT Longa (6 bandas, Centroid, Bandwidth, Rolloff, Flatness, Contrast, MFCC, Chroma) ---
    half_l = long_fft // 2
    y_pad_l = np.pad(y, (half_l, half_l))
    win_view_l = np.lib.stride_tricks.sliding_window_view(y_pad_l, long_fft)
    hann_l = np.hanning(long_fft).astype(np.float32)
    hann_l_power_norm = float(np.sum(hann_l * hann_l)) + _EPS

    freqs_l = np.fft.rfftfreq(long_fft, d=1.0 / float(sr)).astype(np.float32)
    nyq = float(sr) * 0.5

    band_masks = []
    for i, (_name, lo, hi) in enumerate(SIX_BANDS_HZ):
        eff_hi = min(hi, nyq)
        if i == len(SIX_BANDS_HZ) - 1:
            band_masks.append((freqs_l >= lo) & (freqs_l <= eff_hi))
        else:
            band_masks.append((freqs_l >= lo) & (freqs_l < eff_hi))

    contrast_masks = []
    for i in range(len(_CONTRAST_EDGES_HZ) - 1):
        lo = _CONTRAST_EDGES_HZ[i]
        hi = min(_CONTRAST_EDGES_HZ[i + 1], nyq)
        contrast_masks.append((freqs_l >= lo) & (freqs_l <= hi))

    mel_fb = _build_mel_filterbank(sr, long_fft, n_mels=40, fmin=20.0, fmax=nyq)
    dct_mat = _build_dct_matrix(40, 13)
    chroma_fb = _build_chroma_filterbank(sr, long_fft)

    band_power = np.zeros((n_frames, len(SIX_BANDS_HZ)), dtype=np.float32)
    centroid_hz = np.zeros(n_frames, dtype=np.float32)
    bandwidth_hz = np.zeros(n_frames, dtype=np.float32)
    rolloff_hz = np.zeros(n_frames, dtype=np.float32)
    flatness = np.zeros(n_frames, dtype=np.float32)
    contrast = np.zeros((n_frames, len(contrast_masks)), dtype=np.float32)
    mfcc = np.zeros((n_frames, 13), dtype=np.float32)
    chroma = np.zeros((n_frames, 12), dtype=np.float32)

    valid_spec_mask = freqs_l >= 20.0
    freqs_valid = freqs_l[valid_spec_mask]

    for start in range(0, n_frames, CHUNK_FRAMES):
        end = min(n_frames, start + CHUNK_FRAMES)
        idx = centers[start:end]
        frames_l = win_view_l[idx] * hann_l
        spec = np.fft.rfft(frames_l, axis=1)
        mag = np.abs(spec).astype(np.float32)
        power = ((mag * mag) / hann_l_power_norm).astype(np.float32)

        # 6 bandas de potência
        for bi, mask in enumerate(band_masks):
            if np.any(mask):
                band_power[start:end, bi] = np.sum(power[:, mask], axis=1)

        # Centroid, Bandwidth, Rolloff (85%) e Flatness no espectro útil (>= 20 Hz)
        mag_v = mag[:, valid_spec_mask]
        mag_sum = np.sum(mag_v, axis=1) + _EPS
        cent = np.sum(mag_v * freqs_valid[None, :], axis=1) / mag_sum
        centroid_hz[start:end] = cent

        diff_f = freqs_valid[None, :] - cent[:, None]
        bandwidth_hz[start:end] = np.sqrt(np.sum(mag_v * (diff_f * diff_f), axis=1) / mag_sum)

        cum_mag = np.cumsum(mag_v, axis=1)
        thresh = 0.85 * cum_mag[:, -1:]
        roll_idx = np.argmax(cum_mag >= thresh, axis=1)
        rolloff_hz[start:end] = freqs_valid[roll_idx]

        geom = np.exp(np.mean(np.log(mag_v + 1e-9), axis=1))
        arith = np.mean(mag_v, axis=1) + 1e-9
        flatness[start:end] = np.clip(geom / arith, 0.0, 1.0)

        # Spectral Contrast (top 20% vs bottom 20% em log-magnitude por sub-banda)
        for ci, mask in enumerate(contrast_masks):
            if int(np.sum(mask)) < 3:
                continue
            sub_m = np.sort(mag[:, mask], axis=1)
            q = max(1, int(round(sub_m.shape[1] * 0.2)))
            valley = np.mean(sub_m[:, :q], axis=1)
            peak = np.mean(sub_m[:, -q:], axis=1)
            contrast[start:end, ci] = np.log10((peak + 1e-6) / (valley + 1e-6))

        # MFCC (40 Mel -> log -> DCT-II 13)
        mel_e = power @ mel_fb.T
        log_mel = np.log(mel_e + _EPS)
        mfcc[start:end] = log_mel @ dct_mat.T

        # Chroma (12 classes L2-normalizadas)
        ch_e = power @ chroma_fb.T
        ch_norm = np.linalg.norm(ch_e, axis=1, keepdims=True) + 1e-9
        chroma[start:end] = ch_e / ch_norm

    band_db = (10.0 * np.log10(band_power + _EPS)).astype(np.float32)
    total_power = np.sum(band_power, axis=1, keepdims=True) + _EPS
    band_ratios = (band_power / total_power).astype(np.float32)

    low_p = band_power[:, 0] + band_power[:, 1]
    high_p = band_power[:, 4] + band_power[:, 5]
    low_ratio = (low_p / total_power[:, 0]).astype(np.float32)
    high_ratio = (high_p / total_power[:, 0]).astype(np.float32)
    log_low_to_high = np.log10((low_p + _EPS) / (high_p + _EPS)).astype(np.float32)

    return FrameFeatures(
        sample_rate=sr,
        hop_length=int(hop_length),
        times_s=times_s,
        rms=rms,
        rms_db=rms_db,
        side_ratio=side_ratio,
        band_power=band_power,
        band_db=band_db,
        band_ratios=band_ratios,
        low_ratio=low_ratio,
        high_ratio=high_ratio,
        log_low_to_high=log_low_to_high,
        flux_full=flux_full,
        onset_low=onset_low,
        onset_high=onset_high,
        onset_peaks=onset_peaks,
        centroid_hz=centroid_hz,
        bandwidth_hz=bandwidth_hz,
        rolloff_hz=rolloff_hz,
        flatness=flatness,
        contrast=contrast,
        mfcc=mfcc,
        chroma=chroma,
    )
