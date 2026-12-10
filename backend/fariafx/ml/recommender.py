"""
Recomendador pessoal de TimeCues (Regressão Logística L2 + validação Leave-One-Family-Out).

Evolução sobre o protótipo JBLController:
- Opera diretamente sobre o modelo modular TimeCue (`actions`: stick / beam).
- Aceita envelopes tanto de 4 canais HD `[peak, low, mid, high]` quanto 3 canais `[peak, low, high]`.
- Mantém as 14 features validadas, fallback por regra fixa (< 5 faixas ou < 15 TimeCues) e ciclo
  de aprendizado por feedback (accepted / edited / rejected).
"""

from __future__ import annotations

import collections
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from ..audio.waveform_service import WaveformService
from ..core.models import (
    beat_to_time_ms,
    format_beat_to_bars,
    time_ms_to_beat,
    validate_timecue_actions,
)
from ..storage.database import FariaDB

ML_CUE_TYPES = ("DROP", "TRANSICAO", "BUILD_BREAK", "GROOVE_INTRO")

CUE_TYPE_LABELS_PT: Dict[str, str] = {
    "DROP": "DROP",
    "TRANSICAO": "TRANSIÇÃO",
    "BUILD_BREAK": "BREAK / BUILD",
    "GROOVE_INTRO": "INTRO / GROOVE",
}

FEATURE_NAMES: Tuple[str, ...] = (
    "is_bar_downbeat",
    "is_beat4_fill",
    "is_phrase_16",
    "is_phrase_32",
    "is_phrase_64",
    "is_entry_32_64",
    "rel_pos_mid",
    "energy_after_16b",
    "energy_jump_16b",
    "bass_jump_16b",
    "bass_drop_16b",
    "high_riser_16b",
    "local_transient_4b",
    "spectral_novelty",
)


def classify_timecue_role(
    actions_or_preset: Union[str, Dict[str, Any]],
    beat_pos: float = 0.0,
) -> Tuple[str, str, str, List[int], List[int]]:
    """
    Infere o papel musical do TimeCue a partir das ações configuradas para Stick e Beam
    e da posição no compasso. Retorna (role, stick_eff, beam_eff, stick_color, beam_color).
    """
    stick_eff = "NEON"
    beam_eff = "NEON"
    stick_color = [255, 0, 0]
    beam_color = [255, 0, 0]

    try:
        actions = validate_timecue_actions(actions_or_preset)
        if "stick" in actions:
            stick_eff = str(actions["stick"].get("effect", "NEON")).upper()
            stick_color = list(actions["stick"].get("color", [255, 0, 0]))
        if "beam" in actions:
            beam_eff = str(actions["beam"].get("effect", "NEON")).upper()
            beam_color = list(actions["beam"].get("color", stick_color))
        else:
            beam_color = list(stick_color)
    except ValueError:
        pass

    if beam_eff in ("TRIM", "FREEZE") or stick_eff in ("TRIM", "FREEZE"):
        return ("BUILD_BREAK", stick_eff, beam_eff, stick_color, beam_color)

    if (int(round(beat_pos)) % 4) == 3 or beam_eff == "SWITCH" or (stick_eff == "SWITCH" and beam_eff != "BOUNCE"):
        return ("TRANSICAO", stick_eff, beam_eff, stick_color, beam_color)

    if beam_eff == "BOUNCE" or stick_eff == "BOUNCE":
        return ("DROP", stick_eff, beam_eff, stick_color, beam_color)

    return ("GROOVE_INTRO", stick_eff, beam_eff, stick_color, beam_color)


def extract_track_family_key(filename: str, title: str = "") -> str:
    """Agrupa remixes e mashups da mesma música base para evitar vazamento na validação cruzada."""
    raw = (title or filename or "").lower()
    raw = os.path.splitext(raw)[0]
    raw = re.sub(r"^\d+[\.\_\-\s]+", "", raw)
    raw = re.sub(r"\([^\)]*\)", " ", raw)
    raw = re.sub(r"\[[^\]]*\]", " ", raw)

    if " - " in raw:
        song_part = raw.split(" - ", 1)[1].strip()
        if len(song_part) >= 4:
            raw = song_part

    tokens = re.findall(r"[a-z0-9]+", raw)
    return "_".join(tokens[:5]) if tokens else raw.strip()


def _normalize_peaks_array(peaks: Optional[Union[np.ndarray, List[List[float]]]]) -> Optional[np.ndarray]:
    """Padroniza envelopes 1D, 3-bandas [peak, low, high] ou 4-bandas HD [peak, low, mid, high] para float32 0..1."""
    if peaks is None:
        return None
    arr = np.asarray(peaks, dtype=np.float32)
    if arr.size == 0 or arr.shape[0] < 64:
        return None
    if arr.max() > 1.5:
        arr = arr / 255.0
    if arr.ndim == 1:
        return np.column_stack([arr, arr * 0.75, arr * 0.45])
    if arr.shape[1] >= 4:
        # Preserva [peak, low, mid, high] — mantém grave na col 1 e agudo na última col (-1)
        return np.clip(arr[:, :4], 0.0, 1.0)
    if arr.shape[1] == 3:
        return np.clip(arr, 0.0, 1.0)
    return np.column_stack([arr[:, 0], arr[:, 0] * 0.75, arr[:, 0] * 0.45])


