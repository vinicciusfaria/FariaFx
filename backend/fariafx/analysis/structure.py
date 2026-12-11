"""
Scoring explicável de seções, Decoder Temporal Semi-Markov (Viterbi) e Refinamento de Eventos.

Convenções da pesquisa aplicadas explicitamente (Seções 2.1, 5.4, 7, 8 e 10.4):
- Distinção explícita entre:
  - Segmentos (intervalos contínuos): intro, ambient_intro, buildup, breakdown, core,
    cooldown, bridge, outro (com `source_label="drop"` mapeado em `core`).
  - Eventos pontuais: `drop_onset`, `pre_drop_break`, `buildup_start`, `breakdown_start`,
    `cooldown_start`, `outro_start`.
- Decoder Semi-Markov Viterbi impõe duração mínima e transições coerentes (sem flicker).
- Refinamento de `drop_onset` em resolução de frame (~23 ms) preservando timestamp acústico real
  e `downbeat_offset_ms` (sem forçar snap cego se a evidência acústica estiver deslocada).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..core.models import format_beat_to_bars, time_ms_to_beat
from .features import FrameFeatures
from .ingest import AudioViews
from .rhythm import BarFeatures, TempoInfo
from .segmentation import SegmentationResult

ANALYSIS_VERSION = "dsp-1.0.0"

SEGMENT_LABELS: Tuple[str, ...] = (
    "intro",
    "ambient_intro",
    "buildup",
    "breakdown",
    "core",
    "cooldown",
    "bridge",
    "outro",
)
_LABEL_TO_IDX: Dict[str, int] = {lbl: idx for idx, lbl in enumerate(SEGMENT_LABELS)}
_K = len(SEGMENT_LABELS)

# Matriz de log-transições musicais EDM (linha = origem, coluna = destino)
_TRANSITION_BONUS: Dict[Tuple[str, str], float] = {
    ("intro", "buildup"): 0.85,
    ("intro", "core"): 0.70,
    ("intro", "breakdown"): 0.55,
    ("ambient_intro", "buildup"): 0.90,
    ("ambient_intro", "intro"): 0.60,
    ("ambient_intro", "core"): 0.40,
    ("ambient_intro", "breakdown"): 0.35,
    ("breakdown", "buildup"): 1.05,
    ("breakdown", "core"): 0.75,
    ("breakdown", "bridge"): 0.30,
    ("breakdown", "outro"): 0.25,
    ("buildup", "core"): 1.35,
    ("buildup", "breakdown"): 0.15,
    ("core", "cooldown"): 0.85,
    ("core", "breakdown"): 0.85,
    ("core", "outro"): 0.70,
    ("core", "buildup"): 0.45,
    ("core", "bridge"): 0.25,
    ("cooldown", "breakdown"): 0.85,
    ("cooldown", "outro"): 0.95,
    ("cooldown", "buildup"): 0.55,
    ("cooldown", "core"): 0.35,
    ("bridge", "buildup"): 0.95,
    ("bridge", "core"): 0.80,
    ("bridge", "breakdown"): 0.35,
}

# Transições fortemente improváveis (evita resultados absurdos)
_TRANSITION_PENALTY: Dict[Tuple[str, str], float] = {
    ("core", "intro"): -3.5,
    ("core", "ambient_intro"): -3.5,
    ("cooldown", "intro"): -3.5,
    ("cooldown", "ambient_intro"): -3.5,
    ("outro", "intro"): -4.0,
    ("outro", "ambient_intro"): -4.0,
    ("outro", "core"): -2.4,
    ("outro", "buildup"): -2.4,
    ("breakdown", "intro"): -2.8,
    ("buildup", "intro"): -3.0,
    ("buildup", "outro"): -2.0,
    ("bridge", "intro"): -3.0,
}

# Duração mínima (em compassos) por rótulo em faixas normais
_MIN_DUR_BARS: Dict[str, int] = {
    "intro": 4,
    "ambient_intro": 4,
    "buildup": 2,
    "breakdown": 4,
    "core": 4,
    "cooldown": 4,
    "bridge": 4,
    "outro": 4,
}


@dataclass(frozen=True)
class StructuralSegment:
    """Segmento funcional contínuo da música."""

    index: int
    label: str
    source_label: Optional[str]
    start_s: float
    end_s: float
    start_beat: float
    end_beat: float
    start_bar_idx: int
    end_bar_idx: int
    confidence: float
    is_ambiguous: bool
    mean_energy: float
    mean_tension: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "label": self.label,
            "source_label": self.source_label,
            "start": round(self.start_s, 3),
            "end": round(self.end_s, 3),
            "start_ms": int(round(self.start_s * 1000.0)),
            "end_ms": int(round(self.end_s * 1000.0)),
            "start_beat": round(self.start_beat, 2),
            "end_beat": round(self.end_beat, 2),
            "start_bar_label": format_beat_to_bars(self.start_beat),
            "end_bar_label": format_beat_to_bars(self.end_beat),
            "confidence": round(self.confidence, 3),
            "is_ambiguous": self.is_ambiguous,
            "mean_energy": round(self.mean_energy, 3),
            "mean_tension": round(self.mean_tension, 3),
        }


@dataclass(frozen=True)
class StructuralEvent:
    """Evento pontual detectado e refinado em resolução de frame."""

    event_type: str  # drop_onset | pre_drop_break | buildup_start | breakdown_start | cooldown_start | outro_start
    time_s: float
    time_ms: int
    acoustic_time_ms: int
    beat_pos: float
    bar_label: str
    downbeat_offset_ms: float
    confidence: float
    is_ambiguous: bool
    segment_index: int
    evidence: str
    metrics: Dict[str, float]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.event_type,
            "time": round(self.time_s, 3),
            "time_ms": self.time_ms,
            "acoustic_time_ms": self.acoustic_time_ms,
            "beat_pos": round(self.beat_pos, 2),
            "bar_label": self.bar_label,
            "downbeat_offset_ms": round(self.downbeat_offset_ms, 1),
            "confidence": round(self.confidence, 3),
            "is_ambiguous": self.is_ambiguous,
            "segment_index": self.segment_index,
            "evidence": self.evidence,
            "metrics": {k: round(float(v), 3) for k, v in self.metrics.items()},
        }


@dataclass(frozen=True)
class StructureAnalysisResult:
    """Resultado completo e versionado da análise estrutural DSP (Seção 10.4)."""

    analysis_version: str
    tempo: TempoInfo
    duration_ms: int
    segments: List[StructuralSegment]
    events: List[StructuralEvent]
    diagnostics: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "analysis_version": self.analysis_version,
            "tempo": self.tempo.to_dict(),
            "duration_ms": self.duration_ms,
            "segments": [s.to_dict() for s in self.segments],
            "events": [e.to_dict() for e in self.events],
            "diagnostics": self.diagnostics,
        }


def compute_bar_class_scores(
    bars: BarFeatures,
    seg: SegmentationResult,
) -> np.ndarray:
    """
    Calcula scores explicáveis (B, K) para cada classe funcional usando apenas features relativas
    à própria faixa, inclinações multi-escala, recorrência e contexto global.
    """
    n = bars.n_bars
    scores = np.zeros((n, _K), dtype=np.float32)

    # Pré-calcula visão global offline (o que já aconteceu e o que virá — Seção 13.6)
    cum_max_energy = np.maximum.accumulate(bars.energy)
    cum_max_low = np.maximum.accumulate(bars.low_rel)
    future_surge = np.zeros(n, dtype=np.float32)
    for i in range(n):
        look = slice(min(n, i + 1), min(n, i + 9))
        if look.start < look.stop:
            surge_e = float(np.max(bars.energy[look]) - bars.energy[i])
            surge_l = float(np.max(bars.low_rel[look]) - bars.low_rel[i])
            surge_d = float(np.max(bars.delta_low_4b[look]))
            future_surge[i] = float(np.clip(0.45 * max(0.0, surge_l) + 0.35 * max(0.0, surge_e) + 0.35 * max(0.0, surge_d), 0.0, 1.0))

    for i in range(n):
        pos = float(bars.rel_pos[i])
        en = float(bars.energy[i])
        tn = float(bars.tension[i])
        rms_r = float(bars.rms_rel[i])
        low_r = float(bars.low_rel[i])
        high_r = float(bars.high_rel[i])
        kick = float(bars.kick_periodicity[i])
        onset_r = float(bars.onset_rate_rel[i])
        onset_h = float(bars.onset_high_rel[i])
        cent_r = float(bars.centroid_rel[i])
        flat_r = float(bars.flatness_rel[i])
        rec = float(seg.recurrence[i])

        sl_e4 = float(bars.slope_4b_energy[i])
        sl_e8 = float(bars.slope_8b_energy[i])
        sl_c4 = float(bars.slope_4b_centroid[i])
        sl_c8 = float(bars.slope_8b_centroid[i])
        sl_oh4 = float(bars.slope_4b_onset_high[i])
        sl_oh8 = float(bars.slope_8b_onset_high[i])
        sl_l4 = float(bars.slope_4b_low[i])
        sl_h4 = float(bars.slope_4b_high[i])
        fut = float(future_surge[i])

        had_climax = float(np.clip((cum_max_energy[max(0, i - 2)] - 0.62) / 0.25, 0.0, 1.0)) if i >= 4 else 0.0
        had_heavy_low = float(np.clip((cum_max_low[max(0, i - 2)] - 0.65) / 0.25, 0.0, 1.0)) if i >= 4 else 0.0

        # 1. INTRO (percussiva, início da faixa, energia moderada/estável)
        intro_pos = float(np.clip(1.0 - max(0.0, pos - 0.06) / 0.24, 0.0, 1.0)) if pos < 0.30 else 0.0
        s_intro = (
            0.54 * intro_pos
            + 0.24 * (1.0 - abs(en - 0.45)) * intro_pos
            + 0.16 * kick * intro_pos
            + 0.10 * (1.0 - tn) * intro_pos
            - 0.55 * max(0.0, en - 0.78)
        )

        # 2. AMBIENT-INTRO (início sem percussão/kick claro)
        amb_pos = float(np.clip(1.0 - pos / 0.24, 0.0, 1.0)) if pos < 0.25 else 0.0
        s_amb_intro = (
            0.46 * amb_pos
            + 0.28 * (1.0 - kick) * amb_pos
            + 0.18 * (1.0 - low_r) * amb_pos
            + 0.12 * (1.0 - onset_r) * amb_pos
            - 0.40 * kick
        )

        # 3. BUILDUP (tensão crescente, slopes positivos de brilho/agudos/snare + futuro clímax)
        pos_rise = float(
            np.clip(
                0.35 * max(0.0, sl_c4)
                + 0.25 * max(0.0, sl_c8)
                + 0.35 * max(0.0, sl_oh4)
                + 0.25 * max(0.0, sl_oh8)
                + 0.25 * max(0.0, sl_h4),
                0.0,
                1.0,
            )
        )
        # Não exige crescimento de RMS (Seção 7.2): retirada de graves + subida de agudos também é buildup!
        s_buildup = (
            0.34 * tn
            + 0.28 * pos_rise
            + 0.26 * fut
            + 0.12 * (0.5 * high_r + 0.5 * onset_h)
            - 0.28 * max(0.0, low_r - 0.78) * (1.0 - fut)
            - 0.35 * max(0.0, pos - 0.85) / 0.15
        )

        # 4. BREAKDOWN (queda clara de low/kick e energia, fora dos extremos)
        mid_window = 1.0 if (0.08 <= pos <= 0.88) else max(0.0, 1.0 - min(abs(pos - 0.08), abs(pos - 0.88)) / 0.08)
        low_absent = 0.55 * (1.0 - low_r) + 0.45 * (1.0 - kick)
        s_breakdown = (
            0.46 * low_absent * mid_window
            + 0.26 * (1.0 - en) * mid_window
            + 0.16 * (1.0 - onset_r) * mid_window
            + 0.12 * (0.5 * float(bars.side_ratio[i]) + 0.5 * (1.0 - flat_r)) * mid_window
            - 0.35 * low_r
            - 0.25 * pos_rise * fut  # Se já está acelerando forte rumo ao drop, favorece buildup
        )

        # 5. CORE / DROP SECTION (energia + graves + kick + recorrência do groove principal)
        core_window = float(0.35 + 0.65 * np.clip((pos - 0.04) / 0.14, 0.0, 1.0)) * (
            1.0 if pos <= 0.94 else 0.40
        )
        low_core_pen = 0.55 * max(0.0, 0.56 - low_r) + 0.45 * max(0.0, 0.58 - en)
        s_core = (
            0.34 * en
            + 0.30 * low_r
            + 0.18 * kick
            + 0.12 * rms_r
            + 0.12 * rec
            - low_core_pen
            - 0.22 * max(0.0, -sl_e4 - 0.25)
        ) * core_window

        # 6. COOLDOWN (pós-clímax, energia/graves caindo gradualmente antes de breakdown ou outro)
        falling = float(np.clip(0.55 * max(0.0, -sl_e4) + 0.45 * max(0.0, -sl_e8) + 0.35 * max(0.0, -sl_l4), 0.0, 1.0))
        mid_en = float(np.clip(1.0 - abs(en - 0.50) * 1.8, 0.0, 1.0))
        s_cooldown = (
            0.38 * falling * had_climax
            + 0.28 * mid_en * had_climax
            + 0.20 * had_heavy_low * (1.0 - fut)
            + 0.10 * (1.0 - tn) * had_climax
            - 0.35 * max(0.0, pos - 0.90) / 0.10
            - 0.30 * (1.0 - had_climax)
        )

        # 7. BRIDGE (contraste raro no miolo da faixa, baixa recorrência)
        bridge_pos = 1.0 if (0.35 <= pos <= 0.78) else 0.0
        s_bridge = (
            0.34 * (1.0 - rec) * bridge_pos
            + 0.22 * (1.0 - abs(en - 0.52) * 1.5) * bridge_pos
            + 0.14 * cent_r * bridge_pos
            - 0.28  # Prior conservador (bridge é mais raro no Raveform, Seção 7.5)
        )

        # 8. OUTRO (região final, redução de camadas ou groove percussivo simples de mix-out)
        outro_pos = float(np.clip((pos - 0.74) / 0.22, 0.0, 1.0)) if pos > 0.72 else 0.0
        s_outro = (
            0.54 * outro_pos
            + 0.22 * (1.0 - en) * outro_pos
            + 0.14 * (1.0 - tn) * outro_pos
            + 0.12 * falling * outro_pos
            - 0.30 * max(0.0, en - 0.80) * (1.0 - float(np.clip((pos - 0.88) / 0.12, 0.0, 1.0)))
        )

        scores[i] = [s_intro, s_amb_intro, s_buildup, s_breakdown, s_core, s_cooldown, s_bridge, s_outro]

    return scores


def _softmax_rows(scores: np.ndarray, temp: float = 0.28) -> np.ndarray:
    scaled = scores / max(temp, 1e-4)
    shifted = scaled - np.max(scaled, axis=1, keepdims=True)
    ex = np.exp(shifted)
    return (ex / (np.sum(ex, axis=1, keepdims=True) + 1e-12)).astype(np.float32)


def decode_segments_semi_markov(
    bars: BarFeatures,
    seg: SegmentationResult,
    raw_scores: np.ndarray,
) -> List[StructuralSegment]:
    """
    Decoder temporal Semi-Markov (Viterbi com duração explícita e bônus em picos de Foote Novelty).
    Evita alternância absurda compasso a compasso e preserva confiança real por segmento.
    """
    n = bars.n_bars
    probs = _softmax_rows(raw_scores, temp=0.28)
    log_probs = np.log(np.clip(probs, 1e-6, 1.0)).astype(np.float64)

    # Em faixas muito curtas (ex.: snippets/testes sintéticos < 20 compassos), relaxa duração mínima
    min_scale = 0.5 if n < 24 else 1.0
    min_durs = [max(2 if n >= 8 else 1, int(round(_MIN_DUR_BARS[lbl] * min_scale))) for lbl in SEGMENT_LABELS]
    max_dur = min(max(16, n), 48)

    # Matriz de log-transições
    trans = np.full((_K, _K), -0.35, dtype=np.float64)
    np.fill_diagonal(trans, -9.0)  # Mesma classe não faz fronteira consigo mesma
    for (src, dst), val in _TRANSITION_BONUS.items():
        trans[_LABEL_TO_IDX[src], _LABEL_TO_IDX[dst]] = val
    for (src, dst), val in _TRANSITION_PENALTY.items():
        trans[_LABEL_TO_IDX[src], _LABEL_TO_IDX[dst]] = val

    # Soma prefixada dos log_probs para avaliação O(1) de qualquer segmento [a, b)
    prefix_lp = np.zeros((n + 1, _K), dtype=np.float64)
    prefix_lp[1:] = np.cumsum(log_probs, axis=0)

    # Bônus/penalidade de fronteira: exige evidência real de novidade acústica para abrir novo segmento
    boundary_bonus = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        b_bonus = 2.20 * float(seg.novelty[i]) - 1.55
        bidx = int(bars.bar_indices[i])
        if bidx % 16 == 0:
            b_bonus += 0.30
        elif bidx % 8 == 0:
            b_bonus += 0.15
        elif bidx % 4 == 0:
            b_bonus += 0.05
        boundary_bonus[i] = b_bonus

    # DP[b, k] = melhor score terminando exatamente em b (exclusivo) no estado k
    neg_inf = -1e18
    dp = np.full((n + 1, _K), neg_inf, dtype=np.float64)
    back_start = np.full((n + 1, _K), -1, dtype=np.int32)
    back_prev_k = np.full((n + 1, _K), -1, dtype=np.int32)

    # Penalidade leve para abrir segmento inicial improvável (ex.: começar já em cooldown/outro)
    init_prior = np.array([0.45, 0.40, 0.0, -0.35, -0.25, -1.8, -1.5, -2.5], dtype=np.float64)

    for b in range(1, n + 1):
        for k in range(_K):
            min_d = min_durs[k]
            if b < min_d and b < n:
                continue
            a_min = max(0, b - max_dur)
            a_max = max(0, b - min_d) if b >= min_d else 0

            best_val = neg_inf
            best_a = -1
            best_pk = -1
            for a in range(a_min, a_max + 1):
                dur = b - a
                if dur <= 0:
                    continue
                emit = float(prefix_lp[b, k] - prefix_lp[a, k])
                # Bônus leve de coerência para segmentos em múltiplos de 4 compassos
                dur_bonus = 0.15 if (dur >= 4 and dur % 4 == 0) else 0.0
                if a == 0:
                    cand = emit + float(init_prior[k]) + dur_bonus
                    if cand > best_val:
                        best_val = cand
                        best_a = 0
                        best_pk = -1
                else:
                    prev_vals = dp[a, :] + trans[:, k]
                    pk = int(np.argmax(prev_vals))
                    if prev_vals[pk] <= neg_inf * 0.5:
                        continue
                    cand = float(prev_vals[pk]) + emit + float(boundary_bonus[a]) + dur_bonus
                    if cand > best_val:
                        best_val = cand
                        best_a = a
                        best_pk = pk

            dp[b, k] = best_val
            back_start[b, k] = best_a
            back_prev_k[b, k] = best_pk

    # Backtracking
    end_k = int(np.argmax(dp[n, :]))
    raw_spans: List[Tuple[int, int, int]] = []
    cur_b = n
    cur_k = end_k
    while cur_b > 0 and cur_k >= 0:
        a = int(back_start[cur_b, cur_k])
        pk = int(back_prev_k[cur_b, cur_k])
        if a < 0:
            a = 0
        raw_spans.append((a, cur_b, cur_k))
        cur_b = a
        cur_k = pk
    raw_spans.reverse()

    # Monta segmentos com confiança calibrada e detecção explícita de ambiguidade
    segments: List[StructuralSegment] = []
    for idx, (a, b, k) in enumerate(raw_spans):
        lbl = SEGMENT_LABELS[k]
        seg_probs = np.mean(probs[a:b], axis=0)
        chosen_p = float(seg_probs[k])
        other_p = float(np.max(np.delete(seg_probs, k))) if _K > 1 else 0.0
        margin = max(0.0, chosen_p - other_p)
        conf = float(np.clip(0.35 + 0.65 * chosen_p + 0.35 * margin, 0.25, 0.98))
        is_ambig = bool(conf < 0.56 or margin < 0.06)

        start_s = float(bars.start_s[a])
        end_s = float(bars.end_s[b - 1])
        start_beat = float(bars.start_beats[a])
        end_beat = float(bars.start_beats[b - 1] + 4.0)

        segments.append(
            StructuralSegment(
                index=idx,
                label=lbl,
                source_label="drop" if lbl == "core" else None,
                start_s=start_s,
                end_s=end_s,
                start_beat=start_beat,
                end_beat=end_beat,
                start_bar_idx=int(bars.bar_indices[a]),
                end_bar_idx=int(bars.bar_indices[b - 1] + 1),
                confidence=conf,
                is_ambiguous=is_ambig,
                mean_energy=float(np.mean(bars.energy[a:b])),
                mean_tension=float(np.mean(bars.tension[a:b])),
            )
        )
    return segments


def _refine_drop_impact_ms(
    ff: FrameFeatures,
    approx_s: float,
    bpm: float,
) -> Tuple[int, float]:
    """
    Refina o instante acústico de um drop_onset em resolução de frame (~23 ms)
    buscando o pico real de retorno do kick/grave e salto de RMS em ±1.5 beats.
    """
    beat_sec = 60.0 / max(bpm, 30.0)
    fps = ff.frame_rate
    center_f = int(round(approx_s * fps))
    radius = max(4, int(round(1.5 * beat_sec * fps)))
    f0 = max(2, center_f - radius)
    f1 = min(ff.n_frames - 3, center_f + radius)
    if f1 <= f0:
        return int(round(approx_s * 1000.0)), 0.0

    # Contraste curto (~0.45 s antes vs depois) para localizar o ataque exato do 1º kick do Core
    win = max(4, int(round(0.45 * fps)))
    low_env = ff.band_db[:, 0] * 0.45 + ff.band_db[:, 1] * 0.55
    best_f = center_f
    best_score = -1e9

    for f in range(f0, f1 + 1):
        prev_l = float(np.mean(low_env[max(0, f - win) : f]))
        next_l = float(np.mean(low_env[f : min(ff.n_frames, f + win)]))
        d_low_db = max(0.0, next_l - prev_l)

        prev_r = float(np.mean(ff.rms_db[max(0, f - win) : f]))
        next_r = float(np.mean(ff.rms_db[f : min(ff.n_frames, f + win)]))
        d_rms_db = max(0.0, next_r - prev_r)

        # Ataque local de kick + fluxo
        attack = float(ff.onset_low[f] * 2.5 + ff.flux_full[f])
        # Penalidade suave por distância da grade (não impede deslocamento se impacto for muito forte)
        dist_beats = abs(f - center_f) / max(beat_sec * fps, 1.0)
        dist_pen = 0.25 * dist_beats

        score = 0.45 * (d_low_db / 12.0) + 0.30 * (d_rms_db / 10.0) + 0.45 * attack - dist_pen
        if score > best_score:
            best_score = score
            best_f = f

    acoustic_ms = int(round(float(ff.times_s[best_f]) * 1000.0))
    # Calcula ganho real em dB na banda grave no instante refinado
    win_eval = max(6, int(round(1.2 * fps)))
    d_low_real = float(
        np.mean(low_env[best_f : min(ff.n_frames, best_f + win_eval)])
        - np.mean(low_env[max(0, best_f - win_eval) : best_f])
    )
    return acoustic_ms, d_low_real


def _extract_events(
    ff: FrameFeatures,
    bars: BarFeatures,
    seg: SegmentationResult,
    segments: List[StructuralSegment],
) -> List[StructuralEvent]:
    """Extrai e refina eventos pontuais (drop_onset, pre_drop_break e inícios de seção)."""
    events: List[StructuralEvent] = []
    bpm = bars.tempo.bpm
    fb_ms = bars.tempo.first_beat_ms
    beat_ms = 60000.0 / max(bpm, 30.0)
    bar_idx_to_pos = {int(bars.bar_indices[i]): i for i in range(bars.n_bars)}

    drop_bars_used: List[int] = []

    for seg_item in segments:
        bar_pos = bar_idx_to_pos.get(seg_item.start_bar_idx)
        if bar_pos is None:
            continue
        prev_seg = segments[seg_item.index - 1] if seg_item.index > 0 else None

        if seg_item.label == "core" and seg_item.index > 0:
            approx_s = float(bars.start_s[bar_pos])
            downbeat_ms = int(round(approx_s * 1000.0))
            acoustic_ms, d_low_db = _refine_drop_impact_ms(ff, approx_s, bpm)
            offset_ms = float(acoustic_ms - downbeat_ms)

            # Seção 5.4: projeta no downbeat apenas se diferença for pequena (<= 130 ms) e grade confiável
            if abs(offset_ms) <= 130.0 and bars.tempo.confidence >= 0.45:
                final_ms = downbeat_ms
                final_beat = float(bars.start_beats[bar_pos])
            else:
                final_ms = acoustic_ms
                final_beat = round(time_ms_to_beat(final_ms, bpm, fb_ms) * 2.0) / 2.0

            d_low = float(bars.delta_low_4b[bar_pos])
            d_rms = float(bars.delta_rms_4b[bar_pos])
            d_kick = float(bars.delta_kick_4b[bar_pos])
            nov = float(seg.novelty[bar_pos])
            dip = float(bars.pre_bar_dip[bar_pos])
            came_from_prep = prev_seg is not None and prev_seg.label in ("buildup", "breakdown", "bridge", "intro")

            drop_conf = float(
                np.clip(
                    0.32
                    + 0.24 * seg_item.confidence
                    + 0.18 * max(0.0, d_low)
                    + 0.14 * max(0.0, d_kick)
                    + 0.12 * nov
                    + (0.10 if came_from_prep else 0.0)
                    + 0.08 * dip,
                    0.35,
                    0.98,
                )
            )

            parts = []
            if d_low_db >= 2.0:
                parts.append(f"+{d_low_db:.1f} dB grave")
            if float(bars.kick_periodicity[bar_pos]) >= 0.45 or d_kick >= 0.15:
                parts.append("retorno de kick")
            if dip >= 0.25:
                parts.append("após corte pré-drop")
            elif prev_seg is not None:
                parts.append(f"após {prev_seg.label}")
            if not parts:
                parts.append("entrada da seção principal (Core)")

            events.append(
                StructuralEvent(
                    event_type="drop_onset",
                    time_s=final_ms / 1000.0,
                    time_ms=final_ms,
                    acoustic_time_ms=acoustic_ms,
                    beat_pos=final_beat,
                    bar_label=format_beat_to_bars(final_beat),
                    downbeat_offset_ms=offset_ms,
                    confidence=drop_conf,
                    is_ambiguous=bool(drop_conf < 0.56),
                    segment_index=seg_item.index,
                    evidence=" · ".join(parts),
                    metrics={
                        "delta_low_db": d_low_db,
                        "delta_low_4b": d_low,
                        "delta_rms_4b": d_rms,
                        "delta_kick_4b": d_kick,
                        "novelty": nov,
                        "pre_bar_dip": dip,
                    },
                )
            )
            drop_bars_used.append(bar_pos)

            # Verifica se há um cut / virada pré-drop (1 beat antes do drop_onset)
            prev_bar_onset_high = float(bars.onset_high_rel[max(0, bar_pos - 1)])
            if dip >= 0.26 or (prev_bar_onset_high >= 0.65 and came_from_prep and drop_conf >= 0.62):
                pre_beat = final_beat - 1.0
                pre_ms = max(0, int(round(final_ms - beat_ms)))
                pre_conf = float(np.clip(0.45 + 0.35 * dip + 0.20 * prev_bar_onset_high, 0.42, 0.92))
                pre_ev = (
                    "Corte breve de energia antes do drop"
                    if dip >= 0.26
                    else "Virada de alta densidade antes do drop"
                )
                events.append(
                    StructuralEvent(
                        event_type="pre_drop_break",
                        time_s=pre_ms / 1000.0,
                        time_ms=pre_ms,
                        acoustic_time_ms=pre_ms,
                        beat_pos=pre_beat,
                        bar_label=format_beat_to_bars(pre_beat),
                        downbeat_offset_ms=0.0,
                        confidence=pre_conf,
                        is_ambiguous=bool(pre_conf < 0.55),
                        segment_index=max(0, seg_item.index - 1),
                        evidence=pre_ev,
                        metrics={"pre_bar_dip": dip, "onset_high_rel": prev_bar_onset_high},
                    )
                )

        elif seg_item.label == "buildup" and seg_item.index > 0:
            ev_ms = int(round(seg_item.start_s * 1000.0))
            ev_conf = float(np.clip(0.55 * seg_item.confidence + 0.25 * float(seg.novelty[bar_pos]) + 0.20 * seg_item.mean_tension, 0.35, 0.94))
            events.append(
                StructuralEvent(
                    event_type="buildup_start",
                    time_s=seg_item.start_s,
                    time_ms=ev_ms,
                    acoustic_time_ms=ev_ms,
                    beat_pos=seg_item.start_beat,
                    bar_label=format_beat_to_bars(seg_item.start_beat),
                    downbeat_offset_ms=0.0,
                    confidence=ev_conf,
                    is_ambiguous=bool(ev_conf < 0.54),
                    segment_index=seg_item.index,
                    evidence="Início de subida de tensão / filtro / densidade rítmica",
                    metrics={"mean_tension": seg_item.mean_tension, "novelty": float(seg.novelty[bar_pos])},
                )
            )

        elif seg_item.label == "breakdown" and seg_item.index > 0:
            ev_ms = int(round(seg_item.start_s * 1000.0))
            low_drop = max(0.0, -float(bars.delta_low_4b[bar_pos]))
            ev_conf = float(np.clip(0.50 * seg_item.confidence + 0.30 * low_drop + 0.20 * float(seg.novelty[bar_pos]), 0.35, 0.95))
            events.append(
                StructuralEvent(
                    event_type="breakdown_start",
                    time_s=seg_item.start_s,
                    time_ms=ev_ms,
                    acoustic_time_ms=ev_ms,
                    beat_pos=seg_item.start_beat,
                    bar_label=format_beat_to_bars(seg_item.start_beat),
                    downbeat_offset_ms=0.0,
                    confidence=ev_conf,
                    is_ambiguous=bool(ev_conf < 0.54),
                    segment_index=seg_item.index,
                    evidence="Redução de sub/grave e densidade rítmica (Breakdown)",
                    metrics={"low_drop_4b": low_drop, "mean_energy": seg_item.mean_energy},
                )
            )

        elif seg_item.label in ("cooldown", "outro") and seg_item.index > 0:
            ev_ms = int(round(seg_item.start_s * 1000.0))
            ev_type = "cooldown_start" if seg_item.label == "cooldown" else "outro_start"
            ev_conf = float(np.clip(0.60 * seg_item.confidence + 0.25 * float(seg.novelty[bar_pos]), 0.35, 0.92))
            ev_text = (
                "Redução progressiva de energia pós-drop (Cooldown)"
                if seg_item.label == "cooldown"
                else "Trecho de saída / mix-out (Outro)"
            )
            events.append(
                StructuralEvent(
                    event_type=ev_type,
                    time_s=seg_item.start_s,
                    time_ms=ev_ms,
                    acoustic_time_ms=ev_ms,
                    beat_pos=seg_item.start_beat,
                    bar_label=format_beat_to_bars(seg_item.start_beat),
                    downbeat_offset_ms=0.0,
                    confidence=ev_conf,
                    is_ambiguous=bool(ev_conf < 0.54),
                    segment_index=seg_item.index,
                    evidence=ev_text,
                    metrics={"mean_energy": seg_item.mean_energy, "novelty": float(seg.novelty[bar_pos])},
                )
            )

    # Caso secundário: drop forte dentro de um Core longo (ex.: two-stage drop / fake break)
    for b_pos in seg.boundary_bars:
        if any(abs(b_pos - db) < 8 for db in drop_bars_used):
            continue
        d_low = float(bars.delta_low_4b[b_pos])
        d_kick = float(bars.delta_kick_4b[b_pos])
        dip = float(bars.pre_bar_dip[b_pos])
        if (d_low >= 0.32 and d_kick >= 0.20 and float(bars.energy[b_pos]) >= 0.65) or (
            dip >= 0.45 and d_low >= 0.22 and float(bars.energy[b_pos]) >= 0.68
        ):
            approx_s = float(bars.start_s[b_pos])
            downbeat_ms = int(round(approx_s * 1000.0))
            acoustic_ms, d_low_db = _refine_drop_impact_ms(ff, approx_s, bpm)
            offset_ms = float(acoustic_ms - downbeat_ms)
            final_ms = downbeat_ms if abs(offset_ms) <= 130.0 else acoustic_ms
            final_beat = float(bars.start_beats[b_pos]) if final_ms == downbeat_ms else round(time_ms_to_beat(final_ms, bpm, fb_ms) * 2.0) / 2.0
            seg_idx = next(
                (s.index for s in segments if s.start_bar_idx <= int(bars.bar_indices[b_pos]) < s.end_bar_idx),
                0,
            )
            conf = float(np.clip(0.45 + 0.25 * d_low + 0.18 * d_kick + 0.12 * dip, 0.45, 0.90))
            events.append(
                StructuralEvent(
                    event_type="drop_onset",
                    time_s=final_ms / 1000.0,
                    time_ms=final_ms,
                    acoustic_time_ms=acoustic_ms,
                    beat_pos=final_beat,
                    bar_label=format_beat_to_bars(final_beat),
                    downbeat_offset_ms=offset_ms,
                    confidence=conf,
                    is_ambiguous=bool(conf < 0.56),
                    segment_index=seg_idx,
                    evidence=f"Impacto secundário de grave (+{max(0.0, d_low_db):.1f} dB) · retorno de groove",
                    metrics={"delta_low_db": d_low_db, "delta_low_4b": d_low, "delta_kick_4b": d_kick, "pre_bar_dip": dip},
                )
            )
            drop_bars_used.append(b_pos)

    events.sort(key=lambda e: (e.time_ms, e.event_type))
    return events


def analyze_structure_from_views(
    views: AudioViews,
    *,
    prior_bpm: float = 0.0,
    prior_first_beat_ms: float = 0.0,
    ssm_weights: Optional[Dict[str, float]] = None,
) -> StructureAnalysisResult:
    """Executa o pipeline híbrido completo a partir de `AudioViews` já decodificados."""
    from .features import extract_multiresolution_features
    from .rhythm import aggregate_by_bar, resolve_tempo_grid
    from .segmentation import compute_segmentation

    ff = extract_multiresolution_features(views)
    tempo = resolve_tempo_grid(
        ff,
        prior_bpm=prior_bpm,
        prior_first_beat_ms=prior_first_beat_ms,
    )
    bars = aggregate_by_bar(ff, tempo)
    seg = compute_segmentation(bars, weights=ssm_weights)
    raw_scores = compute_bar_class_scores(bars, seg)
    segments = decode_segments_semi_markov(bars, seg, raw_scores)
    events = _extract_events(ff, bars, seg, segments)

    # Diagnóstico compacto e auditável (inclui curvas por compasso para inspeção)
    diagnostics = {
        "audio": views.metadata_dict(),
        "bars_count": bars.n_bars,
        "boundary_bars": [int(bars.bar_indices[i]) for i in seg.boundary_bars],
        "curves": {
            "bar_start_ms": [int(round(s * 1000.0)) for s in bars.start_s],
            "energy": [round(float(v), 3) for v in bars.energy],
            "tension": [round(float(v), 3) for v in bars.tension],
            "novelty": [round(float(v), 3) for v in seg.novelty],
            "kick_periodicity": [round(float(v), 3) for v in bars.kick_periodicity],
        },
    }

    return StructureAnalysisResult(
        analysis_version=ANALYSIS_VERSION,
        tempo=tempo,
        duration_ms=views.duration_ms,
        segments=segments,
        events=events,
        diagnostics=diagnostics,
    )
