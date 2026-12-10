"""Testes de modelos TimeCue, matemática de compassos, SQLite WAL e importador legado."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from fariafx.core.models import (
    beat_to_time_ms,
    click_time_to_snapped_beat,
    format_beat_to_bars,
    format_ms_to_timecode,
    parse_bars_to_beat,
    time_ms_to_beat,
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
    # Novo formato modular (apenas Stick ativo, como um módulo no Rack Ableton)
    stick_only = validate_timecue_actions(
        {"stick": {"enabled": True, "effect": "STATIC", "color": [255, 0, 0], "backlight": True}}
    )
    assert "stick" in stick_only and "beam" not in stick_only
    assert stick_only["stick"]["effect"] == "STATIC"
    assert stick_only["stick"]["backlight"] is True
    assert stick_only["stick"]["brightness"] is None

    # Formato legado JSON do JBLController
    migrated = validate_timecue_actions('{"color":[0,126,255],"stick":"SWITCH","beam":"NEON"}')
    assert migrated["stick"]["effect"] == "SWITCH"
    assert migrated["stick"]["color"] == [0, 126, 255]
    assert migrated["beam"]["effect"] == "NEON"
    assert migrated["beam"]["color"] == [0, 126, 255]

    # Macro legada
    drop = validate_timecue_actions("DROP")
    assert drop["stick"]["effect"] == "ROCK"
    assert drop["beam"]["effect"] == "NEON"

    # Rejeita efeito inválido para Beam e dispositivo fora do escopo (ex.: dmx)
    with pytest.raises(ValueError):
        validate_timecue_actions({"beam": {"effect": "STATIC", "color": [255, 0, 0]}})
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