def extract_candidate_features(
    beat_pos: float,
    bpm: float,
    first_beat_ms: float,
    duration_ms: int,
    peaks: Optional[Union[np.ndarray, List[List[float]]]] = None,
) -> Dict[str, float]:
    """Extrai as 14 features musicais e acústicas de uma posição candidata na faixa."""
    eff_bpm = bpm if (bpm and bpm > 0) else 128.0
    eff_dur = duration_ms if (duration_ms and duration_ms > 0) else 210000
    time_ms = beat_to_time_ms(beat_pos, eff_bpm, first_beat_ms)
    rel_pos = max(0.0, min(1.0, float(time_ms) / float(eff_dur)))

    rb = int(round(beat_pos))
    mod4 = rb % 4
    is_bar_downbeat = 1.0 if mod4 == 0 else 0.0
    is_beat4_fill = 1.0 if mod4 == 3 else 0.0

    ref_b = (rb + 1) if is_beat4_fill else rb
    is_phrase_16 = 1.0 if (ref_b % 16 == 0) else 0.0
    is_phrase_32 = 1.0 if (ref_b % 32 == 0) else 0.0
    is_phrase_64 = 1.0 if (ref_b % 64 == 0) else 0.0
    is_entry_32_64 = 1.0 if ref_b in (32, 64) else 0.0
    rel_pos_mid = 1.0 if (0.08 <= rel_pos <= 0.84) else 0.0

    energy_after_16b = 0.5
    energy_jump_16b = 0.0
    bass_jump_16b = 0.0
    bass_drop_16b = 0.0
    high_riser_16b = 0.0
    local_transient_4b = 0.0
    spectral_novelty = 0.0
    has_audio = 0.0

    arr = _normalize_peaks_array(peaks)
    if arr is not None and eff_dur > 0:
        has_audio = 1.0
        n_bins = arr.shape[0]
        high_col = arr.shape[1] - 1
        ms_per_beat = 60000.0 / eff_bpm

        def slice_bins(start_beat: float, end_beat: float) -> np.ndarray:
            t0 = time_ms + start_beat * ms_per_beat
            t1 = time_ms + end_beat * ms_per_beat
            i0 = max(0, min(n_bins - 1, int((t0 / eff_dur) * n_bins)))
            i1 = max(i0 + 1, min(n_bins, int((t1 / eff_dur) * n_bins)))
            return arr[i0:i1]

        win_prev_16 = slice_bins(-16.0, 0.0)
        win_next_16 = slice_bins(0.0, 16.0)
        win_prev_8 = slice_bins(-8.0, 0.0)
        win_prev_16_8 = slice_bins(-16.0, -8.0)
        win_prev_4 = slice_bins(-4.0, 0.0)
        win_next_4 = slice_bins(0.0, 4.0)

        mean_prev16 = np.mean(win_prev_16, axis=0)
        mean_next16 = np.mean(win_next_16, axis=0)
        mean_prev4 = np.mean(win_prev_4, axis=0)
        mean_next4 = np.mean(win_next_4, axis=0)

        energy_after_16b = float(np.clip(mean_next16[0], 0.0, 1.0))
        raw_e_diff = float(mean_next16[0] - mean_prev16[0])
        raw_b_diff = float(mean_next16[1] - mean_prev16[1])

        energy_jump_16b = float(np.clip(max(0.0, raw_e_diff) * 2.5, 0.0, 1.0))
        bass_jump_16b = float(np.clip(max(0.0, raw_b_diff) * 2.5, 0.0, 1.0))
        bass_drop_16b = float(np.clip(max(0.0, -raw_b_diff) * 2.5, 0.0, 1.0))

        high_early = float(np.mean(win_prev_16_8[:, high_col])) if len(win_prev_16_8) > 0 else 0.0
        high_late = float(np.mean(win_prev_8[:, high_col])) if len(win_prev_8) > 0 else 0.0
        high_riser_16b = float(np.clip(max(0.0, high_late - high_early) * 3.0, 0.0, 1.0))

        local_transient_4b = float(np.clip(np.linalg.norm(mean_next4 - mean_prev4) * 1.8, 0.0, 1.0))
        spectral_novelty = float(np.clip(np.linalg.norm(mean_next16 - mean_prev16) * 1.6, 0.0, 1.0))

    return {
        "beat_pos": float(beat_pos),
        "time_ms": int(time_ms),
        "rel_pos": round(float(rel_pos), 4),
        "has_audio": has_audio,
        "is_bar_downbeat": is_bar_downbeat,
        "is_beat4_fill": is_beat4_fill,
        "is_phrase_16": is_phrase_16,
        "is_phrase_32": is_phrase_32,
        "is_phrase_64": is_phrase_64,
        "is_entry_32_64": is_entry_32_64,
        "rel_pos_mid": rel_pos_mid,
        "energy_after_16b": round(energy_after_16b, 4),
        "energy_jump_16b": round(energy_jump_16b, 4),
        "bass_jump_16b": round(bass_jump_16b, 4),
        "bass_drop_16b": round(bass_drop_16b, 4),
        "high_riser_16b": round(high_riser_16b, 4),
        "local_transient_4b": round(local_transient_4b, 4),
        "spectral_novelty": round(spectral_novelty, 4),
    }


