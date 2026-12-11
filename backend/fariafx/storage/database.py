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
    AUTOMATION_LANES,
    SCENE_MODES,
    TimeCue,
    TrackScene,
    beat_to_time_ms,
    beat_to_time_ms_track,
    empty_automation_lanes,
    format_beat_to_bars,
    normalize_automation_lanes,
    normalize_automation_points,
    normalize_beatgrid_markers,
    time_ms_to_beat_track,
    validate_scene_exit_mode,
    validate_scene_step_beats,
    validate_timecue_actions,
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "waveform_color_mode": "rgb",  # "rgb" (colorida 3 bandas) ou "mono" (neutra Ableton)
    "snap_step": 1.0,
    "latency_ms": 0,
    "accent_color": "#900CE5",  # Roxo de destaque definido pelo usuário
    "show_structure_strip": True,
    "confirm_timecue_delete": True,
    "studio_custom_colors": [],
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

                CREATE TABLE IF NOT EXISTS track_scenes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id INTEGER NOT NULL,
                    start_beat REAL NOT NULL DEFAULT 0.0,
                    end_beat REAL NOT NULL DEFAULT 16.0,
                    start_ms INTEGER NOT NULL DEFAULT 0,
                    end_ms INTEGER NOT NULL DEFAULT 0,
                    label TEXT NOT NULL DEFAULT '',
                    scene_mode TEXT NOT NULL DEFAULT 'stick_campfire_pulse',
                    step_beats REAL NOT NULL DEFAULT 4.0,
                    exit_mode TEXT NOT NULL DEFAULT 'restore',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL DEFAULT 0.0,
                    updated_at REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_track_scenes_track_beat
                    ON track_scenes(track_id, start_beat, end_beat);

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
                    label TEXT NOT NULL DEFAULT '',
                    cue_type TEXT NOT NULL DEFAULT 'DROP',
                    event_type TEXT NOT NULL DEFAULT '',
                    actions_json TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.5,
                    downbeat_offset_ms REAL NOT NULL DEFAULT 0.0,
                    is_ambiguous INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    accepted_beat_pos REAL,
                    accepted_actions_json TEXT,
                    model_version TEXT NOT NULL DEFAULT 'dsp-1.0.0',
                    features_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL DEFAULT 0.0,
                    updated_at REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY(track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS track_structures (
                    track_id INTEGER PRIMARY KEY,
                    analysis_version TEXT NOT NULL DEFAULT 'dsp-1.0.0',
                    bpm_used REAL NOT NULL DEFAULT 0.0,
                    first_beat_ms_used REAL NOT NULL DEFAULT 0.0,
                    tempo_json TEXT NOT NULL DEFAULT '{}',
                    segments_json TEXT NOT NULL DEFAULT '[]',
                    events_json TEXT NOT NULL DEFAULT '[]',
                    diagnostics_json TEXT NOT NULL DEFAULT '{}',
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
            # Migração compatível de bancos existentes (preserva todos os dados do usuário)
            existing_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(cue_suggestions)").fetchall()
            }
            for col_name, col_def in (
                ("label", "TEXT NOT NULL DEFAULT ''"),
                ("event_type", "TEXT NOT NULL DEFAULT ''"),
                ("downbeat_offset_ms", "REAL NOT NULL DEFAULT 0.0"),
                ("is_ambiguous", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE cue_suggestions ADD COLUMN {col_name} {col_def}")
            # Migração compatível da coluna exit_mode em bancos que já criaram track_scenes
            scene_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(track_scenes)").fetchall()
            }
            if "exit_mode" not in scene_cols:
                conn.execute(
                    "ALTER TABLE track_scenes ADD COLUMN exit_mode TEXT NOT NULL DEFAULT 'restore'"
                )
            # Atualiza apenas cadências antigas fora do catálogo oficial em Bars (2, 4, 8, 16 beats) para 1 Bar (4.0)
            conn.execute("UPDATE track_scenes SET step_beats = 4.0 WHERE step_beats NOT IN (2.0, 4.0, 8.0, 16.0)")
            # Migração compatível de grade dinâmica (beatgrid_json) em tracks
            track_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(tracks)").fetchall()
            }
            if "beatgrid_json" not in track_cols:
                conn.execute("ALTER TABLE tracks ADD COLUMN beatgrid_json TEXT NOT NULL DEFAULT '[]'")
            if "brightness_automation_json" not in track_cols:
                conn.execute(
                    "ALTER TABLE tracks ADD COLUMN brightness_automation_json TEXT NOT NULL DEFAULT '[]'"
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

    @staticmethod
    def _parse_beatgrid_json(
        raw_json: Optional[str],
        bpm: float,
        first_beat_ms: float,
    ) -> List[Dict[str, Any]]:
        if not raw_json or raw_json == "[]":
            return []
        try:
            loaded = json.loads(raw_json)
        except Exception:
            return []
        if not isinstance(loaded, list) or not loaded:
            return []
        return normalize_beatgrid_markers(
            loaded,
            fallback_bpm=float(bpm or 0.0),
            fallback_first_beat_ms=float(first_beat_ms or 0.0),
            filter_micro_variations=False,
        )

    @staticmethod
    def _has_manual_beatgrid(raw_json: Optional[str]) -> bool:
        if not raw_json or raw_json == "[]":
            return False
        try:
            loaded = json.loads(raw_json)
        except Exception:
            return False
        return isinstance(loaded, list) and any(
            isinstance(m, dict) and m.get("source") == "manual" for m in loaded
        )

    @staticmethod
    def _parse_automation_json(raw_json: Optional[str]) -> Dict[str, List[Dict[str, float]]]:
        if not raw_json or raw_json in ("[]", "{}"):
            return empty_automation_lanes()
        try:
            loaded = json.loads(raw_json)
        except Exception:
            return empty_automation_lanes()
        try:
            return normalize_automation_lanes(loaded)
        except (ValueError, TypeError):
            return empty_automation_lanes()

    def get_track(self, track_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (int(track_id),)).fetchone()
            if not row:
                return None
            item = dict(row)
            item["filename"] = item["current_filename"]
            item["file_exists"] = bool(item["file_path"] and os.path.isfile(item["file_path"]))
            beatgrid = self._parse_beatgrid_json(
                item.pop("beatgrid_json", "[]"),
                float(item.get("bpm") or 0.0),
                float(item.get("first_beat_ms") or 0.0),
            )
            item["beatgrid"] = beatgrid
            item["dynamic_bpm"] = len(beatgrid) > 1
            item["brightness_automation"] = self._parse_automation_json(
                item.pop("brightness_automation_json", "[]")
            )
            return item

    def set_brightness_automation(
        self,
        track_id: int,
        payload: Any,
        *,
        lane: Optional[str] = None,
    ) -> Optional[Dict[str, List[Dict[str, float]]]]:
        """
        Salva a automação de brilho em 3 camadas (`global`, `stick`, `beam`).
        Quando `lane` é informado, atualiza apenas aquela camada preservando as demais.
        """
        if lane is not None:
            lane_clean = str(lane).strip().lower()
            if lane_clean not in AUTOMATION_LANES:
                raise ValueError(f"Camada de automação inválida: {lane!r}. Esperado {AUTOMATION_LANES}.")
            if not isinstance(payload, list):
                raise ValueError(f"A camada '{lane_clean}' deve ser uma lista de pontos.")
            lane_pts = normalize_automation_points(payload)
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT brightness_automation_json FROM tracks WHERE id = ?",
                    (int(track_id),),
                ).fetchone()
                if not row:
                    return None
                lanes = self._parse_automation_json(row["brightness_automation_json"])
                lanes[lane_clean] = lane_pts
                payload_json = json.dumps(lanes, separators=(",", ":"))
                now = time.time()
                conn.execute(
                    """
                    UPDATE tracks
                    SET brightness_automation_json = ?, config_version = config_version + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (payload_json, now, int(track_id)),
                )
                conn.commit()
            return lanes

        normalized = normalize_automation_lanes(payload)
        payload_json = json.dumps(normalized, separators=(",", ":"))
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE tracks
                SET brightness_automation_json = ?, config_version = config_version + 1, updated_at = ?
                WHERE id = ?
                """,
                (payload_json, now, int(track_id)),
            )
            if int(cur.rowcount or 0) == 0:
                return None
            conn.commit()
        return normalized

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
        beatgrid: Optional[List[Dict[str, Any]]] = None,
        preserve_cue_time: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        Atualiza BPM, 1ª batida, duração e eventuais marcadores de BPM dinâmico (`beatgrid`),
        recalculando TimeCues e Cenas pela grade resultante.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT bpm, first_beat_ms, duration_ms, beatgrid_json FROM tracks WHERE id = ?",
                (int(track_id),),
            ).fetchone()
            if not row:
                return None

            old_bpm = float(row["bpm"] or 0.0)
            old_first = float(row["first_beat_ms"] or 0.0)
            old_grid = self._parse_beatgrid_json(row["beatgrid_json"], old_bpm, old_first)
            new_dur = int(duration_ms) if duration_ms is not None else int(row["duration_ms"])
            now = time.time()

            if beatgrid is not None:
                if len(beatgrid) == 0:
                    new_bpm = float(bpm) if bpm is not None else old_bpm
                    new_first = float(first_beat_ms) if first_beat_ms is not None else old_first
                    norm_grid: List[Dict[str, Any]] = (
                        [{"time_ms": round(new_first, 3), "bpm": round(new_bpm, 4), "beat_pos": 0.0, "source": "manual"}]
                        if new_bpm > 0
                        else []
                    )
                else:
                    norm_grid = normalize_beatgrid_markers(
                        beatgrid,
                        fallback_bpm=float(bpm) if bpm is not None else old_bpm,
                        fallback_first_beat_ms=float(first_beat_ms) if first_beat_ms is not None else old_first,
                        filter_micro_variations=False,
                    )
                    for m in norm_grid:
                        m.setdefault("source", "manual")
                    if not norm_grid:
                        raise ValueError("Nenhum marcador de BPM válido informado.")
                    new_bpm = float(bpm) if bpm is not None else float(norm_grid[0]["bpm"])
                    new_first = float(first_beat_ms) if first_beat_ms is not None else float(norm_grid[0]["time_ms"])
                new_grid_json = json.dumps(norm_grid, separators=(",", ":"))
            else:
                new_bpm = float(bpm) if bpm is not None else old_bpm
                new_first = float(first_beat_ms) if first_beat_ms is not None else old_first
                if len(old_grid) > 1:
                    shifted = []
                    dt_offset = new_first - old_first
                    for idx, marker in enumerate(old_grid):
                        entry = dict(marker)
                        if idx == 0 and bpm is not None and new_bpm > 0:
                            entry["bpm"] = round(new_bpm, 4)
                        entry["time_ms"] = round(float(entry["time_ms"]) + dt_offset, 3)
                        shifted.append(entry)
                    norm_grid = normalize_beatgrid_markers(shifted, filter_micro_variations=False)
                    new_grid_json = json.dumps(norm_grid, separators=(",", ":"))
                else:
                    norm_grid = (
                        [{"time_ms": round(new_first, 3), "bpm": round(new_bpm, 4), "beat_pos": 0.0}]
                        if new_bpm > 0
                        else []
                    )
                    new_grid_json = json.dumps(norm_grid, separators=(",", ":")) if norm_grid else "[]"

            conn.execute(
                """
                UPDATE tracks
                SET bpm = ?, first_beat_ms = ?, duration_ms = ?, beatgrid_json = ?,
                    config_version = config_version + 1, updated_at = ?
                WHERE id = ?
                """,
                (new_bpm, new_first, new_dur, new_grid_json, now, int(track_id)),
            )

            eff_bpm = new_bpm if new_bpm > 0 else (float(norm_grid[0]["bpm"]) if norm_grid else 0.0)
            if eff_bpm > 0:
                cues = conn.execute(
                    "SELECT id, beat_pos, time_ms FROM timecues WHERE track_id = ? AND anchor_mode = 'beat'",
                    (int(track_id),),
                ).fetchall()
                for cue in cues:
                    if preserve_cue_time:
                        recalc_beat = round(
                            time_ms_to_beat_track(float(cue["time_ms"]), eff_bpm, new_first, beatgrid=norm_grid),
                            4,
                        )
                        conn.execute(
                            "UPDATE timecues SET beat_pos = ?, updated_at = ? WHERE id = ?",
                            (recalc_beat, now, int(cue["id"])),
                        )
                    else:
                        recalc_ms = max(
                            0,
                            beat_to_time_ms_track(float(cue["beat_pos"]), eff_bpm, new_first, beatgrid=norm_grid),
                        )
                        conn.execute(
                            "UPDATE timecues SET time_ms = ?, updated_at = ? WHERE id = ?",
                            (recalc_ms, now, int(cue["id"])),
                        )
                scenes = conn.execute(
                    "SELECT id, start_beat, end_beat, start_ms, end_ms FROM track_scenes WHERE track_id = ?",
                    (int(track_id),),
                ).fetchall()
                for scene in scenes:
                    if preserve_cue_time:
                        s_beat = round(
                            time_ms_to_beat_track(float(scene["start_ms"]), eff_bpm, new_first, beatgrid=norm_grid),
                            4,
                        )
                        e_beat = max(
                            s_beat + 0.5,
                            round(
                                time_ms_to_beat_track(float(scene["end_ms"]), eff_bpm, new_first, beatgrid=norm_grid),
                                4,
                            ),
                        )
                        conn.execute(
                            "UPDATE track_scenes SET start_beat = ?, end_beat = ?, updated_at = ? WHERE id = ?",
                            (s_beat, e_beat, now, int(scene["id"])),
                        )
                    else:
                        s_ms = max(
                            0,
                            beat_to_time_ms_track(float(scene["start_beat"]), eff_bpm, new_first, beatgrid=norm_grid),
                        )
                        e_ms = max(
                            s_ms,
                            beat_to_time_ms_track(float(scene["end_beat"]), eff_bpm, new_first, beatgrid=norm_grid),
                        )
                        conn.execute(
                            "UPDATE track_scenes SET start_ms = ?, end_ms = ?, updated_at = ? WHERE id = ?",
                            (s_ms, e_ms, now, int(scene["id"])),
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
                t.duration_ms, t.key_sig, t.beatgrid_json, t.config_version, t.updated_at,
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
                beatgrid = self._parse_beatgrid_json(
                    item.pop("beatgrid_json", "[]"),
                    float(item.get("bpm") or 0.0),
                    float(item.get("first_beat_ms") or 0.0),
                )
                item["dynamic_bpm"] = len(beatgrid) > 1
                item["beatgrid_count"] = len(beatgrid)
                if include_overview:
                    blob = item.pop("overview_blob", None)
                    item["overview_b64"] = base64.b64encode(blob).decode("ascii") if blob else None
                results.append(item)
        return results

    # --- TimeCues CRUD ---

    @staticmethod
    def _row_to_timecue(row: sqlite3.Row) -> TimeCue:
        actions = validate_timecue_actions(row["actions_json"], allow_legacy=True)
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

    @staticmethod
    def _merge_device_action_patch(actions: Dict[str, Any], device_key: str, patch_val: Any) -> None:
        """Mescla alterações parciais de módulo ('stick' ou 'beam') preservando os demais campos do TimeCue."""
        if patch_val is None:
            actions.pop(device_key, None)
            return
        if not isinstance(patch_val, dict):
            raise ValueError(f"Patch de {device_key} inválido: esperado objeto ou null.")
        current = dict(actions.get(device_key) or {})
        if not current:
            current = {
                "enabled": True,
                "effect": "FREEZE" if device_key == "stick" else "BOUNCE",
                "color": [144, 12, 229],
            }
        allowed = (
            ("enabled", "effect", "color", "brightness", "speed", "backlight")
            if device_key == "stick"
            else ("enabled", "effect", "color", "brightness", "speed")
        )
        for key in allowed:
            if key in patch_val:
                current[key] = patch_val[key]
        actions[device_key] = current

    def batch_update_timecues(
        self,
        track_id: int,
        cue_ids: List[int],
        patch: Dict[str, Any],
    ) -> int:
        """Atualiza múltiplos TimeCues de uma faixa em transação atômica, preservando campos não editados."""
        clean_ids = sorted({int(cid) for cid in cue_ids})
        if not clean_ids or not isinstance(patch, dict):
            return 0
        if "anchor_mode" in patch and patch["anchor_mode"] is not None:
            if patch["anchor_mode"] not in ANCHOR_MODES:
                raise ValueError(f"anchor_mode inválido: {patch['anchor_mode']!r}")

        has_beat_delta = "beat_delta" in patch and patch["beat_delta"] is not None
        beat_delta = float(patch["beat_delta"]) if has_beat_delta else 0.0

        placeholders = ",".join("?" for _ in clean_ids)
        with self._connect() as conn:
            track_row = conn.execute(
                "SELECT bpm, first_beat_ms, beatgrid_json FROM tracks WHERE id = ?",
                (int(track_id),),
            ).fetchone()
            t_bpm = float(track_row["bpm"] or 0.0) if track_row else 0.0
            eff_bpm = t_bpm if t_bpm > 0 else 120.0
            t_fb = float(track_row["first_beat_ms"] or 0.0) if track_row else 0.0
            t_grid = (
                self._parse_beatgrid_json(track_row["beatgrid_json"], eff_bpm, t_fb)
                if track_row
                else []
            )

            rows = conn.execute(
                f"SELECT * FROM timecues WHERE track_id = ? AND id IN ({placeholders})",
                (int(track_id), *clean_ids),
            ).fetchall()
            if not rows:
                return 0

            now = time.time()
            has_stick_patch = "stick_patch" in patch
            has_beam_patch = "beam_patch" in patch
            updates: List[Tuple[Any, ...]] = []

            for row in rows:
                actions = json.loads(row["actions_json"]) if row["actions_json"] else {}
                if not isinstance(actions, dict):
                    actions = {}
                if has_stick_patch:
                    self._merge_device_action_patch(actions, "stick", patch["stick_patch"])
                if has_beam_patch:
                    self._merge_device_action_patch(actions, "beam", patch["beam_patch"])
                if has_stick_patch or has_beam_patch:
                    validated_actions = validate_timecue_actions(actions, allow_legacy=True)
                    new_actions_json = json.dumps(validated_actions, separators=(",", ":"))
                else:
                    new_actions_json = row["actions_json"]

                new_beat = float(row["beat_pos"])
                new_ms = int(row["time_ms"])
                if has_beat_delta:
                    shifted_beat = new_beat + beat_delta
                    new_beat = 0.0 if abs(shifted_beat) < 1e-9 else round(shifted_beat, 4)
                    new_ms = max(0, beat_to_time_ms_track(new_beat, eff_bpm, t_fb, beatgrid=t_grid))

                new_mode = str(patch["anchor_mode"]) if patch.get("anchor_mode") is not None else str(row["anchor_mode"])
                new_label = str(patch["label"]).strip() if "label" in patch and patch["label"] is not None else str(row["label"])
                new_type = str(patch["cue_type"]).strip() if "cue_type" in patch and patch["cue_type"] is not None else str(row["cue_type"])
                new_enabled = (1 if patch["enabled"] else 0) if "enabled" in patch and patch["enabled"] is not None else int(row["enabled"])
                updates.append((new_beat, new_ms, new_mode, new_label, new_type, new_actions_json, new_enabled, now, int(row["id"])))

            conn.executemany(
                """
                UPDATE timecues
                SET beat_pos = ?, time_ms = ?, anchor_mode = ?, label = ?, cue_type = ?, actions_json = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                updates,
            )
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(track_id)),
            )
            conn.commit()
            return len(updates)

    def batch_delete_timecues(self, track_id: int, cue_ids: List[int]) -> int:
        """Remove múltiplos TimeCues de uma faixa em transação atômica."""
        clean_ids = sorted({int(cid) for cid in cue_ids})
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"DELETE FROM timecues WHERE track_id = ? AND id IN ({placeholders})",
                (int(track_id), *clean_ids),
            )
            deleted = int(cur.rowcount or 0)
            if deleted > 0:
                conn.execute(
                    "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                    (time.time(), int(track_id)),
                )
                conn.commit()
            return deleted

    def batch_add_timecues(self, track_id: int, items: List[Dict[str, Any]]) -> List[TimeCue]:
        """
        Insere vários TimeCues em uma única transação atômica (colar entre faixas).
        O time_ms é sempre recalculado pela grade (BPM / first_beat_ms) da faixa de destino.
        """
        if not isinstance(items, list) or not items:
            raise ValueError("Informe ao menos um TimeCue para colar.")
        if len(items) > 500:
            raise ValueError("Limite de 500 TimeCues por colagem.")
        track = self.get_track(int(track_id))
        if not track:
            raise ValueError("Faixa não encontrada.")
        bpm = float(track.get("bpm") or 0.0)
        eff_bpm = bpm if bpm > 0 else 120.0
        first_beat = float(track.get("first_beat_ms") or 0.0)
        beatgrid = track.get("beatgrid") or []

        prepared: List[Tuple[Any, ...]] = []
        now = time.time()
        for raw in items:
            if not isinstance(raw, dict) or raw.get("beat_pos") is None:
                raise ValueError("Cada TimeCue colado deve informar beat_pos.")
            beat_pos = float(raw["beat_pos"])
            anchor_mode = str(raw.get("anchor_mode", "beat") or "beat")
            if anchor_mode not in ANCHOR_MODES:
                raise ValueError(f"anchor_mode inválido: {anchor_mode!r}")
            validated = validate_timecue_actions(raw.get("actions"))
            prepared.append(
                (
                    int(track_id),
                    beat_pos,
                    max(0, beat_to_time_ms_track(beat_pos, eff_bpm, first_beat, beatgrid=beatgrid)),
                    anchor_mode,
                    str(raw.get("label", "") or "").strip(),
                    str(raw.get("cue_type", "") or "").strip(),
                    json.dumps(validated, separators=(",", ":")),
                    1 if raw.get("enabled", True) else 0,
                    "manual",
                    now,
                    now,
                )
            )

        new_ids: List[int] = []
        with self._connect() as conn:
            for values in prepared:
                cur = conn.execute(
                    """
                    INSERT INTO timecues (
                        track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                        actions_json, enabled, source, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                new_ids.append(int(cur.lastrowid))
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(track_id)),
            )
            conn.commit()
            placeholders = ",".join("?" for _ in new_ids)
            rows = conn.execute(
                f"SELECT * FROM timecues WHERE id IN ({placeholders}) ORDER BY beat_pos ASC, id ASC",
                tuple(new_ids),
            ).fetchall()
            return [self._row_to_timecue(r) for r in rows]

    # --- Track Scenes CRUD (Cenas com Duração) ---

    @staticmethod
    def _row_to_track_scene(row: sqlite3.Row) -> TrackScene:
        return TrackScene(
            id=int(row["id"]),
            track_id=int(row["track_id"]),
            start_beat=float(row["start_beat"]),
            end_beat=float(row["end_beat"]),
            start_ms=int(row["start_ms"]),
            end_ms=int(row["end_ms"]),
            label=str(row["label"] or "Cena"),
            scene_mode=str(row["scene_mode"] or "stick_campfire_pulse"),
            step_beats=float(row["step_beats"] or 4.0),
            exit_mode=str(row["exit_mode"] or "restore") if "exit_mode" in row.keys() else "restore",
            enabled=bool(row["enabled"]),
            created_at=float(row["created_at"] or 0.0),
            updated_at=float(row["updated_at"] or 0.0),
        )

    def get_track_scenes(self, track_id: int) -> List[TrackScene]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM track_scenes
                WHERE track_id = ?
                ORDER BY start_beat ASC, end_beat ASC, id ASC
                """,
                (int(track_id),),
            ).fetchall()
            return [self._row_to_track_scene(r) for r in rows]

    def get_track_scene(self, scene_id: int) -> Optional[TrackScene]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM track_scenes WHERE id = ?", (int(scene_id),)
            ).fetchone()
            return self._row_to_track_scene(row) if row else None

    def add_track_scene(
        self,
        track_id: int,
        *,
        start_beat: float,
        end_beat: float,
        start_ms: int,
        end_ms: int,
        label: str = "",
        scene_mode: str = "stick_campfire_pulse",
        step_beats: float = 4.0,
        exit_mode: str = "restore",
        enabled: bool = True,
    ) -> TrackScene:
        s_beat = float(start_beat)
        e_beat = float(end_beat)
        if e_beat <= s_beat:
            raise ValueError("O fim da Cena deve ser posterior ao início.")
        mode = str(scene_mode or "stick_campfire_pulse").strip()
        if mode not in SCENE_MODES:
            raise ValueError(f"scene_mode inválido: {mode!r}")
        step = validate_scene_step_beats(step_beats)
        ex_mode = validate_scene_exit_mode(exit_mode)
        now = time.time()

        with self._connect() as conn:
            existing_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM track_scenes WHERE track_id = ?", (int(track_id),)
            ).fetchone()["cnt"]
            clean_label = str(label or "").strip() or f"Cena {int(existing_count) + 1}"
            s_ms = max(0, int(start_ms))
            e_ms = max(s_ms, int(end_ms))
            cur = conn.execute(
                """
                INSERT INTO track_scenes (
                    track_id, start_beat, end_beat, start_ms, end_ms,
                    label, scene_mode, step_beats, exit_mode, enabled, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(track_id),
                    s_beat,
                    e_beat,
                    s_ms,
                    e_ms,
                    clean_label,
                    mode,
                    step,
                    ex_mode,
                    1 if enabled else 0,
                    now,
                    now,
                ),
            )
            scene_id = int(cur.lastrowid)
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(track_id)),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM track_scenes WHERE id = ?", (scene_id,)).fetchone()
            return self._row_to_track_scene(row)

    def update_track_scene(
        self,
        scene_id: int,
        *,
        start_beat: Optional[float] = None,
        end_beat: Optional[float] = None,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        label: Optional[str] = None,
        scene_mode: Optional[str] = None,
        step_beats: Optional[float] = None,
        exit_mode: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> Optional[TrackScene]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM track_scenes WHERE id = ?", (int(scene_id),)).fetchone()
            if not row:
                return None

            s_beat = float(start_beat) if start_beat is not None else float(row["start_beat"])
            e_beat = float(end_beat) if end_beat is not None else float(row["end_beat"])
            if e_beat <= s_beat:
                raise ValueError("O fim da Cena deve ser posterior ao início.")

            mode = str(scene_mode).strip() if scene_mode is not None else str(row["scene_mode"])
            if mode not in SCENE_MODES:
                raise ValueError(f"scene_mode inválido: {mode!r}")
            step = validate_scene_step_beats(step_beats) if step_beats is not None else float(row["step_beats"])
            ex_mode = (
                validate_scene_exit_mode(exit_mode)
                if exit_mode is not None
                else (str(row["exit_mode"] or "restore") if "exit_mode" in row.keys() else "restore")
            )
            s_ms = max(0, int(start_ms)) if start_ms is not None else int(row["start_ms"])
            e_ms = max(s_ms, int(end_ms)) if end_ms is not None else int(row["end_ms"])
            clean_label = str(label).strip() if label is not None else str(row["label"])
            if not clean_label:
                clean_label = "Cena"
            new_enabled = (1 if enabled else 0) if enabled is not None else int(row["enabled"])
            now = time.time()

            conn.execute(
                """
                UPDATE track_scenes
                SET start_beat = ?, end_beat = ?, start_ms = ?, end_ms = ?,
                    label = ?, scene_mode = ?, step_beats = ?, exit_mode = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (s_beat, e_beat, s_ms, e_ms, clean_label, mode, step, ex_mode, new_enabled, now, int(scene_id)),
            )
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (now, int(row["track_id"])),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM track_scenes WHERE id = ?", (int(scene_id),)).fetchone()
            return self._row_to_track_scene(updated)

    def delete_track_scene(self, scene_id: int) -> Optional[int]:
        """Remove a Cena e retorna o track_id afetado (ou None se inexistente)."""
        with self._connect() as conn:
            row = conn.execute("SELECT track_id FROM track_scenes WHERE id = ?", (int(scene_id),)).fetchone()
            if not row:
                return None
            track_id = int(row["track_id"])
            conn.execute("DELETE FROM track_scenes WHERE id = ?", (int(scene_id),))
            conn.execute(
                "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                (time.time(), track_id),
            )
            conn.commit()
            return track_id

    @staticmethod
    def _parse_snapshot_cues(raw_cues: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
        """Valida e normaliza lista de TimeCues antes de aplicar restauração atômica."""
        parsed: List[Dict[str, Any]] = []
        for raw in raw_cues:
            if not isinstance(raw, dict):
                raise ValueError("Cada item em timecues deve ser um objeto.")
            anchor_mode = str(raw.get("anchor_mode", "beat") or "beat")
            if anchor_mode not in ANCHOR_MODES:
                raise ValueError(f"anchor_mode inválido: {anchor_mode!r}")
            actions_raw = raw.get("actions") if raw.get("actions") is not None else raw.get("preset")
            actions = validate_timecue_actions(actions_raw)
            raw_id = raw.get("id")
            parsed_id = int(raw_id) if raw_id is not None and int(raw_id) > 0 else None
            parsed.append(
                {
                    "id": parsed_id,
                    "beat_pos": float(raw.get("beat_pos", 0.0)),
                    "time_ms": max(0, int(raw.get("time_ms", 0))),
                    "anchor_mode": anchor_mode,
                    "label": str(raw.get("label", "") or "").strip(),
                    "cue_type": str(raw.get("cue_type", "") or "").strip(),
                    "actions_json": json.dumps(actions, separators=(",", ":")),
                    "enabled": 1 if raw.get("enabled", True) else 0,
                    "source": str(raw.get("source", "manual") or "manual").strip(),
                    "created_at": float(raw.get("created_at") or now),
                }
            )
        return parsed

    @staticmethod
    def _parse_snapshot_scenes(raw_scenes: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
        """Valida e normaliza lista de Cenas antes de aplicar restauração atômica."""
        parsed: List[Dict[str, Any]] = []
        for raw in raw_scenes:
            if not isinstance(raw, dict):
                raise ValueError("Cada item em scenes deve ser um objeto.")
            s_beat = float(raw.get("start_beat", 0.0))
            e_beat = float(raw.get("end_beat", s_beat + 4.0))
            if e_beat <= s_beat:
                raise ValueError("O fim da Cena deve ser posterior ao início.")
            mode = str(raw.get("scene_mode", "stick_campfire_pulse") or "stick_campfire_pulse").strip()
            if mode not in SCENE_MODES:
                raise ValueError(f"scene_mode inválido: {mode!r}")
            step = validate_scene_step_beats(raw.get("step_beats", 4.0))
            ex_mode = validate_scene_exit_mode(raw.get("exit_mode", "restore"))
            s_ms = max(0, int(raw.get("start_ms", 0)))
            e_ms = max(s_ms, int(raw.get("end_ms", s_ms)))
            clean_label = str(raw.get("label", "Cena") or "Cena").strip() or "Cena"
            raw_id = raw.get("id")
            parsed_id = int(raw_id) if raw_id is not None and int(raw_id) > 0 else None
            parsed.append(
                {
                    "id": parsed_id,
                    "start_beat": s_beat,
                    "end_beat": e_beat,
                    "start_ms": s_ms,
                    "end_ms": e_ms,
                    "label": clean_label,
                    "scene_mode": mode,
                    "step_beats": step,
                    "exit_mode": ex_mode,
                    "enabled": 1 if raw.get("enabled", True) else 0,
                    "created_at": float(raw.get("created_at") or now),
                }
            )
        return parsed

    @staticmethod
    def _parse_snapshot_suggestions(
        raw_pending: Optional[List[Dict[str, Any]]],
        raw_resolved: Optional[List[Dict[str, Any]]],
    ) -> Tuple[Optional[List[Dict[str, Any]]], List[Dict[str, Any]]]:
        """Valida estados pendentes e resolvidos de sugestões DSP para restauração."""
        pending_out: Optional[List[Dict[str, Any]]] = None
        if raw_pending is not None:
            pending_out = []
            for raw in raw_pending:
                if not isinstance(raw, dict) or raw.get("id") is None:
                    raise ValueError("Cada sugestão pendente deve informar id.")
                actions = validate_timecue_actions(raw["actions"])
                pending_out.append(
                    {
                        "id": int(raw["id"]),
                        "beat_pos": float(raw.get("beat_pos", 0.0)),
                        "time_ms": max(0, int(raw.get("time_ms", 0))),
                        "label": str(raw.get("label", "") or "").strip(),
                        "cue_type": str(raw.get("cue_type", "DROP") or "DROP").strip(),
                        "actions_json": json.dumps(actions, separators=(",", ":")),
                    }
                )

        resolved_out: List[Dict[str, Any]] = []
        if raw_resolved:
            for raw in raw_resolved:
                if not isinstance(raw, dict) or raw.get("id") is None:
                    raise ValueError("Cada sugestão resolvida deve informar id.")
                status = str(raw.get("status", "")).lower().strip()
                if status not in ("accepted", "edited", "rejected"):
                    raise ValueError(f"Status de sugestão inválido: {status!r}")
                acc_beat = float(raw["accepted_beat_pos"]) if raw.get("accepted_beat_pos") is not None else None
                acc_actions_raw = raw.get("accepted_actions")
                acc_actions_json = (
                    json.dumps(validate_timecue_actions(acc_actions_raw), separators=(",", ":"))
                    if acc_actions_raw is not None
                    else None
                )
                resolved_out.append(
                    {
                        "id": int(raw["id"]),
                        "status": status,
                        "accepted_beat_pos": acc_beat,
                        "accepted_actions_json": acc_actions_json,
                    }
                )
        return pending_out, resolved_out

    def restore_track_studio_snapshot(
        self,
        track_id: int,
        *,
        timecues: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        pending_suggestions: Optional[List[Dict[str, Any]]] = None,
        resolved_suggestions: Optional[List[Dict[str, Any]]] = None,
        brightness_automation: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """Restaura atomicamente TimeCues, Cenas, automação de brilho e sugestões DSP da faixa para Undo/Redo no Studio."""
        if not self.get_track(track_id):
            return None

        now = time.time()
        tid = int(track_id)
        parsed_cues = self._parse_snapshot_cues(timecues, now)
        parsed_scenes = self._parse_snapshot_scenes(scenes, now)
        parsed_pending, parsed_resolved = self._parse_snapshot_suggestions(
            pending_suggestions, resolved_suggestions
        )
        parsed_auto = (
            normalize_automation_lanes(brightness_automation)
            if brightness_automation is not None
            else None
        )

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM timecues WHERE track_id = ?", (tid,))
            used_cue_ids = {
                int(r[0]) for r in conn.execute("SELECT id FROM timecues WHERE track_id != ?", (tid,)).fetchall()
            }
            for item in parsed_cues:
                cid = item["id"]
                if cid is not None and cid not in used_cue_ids:
                    used_cue_ids.add(cid)
                    conn.execute(
                        """
                        INSERT INTO timecues (
                            id, track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                            actions_json, enabled, source, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cid,
                            tid,
                            item["beat_pos"],
                            item["time_ms"],
                            item["anchor_mode"],
                            item["label"],
                            item["cue_type"],
                            item["actions_json"],
                            item["enabled"],
                            item["source"],
                            item["created_at"],
                            now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO timecues (
                            track_id, beat_pos, time_ms, anchor_mode, label, cue_type,
                            actions_json, enabled, source, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tid,
                            item["beat_pos"],
                            item["time_ms"],
                            item["anchor_mode"],
                            item["label"],
                            item["cue_type"],
                            item["actions_json"],
                            item["enabled"],
                            item["source"],
                            item["created_at"],
                            now,
                        ),
                    )

            conn.execute("DELETE FROM track_scenes WHERE track_id = ?", (tid,))
            used_scene_ids = {
                int(r[0])
                for r in conn.execute("SELECT id FROM track_scenes WHERE track_id != ?", (tid,)).fetchall()
            }
            for sc in parsed_scenes:
                sid = sc["id"]
                if sid is not None and sid not in used_scene_ids:
                    used_scene_ids.add(sid)
                    conn.execute(
                        """
                        INSERT INTO track_scenes (
                            id, track_id, start_beat, end_beat, start_ms, end_ms,
                            label, scene_mode, step_beats, exit_mode, enabled, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            sid,
                            tid,
                            sc["start_beat"],
                            sc["end_beat"],
                            sc["start_ms"],
                            sc["end_ms"],
                            sc["label"],
                            sc["scene_mode"],
                            sc["step_beats"],
                            sc["exit_mode"],
                            sc["enabled"],
                            sc["created_at"],
                            now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO track_scenes (
                            track_id, start_beat, end_beat, start_ms, end_ms,
                            label, scene_mode, step_beats, exit_mode, enabled, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tid,
                            sc["start_beat"],
                            sc["end_beat"],
                            sc["start_ms"],
                            sc["end_ms"],
                            sc["label"],
                            sc["scene_mode"],
                            sc["step_beats"],
                            sc["exit_mode"],
                            sc["enabled"],
                            sc["created_at"],
                            now,
                        ),
                    )

            if parsed_pending is not None:
                for ps in parsed_pending:
                    conn.execute(
                        """
                        UPDATE cue_suggestions
                        SET status = 'pending', beat_pos = ?, time_ms = ?, label = ?, cue_type = ?,
                            actions_json = ?, accepted_beat_pos = NULL, accepted_actions_json = NULL,
                            updated_at = ?
                        WHERE id = ? AND track_id = ?
                        """,
                        (
                            ps["beat_pos"],
                            ps["time_ms"],
                            ps["label"],
                            ps["cue_type"],
                            ps["actions_json"],
                            now,
                            ps["id"],
                            tid,
                        ),
                    )

            for rs in parsed_resolved:
                conn.execute(
                    """
                    UPDATE cue_suggestions
                    SET status = ?, accepted_beat_pos = ?, accepted_actions_json = ?, updated_at = ?
                    WHERE id = ? AND track_id = ?
                    """,
                    (
                        rs["status"],
                        rs["accepted_beat_pos"],
                        rs["accepted_actions_json"],
                        now,
                        rs["id"],
                        tid,
                    ),
                )

            if parsed_auto is not None:
                conn.execute(
                    """
                    UPDATE tracks
                    SET brightness_automation_json = ?, config_version = config_version + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(parsed_auto, separators=(",", ":")), now, tid),
                )
            else:
                conn.execute(
                    "UPDATE tracks SET config_version = config_version + 1, updated_at = ? WHERE id = ?",
                    (now, tid),
                )
            conn.commit()

        refreshed_track = self.get_track(tid) or {}
        return {
            "track_id": tid,
            "timecues": [c.to_dict() for c in self.get_timecues(tid)],
            "scenes": [s.to_dict() for s in self.get_track_scenes(tid)],
            "suggestions": self.get_suggestions(tid, include_resolved=False),
            "brightness_automation": refreshed_track.get("brightness_automation", empty_automation_lanes()),
            "config_version": self.get_track_config_version(tid),
        }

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
                    "SELECT id, file_path, file_size, bpm, first_beat_ms, duration_ms, beatgrid_json FROM tracks WHERE current_filename = ?",
                    (basename,),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        """
                        SELECT t.id, t.file_path, t.file_size, t.bpm, t.first_beat_ms, t.duration_ms, t.beatgrid_json
                        FROM tracks t
                        JOIN track_aliases a ON a.track_id = t.id
                        WHERE a.filename = ? OR a.filename = ?
                        """,
                        (basename, resolved_path),
                    ).fetchone()

                vdj_beatgrid = item.get("beatgrid") or []
                vdj_grid_json = json.dumps(vdj_beatgrid, separators=(",", ":")) if vdj_beatgrid else "[]"

                if row:
                    track_id = int(row["id"])
                    old_path = str(row["file_path"] or "")
                    old_size = int(row["file_size"] or 0)
                    old_bpm = float(row["bpm"] or 0.0)
                    old_fb = float(row["first_beat_ms"] or 0.0)
                    old_dur = int(row["duration_ms"] or 0)
                    old_grid_json = str(row["beatgrid_json"] or "[]")
                    has_manual_grid = self._has_manual_beatgrid(old_grid_json)

                    eff_bpm = old_bpm if (has_manual_grid and old_bpm > 0) else (bpm if bpm > 0 else old_bpm)
                    eff_fb = old_fb if has_manual_grid else (first_beat_ms if has_beatgrid else old_fb)
                    eff_dur = duration_ms if duration_ms > 0 else old_dur
                    eff_grid_json = old_grid_json if has_manual_grid else (vdj_grid_json if vdj_beatgrid else old_grid_json)
                    eff_path = (
                        resolved_path
                        if (resolved_path and (not old_path or not os.path.isfile(old_path)))
                        else (old_path or resolved_path)
                    )
                    eff_folder = self._extract_folder_path(eff_path)
                    eff_size = file_size if file_size > 0 else old_size

                    if eff_bpm > 0 and (
                        abs(eff_bpm - old_bpm) > 1e-4
                        or abs(eff_fb - old_fb) > 1e-2
                        or eff_grid_json != old_grid_json
                    ):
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
                            beatgrid_json = ?,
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
                            eff_grid_json,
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
                            duration_ms, beatgrid_json, key_sig, config_version, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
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
                            vdj_grid_json,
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
            for row in conn.execute("SELECT id, current_filename, bpm, first_beat_ms, duration_ms, beatgrid_json FROM tracks").fetchall():
                t_id = int(row["id"])
                cur_fname = str(row["current_filename"] or "")
                cur_bpm = float(row["bpm"] or 0.0)
                cur_fb = float(row["first_beat_ms"] or 0.0)
                cur_dur = int(row["duration_ms"] or 0)
                cur_grid_json = str(row["beatgrid_json"] or "[]")

                stem = normalize_track_stem(cur_fname)
                donor = vdj_by_stem.get(stem) if stem else None
                if donor:
                    d_bpm = float(donor.get("bpm") or 0.0)
                    d_fb = float(donor.get("first_beat_ms") or 0.0)
                    d_has_bg = bool(donor.get("has_beatgrid")) or (d_fb != 0.0)
                    d_dur = int(donor.get("duration_ms") or 0)
                    d_grid = donor.get("beatgrid") or []
                    d_grid_json = json.dumps(d_grid, separators=(",", ":")) if d_grid else "[]"
                    has_manual = self._has_manual_beatgrid(cur_grid_json)
                    new_bpm = cur_bpm if (has_manual and cur_bpm > 0) else (d_bpm if d_bpm > 0 else cur_bpm)
                    new_fb = cur_fb if has_manual else (d_fb if d_has_bg else cur_fb)
                    new_dur = cur_dur if cur_dur > 0 else d_dur
                    new_grid_json = cur_grid_json if has_manual else (d_grid_json if d_grid else cur_grid_json)
                    if new_bpm > 0 and (
                        abs(new_bpm - cur_bpm) > 1e-4
                        or abs(new_fb - cur_fb) > 1e-2
                        or new_grid_json != cur_grid_json
                    ):
                        conn.execute(
                            "UPDATE tracks SET bpm = ?, first_beat_ms = ?, duration_ms = ?, beatgrid_json = ?, updated_at = ? WHERE id = ?",
                            (new_bpm, new_fb, new_dur, new_grid_json, now, t_id),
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

    # --- Estrutura Musical DSP (Análise Versionada) ---

    def save_track_structure(
        self,
        track_id: int,
        *,
        analysis_version: str,
        bpm_used: float,
        first_beat_ms_used: float,
        tempo: Dict[str, Any],
        segments: List[Dict[str, Any]],
        events: List[Dict[str, Any]],
        diagnostics: Dict[str, Any],
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO track_structures (
                    track_id, analysis_version, bpm_used, first_beat_ms_used,
                    tempo_json, segments_json, events_json, diagnostics_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id) DO UPDATE SET
                    analysis_version = excluded.analysis_version,
                    bpm_used = excluded.bpm_used,
                    first_beat_ms_used = excluded.first_beat_ms_used,
                    tempo_json = excluded.tempo_json,
                    segments_json = excluded.segments_json,
                    events_json = excluded.events_json,
                    diagnostics_json = excluded.diagnostics_json,
                    updated_at = excluded.updated_at
                """,
                (
                    int(track_id),
                    str(analysis_version),
                    float(bpm_used),
                    float(first_beat_ms_used),
                    json.dumps(tempo, separators=(",", ":")),
                    json.dumps(segments, separators=(",", ":")),
                    json.dumps(events, separators=(",", ":")),
                    json.dumps(diagnostics, separators=(",", ":")),
                    now,
                ),
            )
            conn.commit()

    def get_track_structure(self, track_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM track_structures WHERE track_id = ?",
                (int(track_id),),
            ).fetchone()
            if not row:
                return None
            return {
                "track_id": int(row["track_id"]),
                "analysis_version": str(row["analysis_version"]),
                "bpm_used": float(row["bpm_used"]),
                "first_beat_ms_used": float(row["first_beat_ms_used"]),
                "tempo": json.loads(row["tempo_json"]) if row["tempo_json"] else {},
                "segments": json.loads(row["segments_json"]) if row["segments_json"] else [],
                "events": json.loads(row["events_json"]) if row["events_json"] else [],
                "diagnostics": json.loads(row["diagnostics_json"]) if row["diagnostics_json"] else {},
                "updated_at": float(row["updated_at"]),
            }

    # --- Sugestões DSP Editáveis & Feedback ---

    @staticmethod
    def _row_to_suggestion(row: sqlite3.Row) -> Dict[str, Any]:
        actions = validate_timecue_actions(row["actions_json"], allow_legacy=True)
        accepted_actions = (
            validate_timecue_actions(row["accepted_actions_json"], allow_legacy=True)
            if row["accepted_actions_json"]
            else None
        )
        beat_pos = float(row["beat_pos"])
        keys = set(row.keys())
        label = str(row["label"] or "") if "label" in keys else ""
        event_type = str(row["event_type"] or "") if "event_type" in keys else ""
        downbeat_offset_ms = float(row["downbeat_offset_ms"] or 0.0) if "downbeat_offset_ms" in keys else 0.0
        is_ambiguous = bool(row["is_ambiguous"]) if "is_ambiguous" in keys else False
        return {
            "id": int(row["id"]),
            "track_id": int(row["track_id"]),
            "beat_pos": beat_pos,
            "bar_label": format_beat_to_bars(beat_pos),
            "time_ms": int(row["time_ms"]),
            "label": label,
            "cue_type": str(row["cue_type"]),
            "event_type": event_type,
            "actions": actions,
            "confidence": round(float(row["confidence"]), 3),
            "downbeat_offset_ms": round(downbeat_offset_ms, 1),
            "is_ambiguous": is_ambiguous,
            "reason": str(row["reason"] or ""),
            "status": str(row["status"]),
            "accepted_beat_pos": float(row["accepted_beat_pos"]) if row["accepted_beat_pos"] is not None else None,
            "accepted_actions": accepted_actions,
            "model_version": str(row["model_version"] or "dsp-1.0.0"),
            "features": json.loads(row["features_json"]) if row["features_json"] else {},
        }

    def save_suggestions(
        self,
        track_id: int,
        suggestions: List[Dict[str, Any]],
        model_version: str = "dsp-1.0.0",
    ) -> List[Dict[str, Any]]:
        """Substitui sugestões pendentes da faixa preservando histórico revisado."""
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
                beat_pos = float(s.get("beat_pos", 0.0))
                time_ms = max(0, int(s.get("time_ms", 0)))
                label = str(s.get("label", "")).strip()
                cue_type = str(s.get("cue_type", "DROP")).strip()
                event_type = str(s.get("event_type", "")).strip()
                confidence = float(s.get("confidence", 0.5))
                downbeat_offset_ms = float(s.get("downbeat_offset_ms", 0.0))
                is_ambiguous = 1 if s.get("is_ambiguous", False) else 0
                reason = str(s.get("reason", ""))
                cur = conn.execute(
                    """
                    INSERT INTO cue_suggestions (
                        track_id, beat_pos, time_ms, label, cue_type, event_type,
                        actions_json, confidence, downbeat_offset_ms, is_ambiguous,
                        reason, status, model_version, features_json, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                    """,
                    (
                        int(track_id),
                        beat_pos,
                        time_ms,
                        label,
                        cue_type,
                        event_type,
                        actions_json,
                        confidence,
                        downbeat_offset_ms,
                        is_ambiguous,
                        reason,
                        str(model_version),
                        feats_json,
                        now,
                        now,
                    ),
                )
                saved.append(
                    {
                        "id": int(cur.lastrowid),
                        "track_id": int(track_id),
                        "beat_pos": beat_pos,
                        "bar_label": format_beat_to_bars(beat_pos),
                        "time_ms": time_ms,
                        "label": label,
                        "cue_type": cue_type,
                        "event_type": event_type,
                        "actions": actions,
                        "confidence": round(confidence, 3),
                        "downbeat_offset_ms": round(downbeat_offset_ms, 1),
                        "is_ambiguous": bool(is_ambiguous),
                        "reason": reason,
                        "status": "pending",
                        "accepted_beat_pos": None,
                        "accepted_actions": None,
                        "model_version": str(model_version),
                        "features": s.get("features", {}),
                    }
                )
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

    def update_suggestion(
        self,
        suggestion_id: int,
        *,
        beat_pos: Optional[float] = None,
        time_ms: Optional[int] = None,
        label: Optional[str] = None,
        cue_type: Optional[str] = None,
        actions: Optional[Union[str, Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Edita uma sugestão ainda pendente (cores, efeitos, posição e rótulo) sem promovê-la."""
        sug = self.get_suggestion_by_id(suggestion_id)
        if not sug:
            return None
        if sug["status"] != "pending":
            raise ValueError("Apenas sugestões pendentes podem ser editadas.")

        new_beat = float(beat_pos if beat_pos is not None else sug["beat_pos"])
        new_time = max(0, int(time_ms if time_ms is not None else sug["time_ms"]))
        new_label = str(label if label is not None else sug["label"]).strip()
        new_type = str(cue_type if cue_type is not None else sug["cue_type"]).strip()
        new_actions = validate_timecue_actions(actions if actions is not None else sug["actions"])
        new_actions_json = json.dumps(new_actions, separators=(",", ":"))
        now = time.time()

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE cue_suggestions
                SET beat_pos = ?, time_ms = ?, label = ?, cue_type = ?, actions_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_beat, new_time, new_label, new_type, new_actions_json, now, int(suggestion_id)),
            )
            conn.commit()
        return self.get_suggestion_by_id(suggestion_id)

    def record_suggestion_feedback(
        self,
        suggestion_id: int,
        decision: str,
        *,
        accepted_beat_pos: Optional[float] = None,
        accepted_time_ms: Optional[int] = None,
        accepted_label: Optional[str] = None,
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
        eff_label = str(accepted_label if accepted_label is not None else sug.get("label", "")).strip()
        eff_actions = validate_timecue_actions(accepted_actions if accepted_actions is not None else sug["actions"])
        eff_actions_json = json.dumps(eff_actions, separators=(",", ":"))
        orig_actions_json = json.dumps(sug["actions"], separators=(",", ":"))
        eff_type = str(accepted_cue_type if accepted_cue_type is not None else sug["cue_type"])

        if decision in ("accepted", "edited"):
            beat_changed = abs(eff_beat - sug["beat_pos"]) > 0.05
            actions_changed = eff_actions_json != orig_actions_json
            final_status = "edited" if (decision == "edited" or beat_changed or actions_changed) else "accepted"
            cue_source = "dsp_edited" if final_status == "edited" else "dsp_accepted"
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
                    VALUES (?, ?, ?, 'beat', ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (track_id, eff_beat, eff_time, eff_label, eff_type, eff_actions_json, cue_source, now, now),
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
            "label": eff_label,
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
