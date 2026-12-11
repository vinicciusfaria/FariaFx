"""Importador estritamente somente-leitura do banco anterior JBLController/faria_fx.db."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Set, Tuple, Union
from urllib.parse import quote

from ..core.models import validate_timecue_actions
from .database import FariaDB


@dataclass(frozen=True)
class ImportReport:
    """Resumo da migração somente-leitura a partir do banco legado."""

    source_path: str
    tracks_imported: int
    tracks_matched: int
    aliases_imported: int
    timecues_imported: int
    timecues_skipped_duplicate: int
    timecues_invalid: int
    feedbacks_imported: int = 0


def _open_sqlite_readonly(db_path: Path) -> sqlite3.Connection:
    """Abre um arquivo SQLite garantindo estritamente mode=ro (nunca escreve nem cria arquivo)."""
    abs_path = db_path.resolve()
    if not abs_path.is_file():
        raise FileNotFoundError(f"Banco legado não encontrado: {abs_path}")
    uri = f"file:{quote(abs_path.as_posix(), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def import_legacy_jbl_db(
    legacy_db_path: Union[str, Path],
    target_db: FariaDB,
    *,
    only_tracks_with_cues: bool = False,
) -> ImportReport:
    """
    Migra faixas, aliases e Cues do banco antigo (JBLController/faria_fx.db) para o novo
    formato TimeCue em uma única transação rápida e idempotente.
    Nunca altera ou escreve no arquivo de origem.
    """
    src_path = Path(legacy_db_path)
    tracks_imported = 0
    tracks_matched = 0
    aliases_imported = 0
    timecues_imported = 0
    timecues_skipped_duplicate = 0
    timecues_invalid = 0
    feedbacks_imported = 0

    src_conn = _open_sqlite_readonly(src_path)
    try:
        src_tables = {
            r[0] for r in src_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        src_cols = {r[1] for r in src_conn.execute("PRAGMA table_info(tracks)").fetchall()}
        ev_cols = {r[1] for r in src_conn.execute("PRAGMA table_info(events)").fetchall()}

        if only_tracks_with_cues:
            src_tracks = src_conn.execute(
                """
                SELECT DISTINCT t.*
                FROM tracks t
                INNER JOIN events e ON e.track_id = t.id
                """
            ).fetchall()
        else:
            src_tracks = src_conn.execute("SELECT * FROM tracks").fetchall()

        src_aliases = (
            src_conn.execute("SELECT track_id, filename FROM track_aliases").fetchall()
            if "track_aliases" in src_tables
            else []
        )
        src_events = src_conn.execute("SELECT * FROM events ORDER BY track_id ASC, id ASC").fetchall()
        src_feedback = (
            src_conn.execute(
                "SELECT * FROM cue_suggestions WHERE status IN ('accepted', 'edited', 'rejected') ORDER BY id ASC"
            ).fetchall()
            if "cue_suggestions" in src_tables
            else []
        )
    finally:
        src_conn.close()

    now = time.time()
    legacy_to_new_track_id: Dict[int, int] = {}

    with target_db._connect() as dst_conn:
        # Mapa em memória de tracks existentes (exato + case-insensitive) para evitar duplicação
        existing_by_filename: Dict[str, int] = {}
        existing_by_lower: Dict[str, int] = {}
        for row in dst_conn.execute("SELECT id, current_filename FROM tracks").fetchall():
            fn = str(row["current_filename"])
            tid_val = int(row["id"])
            existing_by_filename[fn] = tid_val
            existing_by_lower[fn.lower()] = tid_val

        for row in src_tracks:
            row_dict = dict(row)
            legacy_id = int(row_dict["id"])
            raw_filename = str(row_dict["current_filename"] or "").strip()
            if not raw_filename:
                continue
            basename = os.path.basename(raw_filename.replace("/", "\\")) or raw_filename

            matched_id = existing_by_filename.get(basename) or existing_by_lower.get(basename.lower())
            if matched_id is not None:
                legacy_to_new_track_id[legacy_id] = matched_id
                tracks_matched += 1
                continue

            file_path = str(row_dict.get("file_path") or "") if "file_path" in src_cols else ""
            folder_path = os.path.dirname(file_path.replace("/", "\\")) if file_path else ""
            cur = dst_conn.execute(
                """
                INSERT INTO tracks (
                    current_filename, title, artist, remix, genre, rating,
                    file_path, folder_path, file_size, bpm, first_beat_ms,
                    duration_ms, key_sig, config_version, updated_at
                )
                VALUES (?, ?, ?, ?, '', 0, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    basename,
                    str(row_dict.get("title") or "") if "title" in src_cols else "",
                    str(row_dict.get("artist") or "") if "artist" in src_cols else "",
                    str(row_dict.get("remix") or "") if "remix" in src_cols else "",
                    file_path,
                    folder_path,
                    int(row_dict.get("file_size") or 0) if "file_size" in src_cols else 0,
                    float(row_dict.get("bpm") or 0.0) if "bpm" in src_cols else 0.0,
                    float(row_dict.get("first_beat_ms") or 0.0) if "first_beat_ms" in src_cols else 0.0,
                    int(row_dict.get("duration_ms") or 0) if "duration_ms" in src_cols else 0,
                    str(row_dict.get("key_sig") or "") if "key_sig" in src_cols else "",
                    float(row_dict.get("updated_at") or now) if "updated_at" in src_cols else now,
                ),
            )
            new_id = int(cur.lastrowid)
            existing_by_filename[basename] = new_id
            existing_by_lower[basename.lower()] = new_id
            legacy_to_new_track_id[legacy_id] = new_id
            tracks_imported += 1

        # Importa aliases apenas para faixas presentes no mapa
        for alias_row in src_aliases:
            mapped_tid = legacy_to_new_track_id.get(int(alias_row["track_id"]))
            alias_fn = str(alias_row["filename"] or "").strip()
            if mapped_tid and alias_fn:
                cur = dst_conn.execute(
                    "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                    (mapped_tid, alias_fn),
                )
                if cur.rowcount > 0:
                    aliases_imported += 1

        # Deduplicação idempotente por (track_id, beat_pos arredondado, actions_json)
        existing_cues: Set[Tuple[int, float, str]] = {
            (int(r["track_id"]), round(float(r["beat_pos"]), 4), str(r["actions_json"]))
            for r in dst_conn.execute("SELECT track_id, beat_pos, actions_json FROM timecues").fetchall()
        }

        for ev_row in src_events:
            ev = dict(ev_row)
            mapped_tid = legacy_to_new_track_id.get(int(ev["track_id"]))
            if not mapped_tid:
                continue

            try:
                actions = validate_timecue_actions(str(ev["preset"]), allow_legacy=True)
            except ValueError:
                timecues_invalid += 1
                continue

            actions_json = json.dumps(actions, separators=(",", ":"))
            beat_pos = float(ev.get("beat_pos") or 0.0) if "beat_pos" in ev_cols else 0.0
            time_ms = max(0, int(ev.get("time_ms") or 0))
            dedup_key = (mapped_tid, round(beat_pos, 4), actions_json)
            if dedup_key in existing_cues:
                timecues_skipped_duplicate += 1
                continue

            cue_type = str(ev.get("cue_type") or "") if "cue_type" in ev_cols else ""
            source = str(ev.get("source") or "manual") if "source" in ev_cols else "manual"
            enabled = 1 if int(ev.get("enabled", 1)) else 0

            dst_conn.execute(
                """
                INSERT INTO timecues (
                    track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                    actions_json, enabled, source, created_at, updated_at
                )
                VALUES (?, ?, ?, 'beat', '', ?, ?, ?, ?, ?, ?)
                """,
                (mapped_tid, beat_pos, time_ms, cue_type, actions_json, enabled, source, now, now),
            )
            existing_cues.add(dedup_key)
            timecues_imported += 1

        # Migra feedbacks revisados de ML (accepted / edited / rejected) de forma idempotente
        existing_fb: Set[Tuple[int, float, str]] = {
            (int(r["track_id"]), round(float(r["beat_pos"]), 4), str(r["status"]))
            for r in dst_conn.execute(
                "SELECT track_id, beat_pos, status FROM cue_suggestions WHERE status IN ('accepted', 'edited', 'rejected')"
            ).fetchall()
        }
        for fb_row in src_feedback:
            fb = dict(fb_row)
            mapped_tid = legacy_to_new_track_id.get(int(fb["track_id"]))
            if not mapped_tid:
                continue
            beat_pos = float(fb.get("beat_pos") or 0.0)
            status = str(fb.get("status") or "rejected")
            fb_key = (mapped_tid, round(beat_pos, 4), status)
            if fb_key in existing_fb:
                continue
            try:
                actions_json = json.dumps(
                    validate_timecue_actions(str(fb.get("preset") or ""), allow_legacy=True), separators=(",", ":")
                )
            except ValueError:
                continue
            acc_preset = fb.get("accepted_preset")
            acc_actions_json = None
            if acc_preset:
                try:
                    acc_actions_json = json.dumps(
                        validate_timecue_actions(str(acc_preset), allow_legacy=True), separators=(",", ":")
                    )
                except ValueError:
                    acc_actions_json = None

            dst_conn.execute(
                """
                INSERT INTO cue_suggestions (
                    track_id, beat_pos, time_ms, cue_type, actions_json, confidence,
                    reason, status, accepted_beat_pos, accepted_actions_json,
                    model_version, features_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mapped_tid,
                    beat_pos,
                    max(0, int(fb.get("time_ms") or 0)),
                    str(fb.get("cue_type") or "DROP"),
                    actions_json,
                    float(fb.get("confidence") or 0.5),
                    str(fb.get("reason") or ""),
                    status,
                    float(fb["accepted_beat_pos"]) if fb.get("accepted_beat_pos") is not None else None,
                    acc_actions_json,
                    str(fb.get("model_version") or "v1"),
                    str(fb.get("features_json") or "{}"),
                    float(fb.get("created_at") or now),
                    float(fb.get("updated_at") or now),
                ),
            )
            existing_fb.add(fb_key)
            feedbacks_imported += 1

        dst_conn.commit()

    return ImportReport(
        source_path=str(src_path.resolve()),
        tracks_imported=tracks_imported,
        tracks_matched=tracks_matched,
        aliases_imported=aliases_imported,
        timecues_imported=timecues_imported,
        timecues_skipped_duplicate=timecues_skipped_duplicate,
        timecues_invalid=timecues_invalid,
        feedbacks_imported=feedbacks_imported,
    )