def _to_vector(feat: Dict[str, float]) -> np.ndarray:
    return np.array([float(feat.get(k, 0.0)) for k in FEATURE_NAMES], dtype=np.float64)


def generate_candidates(
    bpm: float,
    first_beat_ms: float,
    duration_ms: int,
    peaks: Optional[Union[np.ndarray, List[List[float]]]] = None,
) -> List[Dict[str, float]]:
    eff_bpm = bpm if (bpm and bpm > 0) else 128.0
    eff_dur = duration_ms if (duration_ms and duration_ms > 0) else 210000

    min_beat = int(math.ceil(time_ms_to_beat(0.0, eff_bpm, first_beat_ms)))
    start_bar = min_beat - (min_beat % 4)
    if start_bar < min_beat:
        start_bar += 4

    max_beat = int(math.floor(time_ms_to_beat(eff_dur - 4000, eff_bpm, first_beat_ms)))
    if max_beat <= start_bar:
        max_beat = start_bar + 256

    norm_peaks = _normalize_peaks_array(peaks)
    candidates: List[Dict[str, float]] = []
    for b in range(start_bar, max_beat + 1, 4):
        if b > start_bar and (b % 16 == 0):
            candidates.append(extract_candidate_features(float(b - 1), eff_bpm, first_beat_ms, eff_dur, norm_peaks))
        candidates.append(extract_candidate_features(float(b), eff_bpm, first_beat_ms, eff_dur, norm_peaks))
    return candidates


def _make_actions(stick_eff: str, beam_eff: str, color: List[int]) -> Dict[str, Dict[str, Any]]:
    return validate_timecue_actions(
        {
            "stick": {"enabled": True, "effect": stick_eff, "color": list(color)},
            "beam": {"enabled": True, "effect": beam_eff, "color": list(color)},
        }
    )


