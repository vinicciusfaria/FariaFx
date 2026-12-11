"""Testes de modelos TimeCue, matemática de compassos, SQLite WAL e importador legado."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from fariafx.core.models import (
    beat_to_time_ms,
    beat_to_time_ms_track,
    click_time_to_snapped_beat,
    empty_automation_lanes,
    evaluate_brightness_automation,
    evaluate_device_automation_scales,
    format_beat_to_bars,
    format_ms_to_timecode,
    normalize_automation_lanes,
    normalize_automation_points,
    normalize_beatgrid_markers,
    parse_bars_to_beat,
    time_ms_to_beat,
    time_ms_to_beat_track,
    validate_scene_exit_mode,
    validate_scene_step_beats,
    validate_timecue_actions,
)
from fariafx.storage import FariaDB, import_legacy_jbl_db


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_bar_beat_math_and_negative_intro_bars() -> None:
    assert format_beat_to_bars(0.0) == "1.1"
    assert format_beat_to_bars(4.0) == "2.1"
    assert format_beat_to_bars(64.0) == "17.1"
    assert format_beat_to_bars(-4.0) == "-2.1"
    assert format_beat_to_bars(-1.0) == "-1.2"

    for beat in (-8.0, -4.0, -1.0, 0.0, 3.0, 16.0, 64.0, 128.0):
        assert parse_bars_to_beat(format_beat_to_bars(beat)) == beat

    # Conversão compatível com o plugin C++ VirtualDJ
    assert beat_to_time_ms(64.0, bpm=128.0, first_beat_ms=500.0) == 30500
    assert pytest.approx(time_ms_to_beat(30500, bpm=128.0, first_beat_ms=500.0), abs=1e-6) == 64.0

    snapped_beat, snapped_ms = click_time_to_snapped_beat(
        click_time_ms=2520.0, bpm=120.0, first_beat_ms=0.0, subdivision=1.0
    )
    assert snapped_beat == 5.0
    assert snapped_ms == 2500
    assert format_ms_to_timecode(62350) == "01:02.3"
    assert format_ms_to_timecode(62350, include_ms=True) == "01:02.350"


def test_timecue_actions_validation_and_legacy_normalization() -> None:
    # Novo formato modular (STATIC legado unificado automaticamente para FREEZE / Congelar)
    stick_only = validate_timecue_actions(
        {"stick": {"enabled": True, "effect": "STATIC", "color": [255, 0, 0], "backlight": True}}
    )
    assert "stick" in stick_only and "beam" not in stick_only
    assert stick_only["stick"]["effect"] == "FREEZE"
    assert stick_only["stick"]["backlight"] is True
    assert stick_only["stick"]["brightness"] is None

    # Formato legado JSON do JBLController
    migrated = validate_timecue_actions('{"color":[0,126,255],"stick":"SWITCH","beam":"NEON"}')
    assert migrated["stick"]["effect"] == "SWITCH"
    assert migrated["stick"]["color"] == [0, 126, 255]
    assert migrated["beam"]["effect"] == "NEON"
    assert migrated["beam"]["color"] == [0, 126, 255]

    # Macro legada mapeada para catálogo oficial JBL One
    drop = validate_timecue_actions("DROP")
    assert drop["stick"]["effect"] == "GLITCH"
    assert drop["beam"]["effect"] == "BOUNCE"

    # Leitura compatível de bancos legados que ainda tinham modos antigos (ROCK -> GLITCH)
    legacy_db_row = validate_timecue_actions(
        {"stick": {"enabled": True, "effect": "ROCK", "color": [255, 0, 0]}},
        allow_legacy=True,
    )
    assert legacy_db_row["stick"]["effect"] == "GLITCH"

    # Rejeita efeito incompatível com Beam, modo fantasma em payload novo e dispositivo fora do escopo
    with pytest.raises(ValueError):
        validate_timecue_actions({"beam": {"effect": "CAMPFIRE", "color": [255, 0, 0]}})
    with pytest.raises(ValueError):
        validate_timecue_actions({"stick": {"effect": "RANDOM", "color": [255, 0, 0]}})
    with pytest.raises(ValueError):
        validate_timecue_actions({"dmx": {"effect": "NEON", "color": [255, 0, 0]}})
    with pytest.raises(ValueError):
        validate_timecue_actions({"stick": {"effect": "NEON", "color": [300, 0, 0]}})


def test_fariadb_crud_grid_recalc_waveform_and_settings(tmp_path: Path) -> None:
    db = FariaDB(tmp_path / "fariafx.db")
    health = db.check_health()
    assert health["ok"] is True

    track_id = db.get_or_create_track(
        "E:\\Musicas\\2 - Techno\\track_test.mp3",
        title="Around",
        artist="Alok",
        genre="Techno",
        file_path="E:\\Musicas\\2 - Techno\\track_test.mp3",
        bpm=120.0,
        first_beat_ms=0.0,
        duration_ms=240000,
        key_sig="12B",
    )
    assert db.resolve_track_id("track_test.mp3") == track_id
    assert db.resolve_track_id("E:\\Musicas\\2 - Techno\\track_test.mp3") == track_id

    # Adiciona 2 TimeCues (um por batida, outro por tempo fixo)
    cue_beat = db.add_timecue(
        track_id,
        beat_pos=64.0,
        time_ms=32000,
        anchor_mode="beat",
        label="Drop 1",
        cue_type="DROP",
        actions={"stick": {"effect": "BOUNCE", "color": [255, 0, 0]}},
    )
    cue_time = db.add_timecue(
        track_id,
        beat_pos=0.0,
        time_ms=1500,
        anchor_mode="time",
        label="Intro Falada",
        actions={"beam": {"effect": "FREEZE", "color": [0, 120, 255]}},
    )
    assert cue_beat.bar_label == "17.1"
    assert db.get_track_config_version(track_id) == 3

    # Atualiza BPM de 120 -> 128 e first_beat_ms -> 500ms: TimeCue 'beat' recalcula, 'time' permanece
    db.update_track_grid(track_id, bpm=128.0, first_beat_ms=500.0)
    cues = db.get_timecues(track_id)
    assert [c.id for c in cues] == [cue_time.id, cue_beat.id]
    assert cues[0].time_ms == 1500
    assert cues[1].time_ms == beat_to_time_ms(64.0, 128.0, 500.0)

    # Salva cache de Waveform HD binário e valida leitura na biblioteca
    db.save_waveform_hd(
        track_id,
        bins_per_sec=100,
        duration_ms=240000,
        sample_rate=22050,
        bin_count=24000,
        hd_zlib_blob=b"compressed-hd",
        overview_blob=b"\x10\x20\x30\x40",
    )
    wf = db.get_waveform_hd(track_id)
    assert wf is not None and wf["bin_count"] == 24000

    summary = db.get_all_tracks_summary(
        filter_mode="with_cues", folder_prefix="E:\\Musicas", include_overview=True
    )
    assert len(summary) == 1
    assert summary[0]["timecue_count"] == 2
    assert summary[0]["overview_b64"] is not None

    # Settings: alternância de cor da waveform
    assert db.get_setting("waveform_color_mode") == "rgb"
    db.set_setting("waveform_color_mode", "mono")
    assert db.get_setting("waveform_color_mode") == "mono"

    # Deleção de TimeCue incrementa config_version
    ver_before = db.get_track_config_version(track_id)
    assert db.delete_timecue(cue_beat.id) == track_id
    assert db.get_track_config_version(track_id) == ver_before + 1


def test_legacy_importer_is_strictly_readonly_and_idempotent(tmp_path: Path) -> None:
    legacy_path = tmp_path / "legacy_faria_fx.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            current_filename TEXT UNIQUE NOT NULL,
            title TEXT DEFAULT '',
            artist TEXT DEFAULT '',
            remix TEXT DEFAULT '',
            file_path TEXT DEFAULT '',
            file_size INTEGER DEFAULT 0,
            bpm REAL DEFAULT 0.0,
            first_beat_ms REAL DEFAULT 0.0,
            duration_ms INTEGER DEFAULT 0,
            key_sig TEXT DEFAULT '',
            config_version INTEGER DEFAULT 1,
            updated_at REAL DEFAULT 0.0
        );
        CREATE TABLE track_aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id INTEGER NOT NULL,
            filename TEXT UNIQUE NOT NULL
        );
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id INTEGER NOT NULL,
            time_ms INTEGER NOT NULL,
            beat_pos REAL DEFAULT 0.0,
            preset TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            source TEXT DEFAULT 'manual',
            cue_type TEXT DEFAULT ''
        );
        INSERT INTO tracks (id, current_filename, title, artist, file_path, bpm, first_beat_ms, duration_ms)
        VALUES (1, 'alok_around.mp3', 'Around', 'Alok', 'E:\\Sets\\alok_around.mp3', 130.0, 120.0, 260000);
        INSERT INTO track_aliases (track_id, filename) VALUES (1, 'old_alok_around.mp3');
        INSERT INTO events (track_id, time_ms, beat_pos, preset, enabled, source, cue_type)
        VALUES (1, 29594, 64.0, '{"color":[0,126,255],"stick":"SWITCH","beam":"NEON"}', 1, 'manual', 'DROP');
        """
    )
    conn.commit()
    conn.close()

    hash_before = _sha256_file(legacy_path)
    mtime_before = os.stat(legacy_path).st_mtime_ns

    target_db = FariaDB(tmp_path / "new_fariafx.db")
    report_1 = import_legacy_jbl_db(legacy_path, target_db)
    assert report_1.tracks_imported == 1
    assert report_1.aliases_imported == 1
    assert report_1.timecues_imported == 1
    assert report_1.timecues_invalid == 0

    # Idempotência: importar de novo não duplica faixas nem TimeCues
    report_2 = import_legacy_jbl_db(legacy_path, target_db)
    assert report_2.tracks_imported == 0
    assert report_2.tracks_matched == 1
    assert report_2.timecues_imported == 0
    assert report_2.timecues_skipped_duplicate == 1

    # Integridade absoluta do arquivo legado
    assert _sha256_file(legacy_path) == hash_before
    assert os.stat(legacy_path).st_mtime_ns == mtime_before


