"""Banco de dados SQLite (WAL) próprio do FariaFx para faixas, TimeCues e waveforms HD."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple, Union

from ..core.models import (
    ANCHOR_MODES,
    TimeCue,
    beat_to_time_ms,
    validate_timecue_actions,
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "waveform_color_mode": "rgb",  # "rgb" (colorida 3 bandas) ou "mono" (neutra Ableton)
    "snap_step": 1.0,
    "latency_ms": 0,
    "accent_color": "#900CE5",  # Roxo de destaque definido pelo usuário
}


def _escape_like(value: str, escape_char: str = "|") -> str:
    """Escapa curingas do LIKE (% e _) para buscas literais por pasta."""
    return (
        value.replace(escape_char, escape_char * 2)
        .replace("%", f"{escape_char}%")
        .replace("_", f"{escape_char}_")
    )


class FariaDB:
    """Gerencia o banco SQLite WAL do FariaFx com integridade referencial."""

    def __init__(self, db_path: Union[str, Path] = "data/fariafx.db") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def connection(self) -> "contextlib.AbstractContextManager[sqlite3.Connection]":
        """Conexão configurada (WAL, busy_timeout, foreign_keys) para módulos de persistência irmãos."""
        return self._connect()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            if self.db_path != ":memory:":
                conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    current_filename TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    remix TEXT NOT NULL DEFAULT '',
                    genre TEXT NOT NULL DEFAULT '',
                    rating INTEGER NOT NULL DEFAULT 0,
                    file_path TEXT NOT NULL DEFAULT '',
                    folder_path TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    bpm REAL NOT NULL DEFAULT 0.0,
                    first_beat_ms REAL NOT NULL DEFAULT 0.0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    key_sig TEXT NOT NULL DEFAULT '',
                    config_version INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS track_aliases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL,
                    filename TEXT UNIQUE NOT NULL,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS timecues (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL,
                    beat_pos REAL NOT NULL DEFAULT 0.0,
                    time_ms INTEGER NOT NULL DEFAULT 0,
                    anchor_mode TEXT NOT NULL DEFAULT 'beat',
                    label TEXT NOT NULL DEFAULT '',
                    cue_type TEXT NOT NULL DEFAULT '',
                    actions_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL DEFAULT 'manual',
                    created_at REAL NOT NULL DEFAULT 0.0,
                    updated_at REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_timecues_track_beat
                    ON timecues(track_id, beat_pos, time_ms);

                CREATE TABLE IF NOT EXISTS waveform_hd (
                    track_id INTEGER PRIMARY KEY,
                    version INTEGER NOT NULL DEFAULT 2,
                    bins_per_sec INTEGER NOT NULL DEFAULT 100,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    sample_rate INTEGER NOT NULL DEFAULT 22050,
                    bin_count INTEGER NOT NULL DEFAULT 0,
                    hd_zlib_blob BLOB NOT NULL,
                    overview_blob BLOB NOT NULL,
                    updated_at REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS cue_suggestions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL,
                    beat_pos REAL NOT NULL,
                    time_ms INTEGER NOT NULL,
                    cue_type TEXT NOT NULL DEFAULT 'DROP',
                    actions_json TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.5,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    accepted_beat_pos REAL,
                    accepted_actions_json TEXT,
                    model_version TEXT NOT NULL DEFAULT 'v2',
                    features_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL DEFAULT 0.0,
                    updated_at REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS ml_models (
                    version TEXT PRIMARY KEY,
                    model_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    trained_tracks_count INTEGER NOT NULL DEFAULT 0,
                    trained_cues_count INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at REAL NOT NULL DEFAULT 0.0
                );
                """
            )
            conn.commit()

    def check_health(self) -> Dict[str, Any]:
        """Retorna métricas de saúde do banco para o painel de diagnósticos."""
        try:
            with self._connect() as conn:
                tracks_count = int(conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0])
                timecues_count = int(conn.execute("SELECT COUNT(*) FROM timecues").fetchone()[0])
                waveforms_count = int(conn.execute("SELECT COUNT(*) FROM waveform_hd").fetchone()[0])
                return {
                    "ok": True,
                    "db_path": os.path.abspath(self.db_path) if self.db_path != ":memory:" else ":memory:",
                    "tracks_count": tracks_count,
                    "timecues_count": timecues_count,
                    "waveforms_hd_count": waveforms_count,
                }
        except Exception as exc:
            return {
                "ok": False,
                "db_path": self.db_path,
                "error": str(exc),
                "tracks_count": 0,
                "timecues_count": 0,
                "waveforms_hd_count": 0,
            }

    # --- Tracks & Aliases ---

    @staticmethod
    def _extract_folder_path(file_path: str) -> str:
        if not file_path:
            return ""
        return os.path.dirname(file_path.replace("/", "\\"))

    def resolve_track_id(self, filename: str) -> Optional[int]:
        """Localiza track_id por current_filename, basename ou track_aliases."""
        if not filename:
            return None
        basename = os.path.basename(filename.replace("/", "\\")) or filename
        with self._connect() as conn:
            for candidate in (filename, basename):
                row = conn.execute(
                    "SELECT id FROM tracks WHERE current_filename = ?", (candidate,)
                ).fetchone()
                if row:
                    return int(row["id"])
                row = conn.execute(
                    "SELECT track_id FROM track_aliases WHERE filename = ?", (candidate,)
                ).fetchone()
                if row:
                    return int(row["track_id"])
        return None

    def get_or_create_track(
        self,
        filename: str,
        *,
        title: str = "",
        artist: str = "",
        remix: str = "",
        genre: str = "",
        rating: int = 0,
        file_path: str = "",
        file_size: int = 0,
        bpm: float = 0.0,
        first_beat_ms: float = 0.0,
        duration_ms: int = 0,
        key_sig: str = "",
    ) -> int:
        if not filename:
            raise ValueError("filename não pode ser vazio.")
        existing = self.resolve_track_id(filename)
        if existing is not None:
            return existing

        basename = os.path.basename(filename.replace("/", "\\")) or filename
        folder_path = self._extract_folder_path(file_path)
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tracks (
                    current_filename, title, artist, remix, genre, rating,
                    file_path, folder_path, file_size, bpm, first_beat_ms,
                    duration_ms, key_sig, config_version, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    basename,
                    title,
                    artist,
                    remix,
                    genre,
                    int(rating or 0),
                    file_path,
                    folder_path,
                    int(file_size or 0),
                    float(bpm or 0.0),
                    float(first_beat_ms or 0.0),
                    int(duration_ms or 0),
                    key_sig,
                    now,
                ),
            )
            track_id = int(cur.lastrowid)
            if filename != basename:
                conn.execute(
                    "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                    (track_id, filename),
                )
            conn.commit()
            return track_id

    def add_alias(self, track_id: int, alias_filename: str) -> None:
        if not alias_filename:
            return
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                (int(track_id), alias_filename),
            )
            conn.commit()

    def get_track(self, track_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (int(track_id),)).fetchone()
            if not row:
                return None
            item = dict(row)
            item["filename"] = item["current_filename"]
            item["file_exists"] = bool(item["file_path"] and os.path.isfile(item["file_path"]))
            return item

    def get_track_config_version(self, track_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT config_version FROM tracks WHERE id = ?", (int(track_id),)
            ).fetchone()
            return int(row["config_version"]) if row else 0

    def update_track_file_path(self, track_id: int, file_path: str) -> None:
        folder_path = self._extract_folder_path(file_path)
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET file_path = ?, folder_path = ?, updated_at = ? WHERE id = ?",
                (file_path, folder_path, time.time(), int(track_id)),
            )
            conn.commit()

    def update_track_grid(
        self,
        track_id: int,
        *,
        bpm: Optional[float] = None,
        first_beat_ms: Optional[float] = None,
        duration_ms: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Atualiza BPM, 1ª batida e duração da faixa, recalculando automaticamente o
        time_ms de todos os TimeCues ancorados em batida (anchor_mode='beat').
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT bpm, first_beat_ms, duration_ms FROM tracks WHERE id = ?",
                (int(track_id),),
            ).fetchone()
            if not row:
                return None

            new_bpm = float(bpm) if bpm is not None else float(row["bpm"])
            new_first = float(first_beat_ms) if first_beat_ms is not None else float(row["first_beat_ms"])
            new_dur = int(duration_ms) if duration_ms is not None else int(row["duration_ms"])
            now = time.time()

            conn.execute(
                """
                UPDATE tracks
                SET bpm = ?, first_beat_ms = ?, duration_ms = ?,
                    config_version = config_version + 1, updated_at = ?
                WHERE id = ?
                """,
                (new_bpm, new_first, new_dur, now, int(track_id)),
            )

            if new_bpm > 0:
                cues = conn.execute(
                    "SELECT id, beat_pos FROM timecues WHERE track_id = ? AND anchor_mode = 'beat'",
                    (int(track_id),),
                ).fetchall()
                for cue in cues:
                    recalc_ms = max(0, beat_to_time_ms(float(cue["beat_pos"]), new_bpm, new_first))
                    conn.execute(
                        "UPDATE timecues SET time_ms = ?, updated_at = ? WHERE id = ?",
                        (recalc_ms, now, int(cue["id"])),
                    )
            conn.commit()
        return self.get_track(track_id)

    def get_all_tracks_summary(
        self,
        *,
        search: str = "",
        filter_mode: str = "all",
        folder_prefix: Optional[str] = None,
        include_overview: bool = False,
    ) -> List[Dict[str, Any]]:
        """Retorna lista resumida da biblioteca com contagem de TimeCues e mini-waveform opcional."""
        where_clauses: List[str] = []
        params: List[Any] = []

        if search:
            like = f"%{search.strip()}%"
            where_clauses.append(
                "(t.current_filename LIKE ? OR t.title LIKE ? OR t.artist LIKE ? OR t.remix LIKE ? OR t.genre LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        if folder_prefix:
            norm_prefix = folder_prefix.replace("/", "\\").rstrip("\\")
            where_clauses.append(
                "(LOWER(t.folder_path) = LOWER(?) OR LOWER(t.folder_path) LIKE LOWER(?) ESCAPE '|')"
            )
            params.extend([norm_prefix, f"{_escape_like(norm_prefix)}\\%"])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        having_sql = ""
        if filter_mode == "with_cues":
            having_sql = "HAVING COUNT(tc.id) > 0"
        elif filter_mode == "without_cues":
            having_sql = "HAVING COUNT(tc.id) = 0"

        overview_col = ", w.overview_blob AS overview_blob" if include_overview else ""
        waveform_join = "LEFT JOIN waveform_hd w ON w.track_id = t.id" if include_overview else ""

        query = f"""
            SELECT
                t.id, t.current_filename, t.title, t.artist, t.remix, t.genre, t.rating,
                t.file_path, t.folder_path, t.file_size, t.bpm, t.first_beat_ms,
                t.duration_ms, t.key_sig, t.config_version, t.updated_at,
                COUNT(tc.id) AS timecue_count
                {overview_col}
            FROM tracks t
            LEFT JOIN timecues tc ON tc.track_id = t.id
            {waveform_join}
            {where_sql}
            GROUP BY t.id
            {having_sql}
            ORDER BY t.artist COLLATE NOCASE ASC, t.title COLLATE NOCASE ASC, t.current_filename COLLATE NOCASE ASC
        """

        results: List[Dict[str, Any]] = []
        with self._connect() as conn:
            for row in conn.execute(query, params).fetchall():
                item = dict(row)
                item["filename"] = item["current_filename"]
                if include_overview:
                    blob = item.pop("overview_blob", None)
                    item["overview_b64"] = base64.b64encode(blob).decode("ascii") if blob else None
                results.append(item)
        return results

    # --- TimeCues CRUD ---

    @staticmethod
    def _row_to_timecue(row: sqlite3.Row) -> TimeCue:
        actions = validate_timecue_actions(row["actions_json"])
        return TimeCue(
            id=int(row["id"]),
            track_id=int(row["track_id"]),
            beat_pos=float(row["beat_pos"]),
            time_ms=int(row["time_ms"]),
            actions=actions,
            anchor_mode=str(row["anchor_mode"] or "beat"),
            label=str(row["label"] or ""),
            cue_type=str(row["cue_type"] or ""),
            enabled=bool(row["enabled"]),
            source=str(row["source"] or "manual"),
            created_at=float(row["created_at"] or 0.0),
            updated_at=float(row["updated_at"] or 0.0),
        )

    def get_timecues(self, track_id: int) -> List[TimeCue]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM timecues
                WHERE track_id = ?
                ORDER BY beat_pos ASC, time_ms ASC, id ASC
                """,
                (int(track_id),),
            ).fetchall()
            return [self._row_to_timecue(r) for r in rows]

    def add_timecue(
        self,
        track_id: int,
        *,
        beat_pos: float,
        time_ms: int,
        actions: Union[str, Dict[str, Any]],
        anchor_mode: str = "beat",
        label: str = "",
        cue_type: str = "",
        enabled: bool = True,
        source: str = "manual",
    ) -> TimeCue:
        if anchor_mode not in ANCHOR_MODES:
            raise ValueError(f"anchor_mode inválido: {anchor_mode!r}")
        validated = validate_timecue_actions(actions)
        actions_json = json.dumps(validated, separators=(",", ":"))
        now = time.time()

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO timecues (
                    track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                    actions_json, enabled, source, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(track_id),
                    float(beat_pos),
                    max(0, int(time_ms)),
                    anchor_mode,
                    str(label or "").strip(),
                    str(cue_type or "").strip(),
                    actions_json,
                    1 if enabled else 0,
                    str(source or "manual").strip(),
                    now,
                    now,
                ),
            )
            cue_id = int(cur.lastrowid)
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(track_id)),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM timecues WHERE id = ?", (cue_id,)).fetchone()
            return self._row_to_timecue(row)

    def update_timecue(
        self,
        cue_id: int,
        *,
        beat_pos: Optional[float] = None,
        time_ms: Optional[int] = None,
        actions: Optional[Union[str, Dict[str, Any]]] = None,
        anchor_mode: Optional[str] = None,
        label: Optional[str] = None,
        cue_type: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> Optional[TimeCue]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM timecues WHERE id = ?", (int(cue_id),)).fetchone()
            if not row:
                return None

            new_beat = float(beat_pos) if beat_pos is not None else float(row["beat_pos"])
            new_ms = max(0, int(time_ms)) if time_ms is not None else int(row["time_ms"])
            new_mode = anchor_mode if anchor_mode is not None else str(row["anchor_mode"])
            if new_mode not in ANCHOR_MODES:
                raise ValueError(f"anchor_mode inválido: {new_mode!r}")

            if actions is not None:
                validated = validate_timecue_actions(actions)
                new_actions_json = json.dumps(validated, separators=(",", ":"))
            else:
                new_actions_json = row["actions_json"]

            new_label = str(label).strip() if label is not None else str(row["label"])
            new_type = str(cue_type).strip() if cue_type is not None else str(row["cue_type"])
            new_enabled = (1 if enabled else 0) if enabled is not None else int(row["enabled"])
            now = time.time()

            conn.execute(
                """
                UPDATE timecues
                SET beat_pos = ?, time_ms = ?, anchor_mode = ?, label = ?, cue_type = ?,
                    actions_json = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_beat, new_ms, new_mode, new_label, new_type, new_actions_json, new_enabled, now, int(cue_id)),
            )
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(row["track_id"])),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM timecues WHERE id = ?", (int(cue_id),)).fetchone()
            return self._row_to_timecue(updated)

    def delete_timecue(self, cue_id: int) -> Optional[int]:
        """Remove o TimeCue e retorna o track_id afetado (ou None se inexistente)."""
        with self._connect() as conn:
            row = conn.execute("SELECT track_id FROM timecues WHERE id = ?", (int(cue_id),)).fetchone()
            if not row:
                return None
            track_id = int(row["track_id"])
            conn.execute("DELETE FROM timecues WHERE id = ?", (int(cue_id),))
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (time.time(), track_id),
            )
            conn.commit()
            return track_id

    # --- Waveform HD Cache ---

    def save_waveform_hd(
        self,
        track_id: int,
        *,
        bins_per_sec: int,
        duration_ms: int,
        sample_rate: int,
        bin_count: int,
        hd_zlib_blob: bytes,
        overview_blob: bytes,
        version: int = 2,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO waveform_hd (
                    track_id, version, bins_per_sec, duration_ms, sample_rate,
                    bin_count, hd_zlib_blob, overview_blob, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id) DO UPDATE SET
                    version = excluded.version,
                    bins_per_sec = excluded.bins_per_sec,
                    duration_ms = excluded.duration_ms,
                    sample_rate = excluded.sample_rate,
                    bin_count = excluded.bin_count,
                    hd_zlib_blob = excluded.hd_zlib_blob,
                    overview_blob = excluded.overview_blob,
                    updated_at = excluded.updated_at
                """,
                (
                    int(track_id),
                    int(version),
                    int(bins_per_sec),
                    int(duration_ms),
                    int(sample_rate),
                    int(bin_count),
                    sqlite3.Binary(hd_zlib_blob),
                    sqlite3.Binary(overview_blob),
                    time.time(),
                ),
            )
            conn.commit()

    def get_waveform_hd(self, track_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM waveform_hd WHERE track_id = ?", (int(track_id),)
            ).fetchone()
            if not row:
                return None
            return {
                "track_id": int(row["track_id"]),
                "version": int(row["version"]),
                "bins_per_sec": int(row["bins_per_sec"]),
                "duration_ms": int(row["duration_ms"]),
                "sample_rate": int(row["sample_rate"]),
                "bin_count": int(row["bin_count"]),
                "hd_zlib_blob": bytes(row["hd_zlib_blob"]),
                "overview_blob": bytes(row["overview_blob"]),
                "updated_at": float(row["updated_at"]),
            }

    # --- Settings ---

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
            if not row:
                return DEFAULT_SETTINGS.get(key, default)
            return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), time.time()),
            )
            conn.commit()

    def get_all_settings(self) -> Dict[str, Any]:
        settings = dict(DEFAULT_SETTINGS)
        with self._connect() as conn:
            for row in conn.execute("SELECT key, value_json FROM app_settings").fetchall():
                settings[row["key"]] = json.loads(row["value_json"])
        return settings

    # --- Sincronização de Biblioteca VirtualDJ & Consultas Auxiliares ---

    def sync_vdj_library(self, vdj_tracks: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Indexa faixas lidas (somente-leitura) do database.xml do VirtualDJ no banco do FariaFx,
        sem duplicar faixas nem sobrescrever TimeCues existentes.
        """
        from ..library.readonly_io import normalize_track_stem

        imported = 0
        updated = 0
        bpm_updated = 0
        ambiguous_list: List[Dict[str, Any]] = []
        now = time.time()

        vdj_by_stem: Dict[str, Dict[str, Any]] = {}
        for item in vdj_tracks:
            bname = (item.get("filename") or "").strip()
            stem = item.get("norm_stem") or normalize_track_stem(bname)
            item_bpm = float(item.get("bpm", 0.0) or 0.0)
            if stem and item_bpm > 0:
                prev = vdj_by_stem.get(stem)
                if not prev or (item.get("has_beatgrid") and not prev.get("has_beatgrid")):
                    vdj_by_stem[stem] = item

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")

            for item in vdj_tracks:
                basename = (item.get("filename") or "").strip()
                if not basename:
                    continue

                resolved_path = item.get("resolved_file_path") or item.get("vdj_file_path") or ""
                vdj_path = item.get("vdj_file_path") or ""
                file_size = int(item.get("file_size") or 0)
                bpm = float(item.get("bpm") or 0.0)
                first_beat_ms = float(item.get("first_beat_ms") or 0.0)
                has_beatgrid = bool(item.get("has_beatgrid")) or (first_beat_ms != 0.0)
                duration_ms = int(item.get("duration_ms") or 0)
                artist = str(item.get("artist") or "")
                title = str(item.get("title") or "")
                remix = str(item.get("remix") or "")
                genre = str(item.get("genre") or "")
                key_sig = str(item.get("key_sig") or "")
                amb_paths = item.get("ambiguous_paths") or []

                if len(amb_paths) > 1:
                    ambiguous_list.append({"filename": basename, "candidates": list(amb_paths)})
                    if not (resolved_path and os.path.isfile(resolved_path)):
                        continue

                row = conn.execute(
                    "SELECT id, file_path, file_size, bpm, first_beat_ms, duration_ms FROM tracks WHERE current_filename = ?",
                    (basename,),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        """
                        SELECT t.id, t.file_path, t.file_size, t.bpm, t.first_beat_ms, t.duration_ms
                        FROM tracks t
                        JOIN track_aliases a ON a.track_id = t.id
                        WHERE a.filename = ? OR a.filename = ?
                        """,
                        (basename, resolved_path),
                    ).fetchone()

                if row:
                    track_id = int(row["id"])
                    old_path = str(row["file_path"] or "")
                    old_size = int(row["file_size"] or 0)
                    old_bpm = float(row["bpm"] or 0.0)
                    old_fb = float(row["first_beat_ms"] or 0.0)
                    old_dur = int(row["duration_ms"] or 0)

                    eff_bpm = bpm if bpm > 0 else old_bpm
                    eff_fb = first_beat_ms if has_beatgrid else old_fb
                    eff_dur = duration_ms if duration_ms > 0 else old_dur
                    eff_path = (
                        resolved_path
                        if (resolved_path and (not old_path or not os.path.isfile(old_path)))
                        else (old_path or resolved_path)
                    )
                    eff_folder = self._extract_folder_path(eff_path)
                    eff_size = file_size if file_size > 0 else old_size

                    if eff_bpm > 0 and (abs(eff_bpm - old_bpm) > 1e-4 or abs(eff_fb - old_fb) > 1e-2):
                        bpm_updated += 1

                    conn.execute(
                        """
                        UPDATE tracks
                        SET title = CASE WHEN title = '' THEN ? ELSE title END,
                            artist = CASE WHEN artist = '' THEN ? ELSE artist END,
                            remix = CASE WHEN remix = '' THEN ? ELSE remix END,
                            genre = CASE WHEN genre = '' THEN ? ELSE genre END,
                            file_path = ?,
                            folder_path = ?,
                            file_size = ?,
                            bpm = ?,
                            first_beat_ms = ?,
                            duration_ms = ?,
                            key_sig = CASE WHEN key_sig = '' THEN ? ELSE key_sig END,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            title,
                            artist,
                            remix,
                            genre,
                            eff_path,
                            eff_folder,
                            eff_size,
                            eff_bpm,
                            eff_fb,
                            eff_dur,
                            key_sig,
                            now,
                            track_id,
                        ),
                    )
                    if resolved_path:
                        conn.execute(
                            "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                            (track_id, resolved_path),
                        )
                    if vdj_path and vdj_path != resolved_path:
                        conn.execute(
                            "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                            (track_id, vdj_path),
                        )
                    updated += 1
                else:
                    folder_path = self._extract_folder_path(resolved_path)
                    cur = conn.execute(
                        """
                        INSERT INTO tracks (
                            current_filename, title, artist, remix, genre, rating,
                            file_path, folder_path, file_size, bpm, first_beat_ms,
                            duration_ms, key_sig, config_version, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                        """,
                        (
                            basename,
                            title,
                            artist,
                            remix,
                            genre,
                            resolved_path,
                            folder_path,
                            file_size,
                            bpm,
                            first_beat_ms,
                            duration_ms,
                            key_sig,
                            now,
                        ),
                    )
                    track_id = int(cur.lastrowid)
                    if bpm > 0:
                        bpm_updated += 1
                    if resolved_path:
                        conn.execute(
                            "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                            (track_id, resolved_path),
                        )
                    if vdj_path and vdj_path != resolved_path:
                        conn.execute(
                            "INSERT OR IGNORE INTO track_aliases (track_id, filename) VALUES (?, ?)",
                            (track_id, vdj_path),
                        )
                    imported += 1

            # Segunda passagem: vincula faixas sem BPM pelo stem normalizado ou padrão no nome
            for row in conn.execute("SELECT id, current_filename, bpm, first_beat_ms, duration_ms FROM tracks").fetchall():
                t_id = int(row["id"])
                cur_fname = str(row["current_filename"] or "")
                cur_bpm = float(row["bpm"] or 0.0)
                cur_fb = float(row["first_beat_ms"] or 0.0)
                cur_dur = int(row["duration_ms"] or 0)

                stem = normalize_track_stem(cur_fname)
                donor = vdj_by_stem.get(stem) if stem else None
                if donor:
                    d_bpm = float(donor.get("bpm") or 0.0)
                    d_fb = float(donor.get("first_beat_ms") or 0.0)
                    d_has_bg = bool(donor.get("has_beatgrid")) or (d_fb != 0.0)
                    d_dur = int(donor.get("duration_ms") or 0)
                    new_bpm = d_bpm if d_bpm > 0 else cur_bpm
                    new_fb = d_fb if d_has_bg else cur_fb
                    new_dur = cur_dur if cur_dur > 0 else d_dur
                    if new_bpm > 0 and (abs(new_bpm - cur_bpm) > 1e-4 or abs(new_fb - cur_fb) > 1e-2):
                        conn.execute(
                            "UPDATE tracks SET bpm = ?, first_beat_ms = ?, duration_ms = ?, updated_at = ? WHERE id = ?",
                            (new_bpm, new_fb, new_dur, now, t_id),
                        )
                        bpm_updated += 1
                elif cur_bpm <= 0:
                    match = re.search(r"(?<!\d)(\d{2,3}(?:\.\d+)?)\s*bpm\b", cur_fname, flags=re.IGNORECASE)
                    if not match:
                        match = re.search(
                            r"^\[\s*\d{1,2}[AB]\s*[,/\-]\s*(\d{2,3}(?:\.\d+)?)\s*\]",
                            cur_fname,
                            flags=re.IGNORECASE,
                        )
                    if match:
                        parsed_bpm = float(match.group(1))
                        if 40.0 <= parsed_bpm <= 260.0:
                            conn.execute(
                                "UPDATE tracks SET bpm = ?, updated_at = ? WHERE id = ?",
                                (parsed_bpm, now, t_id),
                            )
                            bpm_updated += 1

            conn.commit()

        return {
            "imported": imported,
            "updated": updated,
            "bpm_updated": bpm_updated,
            "ambiguous": ambiguous_list,
        }

    def get_tracks_missing_audio(self) -> List[Dict[str, Any]]:
        """Retorna faixas cujo file_path está vazio ou não existe no disco atual."""
        missing: List[Dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, current_filename, file_path, file_size FROM tracks ORDER BY id ASC"
            ).fetchall()
            alias_rows = conn.execute("SELECT track_id, filename FROM track_aliases").fetchall()
            aliases_by_tid: Dict[int, List[str]] = {}
            for a in alias_rows:
                aliases_by_tid.setdefault(int(a["track_id"]), []).append(str(a["filename"]))

            for r in rows:
                fp = str(r["file_path"] or "")
                if not fp or not os.path.isfile(fp):
                    tid = int(r["id"])
                    missing.append(
                        {
                            "id": tid,
                            "filename": str(r["current_filename"]),
                            "file_path": fp,
                            "file_size": int(r["file_size"] or 0),
                            "aliases": aliases_by_tid.get(tid, []),
                        }
                    )
        return missing

    def get_tracks_by_ids(
        self,
        track_ids: Iterable[int],
        *,
        include_overview: bool = False,
    ) -> List[Dict[str, Any]]:
        """Retorna resumo de faixas preservando exatamente a ordem dos IDs fornecidos (playlists)."""
        ordered_ids = [int(tid) for tid in track_ids]
        if not ordered_ids:
            return []
        unique_ids = list(dict.fromkeys(ordered_ids))
        placeholders = ",".join("?" for _ in unique_ids)
        overview_col = ", w.overview_blob AS overview_blob" if include_overview else ""
        waveform_join = "LEFT JOIN waveform_hd w ON w.track_id = t.id" if include_overview else ""
        query = f"""
            SELECT
                t.id, t.current_filename, t.title, t.artist, t.remix, t.genre, t.rating,
                t.file_path, t.folder_path, t.file_size, t.bpm, t.first_beat_ms,
                t.duration_ms, t.key_sig, t.config_version, t.updated_at,
                COUNT(tc.id) AS timecue_count
                {overview_col}
            FROM tracks t
            LEFT JOIN timecues tc ON tc.track_id = t.id
            {waveform_join}
            WHERE t.id IN ({placeholders})
            GROUP BY t.id
        """
        by_id: Dict[int, Dict[str, Any]] = {}
        with self._connect() as conn:
            for row in conn.execute(query, unique_ids).fetchall():
                item = dict(row)
                item["filename"] = item["current_filename"]
                if include_overview:
                    blob = item.pop("overview_blob", None)
                    item["overview_b64"] = base64.b64encode(blob).decode("ascii") if blob else None
                by_id[int(item["id"])] = item
        return [by_id[tid] for tid in ordered_ids if tid in by_id]

    def backfill_grid_from_timecues(self) -> int:
        """
        Para faixas com TimeCues manuais (beat_pos e time_ms > 0) mas bpm <= 0,
        infere BPM e first_beat_ms pela relação linear time_ms = fb + beat * (60000 / bpm).
        """
        updated = 0
        with self._connect() as conn:
            candidates = conn.execute(
                "SELECT id FROM tracks WHERE COALESCE(bpm, 0) <= 0"
            ).fetchall()
            for row in candidates:
                tid = int(row["id"])
                pts = conn.execute(
                    "SELECT beat_pos, time_ms FROM timecues WHERE track_id = ? AND time_ms > 0 ORDER BY beat_pos ASC",
                    (tid,),
                ).fetchall()
                inf_bpm = 0.0
                inf_fb = 0.0
                if len(pts) >= 2:
                    b1, t1 = float(pts[0]["beat_pos"]), float(pts[0]["time_ms"])
                    b2, t2 = float(pts[-1]["beat_pos"]), float(pts[-1]["time_ms"])
                    if abs(b2 - b1) > 1.0 and abs(t2 - t1) > 100.0:
                        ms_per_beat = (t2 - t1) / (b2 - b1)
                        if 200.0 <= ms_per_beat <= 1500.0:
                            inf_bpm = round(60000.0 / ms_per_beat, 2)
                            inf_fb = round(t1 - b1 * ms_per_beat, 1)
                elif len(pts) == 1:
                    b1, t1 = float(pts[0]["beat_pos"]), float(pts[0]["time_ms"])
                    if b1 > 0 and t1 > 0:
                        ms_per_beat = t1 / b1
                        if 200.0 <= ms_per_beat <= 1500.0:
                            inf_bpm = round(60000.0 / ms_per_beat, 2)
                            inf_fb = 0.0
                if 60.0 <= inf_bpm <= 200.0:
                    conn.execute(
                        "UPDATE tracks SET bpm = ?, first_beat_ms = ?, updated_at = ? WHERE id = ?",
                        (inf_bpm, inf_fb, time.time(), tid),
                    )
                    updated += 1
            if updated > 0:
                conn.commit()
        return updated

    # --- Sugestões ML & Feedback ---

    @staticmethod
    def _row_to_suggestion(row: sqlite3.Row) -> Dict[str, Any]:
        actions = validate_timecue_actions(row["actions_json"])
        accepted_actions = (
            validate_timecue_actions(row["accepted_actions_json"])
            if row["accepted_actions_json"]
            else None
        )
        return {
            "id": int(row["id"]),
            "track_id": int(row["track_id"]),
            "beat_pos": float(row["beat_pos"]),
            "time_ms": int(row["time_ms"]),
            "cue_type": str(row["cue_type"]),
            "actions": actions,
            "confidence": round(float(row["confidence"]), 3),
            "reason": str(row["reason"] or ""),
            "status": str(row["status"]),
            "accepted_beat_pos": float(row["accepted_beat_pos"]) if row["accepted_beat_pos"] is not None else None,
            "accepted_actions": accepted_actions,
            "model_version": str(row["model_version"] or "v2"),
            "features": json.loads(row["features_json"]) if row["features_json"] else {},
        }

    def save_suggestions(
        self,
        track_id: int,
        suggestions: List[Dict[str, Any]],
        model_version: str = "v2",
    ) -> List[Dict[str, Any]]:
        """Substitui sugestões pendentes preservando feedbacks já revisados para treinos futuros."""
        now = time.time()
        saved: List[Dict[str, Any]] = []
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "DELETE FROM cue_suggestions WHERE track_id = ? AND status = 'pending'",
                (int(track_id),),
            )
            for s in suggestions:
                actions = validate_timecue_actions(s["actions"])
                actions_json = json.dumps(actions, separators=(",", ":"))
                feats_json = json.dumps(s.get("features", {}), separators=(",", ":"))
                cur = conn.execute(
                    """
                    INSERT INTO cue_suggestions (
                        track_id, beat_pos, time_ms, cue_type, actions_json, confidence,
                        reason, status, model_version, features_json, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                    """,
                    (
                        int(track_id),
                        float(s.get("beat_pos", 0.0)),
                        max(0, int(s.get("time_ms", 0))),
                        str(s.get("cue_type", "DROP")),
                        actions_json,
                        float(s.get("confidence", 0.5)),
                        str(s.get("reason", "")),
                        str(model_version),
                        feats_json,
                        now,
                        now,
                    ),
                )
                item = dict(s)
                item["id"] = int(cur.lastrowid)
                item["track_id"] = int(track_id)
                item["actions"] = actions
                item["status"] = "pending"
                item["model_version"] = str(model_version)
                saved.append(item)
            conn.commit()
        return saved

    def get_suggestions(self, track_id: int, include_resolved: bool = False) -> List[Dict[str, Any]]:
        where = "WHERE track_id = ?" if include_resolved else "WHERE track_id = ? AND status = 'pending'"
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM cue_suggestions {where} ORDER BY beat_pos ASC, id ASC",
                (int(track_id),),
            ).fetchall()
            return [self._row_to_suggestion(r) for r in rows]

    def get_suggestion_by_id(self, suggestion_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cue_suggestions WHERE id = ?", (int(suggestion_id),)
            ).fetchone()
            return self._row_to_suggestion(row) if row else None

    def record_suggestion_feedback(
        self,
        suggestion_id: int,
        decision: str,
        *,
        accepted_beat_pos: Optional[float] = None,
        accepted_time_ms: Optional[int] = None,
        accepted_actions: Optional[Union[str, Dict[str, Any]]] = None,
        accepted_cue_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Registra aceite/edição/rejeição de uma sugestão e cria o TimeCue correspondente se aceita."""
        sug = self.get_suggestion_by_id(suggestion_id)
        if not sug:
            return None

        track_id = int(sug["track_id"])
        now = time.time()
        eff_beat = float(accepted_beat_pos if accepted_beat_pos is not None else sug["beat_pos"])
        eff_time = max(0, int(accepted_time_ms if accepted_time_ms is not None else sug["time_ms"]))
        eff_actions = validate_timecue_actions(accepted_actions if accepted_actions is not None else sug["actions"])
        eff_actions_json = json.dumps(eff_actions, separators=(",", ":"))
        orig_actions_json = json.dumps(sug["actions"], separators=(",", ":"))
        eff_type = str(accepted_cue_type if accepted_cue_type is not None else sug["cue_type"])

        if decision in ("accepted", "edited"):
            beat_changed = abs(eff_beat - sug["beat_pos"]) > 0.05
            actions_changed = eff_actions_json != orig_actions_json
            final_status = "edited" if (decision == "edited" or beat_changed or actions_changed) else "accepted"
            cue_source = "ml_edited" if final_status == "edited" else "ml_accepted"
        else:
            final_status = "rejected"
            cue_source = None

        created_timecue_id: Optional[int] = None
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE cue_suggestions
                SET status = ?, accepted_beat_pos = ?, accepted_actions_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    final_status,
                    eff_beat if cue_source else None,
                    eff_actions_json if cue_source else None,
                    now,
                    int(suggestion_id),
                ),
            )
            if cue_source is not None:
                cur = conn.execute(
                    """
                    INSERT INTO timecues (
                        track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                        actions_json, enabled, source, created_at, updated_at
                    )
                    VALUES (?, ?, ?, 'beat', '', ?, ?, 1, ?, ?, ?)
                    """,
                    (track_id, eff_beat, eff_time, eff_type, eff_actions_json, cue_source, now, now),
                )
                created_timecue_id = int(cur.lastrowid)
                conn.execute(
                    "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                    (now, track_id),
                )
            conn.commit()

        return {
            "suggestion_id": int(suggestion_id),
            "track_id": track_id,
            "status": final_status,
            "source": cue_source,
            "created_timecue_id": created_timecue_id,
            "beat_pos": eff_beat,
            "actions": eff_actions,
        }

    def get_all_suggestion_feedback(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM cue_suggestions
                WHERE status IN ('accepted', 'edited', 'rejected')
                ORDER BY updated_at ASC
                """
            ).fetchall()
            return [self._row_to_suggestion(r) for r in rows]

    def save_ml_model(
        self,
        version: str,
        model_dict: Dict[str, Any],
        metrics_dict: Dict[str, Any],
        trained_tracks_count: int,
        trained_cues_count: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ml_models (
                    version, model_json, metrics_json, trained_tracks_count, trained_cues_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(version) DO UPDATE SET
                    model_json = excluded.model_json,
                    metrics_json = excluded.metrics_json,
                    trained_tracks_count = excluded.trained_tracks_count,
                    trained_cues_count = excluded.trained_cues_count,
                    created_at = excluded.created_at
                """,
                (
                    str(version),
                    json.dumps(model_dict),
                    json.dumps(metrics_dict),
                    int(trained_tracks_count),
                    int(trained_cues_count),
                    time.time(),
                ),
            )
            conn.commit()

    def get_latest_ml_model(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT version, model_json, metrics_json, trained_tracks_count, trained_cues_count, created_at
                FROM ml_models
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            return {
                "version": str(row["version"]),
                "model": json.loads(row["model_json"]),
                "metrics": json.loads(row["metrics_json"]) if row["metrics_json"] else {},
                "trained_tracks_count": int(row["trained_tracks_count"]),
                "trained_cues_count": int(row["trained_cues_count"]),
                "created_at": float(row["created_at"]),
            }
