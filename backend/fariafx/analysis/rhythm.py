"""
Motor rítmico, grade métrica (BPM/beats/downbeats) e agregação por compasso multi-escala.

Estratégia desenhada para o FariaFx (Seções 4.8, 5 e 7.6 da pesquisa):
- Usa o beatgrid do VirtualDJ/manual como prior forte quando presente, mantendo 1:1 com o palco
  ao vivo, mas mede confiança acústica da grade e sinaliza eventual ambiguidade de meia/dobra.
- Quando a faixa não possui BPM/beatgrid, estima BPM, fase de beat e downbeat por autocorrelação
  da curva de onset strength, preservando candidatos alternativos e confiança.
- Agrega features por compasso (bar) e em janelas de 1, 2, 4, 8 e 16 compassos, incluindo
  periodicidade de kick, inclinações (slopes), contrastes antes/depois e dois eixos separados:
  Energia vs. Tensão.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .features import FrameFeatures

_EPS = 1e-9


@dataclass(frozen=True)
class TempoInfo:
    """Metadados da grade métrica utilizada na análise."""

    bpm: float
    first_beat_ms: float
    meter: str
    confidence: float
    source: str  # "virtualdj_prior" | "dsp_estimated"
    candidates_bpm: List[float]
    half_double_warning: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bpm": round(self.bpm, 2),
            "first_beat_ms": round(self.first_beat_ms, 1),
            "meter": self.meter,
            "confidence": round(self.confidence, 3),
            "source": self.source,
            "candidates_bpm": [round(c, 2) for c in self.candidates_bpm],
            "half_double_warning": self.half_double_warning,
        }


@dataclass(frozen=True)
class BarFeatures:
    """Features agregadas por compasso (bar) e contexto multi-escala (1/2/4/8/16 compassos)."""

    tempo: TempoInfo
    n_bars: int
    bar_indices: np.ndarray  # (B,) índice musical do compasso (0 = Bar 1.1)
    start_beats: np.ndarray  # (B,) beat inicial (múltiplo de 4)
    start_s: np.ndarray  # (B,) instante inicial em segundos
    end_s: np.ndarray  # (B,) instante final em segundos
    rel_pos: np.ndarray  # (B,) posição relativa 0..1 na faixa

    # Features médias por compasso
    rms_db: np.ndarray  # (B,)
    band_db: np.ndarray  # (B, 6)
    band_ratios: np.ndarray  # (B, 6)
    low_ratio: np.ndarray  # (B,)
    high_ratio: np.ndarray  # (B,)
    log_low_to_high: np.ndarray  # (B,)
    flux_mean: np.ndarray  # (B,)
    flux_peak: np.ndarray  # (B,)
    onset_low: np.ndarray  # (B,)
    onset_high: np.ndarray  # (B,)
    onset_rate: np.ndarray  # (B,) picos de onset por segundo
    centroid_hz: np.ndarray  # (B,)
    rolloff_hz: np.ndarray  # (B,)
    flatness: np.ndarray  # (B,)
    contrast_mean: np.ndarray  # (B,)
    side_ratio: np.ndarray  # (B,)
    kick_periodicity: np.ndarray  # (B,) 0..1
    mfcc: np.ndarray  # (B, 13)
    chroma: np.ndarray  # (B, 12)

    # Normalizadas relativamente à própria faixa (0..1, imunes à masterização)
    rms_rel: np.ndarray  # (B,)
    low_rel: np.ndarray  # (B,)
    high_rel: np.ndarray  # (B,)
    centroid_rel: np.ndarray  # (B,)
    flatness_rel: np.ndarray  # (B,)
    onset_rate_rel: np.ndarray  # (B,)
    onset_high_rel: np.ndarray  # (B,)

    # Eixos perceptuais distintos (Seção 7.6)
    energy: np.ndarray  # (B,) 0..1
    tension: np.ndarray  # (B,) 0..1

    # Contexto multi-escala (inclinações e contrastes antes/depois na fronteira do compasso)
    slope_4b_energy: np.ndarray
    slope_8b_energy: np.ndarray
    slope_4b_low: np.ndarray
    slope_8b_low: np.ndarray
    slope_4b_high: np.ndarray
    slope_8b_high: np.ndarray
    slope_4b_centroid: np.ndarray
    slope_8b_centroid: np.ndarray
    slope_4b_onset_high: np.ndarray
    slope_8b_onset_high: np.ndarray
    slope_4b_flatness: np.ndarray

    delta_low_4b: np.ndarray  # mean[i:i+4] - mean[i-4:i]
    delta_low_8b: np.ndarray
    delta_rms_4b: np.ndarray
    delta_rms_8b: np.ndarray
    delta_kick_4b: np.ndarray
    delta_kick_8b: np.ndarray
    delta_onset_4b: np.ndarray
    delta_low_ratio_4b: np.ndarray
    pre_bar_dip: np.ndarray  # (B,) indica corte/silêncio breve 1-2 beats antes do compasso i


def robust_track_norm(values: np.ndarray, p_low: float = 10.0, p_high: float = 95.0) -> np.ndarray:
    """Normaliza uma série por percentis da própria faixa (Seção 8.1 e 13.2 — imune a loudness)."""
    arr = np.asarray(values, dtype=np.float32)
    if arr.size == 0:
        return arr
    lo = float(np.percentile(arr, p_low))
    hi = float(np.percentile(arr, p_high))
    if hi - lo <= 1e-6:
        return np.full_like(arr, 0.5, dtype=np.float32)
    return np.clip((arr - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def _estimate_bpm_autocorr(ff: FrameFeatures) -> Tuple[float, float, List[float]]:
    """Estima BPM por autocorrelação da curva de onset (global + grave) com prior suave para EDM."""
    env = ff.flux_full + 0.85 * ff.onset_low
    n = env.size
    fps = ff.frame_rate
    if n < int(fps * 6):
        return 128.0, 0.25, [128.0]

    env = env - float(np.mean(env))
    if float(np.std(env)) < 1e-6:
        return 128.0, 0.15, [128.0]

    # Autocorrelação rápida via FFT
    n_fft = 1 << int(math.ceil(math.log2(2 * n)))
    spec = np.fft.rfft(env, n=n_fft)
    ac = np.fft.irfft(spec * np.conj(spec), n=n_fft)[:n]
    ac = ac / (float(ac[0]) + _EPS)

    min_bpm, max_bpm = 65.0, 185.0
    min_lag = max(2, int(round(fps * 60.0 / max_bpm)))
    max_lag = min(n // 2, int(round(fps * 60.0 / min_bpm)))
    if max_lag <= min_lag + 2:
        return 128.0, 0.2, [128.0]

    lags = np.arange(min_lag, max_lag + 1)
    bpms = 60.0 * fps / lags.astype(np.float64)

    # Prior log-normal suave centrado em 128 BPM (não impede 90 ou 174 BPM quando fortes)
    prior = np.exp(-0.5 * (np.log(bpms / 128.0) / 0.38) ** 2)
    # Reforço harmônico (1x beat + 2x beat + 4x beat)
    scores = np.zeros_like(bpms)
    for idx, lag in enumerate(lags):
        s = float(ac[lag])
        if 2 * lag < n:
            s += 0.5 * float(ac[2 * lag])
        if 4 * lag < n:
            s += 0.25 * float(ac[4 * lag])
        scores[idx] = max(0.0, s) * float(prior[idx])

    best_pos = int(np.argmax(scores))
    best_lag = int(lags[best_pos])
    # Refinamento parabólico no pico de autocorrelação
    if 1 <= best_pos < lags.size - 1:
        y0, y1, y2 = scores[best_pos - 1], scores[best_pos], scores[best_pos + 1]
        denom = (y0 - 2.0 * y1 + y2)
        shift = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-9 else 0.0
        shift = float(np.clip(shift, -0.5, 0.5))
        refined_lag = best_lag + shift
    else:
        refined_lag = float(best_lag)

    best_bpm = round(60.0 * fps / max(refined_lag, 1.0), 2)
    # Candidatos alternativos (incluindo picos distintos + meia/dobra)
    order = np.argsort(scores)[::-1]
    cands: List[float] = [best_bpm]
    for oi in order:
        cand_bpm = round(float(bpms[oi]), 2)
        if all(abs(cand_bpm - c) >= 4.0 for c in cands):
            cands.append(cand_bpm)
        if len(cands) >= 3:
            break

    peak_val = float(scores[best_pos])
    med_val = float(np.median(scores)) + 1e-6
    conf = float(np.clip((peak_val / med_val - 1.0) / 5.0, 0.15, 0.95))
    return best_bpm, conf, cands


def _estimate_first_beat_ms(ff: FrameFeatures, bpm: float) -> float:
    """Estima fase de beat e downbeat (Bar 1.1) maximizando energia de onset nos beats 1..4."""
    fps = ff.frame_rate
    beat_frames = (60.0 / bpm) * fps
    if beat_frames < 2.0 or ff.n_frames < int(beat_frames * 8):
        return 0.0

    env = ff.onset_low * 1.2 + ff.flux_full * 0.6
    steps = max(8, int(round(beat_frames)))
    best_phase = 0.0
    best_score = -1.0
    for k in range(steps):
        phase = (k / float(steps)) * beat_frames
        grid = np.arange(phase, ff.n_frames, beat_frames)
        idx = np.clip(np.round(grid).astype(np.int64), 0, ff.n_frames - 1)
        score = float(np.mean(env[idx]))
        if score > best_score:
            best_score = score
            best_phase = phase

    # Escolhe qual dos 4 beats tem acento mais forte para downbeat
    bar_frames = 4.0 * beat_frames
    accent_env = ff.onset_low + 0.5 * ff.flux_full + 0.3 * np.maximum(0.0, np.diff(ff.rms, prepend=ff.rms[0]))
    best_downbeat_offset = 0
    best_db_score = -1.0
    for b in range(4):
        grid = np.arange(best_phase + b * beat_frames, ff.n_frames, bar_frames)
        idx = np.clip(np.round(grid).astype(np.int64), 0, ff.n_frames - 1)
        if idx.size == 0:
            continue
        sc = float(np.mean(accent_env[idx]))
        if sc > best_db_score:
            best_db_score = sc
            best_downbeat_offset = b

    first_frame = best_phase + best_downbeat_offset * beat_frames
    return round((first_frame / fps) * 1000.0, 1)


def _measure_grid_alignment(ff: FrameFeatures, bpm: float, first_beat_ms: float) -> Tuple[float, bool]:
    """Mede quão bem os picos de onset_low batem com a grade e checa suspeita de meia/dobra."""
    fps = ff.frame_rate
    beat_sec = 60.0 / max(bpm, 30.0)
    env = ff.onset_low + 0.5 * ff.flux_full
    if ff.n_frames < 32 or float(np.max(env)) <= 1e-6:
        return 0.3, False

    t0 = first_beat_ms / 1000.0
    dur = float(ff.times_s[-1])
    n_start = int(math.ceil(-t0 / beat_sec))
    n_end = int(math.floor((dur - t0) / beat_sec))
    if n_end - n_start < 4:
        return 0.4, False

    beat_times = t0 + np.arange(n_start, n_end + 1) * beat_sec
    on_idx = np.clip(np.round(beat_times * fps).astype(np.int64), 0, ff.n_frames - 1)
    off_idx = np.clip(np.round((beat_times + 0.5 * beat_sec) * fps).astype(np.int64), 0, ff.n_frames - 1)

    # Janela tolerante de ±1 frame (~23 ms) em torno da batida
    on_vals = np.maximum.reduce([
        env[np.clip(on_idx - 1, 0, ff.n_frames - 1)],
        env[on_idx],
        env[np.clip(on_idx + 1, 0, ff.n_frames - 1)],
    ])
    off_vals = env[off_idx]
    ratio = float(np.mean(on_vals)) / (float(np.mean(off_vals)) + 1e-6)
    conf = float(np.clip((ratio - 0.85) / 1.4, 0.25, 0.98))

    # Verificação de meia/dobra (Seção 5.5): se 2x BPM tiver muito mais energia nos contra-tempos
    half_double_warn = bool((bpm < 88.0 and ratio < 1.15) or (bpm > 175.0 and ratio < 1.15))
    return conf, half_double_warn


def resolve_tempo_grid(
    ff: FrameFeatures,
    *,
    prior_bpm: float = 0.0,
    prior_first_beat_ms: float = 0.0,
) -> TempoInfo:
    """Resolve a grade métrica: prioriza VirtualDJ/manual se válido, ou estima por DSP."""
    est_bpm, est_conf, cands = _estimate_bpm_autocorr(ff)

    if prior_bpm and 40.0 <= float(prior_bpm) <= 240.0:
        bpm = float(prior_bpm)
        fb_ms = float(prior_first_beat_ms)
        align_conf, hd_warn = _measure_grid_alignment(ff, bpm, fb_ms)
        # Verifica também se o estimador DSP divergiu exatamente por fator 2x / 0.5x
        if abs(est_bpm - bpm * 2.0) <= 3.0 or abs(est_bpm - bpm * 0.5) <= 2.0:
            hd_warn = True
        all_cands = [round(bpm, 2)] + [c for c in cands if abs(c - bpm) >= 3.0][:2]
        return TempoInfo(
            bpm=bpm,
            first_beat_ms=fb_ms,
            meter="4/4",
            confidence=max(align_conf, 0.55),  # Prior do VirtualDJ já traz forte confiabilidade métrica
            source="virtualdj_prior",
            candidates_bpm=all_cands,
            half_double_warning=hd_warn,
        )

    fb_ms = _estimate_first_beat_ms(ff, est_bpm)
    align_conf, hd_warn = _measure_grid_alignment(ff, est_bpm, fb_ms)
    combined_conf = float(np.clip(0.55 * est_conf + 0.45 * align_conf, 0.15, 0.95))
    return TempoInfo(
        bpm=est_bpm,
        first_beat_ms=fb_ms,
        meter="4/4",
        confidence=combined_conf,
        source="dsp_estimated",
        candidates_bpm=cands,
        half_double_warning=hd_warn,
    )


def _trailing_slope(arr: np.ndarray, window: int) -> np.ndarray:
    """Inclinação linear por mínimos quadrados nos `window` compassos encerrando em i."""
    n = arr.size
    out = np.zeros(n, dtype=np.float32)
    if n < 2 or window < 2:
        return out
    x_full = np.arange(window, dtype=np.float64)
    x_full -= np.mean(x_full)
    denom_full = float(np.sum(x_full * x_full)) + _EPS
    for i in range(1, n):
        start = max(0, i - window + 1)
        seg = arr[start : i + 1].astype(np.float64)
        m = seg.size
        if m == window:
            out[i] = float(np.dot(x_full, seg) / denom_full) * window
        elif m >= 2:
            x = np.arange(m, dtype=np.float64)
            x -= np.mean(x)
            out[i] = float(np.dot(x, seg) / (float(np.sum(x * x)) + _EPS)) * m
    return out


def _boundary_contrast(arr: np.ndarray, window: int) -> np.ndarray:
    """Contraste mean(arr[i : i+W]) - mean(arr[i-W : i]) na fronteira de entrada do compasso i."""
    n = arr.size
    out = np.zeros(n, dtype=np.float32)
    for i in range(n):
        prev_slice = arr[max(0, i - window) : i]
        next_slice = arr[i : min(n, i + window)]
        if prev_slice.size > 0 and next_slice.size > 0:
            out[i] = float(np.mean(next_slice) - np.mean(prev_slice))
    return out


def _bar_kick_periodicity(
    onset_low: np.ndarray,
    low_ratio: np.ndarray,
    i0: int,
    i1: int,
    lag_1beat: int,
    lag_2beat: int,
) -> float:
    """Mede periodicidade consistente de kick dentro do compasso usando autocorrelação da banda grave."""
    n = onset_low.size
    # Estende um pouco a janela para 2 compassos centrados para estabilidade estatística
    pad = max(lag_1beat, (i1 - i0) // 2)
    a = max(0, i0 - pad // 2)
    b = min(n, i1 + pad // 2)
    seg = onset_low[a:b]
    if seg.size <= lag_1beat + 3:
        return 0.0

    # Gate pela presença real de graves (evita ruído baixo gerar autocorrelação falsa)
    bar_low_share = float(np.mean(low_ratio[i0:i1])) if i1 > i0 else 0.0
    if bar_low_share < 0.08:
        return 0.0

    z = seg - float(np.mean(seg))
    energy = float(np.dot(z, z))
    if energy <= 1e-8:
        return 0.0

    ac1 = float(np.dot(z[:-lag_1beat], z[lag_1beat:])) / (
        float(np.sqrt(np.dot(z[:-lag_1beat], z[:-lag_1beat]) * np.dot(z[lag_1beat:], z[lag_1beat:]))) + _EPS
    )
    ac2 = 0.0
    if seg.size > lag_2beat + 3:
        ac2 = float(np.dot(z[:-lag_2beat], z[lag_2beat:])) / (
            float(np.sqrt(np.dot(z[:-lag_2beat], z[:-lag_2beat]) * np.dot(z[lag_2beat:], z[lag_2beat:]))) + _EPS
        )

    # Também mede nitidez de pulso (pico vs média de onset_low no compasso)
    bar_seg = onset_low[i0:i1]
    pulse_sharpness = float(np.max(bar_seg) / (np.mean(bar_seg) + 1e-6)) if bar_seg.size else 0.0
    sharp_factor = float(np.clip((pulse_sharpness - 1.5) / 3.0, 0.0, 1.0))

    raw_per = max(0.0, max(ac1, 0.78 * ac2))
    low_gate = float(np.clip((bar_low_share - 0.08) / 0.28, 0.0, 1.0))
    return float(np.clip((0.65 * raw_per + 0.35 * sharp_factor) * low_gate, 0.0, 1.0))


def aggregate_by_bar(
    ff: FrameFeatures,
    tempo: TempoInfo,
) -> BarFeatures:
    """Agrega as features por frame em compassos 4/4 + contexto multi-escala e eixos Energia/Tensão."""
    dur_s = float(ff.times_s[-1]) + (float(ff.hop_length) / float(ff.sample_rate))
    beat_sec = 60.0 / max(tempo.bpm, 30.0)
    bar_sec = 4.0 * beat_sec
    first_beat_s = tempo.first_beat_ms / 1000.0

    # Inclui compassos negativos se houver intro antes do Bar 1.1
    first_bar_idx = int(math.floor((0.0 - first_beat_s) / bar_sec))
    last_bar_idx = int(math.ceil((dur_s - first_beat_s) / bar_sec))
    if last_bar_idx <= first_bar_idx:
        last_bar_idx = first_bar_idx + 1

    bar_indices = np.arange(first_bar_idx, last_bar_idx, dtype=np.int32)
    start_beats = (bar_indices * 4).astype(np.float32)
    raw_start_s = first_beat_s + bar_indices.astype(np.float64) * bar_sec
    raw_end_s = raw_start_s + bar_sec

    # Filtra compassos inteiramente fora do áudio
    valid_mask = (raw_end_s > 0.15) & (raw_start_s < dur_s - 0.10)
    bar_indices = bar_indices[valid_mask]
    start_beats = start_beats[valid_mask]
    start_s = np.clip(raw_start_s[valid_mask], 0.0, dur_s)
    end_s = np.clip(raw_end_s[valid_mask], 0.0, dur_s)
    n_bars = int(bar_indices.size)
    if n_bars == 0:
        raise ValueError("Duração insuficiente para agregar compassos.")

    fps = ff.frame_rate
    lag_1beat = max(2, int(round(beat_sec * fps)))
    lag_2beat = max(4, int(round(2.0 * beat_sec * fps)))

    rms_db = np.zeros(n_bars, dtype=np.float32)
    band_db = np.zeros((n_bars, 6), dtype=np.float32)
    band_ratios = np.zeros((n_bars, 6), dtype=np.float32)
    low_ratio = np.zeros(n_bars, dtype=np.float32)
    high_ratio = np.zeros(n_bars, dtype=np.float32)
    log_low_to_high = np.zeros(n_bars, dtype=np.float32)
    flux_mean = np.zeros(n_bars, dtype=np.float32)
    flux_peak = np.zeros(n_bars, dtype=np.float32)
    onset_low = np.zeros(n_bars, dtype=np.float32)
    onset_high = np.zeros(n_bars, dtype=np.float32)
    onset_rate = np.zeros(n_bars, dtype=np.float32)
    centroid_hz = np.zeros(n_bars, dtype=np.float32)
    rolloff_hz = np.zeros(n_bars, dtype=np.float32)
    flatness = np.zeros(n_bars, dtype=np.float32)
    contrast_mean = np.zeros(n_bars, dtype=np.float32)
    side_ratio = np.zeros(n_bars, dtype=np.float32)
    kick_periodicity = np.zeros(n_bars, dtype=np.float32)
    mfcc = np.zeros((n_bars, 13), dtype=np.float32)
    chroma = np.zeros((n_bars, 12), dtype=np.float32)
    pre_bar_dip = np.zeros(n_bars, dtype=np.float32)

    for i in range(n_bars):
        i0 = max(0, min(ff.n_frames - 1, int(round(start_s[i] * fps))))
        i1 = max(i0 + 1, min(ff.n_frames, int(round(end_s[i] * fps))))
        dur_bar = max(0.05, float(end_s[i] - start_s[i]))

        rms_db[i] = float(np.mean(ff.rms_db[i0:i1]))
        band_db[i] = np.mean(ff.band_db[i0:i1], axis=0)
        band_ratios[i] = np.mean(ff.band_ratios[i0:i1], axis=0)
        low_ratio[i] = float(np.mean(ff.low_ratio[i0:i1]))
        high_ratio[i] = float(np.mean(ff.high_ratio[i0:i1]))
        log_low_to_high[i] = float(np.mean(ff.log_low_to_high[i0:i1]))
        flux_mean[i] = float(np.mean(ff.flux_full[i0:i1]))
        flux_peak[i] = float(np.max(ff.flux_full[i0:i1]))
        onset_low[i] = float(np.mean(ff.onset_low[i0:i1]))
        onset_high[i] = float(np.mean(ff.onset_high[i0:i1]))
        onset_rate[i] = float(np.sum(ff.onset_peaks[i0:i1])) / dur_bar
        centroid_hz[i] = float(np.mean(ff.centroid_hz[i0:i1]))
        rolloff_hz[i] = float(np.mean(ff.rolloff_hz[i0:i1]))
        flatness[i] = float(np.mean(ff.flatness[i0:i1]))
        contrast_mean[i] = float(np.mean(ff.contrast[i0:i1]))
        side_ratio[i] = float(np.mean(ff.side_ratio[i0:i1]))
        kick_periodicity[i] = _bar_kick_periodicity(
            ff.onset_low, ff.low_ratio, i0, i1, lag_1beat, lag_2beat
        )
        mfcc[i] = np.mean(ff.mfcc[i0:i1], axis=0)
        ch_m = np.mean(ff.chroma[i0:i1], axis=0)
        chroma[i] = ch_m / (float(np.linalg.norm(ch_m)) + _EPS)

        # Detector de cut / silêncio breve (últimas 1.5 batidas antes da entrada do compasso i)
        if i >= 1:
            cut_frames = max(3, int(round(1.5 * beat_sec * fps)))
            ctx_frames = max(cut_frames * 2, int(round(bar_sec * fps)))
            c0 = max(0, i0 - cut_frames)
            ctx0 = max(0, i0 - ctx_frames)
            if i0 > c0 and i0 > ctx0:
                rms_cut = float(np.mean(ff.rms[c0:i0]))
                rms_after = float(np.mean(ff.rms[i0 : min(ff.n_frames, i0 + cut_frames)]))
                rms_prev = float(np.mean(ff.rms[ctx0:c0])) if c0 > ctx0 else rms_after
                ref = max(rms_after, rms_prev, 1e-5)
                dip = max(0.0, 1.0 - (rms_cut / ref))
                # Só considera dip relevante se depois o sinal volta com força
                if rms_after > rms_cut * 1.35:
                    pre_bar_dip[i] = float(np.clip(dip, 0.0, 1.0))

    rel_pos = np.clip((0.5 * (start_s + end_s)) / max(dur_s, 1.0), 0.0, 1.0).astype(np.float32)

    # Normalização robusta relativa à faixa (0..1)
    low_db_combined = 0.45 * band_db[:, 0] + 0.55 * band_db[:, 1]
    high_db_combined = 0.55 * band_db[:, 4] + 0.45 * band_db[:, 5]

    rms_rel = robust_track_norm(rms_db, 10.0, 95.0)
    low_rel = robust_track_norm(low_db_combined, 10.0, 95.0)
    high_rel = robust_track_norm(high_db_combined, 10.0, 95.0)
    centroid_rel = robust_track_norm(centroid_hz, 10.0, 95.0)
    flatness_rel = robust_track_norm(flatness, 10.0, 95.0)
    onset_rate_rel = robust_track_norm(onset_rate, 10.0, 95.0)
    onset_high_rel = robust_track_norm(onset_high, 10.0, 95.0)
    low_ratio_rel = robust_track_norm(low_ratio, 10.0, 95.0)

    # Inclinações temporais em 4 e 8 compassos
    slope_4b_low = _trailing_slope(low_rel, 4)
    slope_8b_low = _trailing_slope(low_rel, 8)
    slope_4b_high = _trailing_slope(high_rel, 4)
    slope_8b_high = _trailing_slope(high_rel, 8)
    slope_4b_centroid = _trailing_slope(centroid_rel, 4)
    slope_8b_centroid = _trailing_slope(centroid_rel, 8)
    slope_4b_onset_high = _trailing_slope(onset_high_rel, 4)
    slope_8b_onset_high = _trailing_slope(onset_high_rel, 8)
    slope_4b_flatness = _trailing_slope(flatness_rel, 4)

    # Eixo 1: Energia (magnitude acústica + peso de graves + groove/kick)
    energy = np.clip(
        0.34 * rms_rel + 0.36 * low_rel + 0.18 * kick_periodicity + 0.12 * onset_rate_rel,
        0.0,
        1.0,
    ).astype(np.float32)

    slope_4b_energy = _trailing_slope(energy, 4)
    slope_8b_energy = _trailing_slope(energy, 8)

    # Eixo 2: Tensão (cresce em risers, snare rolls, filtros abrindo e retirada de graves com áudio ativo)
    rising_bright = np.clip(0.5 * np.maximum(0.0, slope_4b_centroid) + 0.5 * np.maximum(0.0, slope_8b_centroid), 0.0, 1.0)
    rising_snare = np.clip(0.5 * np.maximum(0.0, slope_4b_onset_high) + 0.5 * np.maximum(0.0, slope_8b_onset_high), 0.0, 1.0)
    rising_noise = np.clip(np.maximum(0.0, slope_4b_flatness), 0.0, 1.0)
    bass_withheld = np.clip((1.0 - low_ratio_rel) * np.clip(rms_rel * 1.4, 0.0, 1.0), 0.0, 1.0)

    tension = np.clip(
        0.24 * rising_bright
        + 0.24 * rising_snare
        + 0.14 * rising_noise
        + 0.18 * (0.5 * centroid_rel + 0.5 * flatness_rel)
        + 0.20 * bass_withheld,
        0.0,
        1.0,
    ).astype(np.float32)

    # Contrastes antes/depois nas fronteiras dos compassos (4 e 8 compassos)
    delta_low_4b = _boundary_contrast(low_rel, 4)
    delta_low_8b = _boundary_contrast(low_rel, 8)
    delta_rms_4b = _boundary_contrast(rms_rel, 4)
    delta_rms_8b = _boundary_contrast(rms_rel, 8)
    delta_kick_4b = _boundary_contrast(kick_periodicity, 4)
    delta_kick_8b = _boundary_contrast(kick_periodicity, 8)
    delta_onset_4b = _boundary_contrast(onset_rate_rel, 4)
    delta_low_ratio_4b = _boundary_contrast(low_ratio_rel, 4)

    return BarFeatures(
        tempo=tempo,
        n_bars=n_bars,
        bar_indices=bar_indices,
        start_beats=start_beats,
        start_s=start_s.astype(np.float64),
        end_s=end_s.astype(np.float64),
        rel_pos=rel_pos,
        rms_db=rms_db,
        band_db=band_db,
        band_ratios=band_ratios,
        low_ratio=low_ratio,
        high_ratio=high_ratio,
        log_low_to_high=log_low_to_high,
        flux_mean=flux_mean,
        flux_peak=flux_peak,
        onset_low=onset_low,
        onset_high=onset_high,
        onset_rate=onset_rate,
        centroid_hz=centroid_hz,
        rolloff_hz=rolloff_hz,
        flatness=flatness,
        contrast_mean=contrast_mean,
        side_ratio=side_ratio,
        kick_periodicity=kick_periodicity,
        mfcc=mfcc,
        chroma=chroma,
        rms_rel=rms_rel,
        low_rel=low_rel,
        high_rel=high_rel,
        centroid_rel=centroid_rel,
        flatness_rel=flatness_rel,
        onset_rate_rel=onset_rate_rel,
        onset_high_rel=onset_high_rel,
        energy=energy,
        tension=tension,
        slope_4b_energy=slope_4b_energy,
        slope_8b_energy=slope_8b_energy,
        slope_4b_low=slope_4b_low,
        slope_8b_low=slope_8b_low,
        slope_4b_high=slope_4b_high,
        slope_8b_high=slope_8b_high,
        slope_4b_centroid=slope_4b_centroid,
        slope_8b_centroid=slope_8b_centroid,
        slope_4b_onset_high=slope_4b_onset_high,
        slope_8b_onset_high=slope_8b_onset_high,
        slope_4b_flatness=slope_4b_flatness,
        delta_low_4b=delta_low_4b,
        delta_low_8b=delta_low_8b,
        delta_rms_4b=delta_rms_4b,
        delta_rms_8b=delta_rms_8b,
        delta_kick_4b=delta_kick_4b,
        delta_kick_8b=delta_kick_8b,
        delta_onset_4b=delta_onset_4b,
        delta_low_ratio_4b=delta_low_ratio_4b,
        pre_bar_dip=pre_bar_dip,
    )
