"""
Avaliador científico de fronteiras e eventos pontuais (Capítulo 12 da pesquisa).

Permite medir Precision, Recall, F1 e erro absoluto médio (MAE em ms) com tolerâncias
explícitas (±0.5 s, ±1 beat, ±1 compasso) sobre faixas anotadas em qualquer banco FariaFx,
além de listar falsos positivos típicos para regressão.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..storage.database import FariaDB
from .ingest import load_and_validate_audio
from .structure import ANALYSIS_VERSION, analyze_structure_from_views
from .suggester import generate_suggestions_from_structure


def match_events_within_tolerance(
    predicted_ms: Sequence[int],
    truth_ms: Sequence[int],
    tolerance_ms: float,
) -> Dict[str, Any]:
    """Casamento guloso 1-para-1 pelo menor erro absoluto dentro da tolerância declarada."""
    preds = [int(p) for p in predicted_ms]
    truths = [int(t) for t in truth_ms]

    pairs: List[Tuple[float, int, int]] = []
    for pi, p in enumerate(preds):
        for ti, t in enumerate(truths):
            err = abs(p - t)
            if err <= tolerance_ms:
                pairs.append((float(err), pi, ti))
    pairs.sort(key=lambda x: x[0])

    used_p = set()
    used_t = set()
    matched_errors: List[float] = []
    for err, pi, ti in pairs:
        if pi in used_p or ti in used_t:
            continue
        used_p.add(pi)
        used_t.add(ti)
        matched_errors.append(err)

    tp = len(matched_errors)
    fp = len(preds) - tp
    fn = len(truths) - tp
    precision = tp / float(tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / float(tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    mae_ms = sum(matched_errors) / float(tp) if tp > 0 else None

    return {
        "tolerance_ms": round(float(tolerance_ms), 1),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mae_ms": round(mae_ms, 1) if mae_ms is not None else None,
        "false_positive_ms": [preds[i] for i in range(len(preds)) if i not in used_p],
        "false_negative_ms": [truths[i] for i in range(len(truths)) if i not in used_t],
    }


def evaluate_database_tracks(
    db_path: Path,
    *,
    max_tracks: Optional[int] = None,
) -> Dict[str, Any]:
    """Avalia o pipeline DSP sobre as faixas com TimeCues manuais e áudio acessível no disco."""
    db = FariaDB(db_path)
    tracks = db.get_all_tracks_summary(filter_mode="with_cues", include_overview=False)

    per_track: List[Dict[str, Any]] = []
    agg = {
        "tol_500ms": {"tp": 0, "fp": 0, "fn": 0, "errs": []},
        "tol_1beat": {"tp": 0, "fp": 0, "fn": 0, "errs": []},
        "tol_1bar": {"tp": 0, "fp": 0, "fn": 0, "errs": []},
    }
    skipped_offline = 0

    for t in tracks:
        if max_tracks is not None and len(per_track) >= max_tracks:
            break
        fp = str(t.get("file_path") or "")
        if not fp or not os.path.isfile(fp):
            skipped_offline += 1
            continue

        tid = int(t["id"])
        cues = [c for c in db.get_timecues(tid) if c.enabled]
        if not cues:
            continue

        bpm = float(t.get("bpm") or 0.0)
        fb_ms = float(t.get("first_beat_ms") or 0.0)
        try:
            views = load_and_validate_audio(fp)
            struct = analyze_structure_from_views(views, prior_bpm=bpm, prior_first_beat_ms=fb_ms)
            sugs = generate_suggestions_from_structure(struct, existing_beats=(), max_suggestions=10)
        except Exception as exc:
            per_track.append({"track_id": tid, "title": t.get("title") or t.get("filename"), "error": str(exc)})
            continue

        eff_bpm = struct.tempo.bpm
        beat_ms = 60000.0 / max(eff_bpm, 30.0)
        pred_ms = [int(s["time_ms"]) for s in sugs]
        truth_ms = [int(c.time_ms) for c in cues]

        m_500 = match_events_within_tolerance(pred_ms, truth_ms, 500.0)
        m_1b = match_events_within_tolerance(pred_ms, truth_ms, beat_ms)
        m_1bar = match_events_within_tolerance(pred_ms, truth_ms, 4.0 * beat_ms)

        for key, m in (("tol_500ms", m_500), ("tol_1beat", m_1b), ("tol_1bar", m_1bar)):
            agg[key]["tp"] += m["tp"]
            agg[key]["fp"] += m["fp"]
            agg[key]["fn"] += m["fn"]
            if m["mae_ms"] is not None:
                agg[key]["errs"].append(m["mae_ms"])

        per_track.append(
            {
                "track_id": tid,
                "title": t.get("title") or t.get("filename"),
                "bpm": eff_bpm,
                "segments_count": len(struct.segments),
                "predicted_count": len(pred_ms),
                "truth_count": len(truth_ms),
                "tol_500ms": m_500,
                "tol_1beat": m_1b,
                "tol_1bar": m_1bar,
            }
        )

    summary: Dict[str, Any] = {}
    for key, bucket in agg.items():
        tp, fp_c, fn_c = bucket["tp"], bucket["fp"], bucket["fn"]
        p = tp / float(tp + fp_c) if (tp + fp_c) > 0 else 0.0
        r = tp / float(tp + fn_c) if (tp + fn_c) > 0 else 0.0
        f1 = (2.0 * p * r / (p + r)) if (p + r) > 0 else 0.0
        summary[key] = {
            "tp": tp,
            "fp": fp_c,
            "fn": fn_c,
            "precision": round(p, 4),
            "recall": round(r, 4),
            "f1": round(f1, 4),
            "mean_track_mae_ms": round(sum(bucket["errs"]) / len(bucket["errs"]), 1) if bucket["errs"] else None,
        }

    return {
        "analysis_version": ANALYSIS_VERSION,
        "evaluated_tracks": len([r for r in per_track if "error" not in r]),
        "skipped_offline_tracks": skipped_offline,
        "summary": summary,
        "tracks": per_track,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Avalia o analisador estrutural DSP contra TimeCues anotados.")
    parser.add_argument("--db", required=True, help="Caminho para o banco SQLite FariaFx (ex.: data/fariafx.db)")
    parser.add_argument("--max-tracks", type=int, default=None, help="Limite opcional de faixas para avaliar")
    args = parser.parse_args()
    report = evaluate_database_tracks(Path(args.db), max_tracks=args.max_tracks)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