class PersonalCueMLRecommender:
    """
    Sugere TimeCues a partir dos TimeCues manuais e revisados salvos no FariaDB.
    Com poucos dados (< 5 faixas ou < 15 TimeCues), usa regra fixa (baseline) em vez de
    ajustar pesos sem amostra suficiente.
    """

    MODEL_VERSION = "v2"
    MIN_TRACKS = 5
    MIN_CUES = 15

    def __init__(self, db: FariaDB, waveform_service: Optional[WaveformService] = None) -> None:
        self.db = db
        self.waveform_service = waveform_service
        saved = self.db.get_latest_ml_model()
        self.model_state = saved["model"] if (saved and saved.get("model")) else None

    def _load_track_peaks(self, track_id: int) -> Optional[np.ndarray]:
        if self.waveform_service is not None:
            return self.waveform_service.load_hd_array(track_id)
        cached = self.db.get_waveform_hd(track_id)
        if not cached:
            return None
        from ..audio.waveform_dsp import unpack_hd_blob

        return unpack_hd_blob(cached["hd_zlib_blob"], cached["bin_count"])

    def collect_training_dataset(self) -> Dict[str, Any]:
        self.db.backfill_grid_from_timecues()
        all_tracks = self.db.get_all_tracks_summary(filter_mode="with_cues", include_overview=False)
        feedback_rows = self.db.get_all_suggestion_feedback()
        feedback_by_track: Dict[int, List[Dict[str, Any]]] = collections.defaultdict(list)
        for fb in feedback_rows:
            feedback_by_track[int(fb["track_id"])].append(fb)

        dataset_tracks: List[Dict[str, Any]] = []
        total_cues = 0
        role_counter: collections.Counter = collections.Counter()

        for t_summary in all_tracks:
            tid = int(t_summary["id"])
            raw_cues = self.db.get_timecues(tid)
            valid_cues = [
                tc
                for tc in raw_cues
                if tc.enabled and tc.source in ("manual", "ml_accepted", "ml_edited")
            ]
            if not valid_cues:
                continue

            dedup_cues = []
            for tc in valid_cues:
                if dedup_cues and abs(tc.beat_pos - dedup_cues[-1].beat_pos) < 0.25:
                    dedup_cues[-1] = tc
                else:
                    dedup_cues.append(tc)

            bpm = float(t_summary.get("bpm") or 0.0) or 130.0
            first_beat_ms = float(t_summary.get("first_beat_ms") or 0.0)
            duration_ms = int(t_summary.get("duration_ms") or 0)
            if duration_ms <= 0:
                max_b = max((tc.beat_pos for tc in dedup_cues), default=256.0)
                duration_ms = max(180000, beat_to_time_ms(max_b + 64.0, bpm, first_beat_ms))

            peaks = _normalize_peaks_array(self._load_track_peaks(tid))

            cues = []
            for tc in dedup_cues:
                bpos = float(tc.beat_pos)
                tms = beat_to_time_ms(bpos, bpm, first_beat_ms)
                rel_p = max(0.0, min(1.0, tms / float(duration_ms)))
                role, s_eff, b_eff, s_col, b_col = classify_timecue_role(tc.actions, bpos)
                if tc.cue_type in ML_CUE_TYPES:
                    role = tc.cue_type

                role_counter[role] += 1
                cues.append(
                    {
                        "id": tc.id,
                        "beat_pos": bpos,
                        "time_ms": tms,
                        "rel_pos": rel_p,
                        "cue_type": role,
                        "stick": s_eff,
                        "beam": b_eff,
                        "stick_color": s_col,
                        "beam_color": b_col,
                        "actions": tc.actions,
                        "source": tc.source,
                    }
                )
                total_cues += 1

            dataset_tracks.append(
                {
                    "track_id": tid,
                    "filename": t_summary["filename"],
                    "title": t_summary.get("title", ""),
                    "family_key": extract_track_family_key(t_summary["filename"], t_summary.get("title", "")),
                    "bpm": bpm,
                    "first_beat_ms": first_beat_ms,
                    "duration_ms": duration_ms,
                    "has_audio_peaks": peaks is not None,
                    "peaks": peaks,
                    "cues": cues,
                    "feedback": feedback_by_track.get(tid, []),
                }
            )

        return {
            "tracks": dataset_tracks,
            "tracks_count": len(dataset_tracks),
            "cues_count": total_cues,
            "audio_tracks_count": sum(1 for t in dataset_tracks if t["has_audio_peaks"]),
            "feedback_count": len(feedback_rows),
            "role_counts": dict(role_counter),
        }

    @staticmethod
    def _fit_model_on_tracks(train_tracks: List[Dict[str, Any]]) -> Dict[str, Any]:
        X_list: List[np.ndarray] = []
        y_list: List[float] = []
        w_list: List[float] = []
        role_counts: collections.Counter = collections.Counter()
        preset_by_role: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        color_counts: collections.Counter = collections.Counter()
        beat_bucket_hits: collections.Counter = collections.Counter()
        cues_per_min: List[float] = []

        for tr in train_tracks:
            bpm, fb, dur, peaks, cues = tr["bpm"], tr["first_beat_ms"], tr["duration_ms"], tr["peaks"], tr["cues"]
            if len(cues) >= 2 and dur > 0:
                cues_per_min.append(len(cues) / (dur / 60000.0))

            for c in cues:
                r = c["cue_type"]
                role_counts[r] += 1
                preset_by_role[r][(c["stick"], c["beam"])] += 1
                color_counts[tuple(c["stick_color"])] += 1
                beat_bucket_hits[int(round(c["beat_pos"] / 16.0) * 16)] += 1

                feat = extract_candidate_features(c["beat_pos"], bpm, fb, dur, peaks)
                X_list.append(_to_vector(feat))
                y_list.append(1.0)
                w = 1.4 if c.get("source") == "ml_edited" else 1.0
                if tr["has_audio_peaks"]:
                    w *= 1.25
                w_list.append(w)

            for fb_item in tr.get("feedback", []):
                if fb_item["status"] == "rejected":
                    feat_neg = extract_candidate_features(fb_item["beat_pos"], bpm, fb, dur, peaks)
                    X_list.append(_to_vector(feat_neg))
                    y_list.append(0.0)
                    w_list.append(2.0)
                elif fb_item["status"] == "edited" and fb_item.get("accepted_beat_pos") is not None:
                    if abs(fb_item["accepted_beat_pos"] - fb_item["beat_pos"]) >= 4.0:
                        feat_neg = extract_candidate_features(fb_item["beat_pos"], bpm, fb, dur, peaks)
                        X_list.append(_to_vector(feat_neg))
                        y_list.append(0.0)
                        w_list.append(1.5)

            max_cue_beat = max((c["beat_pos"] for c in cues), default=64.0)
            for cand in generate_candidates(bpm, fb, dur, peaks):
                cb = cand["beat_pos"]
                if cb > max_cue_beat + 32.0 or any(abs(cb - c["beat_pos"]) < 12.0 for c in cues):
                    continue
                X_list.append(_to_vector(cand))
                y_list.append(0.0)
                w_list.append(0.22)

        weights = np.zeros(len(FEATURE_NAMES), dtype=np.float64)
        bias = -1.0

        if len(X_list) >= 10 and sum(y_list) >= 3:
            X = np.vstack(X_list)
            y = np.array(y_list, dtype=np.float64)
            sample_w = np.array(w_list, dtype=np.float64)

            pos_mask = y > 0.5
            pos_sum = float(np.sum(sample_w[pos_mask]))
            neg_sum = float(np.sum(sample_w[~pos_mask]))
            if pos_sum > 0 and neg_sum > 0:
                sample_w[~pos_mask] *= pos_sum / neg_sum

            for _ in range(180):
                logits = np.clip(X @ weights + bias, -20.0, 20.0)
                probs = 1.0 / (1.0 + np.exp(-logits))
                diff = (probs - y) * sample_w
                weights -= 0.15 * ((X.T @ diff) / len(y) + 0.35 * weights)
                bias -= 0.15 * float(np.mean(diff))

        max_bucket = max(beat_bucket_hits.values(), default=1)
        beat_bucket_prior = {str(k): round(float(v) / float(max_bucket), 4) for k, v in beat_bucket_hits.items()}

        defaults = {
            "DROP": ("BOUNCE", "BOUNCE"),
            "TRANSICAO": ("NEON", "SWITCH"),
            "BUILD_BREAK": ("TRIM", "TRIM"),
            "GROOVE_INTRO": ("NEON", "NEON"),
        }
        preset_dist: Dict[str, List[Dict[str, Any]]] = {}
        for r in ML_CUE_TYPES:
            cnt = preset_by_role.get(r, collections.Counter())
            tot = sum(cnt.values())
            if tot > 0:
                preset_dist[r] = [
                    {"stick": k[0], "beam": k[1], "prob": round(float(c) / float(tot), 4), "count": int(c)}
                    for k, c in cnt.most_common()
                ]
            else:
                s_def, b_def = defaults[r]
                preset_dist[r] = [{"stick": s_def, "beam": b_def, "prob": 1.0, "count": 0}]

        avg_cpm = float(np.mean(cues_per_min)) if cues_per_min else 1.25
        top_colors = [list(col) for col, _ in color_counts.most_common(8)] or [[255, 0, 0], [0, 255, 255]]

        return {
            "version": PersonalCueMLRecommender.MODEL_VERSION,
            "trained_tracks_count": len(train_tracks),
            "trained_cues_count": int(sum(role_counts.values())),
            "audio_tracks_count": sum(1 for t in train_tracks if t["has_audio_peaks"]),
            "feature_names": list(FEATURE_NAMES),
            "weights": [round(float(w), 5) for w in weights],
            "bias": round(float(bias), 5),
            "beat_bucket_prior": beat_bucket_prior,
            "role_counts": dict(role_counts),
            "preset_dist": preset_dist,
            "top_colors": top_colors,
            "avg_cues_per_min": round(avg_cpm, 3),
        }

    def train_and_evaluate(self) -> Dict[str, Any]:
        data = self.collect_training_dataset()
        tracks = data["tracks"]
        model_dict = self._fit_model_on_tracks(tracks)
        eval_metrics = self.evaluate_leave_one_family_out(tracks)

        self.model_state = model_dict
        self.db.save_ml_model(
            version=self.MODEL_VERSION,
            model_dict=model_dict,
            metrics_dict=eval_metrics,
            trained_tracks_count=data["tracks_count"],
            trained_cues_count=data["cues_count"],
        )
        return {
            "model": model_dict,
            "evaluation": eval_metrics,
            "dataset": {
                "tracks_count": data["tracks_count"],
                "cues_count": data["cues_count"],
                "audio_tracks_count": data["audio_tracks_count"],
                "feedback_count": data["feedback_count"],
                "role_counts": data["role_counts"],
            },
        }

    @classmethod
    def _score_candidates_with_model(
        cls,
        model: Dict[str, Any],
        bpm: float,
        first_beat_ms: float,
        duration_ms: int,
        peaks: Optional[Union[np.ndarray, List[List[float]]]] = None,
        existing_cues: Optional[List[Any]] = None,
        max_suggestions: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        candidates = generate_candidates(bpm, first_beat_ms, duration_ms, peaks)
        if not candidates:
            return []

        weights = np.array(model.get("weights", [0.0] * len(FEATURE_NAMES)), dtype=np.float64)
        bias = float(model.get("bias", -1.0))
        bucket_prior = model.get("beat_bucket_prior", {})

        existing_beats = [
            float(ec.beat_pos if hasattr(ec, "beat_pos") else ec.get("beat_pos", 0.0))
            for ec in (existing_cues or [])
        ]

        scored = []
        for cand in candidates:
            bpos = cand["beat_pos"]
            if existing_beats and any(abs(bpos - eb) <= 2.0 for eb in existing_beats):
                continue

            logit = float(np.dot(weights, _to_vector(cand)) + bias)
            ml_prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, logit))))
            prior_val = float(bucket_prior.get(str(int(round(bpos / 16.0) * 16)), 0.0))

            if cand["has_audio"] > 0.5:
                acoustic = (
                    0.35 * cand["bass_jump_16b"]
                    + 0.25 * cand["energy_jump_16b"]
                    + 0.15 * cand["bass_drop_16b"]
                    + 0.15 * cand["high_riser_16b"]
                    + 0.10 * cand["local_transient_4b"]
                )
                score = 0.50 * ml_prob + 0.25 * prior_val + 0.25 * acoustic
            else:
                score = 0.55 * ml_prob + 0.45 * prior_val

            if cand["rel_pos"] > 0.88 or bpos < 0:
                score *= 0.35

            item = dict(cand)
            item["score"] = round(float(np.clip(score, 0.01, 0.99)), 4)
            item["prior_val"] = round(prior_val, 3)
            scored.append(item)

        if max_suggestions is None:
            dur_min = max(1.5, float(duration_ms or 210000) / 60000.0)
            target_k = int(round(dur_min * float(model.get("avg_cues_per_min", 1.25))))
            max_suggestions = max(3, min(7, target_k))

        selected = []
        for cand in sorted(scored, key=lambda x: x["score"], reverse=True):
            if len(selected) >= max_suggestions:
                break
            if not any(abs(cand["beat_pos"] - s["beat_pos"]) < 28.0 for s in selected):
                selected.append(cand)
        selected.sort(key=lambda x: x["beat_pos"])

        track_color = None
        if existing_cues:
            first_ec = existing_cues[0]
            act = first_ec.actions if hasattr(first_ec, "actions") else first_ec.get("actions")
            if act:
                _, _, _, track_color, _ = classify_timecue_role(act)
        if not track_color:
            track_color = list((model.get("top_colors") or [[255, 0, 0]])[0])

        preset_dist = model.get("preset_dist", {})
        role_counts = model.get("role_counts", {})
        tot_roles = max(1, sum(role_counts.values()))

        suggestions = []
        for idx, cand in enumerate(selected):
            best_role = cls._pick_role_for_candidate(cand, idx, role_counts, tot_roles)
            role_presets = preset_dist.get(best_role, [{"stick": "NEON", "beam": "BOUNCE", "prob": 1.0, "count": 1}])
            chosen_p = role_presets[0]
            if (
                suggestions
                and len(role_presets) > 1
                and suggestions[-1]["stick"] == chosen_p["stick"]
                and suggestions[-1]["beam"] == chosen_p["beam"]
                and role_presets[1]["prob"] >= 0.18
            ):
                chosen_p = role_presets[1]

            preset_uncertain = bool(chosen_p.get("prob", 1.0) < 0.35 or chosen_p.get("count", 0) < 2)
            actions = _make_actions(chosen_p["stick"], chosen_p["beam"], track_color)
            bar_str = format_beat_to_bars(cand["beat_pos"])

            reasons = []
            if cand["prior_val"] >= 0.45:
                reasons.append(f"compasso frequente nos seus TimeCues (Bar {bar_str})")
            elif cand["is_phrase_32"] > 0.5:
                reasons.append(f"início de frase de 8 compassos (Bar {bar_str})")
            elif cand["is_phrase_16"] > 0.5:
                reasons.append(f"mudança de bloco de 4 compassos (Bar {bar_str})")
            elif cand["is_beat4_fill"] > 0.5:
                reasons.append(f"4º tempo antes de virada de frase (Bar {bar_str})")

            if cand["has_audio"] > 0.5:
                if cand["bass_jump_16b"] >= 0.28:
                    reasons.append(f"entrada de graves (+{int(cand['bass_jump_16b'] * 100)}%)")
                elif cand["bass_drop_16b"] >= 0.28:
                    reasons.append(f"queda de graves (-{int(cand['bass_drop_16b'] * 100)}%)")
                elif cand["energy_jump_16b"] >= 0.25:
                    reasons.append(f"subida de energia (+{int(cand['energy_jump_16b'] * 100)}%)")
                elif cand["local_transient_4b"] >= 0.30:
                    reasons.append("mudança brusca no áudio")
            else:
                reasons.append("sem áudio local (usando apenas grade de compassos)")

            if preset_uncertain:
                reasons.append("poucos exemplos desse efeito no histórico")

            suggestions.append(
                {
                    "beat_pos": cand["beat_pos"],
                    "bar_label": bar_str,
                    "time_ms": cand["time_ms"],
                    "cue_type": best_role,
                    "cue_type_label": CUE_TYPE_LABELS_PT.get(best_role, best_role),
                    "stick": chosen_p["stick"],
                    "beam": chosen_p["beam"],
                    "actions": actions,
                    "confidence": round(cand["score"], 3),
                    "preset_uncertain": preset_uncertain,
                    "reason": "; ".join(reasons).capitalize() + ".",
                    "features": {
                        k: cand[k]
                        for k in (
                            "has_audio",
                            "is_phrase_16",
                            "is_phrase_32",
                            "bass_jump_16b",
                            "bass_drop_16b",
                            "energy_jump_16b",
                            "prior_val",
                        )
                    },
                }
            )

        return suggestions

    @staticmethod
    def _pick_role_for_candidate(
        cand: Dict[str, float], idx: int, role_counts: Dict[str, int], tot_roles: int
    ) -> str:
        scores = {}
        for r in ML_CUE_TYPES:
            s = 0.5 * (float(role_counts.get(r, 1)) / float(tot_roles))
            if r == "DROP":
                s += 0.55 * cand["bass_jump_16b"] + 0.35 * cand["energy_jump_16b"] + 0.25 * cand["energy_after_16b"]
                if idx == 0 and cand["beat_pos"] in (32.0, 64.0) and cand["bass_jump_16b"] < 0.25:
                    s -= 0.15
            elif r == "TRANSICAO":
                if cand["is_beat4_fill"] > 0.5:
                    s += 0.85
                s += 0.35 * cand["local_transient_4b"] + 0.25 * cand["high_riser_16b"]
            elif r == "BUILD_BREAK":
                s += 0.65 * cand["bass_drop_16b"] + 0.25 * (1.0 - cand["energy_after_16b"])
            elif r == "GROOVE_INTRO":
                if idx == 0 and cand["beat_pos"] <= 64.0:
                    s += 0.45
                if cand["has_audio"] > 0.5 and cand["bass_jump_16b"] < 0.2 and cand["bass_drop_16b"] < 0.2:
                    s += 0.20
            scores[r] = s
        return max(scores.items(), key=lambda kv: kv[1])[0]

    @staticmethod
    def generate_baseline_suggestions(
        bpm: float,
        first_beat_ms: float,
        duration_ms: int,
        max_suggestions: int = 5,
    ) -> List[Dict[str, Any]]:
        """Regra fixa usada como comparação e fallback quando há poucos TimeCues salvos."""
        eff_bpm = bpm if (bpm and bpm > 0) else 128.0
        eff_dur = duration_ms if (duration_ms and duration_ms > 0) else 210000
        max_beat = time_ms_to_beat(eff_dur - 5000, eff_bpm, first_beat_ms)

        out = []
        beat = 64.0
        while beat <= max_beat and len(out) < max_suggestions:
            tms = beat_to_time_ms(beat, eff_bpm, first_beat_ms)
            out.append(
                {
                    "beat_pos": beat,
                    "bar_label": format_beat_to_bars(beat),
                    "time_ms": tms,
                    "cue_type": "DROP",
                    "cue_type_label": "REGRA FIXA (A CADA 24 COMPASSOS)",
                    "stick": "NEON",
                    "beam": "BOUNCE",
                    "actions": _make_actions("NEON", "BOUNCE", [255, 0, 0]),
                    "confidence": 0.40,
                    "preset_uncertain": True,
                    "reason": "Regra fixa a cada 24 compassos (poucos dados para o modelo).",
                    "features": {},
                }
            )
            beat += 96.0
        return out

    def evaluate_leave_one_family_out(self, tracks: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        if tracks is None:
            tracks = self.collect_training_dataset()["tracks"]

        eval_tracks = [t for t in tracks if len(t["cues"]) >= 2]
        if len(eval_tracks) < 3:
            return {
                "is_preliminary": True,
                "note": "Poucas faixas com 2+ TimeCues para validação cruzada.",
                "evaluated_tracks": len(eval_tracks),
            }

        tolerance_beats = 4.0
        ml_hits = ml_total_pred = ml_total_true = ml_role_hits = ml_preset_hits = 0
        base_hits = base_total_pred = 0

        for held_out in eval_tracks:
            train_fold = [
                t
                for t in tracks
                if t["track_id"] != held_out["track_id"] and t["family_key"] != held_out["family_key"]
            ]
            if not train_fold:
                continue

            fold_model = self._fit_model_on_tracks(train_fold)
            k_target = len(held_out["cues"])

            ml_preds = self._score_candidates_with_model(
                fold_model,
                held_out["bpm"],
                held_out["first_beat_ms"],
                held_out["duration_ms"],
                peaks=held_out["peaks"],
                existing_cues=[],
                max_suggestions=k_target,
            )
            base_preds = self.generate_baseline_suggestions(
                held_out["bpm"], held_out["first_beat_ms"], held_out["duration_ms"], max_suggestions=k_target
            )

            true_cues = held_out["cues"]
            ml_total_true += len(true_cues)
            ml_total_pred += len(ml_preds)
            base_total_pred += len(base_preds)

            matched_true = set()
            for pred in ml_preds:
                best_idx, best_dist = None, 999999.0
                for idx, tc in enumerate(true_cues):
                    if idx not in matched_true:
                        d = abs(pred["beat_pos"] - tc["beat_pos"])
                        if d <= tolerance_beats and d < best_dist:
                            best_dist, best_idx = d, idx
                if best_idx is not None:
                    matched_true.add(best_idx)
                    ml_hits += 1
                    tc = true_cues[best_idx]
                    if pred["cue_type"] == tc["cue_type"]:
                        ml_role_hits += 1
                    if pred["stick"] == tc["stick"] or pred["beam"] == tc["beam"]:
                        ml_preset_hits += 1

            base_matched = set()
            for bpred in base_preds:
                for idx, tc in enumerate(true_cues):
                    if idx not in base_matched and abs(bpred["beat_pos"] - tc["beat_pos"]) <= tolerance_beats:
                        base_matched.add(idx)
                        base_hits += 1
                        break

        ml_prec = ml_hits / max(1, ml_total_pred)
        ml_rec = ml_hits / max(1, ml_total_true)
        ml_f1 = (2 * ml_prec * ml_rec / (ml_prec + ml_rec)) if (ml_prec + ml_rec) > 0 else 0.0

        base_prec = base_hits / max(1, base_total_pred)
        base_rec = base_hits / max(1, ml_total_true)
        base_f1 = (2 * base_prec * base_rec / (base_prec + base_rec)) if (base_prec + base_rec) > 0 else 0.0

        return {
            "is_preliminary": len(tracks) < 30,
            "validation_method": "Leave-One-Family-Out",
            "tolerance_beats": tolerance_beats,
            "evaluated_tracks": len(eval_tracks),
            "total_ground_truth_cues": ml_total_true,
            "ml_model": {
                "precision": round(ml_prec, 3),
                "recall": round(ml_rec, 3),
                "f1": round(ml_f1, 3),
                "cue_type_accuracy_on_hits": round(ml_role_hits / max(1, ml_hits), 3),
                "device_effect_match_on_hits": round(ml_preset_hits / max(1, ml_hits), 3),
                "irrelevant_per_track": round((ml_total_pred - ml_hits) / max(1, len(eval_tracks)), 2),
            },
            "baseline": {
                "precision": round(base_prec, 3),
                "recall": round(base_rec, 3),
                "f1": round(base_f1, 3),
                "irrelevant_per_track": round((base_total_pred - base_hits) / max(1, len(eval_tracks)), 2),
            },
            "improvement_f1_over_baseline": round(ml_f1 - base_f1, 3),
        }

    def recommend_for_track(self, track_id: int, force_recompute: bool = False) -> Dict[str, Any]:
        meta = self.db.get_track(track_id)
        if not meta:
            raise ValueError(f"Faixa #{track_id} não encontrada.")

        if not force_recompute:
            existing = self.db.get_suggestions(track_id, include_resolved=False)
            if existing:
                saved = self.db.get_latest_ml_model()
                for s in existing:
                    s["bar_label"] = format_beat_to_bars(s["beat_pos"])
                    s["cue_type_label"] = CUE_TYPE_LABELS_PT.get(s["cue_type"], s["cue_type"])
                return {
                    "track_id": track_id,
                    "mode": "personal_ml" if saved else "baseline",
                    "model_version": existing[0].get("model_version", self.MODEL_VERSION),
                    "is_preliminary": not saved or saved.get("trained_tracks_count", 0) < 30,
                    "trained_tracks_count": saved.get("trained_tracks_count", 0) if saved else 0,
                    "trained_cues_count": saved.get("trained_cues_count", 0) if saved else 0,
                    "metrics": saved.get("metrics", {}) if saved else {},
                    "suggestions": existing,
                }

        if self.model_state is None:
            self.train_and_evaluate()

        saved = self.db.get_latest_ml_model()
        trained_tracks = saved.get("trained_tracks_count", 0) if saved else 0
        trained_cues = saved.get("trained_cues_count", 0) if saved else 0

        bpm = float(meta.get("bpm") or 128.0) if (meta.get("bpm") or 0) > 0 else 128.0
        first_beat_ms = float(meta.get("first_beat_ms") or 0.0)
        duration_ms = int(meta.get("duration_ms") or 210000)
        existing_cues = self.db.get_timecues(track_id)

        peaks = _normalize_peaks_array(self._load_track_peaks(track_id))

        if trained_tracks >= self.MIN_TRACKS and trained_cues >= self.MIN_CUES and self.model_state:
            mode = "personal_ml"
            raw_suggestions = self._score_candidates_with_model(
                self.model_state, bpm, first_beat_ms, duration_ms, peaks=peaks, existing_cues=existing_cues
            )
            version_str = self.MODEL_VERSION
        else:
            mode = "baseline_fallback"
            raw_suggestions = self.generate_baseline_suggestions(bpm, first_beat_ms, duration_ms)
            version_str = "baseline_v2"

        persisted = self.db.save_suggestions(track_id, raw_suggestions, model_version=version_str)
        for s in persisted:
            s["bar_label"] = format_beat_to_bars(s["beat_pos"])
            s["cue_type_label"] = CUE_TYPE_LABELS_PT.get(s["cue_type"], s["cue_type"])

        return {
            "track_id": track_id,
            "mode": mode,
            "model_version": version_str,
            "is_preliminary": trained_tracks < 30,
            "trained_tracks_count": trained_tracks,
            "trained_cues_count": trained_cues,
            "metrics": saved.get("metrics", {}) if saved else {},
            "suggestions": persisted,
        }