def test_real_legacy_db_import_preserves_original_file(tmp_path: Path) -> None:
    """Valida a migração real de um banco legado (via FARIAFX_LEGACY_DB) sem alterá-lo."""
    env_path = os.environ.get("FARIAFX_LEGACY_DB", "").strip()
    if not env_path:
        pytest.skip("Defina FARIAFX_LEGACY_DB para validar migração em banco legado real.")
    real_legacy = Path(env_path)
    if not real_legacy.is_file():
        pytest.skip("Banco legado informado em FARIAFX_LEGACY_DB não encontrado.")

    hash_before = _sha256_file(real_legacy)
    mtime_before = os.stat(real_legacy).st_mtime_ns

    target_db = FariaDB(tmp_path / "migrated_real.db")
    report = import_legacy_jbl_db(real_legacy, target_db)

    assert report.tracks_imported > 0
    assert report.timecues_imported > 0
    assert _sha256_file(real_legacy) == hash_before
    assert os.stat(real_legacy).st_mtime_ns == mtime_before

    # Segunda execução idempotente
    report_again = import_legacy_jbl_db(real_legacy, target_db)
    assert report_again.timecues_imported == 0
    assert report_again.timecues_skipped_duplicate == report.timecues_imported


def test_track_scene_crud_validation_and_grid_recalc(tmp_path: Path) -> None:
    """Valida criação, edição, exclusão, cadência em Bars (1/2/4/8/16 beats) e recálculo de grade de Cenas."""
    assert validate_scene_step_beats(1.0) == 1.0
    assert validate_scene_step_beats(2.0) == 2.0
    assert validate_scene_step_beats(4) == 4.0
    assert validate_scene_step_beats(8.0) == 8.0
    assert validate_scene_step_beats(16.0) == 16.0
    for bad in (0.5, 3.0, "4", True):
        with pytest.raises(ValueError):
            validate_scene_step_beats(bad)

    db_path = tmp_path / "scenes.db"
    db = FariaDB(db_path)
    tid = db.get_or_create_track("scene_track.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=240000)
    v0 = db.get_track_config_version(tid)

    created = db.add_track_scene(
        tid,
        start_beat=24.0,
        end_beat=40.0,
        start_ms=beat_to_time_ms(24.0, 120.0, 0.0),
        end_ms=beat_to_time_ms(40.0, 120.0, 0.0),
        label="Fogueira Intro",
        step_beats=4.0,
    )
    assert created.start_bar_label == "7.1"
    assert created.end_bar_label == "11.1"
    assert created.start_ms == 12000
    assert created.end_ms == 20000
    assert created.step_beats == 4.0
    assert db.get_track_config_version(tid) == v0 + 1

    updated = db.update_track_scene(
        created.id,
        end_beat=44.0,
        end_ms=beat_to_time_ms(44.0, 120.0, 0.0),
        step_beats=8.0,
        label="Fogueira Build",
    )
    assert updated is not None
    assert updated.end_bar_label == "12.1"
    assert updated.step_beats == 8.0

    # Mudança de grade recalcula start_ms / end_ms da Cena automaticamente
    db.update_track_grid(tid, bpm=150.0, first_beat_ms=500.0)
    recalc = db.get_track_scene(created.id)
    assert recalc is not None
    assert recalc.start_ms == beat_to_time_ms(24.0, 150.0, 500.0)
    assert recalc.end_ms == beat_to_time_ms(44.0, 150.0, 500.0)

    # Migração automática preserva 2.0 (1/2 Bar) e converte cadência antiga (1.0) para 4.0 (1 Bar)
    half_bar_scene = db.add_track_scene(
        tid,
        start_beat=48.0,
        end_beat=56.0,
        start_ms=24000,
        end_ms=28000,
        label="Fire Meio Bar",
        step_beats=2.0,
    )
    with sqlite3.connect(str(db_path)) as raw_conn:
        raw_conn.execute("UPDATE track_scenes SET step_beats = 1.0 WHERE id = ?", (created.id,))
        raw_conn.commit()
    reopened = FariaDB(db_path)
    migrated_scene = reopened.get_track_scene(created.id)
    kept_half = reopened.get_track_scene(half_bar_scene.id)
    assert migrated_scene is not None and migrated_scene.step_beats == 4.0
    assert kept_half is not None and kept_half.step_beats == 2.0

    reopened.delete_track_scene(half_bar_scene.id)
    deleted_tid = reopened.delete_track_scene(created.id)
    assert deleted_tid == tid
    assert reopened.get_track_scenes(tid) == []


def test_fariadb_batch_update_and_delete_preserves_untouched_fields(tmp_path: Path) -> None:
    """Atualização em lote altera apenas campos editados, preservando cores e posições individuais."""
    db = FariaDB(tmp_path / "batch.db")
    tid = db.get_or_create_track("batch.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)

    c1 = db.add_timecue(
        tid,
        beat_pos=4.0,
        time_ms=2000,
        label="Cue Vermelho",
        actions={
            "stick": {"enabled": True, "effect": "FREEZE", "color": [255, 0, 0]},
            "beam": {"enabled": True, "effect": "BOUNCE", "color": [255, 0, 0]},
        },
    )
    c2 = db.add_timecue(
        tid,
        beat_pos=8.0,
        time_ms=4000,
        label="Cue Azul",
        actions={
            "stick": {"enabled": True, "effect": "GLITCH", "color": [0, 100, 255]},
            "beam": {"enabled": True, "effect": "LOOP", "color": [0, 100, 255]},
        },
    )

    v_before = db.get_track_config_version(tid)
    updated_count = db.batch_update_timecues(
        tid,
        [c1.id, c2.id],
        {"stick_patch": {"effect": "NEON"}},
    )
    assert updated_count == 2
    assert db.get_track_config_version(tid) == v_before + 1

    cues = db.get_timecues(tid)
    # Ambos recebem NEON no Stick, mas mantêm cores, beats, labels e Beam intactos
    assert cues[0].beat_pos == 4.0 and cues[0].label == "Cue Vermelho"
    assert cues[0].actions["stick"]["effect"] == "NEON"
    assert cues[0].actions["stick"]["color"] == [255, 0, 0]
    assert cues[0].actions["beam"]["effect"] == "BOUNCE"

    assert cues[1].beat_pos == 8.0 and cues[1].label == "Cue Azul"
    assert cues[1].actions["stick"]["effect"] == "NEON"
    assert cues[1].actions["stick"]["color"] == [0, 100, 255]
    assert cues[1].actions["beam"]["effect"] == "LOOP"

    assert db.batch_delete_timecues(tid, [c1.id, c2.id]) == 2
    assert db.get_timecues(tid) == []


def test_track_scene_exit_mode_validation_and_migration(tmp_path: Path) -> None:
    """Valida persistência, rejeição de valores inválidos e migração de exit_mode em track_scenes."""
    assert validate_scene_exit_mode(None) == "restore"
    assert validate_scene_exit_mode("restore") == "restore"
    assert validate_scene_exit_mode("hold_until_cue") == "hold_until_cue"
    with pytest.raises(ValueError):
        validate_scene_exit_mode("keep_forever")

    db_path = tmp_path / "scene_exit.db"
    db = FariaDB(db_path)
    tid = db.get_or_create_track("exit_mode.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)

    default_scene = db.add_track_scene(
        tid, start_beat=0.0, end_beat=8.0, start_ms=0, end_ms=4000, label="Padrao"
    )
    assert default_scene.exit_mode == "restore"

    hold_scene = db.add_track_scene(
        tid,
        start_beat=16.0,
        end_beat=24.0,
        start_ms=8000,
        end_ms=12000,
        label="Segurar Fogueira",
        exit_mode="hold_until_cue",
    )
    assert hold_scene.exit_mode == "hold_until_cue"
    assert db.get_track_scene(hold_scene.id).exit_mode == "hold_until_cue"  # type: ignore[union-attr]

    updated = db.update_track_scene(hold_scene.id, exit_mode="restore")
    assert updated.exit_mode == "restore"

    with pytest.raises(ValueError):
        db.add_track_scene(tid, start_beat=28.0, end_beat=32.0, start_ms=14000, end_ms=16000, exit_mode="invalid")
    with pytest.raises(ValueError):
        db.update_track_scene(hold_scene.id, exit_mode="invalid")

    # Simula tabela legada track_scenes sem a coluna exit_mode -> FariaDB deve migrar para 'restore'
    legacy_path = tmp_path / "legacy_scene_schema.db"
    legacy_db = FariaDB(legacy_path)
    old_tid = legacy_db.get_or_create_track("old.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=120000)
    old_scene = legacy_db.add_track_scene(
        old_tid,
        start_beat=4.0,
        end_beat=8.0,
        start_ms=2000,
        end_ms=4000,
        label="Fire Antiga",
        step_beats=4.0,
    )
    with sqlite3.connect(str(legacy_path)) as raw:
        raw.execute("ALTER TABLE track_scenes DROP COLUMN exit_mode")
        raw.commit()

    migrated_db = FariaDB(legacy_path)
    migrated_row = migrated_db.get_track_scene(old_scene.id)
    assert migrated_row is not None
    assert migrated_row.exit_mode == "restore"


def test_restore_track_studio_snapshot_atomic_undo_redo(tmp_path: Path) -> None:
    """Valida restauração atômica de TimeCues, Cenas e sugestões DSP entre faixas distintas."""
    db = FariaDB(tmp_path / "studio_snapshot.db")
    t1 = db.get_or_create_track("t1_undo.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    t2 = db.get_or_create_track("t2_other.mp3", bpm=128.0, first_beat_ms=0.0, duration_ms=180000)

    c1 = db.add_timecue(
        t1,
        beat_pos=4.0,
        time_ms=2000,
        label="Original",
        actions={"stick": {"enabled": True, "effect": "FREEZE", "color": [255, 0, 0]}},
    )
    c_other = db.add_timecue(
        t2,
        beat_pos=8.0,
        time_ms=3750,
        label="Outro Track",
        actions={"beam": {"enabled": True, "effect": "BOUNCE", "color": [0, 255, 0]}},
    )
    s1 = db.add_track_scene(
        t1,
        start_beat=8.0,
        end_beat=16.0,
        start_ms=4000,
        end_ms=8000,
        label="Fogueira T1",
        step_beats=4.0,
        exit_mode="hold_until_cue",
    )
    saved_sugs = db.save_suggestions(
        t1,
        [
            {
                "beat_pos": 16.0,
                "time_ms": 8000,
                "label": "Drop Sugestao",
                "cue_type": "DROP",
                "actions": {"stick": {"enabled": True, "effect": "GLITCH", "color": [144, 12, 229]}},
            },
            {
                "beat_pos": 24.0,
                "time_ms": 12000,
                "label": "Break Sugestao",
                "cue_type": "BREAKDOWN",
                "actions": {"stick": {"enabled": True, "effect": "LOOP", "color": [0, 110, 255]}},
            },
        ],
    )
    sug1, sug2 = saved_sugs

    snap_t0_cues = [c.to_dict() for c in db.get_timecues(t1)]
    snap_t0_scenes = [s.to_dict() for s in db.get_track_scenes(t1)]
    snap_t0_sugs = db.get_suggestions(t1, include_resolved=False)

    # Mutações: edita c1, deleta s1, aceita sug1 e rejeita sug2
    db.update_timecue(c1.id, beat_pos=6.0, time_ms=3000, label="Editado")
    db.delete_track_scene(s1.id)
    fb1 = db.record_suggestion_feedback(sug1["id"], "accepted")
    db.record_suggestion_feedback(sug2["id"], "rejected")
    assert fb1 is not None and fb1["status"] == "accepted"
    assert len(db.get_timecues(t1)) == 2
    assert db.get_track_scenes(t1) == []
    assert db.get_suggestions(t1, include_resolved=False) == []

    snap_t1_cues = [c.to_dict() for c in db.get_timecues(t1)]
    snap_t1_scenes = [s.to_dict() for s in db.get_track_scenes(t1)]
    snap_t1_sugs = db.get_suggestions(t1, include_resolved=False)

    # Undo -> restaura T0 (IDs preservados + sugestões de volta para pending)
    v_before = db.get_track_config_version(t1)
    undone = db.restore_track_studio_snapshot(
        t1,
        timecues=snap_t0_cues,
        scenes=snap_t0_scenes,
        pending_suggestions=snap_t0_sugs,
    )
    assert undone is not None
    assert undone["config_version"] == v_before + 1
    assert [c["id"] for c in undone["timecues"]] == [c1.id]
    assert undone["timecues"][0]["label"] == "Original"
    assert undone["timecues"][0]["beat_pos"] == 4.0
    assert [s["id"] for s in undone["scenes"]] == [s1.id]
    assert undone["scenes"][0]["exit_mode"] == "hold_until_cue"
    assert [g["id"] for g in undone["suggestions"]] == [sug1["id"], sug2["id"]]

    # Redo -> reaplica T1 incluindo resolução das sugestões
    redone = db.restore_track_studio_snapshot(
        t1,
        timecues=snap_t1_cues,
        scenes=snap_t1_scenes,
        pending_suggestions=snap_t1_sugs,
        resolved_suggestions=[
            {
                "id": sug1["id"],
                "status": "accepted",
                "accepted_beat_pos": fb1["beat_pos"],
                "accepted_actions": fb1["actions"],
            },
            {"id": sug2["id"], "status": "rejected"},
        ],
    )
    assert redone is not None
    assert len(redone["timecues"]) == 2
    assert redone["timecues"][0]["label"] == "Editado"
    assert redone["scenes"] == []
    assert redone["suggestions"] == []
    assert db.get_suggestion_by_id(sug1["id"])["status"] == "accepted"  # type: ignore[index]
    assert db.get_suggestion_by_id(sug2["id"])["status"] == "rejected"  # type: ignore[index]

    # T2 permanece intacta
    assert [c.id for c in db.get_timecues(t2)] == [c_other.id]

    # Payload inválido falha na validação sem corromper o banco
    with pytest.raises(ValueError):
        db.restore_track_studio_snapshot(
            t1,
            timecues=[{"beat_pos": 4.0, "time_ms": 2000, "actions": {"beam": {"effect": "CAMPFIRE"}}}],
            scenes=[],
        )
    assert len(db.get_timecues(t1)) == 2


def test_batch_add_timecues_cross_track_paste_recalculates_grid(tmp_path: Path) -> None:
    """Colar vários TimeCues em outra faixa: transação única e time_ms pela grade da faixa destino."""
    db = FariaDB(tmp_path / "paste.db")
    dest = db.get_or_create_track("dest_paste.mp3", bpm=128.0, first_beat_ms=500.0, duration_ms=240000)
    version_before = db.get_track_config_version(dest)

    created = db.batch_add_timecues(
        dest,
        [
            {
                "beat_pos": 80.0,
                "label": "Drop",
                "cue_type": "DROP",
                "actions": {"stick": {"enabled": True, "effect": "FREEZE", "color": [144, 12, 229]}},
            },
            {
                "beat_pos": 64.0,
                "label": "Build",
                "cue_type": "BUILDUP",
                "enabled": False,
                "actions": {"beam": {"enabled": True, "effect": "SWITCH", "color": [255, 255, 255]}},
            },
        ],
    )
    assert [c.beat_pos for c in created] == [64.0, 80.0]
    assert created[0].time_ms == beat_to_time_ms(64.0, bpm=128.0, first_beat_ms=500.0)
    assert created[0].enabled is False
    assert created[1].actions["stick"]["effect"] == "FREEZE"
    assert db.get_track_config_version(dest) == version_before + 1
    assert len(db.get_timecues(dest)) == 2

    # Payload inválido não grava nada (atômico)
    with pytest.raises(ValueError):
        db.batch_add_timecues(
            dest,
            [
                {"beat_pos": 0.0, "actions": {"stick": {"effect": "NEON", "color": [255, 0, 0]}}},
                {"beat_pos": 4.0, "actions": {"beam": {"effect": "CAMPFIRE", "color": [255, 0, 0]}}},
            ],
        )
    assert len(db.get_timecues(dest)) == 2
    with pytest.raises(ValueError):
        db.batch_add_timecues(dest, [])


def test_dynamic_beatgrid_bijection_and_preserve_cue_time(tmp_path: Path) -> None:
    """Conversão piecewise de BPM dinâmico é estritamente monotônica, invertível e preserva audio time_ms."""
    raw = [
        {"time_ms": 200.0, "bpm": 128.0},
        {"time_ms": 43565.0, "bpm": 100.0},
        {"time_ms": 92802.0, "bpm": 128.0},
    ]
    markers = normalize_beatgrid_markers(raw, filter_micro_variations=True)
    assert len(markers) == 3

    prev_b = -1e9
    for ms in range(0, 120000, 137):
        b = time_ms_to_beat_track(ms, 128.0, 200.0, beatgrid=markers)
        assert b > prev_b
        prev_b = b
        rt_ms = beat_to_time_ms_track(b, 128.0, 200.0, beatgrid=markers)
        assert abs(rt_ms - ms) <= 1

    # preserve_cue_time=True mantém time_ms exato do áudio ao aplicar nova grade dinâmica
    db = FariaDB(tmp_path / "dyn_preserve.db")
    tid = db.get_or_create_track("dyn_preserve.mp3", bpm=128.0, first_beat_ms=200.0, duration_ms=180000)
    cue = db.add_timecue(
        tid,
        beat_pos=100.0,
        time_ms=47075,
        actions={"stick": {"effect": "FREEZE", "color": [144, 12, 229]}},
    )
    updated = db.update_track_grid(tid, beatgrid=markers, preserve_cue_time=True)
    assert updated is not None and updated["dynamic_bpm"] is True
    cues_after = db.get_timecues(tid)
    assert cues_after[0].id == cue.id
    assert cues_after[0].time_ms == 47075
    assert cues_after[0].beat_pos != 100.0


def test_fariadb_batch_shift_timecues_beat_delta(tmp_path: Path) -> None:
    """Deslocar vários TimeCues com beat_delta recalcula time_ms em transação atômica e preserva ações."""
    db = FariaDB(tmp_path / "shift.db")
    tid = db.get_or_create_track("shift.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    c1 = db.add_timecue(
        tid, beat_pos=4.0, time_ms=2000, label="Intro", actions={"stick": {"effect": "NEON", "color": [255, 0, 0]}}
    )
    c2 = db.add_timecue(
        tid, beat_pos=8.0, time_ms=4000, label="Drop", actions={"beam": {"effect": "BOUNCE", "color": [0, 255, 0]}}
    )

    v0 = db.get_track_config_version(tid)
    cnt = db.batch_update_timecues(tid, [c1.id, c2.id], {"beat_delta": 2.5})
    assert cnt == 2
    assert db.get_track_config_version(tid) == v0 + 1

    cues = db.get_timecues(tid)
    assert cues[0].beat_pos == 6.5 and cues[0].time_ms == 3250 and cues[0].label == "Intro"
    assert cues[1].beat_pos == 10.5 and cues[1].time_ms == 5250 and cues[1].label == "Drop"


def test_brightness_automation_math_and_storage(tmp_path: Path) -> None:
    """Valida curva exponencial/logarítmica (fade-in/out), degraus verticais, SQLite e snapshot Undo/Redo."""
    # Sem pontos -> None
    assert evaluate_brightness_automation([], 4.0) is None
    assert evaluate_brightness_automation([{"beat_pos": 4.0, "value": 60.0, "curve": 0.0}], 99.0) == 60.0

    # Normalização permite até 2 pontos no mesmo beat (degrau instantâneo) e descarta excedentes
    step_pts = normalize_automation_points(
        [
            {"beat_pos": 8.0, "value": 100.0, "curve": 0.0},
            {"beat_pos": 8.0, "value": 15.0, "curve": 0.0},
            {"beat_pos": 8.0, "value": 0.0, "curve": 0.0},
            {"beat_pos": 12.0, "value": 120.0, "curve": -2.5},
        ]
    )
    assert len(step_pts) == 3
    assert step_pts[0] == {"beat_pos": 8.0, "value": 100.0, "curve": 0.0}
    assert step_pts[1]["beat_pos"] == 8.0 and step_pts[1]["value"] == 0.0
    assert step_pts[2]["value"] == 100.0 and step_pts[2]["curve"] == -1.0

    assert evaluate_brightness_automation(step_pts, 7.5) == 100.0
    assert evaluate_brightness_automation(step_pts, 10.0) == pytest.approx(50.0, abs=0.01)

    # Curva positiva (+0.8) arqueia visualmente PARA CIMA tanto em subida quanto em descida
    fade_in_up = [{"beat_pos": 0.0, "value": 0.0, "curve": 0.8}, {"beat_pos": 4.0, "value": 100.0, "curve": 0.0}]
    fade_in_down = [{"beat_pos": 0.0, "value": 0.0, "curve": -0.8}, {"beat_pos": 4.0, "value": 100.0, "curve": 0.0}]
    assert evaluate_brightness_automation(fade_in_up, 2.0) > 65.0
    assert evaluate_brightness_automation(fade_in_down, 2.0) < 35.0

    fade_out_up = [{"beat_pos": 0.0, "value": 100.0, "curve": 0.8}, {"beat_pos": 4.0, "value": 0.0, "curve": 0.0}]
    fade_out_down = [{"beat_pos": 0.0, "value": 100.0, "curve": -0.8}, {"beat_pos": 4.0, "value": 0.0, "curve": 0.0}]
    assert evaluate_brightness_automation(fade_out_up, 2.0) > 65.0
    assert evaluate_brightness_automation(fade_out_down, 2.0) < 35.0

    # Persistência em FariaDB (3 camadas + retrocompatibilidade de lista simples) + Snapshot Undo/Redo
    db = FariaDB(tmp_path / "auto_db.db")
    tid = db.get_or_create_track("auto.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    assert db.get_track(tid)["brightness_automation"] == empty_automation_lanes()

    # Multiplicação de camadas: Global=50%, Stick=80%, Beam=[] -> Stick=0.40, Beam=0.50
    lanes_mul = {
        "global": [{"beat_pos": 0.0, "value": 50.0, "curve": 0.0}],
        "stick": [{"beat_pos": 0.0, "value": 80.0, "curve": 0.0}],
        "beam": [],
    }
    scales_mul = evaluate_device_automation_scales(lanes_mul, 2.0)
    assert scales_mul["stick"] == pytest.approx(0.40)
    assert scales_mul["beam"] == pytest.approx(0.50)

    # Sem Global e só Beam configurada -> Stick fica None (zero pacotes extras no BLE!)
    scales_beam_only = evaluate_device_automation_scales(
        {"global": [], "stick": [], "beam": [{"beat_pos": 0.0, "value": 60.0, "curve": 0.0}]},
        2.0,
    )
    assert scales_beam_only["stick"] is None
    assert scales_beam_only["beam"] == pytest.approx(0.60)

    # Aceita cadência 1/4 Bar (step_beats = 1.0)
    assert validate_scene_step_beats(1.0) == 1.0

    v0 = db.get_track_config_version(tid)
    saved = db.set_brightness_automation(
        tid,
        {"global": fade_in_up, "stick": [{"beat_pos": 0.0, "value": 50.0, "curve": 0.0}], "beam": []},
    )
    assert saved is not None
    assert saved["global"] == [{"beat_pos": 0.0, "value": 0.0, "curve": 0.8}, {"beat_pos": 4.0, "value": 100.0, "curve": 0.0}]
    assert saved["stick"] == [{"beat_pos": 0.0, "value": 50.0, "curve": 0.0}]
    assert saved["beam"] == []
    assert db.get_track_config_version(tid) == v0 + 1
    assert db.get_track(tid)["brightness_automation"] == saved

    # Atualização de 1 camada isolada preserva as outras duas
    beam_pts = [{"beat_pos": 0.0, "value": 25.0, "curve": 0.0}]
    saved_beam = db.set_brightness_automation(tid, beam_pts, lane="beam")
    assert saved_beam["global"] == saved["global"]
    assert saved_beam["stick"] == saved["stick"]
    assert saved_beam["beam"] == beam_pts

    # Snapshot Undo restaura vazio; Redo volta as 3 camadas
    undone = db.restore_track_studio_snapshot(
        tid, timecues=[], scenes=[], brightness_automation=empty_automation_lanes()
    )
    assert undone is not None
    assert undone["brightness_automation"] == empty_automation_lanes()
    assert db.get_track(tid)["brightness_automation"] == empty_automation_lanes()

    redone = db.restore_track_studio_snapshot(tid, timecues=[], scenes=[], brightness_automation=saved_beam)
    assert redone is not None
    assert redone["brightness_automation"] == saved_beam
