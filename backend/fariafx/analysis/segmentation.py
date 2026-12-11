"""
Segmentação estrutural por Self-Similarity Matrix (SSM), Foote Checkerboard Novelty e Recorrência.

Implementa o Capítulo 6 e Seção 10.3 da pesquisa em NumPy puro:
- SSM multi-canal por compasso: S = α·S_timbre + β·S_rhythm + γ·S_bands + δ·S_chroma
  (pesos explícitos e configuráveis para testes de ablação).
- Kernel checkerboard gaussiano de Foote (2000) em duas escalas (L=4 e L=8 compassos).
- Distância de mudança de distribuição (change-point detection) antes/depois.
- Índice de recorrência fora da diagonal para identificar retorno do Core/Drop principal.
- Pós-processamento de boundaries com prior suave de frase musical (nunca snap rígido).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from .rhythm import BarFeatures, robust_track_norm

_EPS = 1e-9

DEFAULT_SSM_WEIGHTS: Dict[str, float] = {
    "timbre": 0.30,
    "rhythm": 0.30,
    "bands": 0.28,
    "chroma": 0.12,
}


@dataclass(frozen=True)
class SegmentationResult:
    """Saída intermediária auditável da etapa de segmentação (Seção 1.3 e 6)."""

    ssm: np.ndarray  # (B, B) similaridade combinada 0..1
    novelty_short: np.ndarray  # (B,) Foote L=4 compassos (normalizada 0..1)
    novelty_macro: np.ndarray  # (B,) Foote L=8 compassos (normalizada 0..1)
    change_dist: np.ndarray  # (B,) mudança de distribuição local (0..1)
    novelty: np.ndarray  # (B,) curva combinada de novidade 0..1
    recurrence: np.ndarray  # (B,) força de repetição distante na faixa 0..1
    boundary_bars: List[int]  # índices de compasso candidatos a fronteira
    boundary_scores: List[float]


def _zscore_cols(mat: np.ndarray) -> np.ndarray:
    arr = np.asarray(mat, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr[:, None]
    mean = np.mean(arr, axis=0, keepdims=True)
    std = np.std(arr, axis=0, keepdims=True)
    return np.where(std > 1e-6, (arr - mean) / (std + _EPS), 0.0).astype(np.float32)


def _cosine_ssm(mat: np.ndarray) -> np.ndarray:
    """Calcula matriz de similaridade de cosseno mapeada para [0, 1]."""
    arr = np.asarray(mat, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    valid = norms[:, 0] > 1e-6
    unit = np.zeros_like(arr, dtype=np.float32)
    unit[valid] = arr[valid] / norms[valid]
    sim = unit @ unit.T
    sim = np.clip(0.5 * (sim + 1.0), 0.0, 1.0)
    np.fill_diagonal(sim, 1.0)
    return sim.astype(np.float32)


def _checkerboard_kernel(half_size: int) -> np.ndarray:
    """Kernel checkerboard gaussiano (2L x 2L) conforme Foote (2000)."""
    L = max(2, int(half_size))
    size = 2 * L
    coords = (np.arange(size, dtype=np.float32) - (L - 0.5)) / float(L)
    gx, gy = np.meshgrid(coords, coords)
    gauss = np.exp(-0.5 * (gx * gx + gy * gy) / (0.55 * 0.55))

    sign = np.ones((size, size), dtype=np.float32)
    sign[:L, L:] = -1.0
    sign[L:, :L] = -1.0
    kernel = sign * gauss
    # Normalização para resposta comparável entre escalas
    norm = float(np.sum(np.abs(kernel))) + _EPS
    return (kernel / norm).astype(np.float32)


def _foote_novelty(ssm: np.ndarray, half_size: int) -> np.ndarray:
    """Desliza o kernel checkerboard ao longo da diagonal principal da SSM."""
    n = int(ssm.shape[0])
    out = np.zeros(n, dtype=np.float32)
    if n < 4:
        return out

    L = min(max(2, int(half_size)), max(2, n // 3))
    kernel = _checkerboard_kernel(L)
    padded = np.pad(ssm, ((L, L), (L, L)), mode="edge")
    for i in range(n):
        patch = padded[i : i + 2 * L, i : i + 2 * L]
        out[i] = max(0.0, float(np.sum(patch * kernel)))
    return robust_track_norm(out, 5.0, 98.0)


def _distribution_change_curve(bars: BarFeatures, window: int = 4) -> np.ndarray:
    """Change-point detection comparando vetor médio + dispersão de features antes vs. depois."""
    n = bars.n_bars
    out = np.zeros(n, dtype=np.float32)
    if n < 4:
        return out

    w = min(max(2, int(window)), max(2, n // 4))
    feat = np.column_stack(
        [
            bars.rms_rel,
            bars.low_rel,
            bars.high_rel,
            bars.kick_periodicity,
            bars.onset_rate_rel,
            bars.centroid_rel,
            bars.flatness_rel,
            bars.band_ratios,
        ]
    ).astype(np.float32)
    feat_z = _zscore_cols(feat)

    for i in range(1, n):
        a = feat_z[max(0, i - w) : i]
        b = feat_z[i : min(n, i + w)]
        if a.shape[0] == 0 or b.shape[0] == 0:
            continue
        mean_dist = float(np.linalg.norm(np.mean(b, axis=0) - np.mean(a, axis=0)))
        std_dist = float(np.linalg.norm(np.std(b, axis=0) - np.std(a, axis=0)))
        out[i] = mean_dist + 0.35 * std_dist
    return robust_track_norm(out, 5.0, 98.0)


def _compute_recurrence(ssm: np.ndarray, min_lag: int = 12, stripe_len: int = 4) -> np.ndarray:
    """
    Mede recorrência estrutural fora da diagonal (blocos semelhantes a >= min_lag compassos).
    Ajuda a reconhecer que o 2º Core retorna ao material rítmico/tímbrico do 1º Core.
    """
    n = int(ssm.shape[0])
    rec = np.zeros(n, dtype=np.float32)
    if n < min_lag + stripe_len + 1:
        return rec

    s_len = min(stripe_len, max(1, n // 8))
    # Média ao longo de pequenas diagonais de comprimento s_len para filtrar coincidências de 1 compasso
    stripe_ssm = np.zeros((n, n), dtype=np.float32)
    for k in range(s_len):
        end = n - k
        stripe_ssm[:end, :end] += ssm[k:n, k:n]
    stripe_ssm /= float(s_len)

    idx = np.arange(n)
    far_mask = np.abs(idx[:, None] - idx[None, :]) >= min_lag
    masked = np.where(far_mask, stripe_ssm, 0.0)
    # Média dos 3 melhores retornos distantes para robustez
    k_top = min(3, max(1, n - min_lag))
    part = np.sort(masked, axis=1)[:, -k_top:]
    rec = np.mean(part, axis=1).astype(np.float32)
    return robust_track_norm(rec, 15.0, 96.0)


def compute_segmentation(
    bars: BarFeatures,
    *,
    weights: Optional[Dict[str, float]] = None,
) -> SegmentationResult:
    """Calcula SSM multi-canal, Foote Novelty multi-escala, recorrência e boundaries candidatos."""
    w = dict(DEFAULT_SSM_WEIGHTS)
    if weights:
        w.update(weights)
    w_sum = sum(max(0.0, float(v)) for v in w.values()) + _EPS

    n = bars.n_bars
    if n < 3:
        eye = np.eye(max(1, n), dtype=np.float32)
        zeros = np.zeros(n, dtype=np.float32)
        return SegmentationResult(
            ssm=eye,
            novelty_short=zeros,
            novelty_macro=zeros,
            change_dist=zeros,
            novelty=zeros,
            recurrence=zeros,
            boundary_bars=[],
            boundary_scores=[],
        )

    # 4 representações distintas para fusão (Seção 6.1 e 10.3)
    timbre_mat = _zscore_cols(
        np.column_stack([bars.mfcc[:, 1:], bars.centroid_rel, bars.flatness_rel, bars.contrast_mean])
    )
    rhythm_mat = _zscore_cols(
        np.column_stack([bars.kick_periodicity, bars.onset_rate_rel, bars.onset_high_rel, bars.flux_mean])
    )
    bands_mat = _zscore_cols(
        np.column_stack([bars.band_ratios, bars.low_rel, bars.high_rel, bars.rms_rel])
    )
    chroma_mat = bars.chroma

    s_timbre = _cosine_ssm(timbre_mat)
    s_rhythm = _cosine_ssm(rhythm_mat)
    s_bands = _cosine_ssm(bands_mat)
    s_chroma = _cosine_ssm(chroma_mat)

    ssm = (
        max(0.0, float(w.get("timbre", 0.3))) * s_timbre
        + max(0.0, float(w.get("rhythm", 0.3))) * s_rhythm
        + max(0.0, float(w.get("bands", 0.28))) * s_bands
        + max(0.0, float(w.get("chroma", 0.12))) * s_chroma
    ) / w_sum
    ssm = np.clip(ssm, 0.0, 1.0).astype(np.float32)

    novelty_short = _foote_novelty(ssm, half_size=4)
    novelty_macro = _foote_novelty(ssm, half_size=8)
    change_dist = _distribution_change_curve(bars, window=4)
    novelty = np.clip(
        0.44 * novelty_macro + 0.30 * novelty_short + 0.26 * change_dist,
        0.0,
        1.0,
    ).astype(np.float32)

    recurrence = _compute_recurrence(ssm, min_lag=min(12, max(4, n // 4)), stripe_len=4)

    # Peak picking com prior suave para frases de 8/16 compassos (nunca snap forçado)
    scored = novelty.copy()
    for i in range(n):
        bidx = int(bars.bar_indices[i])
        if bidx % 16 == 0:
            scored[i] = min(1.0, scored[i] * 1.14)
        elif bidx % 8 == 0:
            scored[i] = min(1.0, scored[i] * 1.07)

    thresh = max(0.32, float(np.percentile(scored, 72)))
    raw_peaks: List[tuple[int, float]] = []
    for i in range(2, n - 1):
        val = float(scored[i])
        if val >= thresh and val >= float(scored[i - 1]) and val >= float(scored[i + 1]):
            raw_peaks.append((i, val))

    # Pós-processamento: fundir picos dentro de 3 compassos mantendo o mais forte (Seção 6.5)
    merged: List[tuple[int, float]] = []
    for idx, val in sorted(raw_peaks, key=lambda x: x[1], reverse=True):
        if all(abs(idx - m_idx) >= 3 for m_idx, _ in merged):
            merged.append((idx, val))
    merged.sort(key=lambda x: x[0])

    return SegmentationResult(
        ssm=ssm,
        novelty_short=novelty_short,
        novelty_macro=novelty_macro,
        change_dist=change_dist,
        novelty=novelty,
        recurrence=recurrence,
        boundary_bars=[m[0] for m in merged],
        boundary_scores=[round(m[1], 3) for m in merged],
    )
