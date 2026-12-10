"""Testes do recomendador pessoal de TimeCues (baseline, treino L2, LOFO 4 bandas e feedback)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from fariafx.audio.waveform_dsp import pack_hd_blob
from fariafx.core.models import beat_to_time_ms, validate_timecue_actions
from fariafx.ml import PersonalCueMLRecommender, extract_track_family_key
from fariafx.storage import FariaDB


def _make_synthetic_hd_waveform(duration_ms: int = 240000, bins_per_sec: int = 10) -> np.ndarray:
    """Cria envelope HD sintético [peak, low, mid, high] uint8 com drop forte aos 30s e break aos 60s."""
    n_bins = int((duration_ms / 1000.0) * bins_per_sec)
    arr = np.full((n_bins, 4), 40, dtype=np.uint8)
    # 30s..60s (drop a partir do beat 64 em 128 BPM): energia e grave altos
    i_drop = int(30 * bins_per_sec)
    i_break = int(60 * bins_per_sec)
    i_drop2 = int(90 * bins_per_sec)
    arr[i_drop:i_break, 0] = 240
    arr[i_drop:i_break, 1] = 235
    arr[i_drop:i_break, 2] = 170
    arr[i_drop:i_break, 3] = 150
    # 60s..90s (break): queda de grave, riser de agudos no final
    arr[i_break:i_drop2, 0] = 90
    arr[i_break:i_drop2, 1] = 25
    arr[i_break + 150 : i_drop2, 3] = 220
    # 90s..150s (segundo drop)
    arr[i_drop2 : int(150 * bins_per_sec), 0] = 245
    arr[i_drop2 : int(150 * bins_per_sec), 1] = 240
    return arr


def test_family_key_groups_remixes_together() -> None:
    k1 = extract_track_family_key("01. Alok - Around (Extended Mix).mp3")
    k2 = extract_track_family_key("Alok - Around (Intro Edit) [12B].wav")
    assert k1 == k2


def test_ml_recommender_baseline_fallback_with_few_tracks(tmp_path: Path) -> None:
    db = FariaDB(tmp_path / "ml_small.db")
    tid = db.get_or_create_track("single_track.mp3", bpm=128.0, duration_ms=240000)

    rec = PersonalCueMLRecommender(db)
    res = rec.recommend_for_track(tid, force_recompute=True)
    assert res["mode"] == "baseline_fallback"
    assert len(res["suggestions"]) >= 3
    for s in res["suggestions"]:
        # Todas as sugestões já vêm no contrato TimeCue modular validado
        validated = validate_timecue_actions(s["actions"])
        assert "stick" in validated and "beam" in validated
        assert s["bar_label"]


def test_ml_recommender_train_lofo_4band_and_feedback_cycle(tmp_path: Path) -> None:
    db = FariaDB(tmp_path / "ml_full.db")
    hd = _make_synthetic_hd_waveform(duration_ms=240000, bins_per_sec=10)
    hd_blob = pack_hd_blob(hd)
    overview_blob = hd[:100].tobytes()

    track_specs = [
        ("Artist A - Track Alpha.mp3", "Track Alpha"),
        ("Artist A - Track Alpha (VIP Remix).mp3", "Track Alpha (VIP Remix)"),
        ("Artist B - Track Beta.mp3", "Track Beta"),
        ("Artist C - Track Gamma.mp3", "Track Gamma"),
        ("Artist D - Track Delta.mp3", "Track Delta"),
        ("Artist E - Track Epsilon.mp3", "Track Epsilon"),
    ]

    for fname, title in track_specs:
        tid = db.get_or_create_track(fname, title=title, bpm=128.0, first_beat_ms=0.0, duration_ms=240000)
        db.save_waveform_hd(
            tid,
            bins_per_sec=10,
            duration_ms=240000,
            sample_rate=22050,
            bin_count=hd.shape[0],
            hd_zlib_blob=hd_blob,
            overview_blob=overview_blob,
        )
        # 3 TimeCues por faixa = 18 TimeCues em 6 faixas (>= MIN_TRACKS e MIN_CUES)
        for beat, ctype, s_eff, b_eff in (
            (64.0, "DROP", "BOUNCE", "BOUNCE"),
            (128.0, "BUILD_BREAK", "TRIM", "TRIM"),
            (192.0, "DROP", "BOUNCE", "BOUNCE"),
        ):
            db.add_timecue(
                tid,
                beat_pos=beat,
                time_ms=beat_to_time_ms(beat, 128.0, 0.0),
                cue_type=ctype,
                actions={
                    "stick": {"effect": s_eff, "color": [144, 12, 229]},
                    "beam": {"effect": b_eff, "color": [144, 12, 229]},
                },
            )

    rec = PersonalCueMLRecommender(db)
    train_res = rec.train_and_evaluate()
    assert train_res["dataset"]["tracks_count"] == 6
    assert train_res["dataset"]["cues_count"] == 18
    assert train_res["dataset"]["audio_tracks_count"] == 6
    assert train_res["evaluation"]["validation_method"] == "Leave-One-Family-Out"

    # Nova faixa sem TimeCues recebe sugestões personalizadas com envelope 4 bandas
    target_id = db.get_or_create_track("Artist Z - Nova Faixa.mp3", bpm=128.0, duration_ms=240000)
    db.save_waveform_hd(
        target_id,
        bins_per_sec=10,
        duration_ms=240000,
        sample_rate=22050,
        bin_count=hd.shape[0],
        hd_zlib_blob=hd_blob,
        overview_blob=overview_blob,
    )
    out = rec.recommend_for_track(target_id, force_recompute=True)
    assert out["mode"] == "personal_ml"
    assert len(out["suggestions"]) >= 3

    # Ciclo completo de feedback: aceitar 1, editar 1, rejeitar 1
    s0, s1, s2 = out["suggestions"][0], out["suggestions"][1], out["suggestions"][2]
    fb_acc = db.record_suggestion_feedback(s0["id"], "accepted")
    assert fb_acc is not None and fb_acc["status"] == "accepted" and fb_acc["created_timecue_id"] is not None

    fb_edit = db.record_suggestion_feedback(
        s1["id"],
        "edited",
        accepted_beat_pos=s1["beat_pos"] + 4.0,
        accepted_actions={"stick": {"effect": "STATIC", "color": [255, 0, 0]}},
    )
    assert fb_edit is not None and fb_edit["status"] == "edited" and fb_edit["created_timecue_id"] is not None

    fb_rej = db.record_suggestion_feedback(s2["id"], "rejected")
    assert fb_rej is not None and fb_rej["status"] == "rejected" and fb_rej["created_timecue_id"] is None

    # Confirma que apenas as 2 aceitas/editadas viraram TimeCues na faixa
    created_cues = db.get_timecues(target_id)
    assert len(created_cues) == 2
    assert {c.source for c in created_cues} == {"ml_accepted", "ml_edited"}

    # Retreino incorpora os 3 feedbacks sem erro
    retrain = rec.train_and_evaluate()
    assert retrain["dataset"]["feedback_count"] == 3
