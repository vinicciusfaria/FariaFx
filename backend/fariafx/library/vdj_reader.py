"""Leitor estritamente somente-leitura do database.xml do VirtualDJ (migrado do JBLController)."""

from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from ..core.models import normalize_beatgrid_markers
from .readonly_io import AUDIO_EXTENSIONS, normalize_track_stem, open_readonly_binary

logger = logging.getLogger(__name__)

_EXTERNAL_DRIVE_LETTERS = "DEFGHIJKLMNOPQRSTUVWXYZ"
_SKIP_DIRS = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "appdata",
        "node_modules",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
    }
)


def local_virtualdj_roots() -> List[str]:
    """Pastas locais onde o VirtualDJ guarda database.xml, histórico e playlists."""
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~/AppData/Local")), "VirtualDJ"),
        os.path.expanduser("~/Documents/VirtualDJ"),
    ]
    return [c for c in candidates if os.path.isdir(c)]


def external_virtualdj_roots() -> List[str]:
    """Pastas VirtualDJ em pen drives/unidades externas (D:..Z:)."""
    roots = []
    for letter in _EXTERNAL_DRIVE_LETTERS:
        path = f"{letter}:\\VirtualDJ"
        if os.path.isdir(path):
            roots.append(path)
    return roots


class VDJLibraryReader:
    """
    Consumidor somente-leitura do database.xml do VirtualDJ e da localização dos arquivos de áudio.
    NUNCA modifica, cria, renomeia ou exclui arquivos do VirtualDJ ou de áudio.
    """

    def __init__(
        self,
        xml_paths: Optional[List[str]] = None,
        search_roots: Optional[List[str]] = None,
        extra_search_dirs: Optional[List[str]] = None,
    ) -> None:
        self._custom_xml_paths: List[str] = []
        if xml_paths is not None:
            self._auto_discover_xml = False
            self.xml_paths = list(xml_paths)
        else:
            self._auto_discover_xml = True
            self.xml_paths = self._discover_default_xml_paths()

        self.search_roots = (
            list(search_roots) if search_roots is not None else self._discover_default_music_roots()
        )
        for d in extra_search_dirs or []:
            self.add_search_root(d)

    @staticmethod
    def _discover_default_xml_paths() -> List[str]:
        """Pen drives (D:..Z:) primeiro: o VirtualDJ guarda a análise das faixas do pen drive no próprio drive."""
        candidates = [os.path.join(r, "database.xml") for r in external_virtualdj_roots()]
        candidates += [os.path.join(r, "database.xml") for r in local_virtualdj_roots()]
        return [c for c in candidates if os.path.isfile(c)]

    @staticmethod
    def _discover_default_music_roots() -> List[str]:
        roots = [os.path.expanduser("~/Music")]
        extra_env = os.environ.get("FARIAFX_MUSIC_DIRS", "")
        if extra_env:
            roots.extend(p.strip() for p in extra_env.split(os.pathsep) if p.strip())
        return [r for r in roots if os.path.isdir(r)]

    def refresh_discovered_xml_paths(self) -> List[str]:
        if not self._auto_discover_xml:
            return self.xml_paths
        combined: List[str] = []
        seen = set()
        for p in self._custom_xml_paths + self._discover_default_xml_paths():
            if p and os.path.isfile(p):
                key = os.path.normcase(os.path.abspath(p))
                if key not in seen:
                    seen.add(key)
                    combined.append(p)
        self.xml_paths = combined
        return self.xml_paths

    def add_custom_xml_path(self, xml_path: str) -> bool:
        """Registra um database.xml escolhido pelo usuário com prioridade máxima (somente leitura)."""
        if not xml_path or not os.path.isfile(xml_path):
            return False
        abs_xml = os.path.abspath(xml_path)
        norm_xml = os.path.normcase(abs_xml)
        self._custom_xml_paths = [
            p for p in self._custom_xml_paths if os.path.normcase(os.path.abspath(p)) != norm_xml
        ]
        self._custom_xml_paths.insert(0, abs_xml)
        self.xml_paths = [p for p in self.xml_paths if os.path.normcase(os.path.abspath(p)) != norm_xml]
        self.xml_paths.insert(0, abs_xml)

        grandparent = os.path.dirname(os.path.dirname(abs_xml))
        if grandparent and os.path.isdir(grandparent):
            self.add_search_root(grandparent)
        return True

    def add_search_root(self, folder_path: str) -> bool:
        if not folder_path or not os.path.isdir(folder_path):
            return False
        abs_dir = os.path.abspath(folder_path)
        existing = {os.path.normcase(os.path.abspath(p)) for p in self.search_roots}
        if os.path.normcase(abs_dir) not in existing:
            self.search_roots.insert(0, abs_dir)
        return True

    @staticmethod
    def discover_external_drives() -> List[str]:
        return [f"{l}:\\" for l in _EXTERNAL_DRIVE_LETTERS if os.path.isdir(f"{l}:\\")]

    @staticmethod
    def try_resolve_drive_letter_swap(old_path: str) -> Optional[str]:
        """Resolve faixas de pen drive que voltaram montadas com outra letra (E: -> F:)."""
        if not old_path or len(old_path) < 4:
            return None
        norm = old_path.replace("/", "\\")
        if norm[1:3] != ":\\":
            return None
        tail = norm[2:]
        for letter in _EXTERNAL_DRIVE_LETTERS + "C":
            candidate = f"{letter}:{tail}"
            if os.path.isfile(candidate):
                return candidate
        return None

    @staticmethod
    def spb_or_bpm_to_bpm(raw_val: Optional[str]) -> float:
        """No database.xml, <Scan Bpm="0.461538"/> é Segundos Por Batida (SPB = 60 / BPM)."""
        if not raw_val:
            return 0.0
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            return 0.0
        if val <= 0:
            return 0.0
        if 0.1 <= val <= 3.0:
            return round(60.0 / val, 2)
        if 20.0 <= val <= 300.0:
            return round(val, 2)
        return 0.0

    def _build_local_file_index(self, extra_roots: Optional[List[str]] = None) -> Dict[str, List[str]]:
        """Índice em memória (somente leitura) de áudios por basename minúsculo."""
        index: Dict[str, List[str]] = {}
        roots: List[str] = []
        seen_roots = set()
        for r in list(extra_roots or []) + list(self.search_roots):
            if r and os.path.isdir(r):
                key = os.path.normcase(os.path.abspath(r))
                if key not in seen_roots:
                    seen_roots.add(key)
                    roots.append(r)

        seen_files: Dict[str, set] = {}
        for root_dir in roots:
            try:
                for dirpath, dirnames, filenames in os.walk(root_dir):
                    dirnames[:] = [
                        d for d in dirnames if d.lower() not in _SKIP_DIRS and not d.startswith(".")
                    ]
                    for fn in filenames:
                        if os.path.splitext(fn)[1].lower() in AUDIO_EXTENSIONS:
                            full = os.path.join(dirpath, fn)
                            key = fn.lower()
                            norm = os.path.normcase(os.path.abspath(full))
                            bucket = seen_files.setdefault(key, set())
                            if norm not in bucket:
                                bucket.add(norm)
                                index.setdefault(key, []).append(full)
            except OSError:
                continue
        return index

    def find_missing_audio_files(
        self,
        missing_tracks: List[Dict[str, Any]],
        extra_dirs: Optional[List[str]] = None,
        include_external_drives: bool = True,
    ) -> Dict[int, str]:
        """Tenta localizar áudios ausentes (troca de letra, pastas extras e pen drives)."""
        if not missing_tracks:
            return {}
        resolved: Dict[int, str] = {}
        still_missing: List[Dict[str, Any]] = []

        for t in missing_tracks:
            tid = int(t["id"])
            candidates = [t["file_path"]] if t.get("file_path") else []
            candidates += [a for a in t.get("aliases", []) if a and a not in candidates]
            found = None
            for old in candidates:
                if os.path.isfile(old):
                    found = old
                    break
                swapped = self.try_resolve_drive_letter_swap(old)
                if swapped:
                    found = swapped
                    break
            if found:
                resolved[tid] = found
            else:
                still_missing.append(t)

        if not still_missing:
            return resolved

        scan_dirs = list(extra_dirs or [])
        for d in scan_dirs:
            self.add_search_root(d)
        if include_external_drives:
            scan_dirs += [d for d in self.discover_external_drives() if d not in scan_dirs]

        local_index = self._build_local_file_index(extra_roots=scan_dirs)
        stem_index: Dict[str, List[str]] = {}
        for fn_lower, paths in local_index.items():
            stem = os.path.splitext(fn_lower)[0].strip()
            if stem:
                stem_index.setdefault(stem, []).extend(paths)

        for t in still_missing:
            tid = int(t["id"])
            fn = (t.get("filename") or "").strip().lower()
            if not fn:
                continue
            candidates = local_index.get(fn, []) or stem_index.get(os.path.splitext(fn)[0].strip(), [])
            if len(candidates) == 1:
                resolved[tid] = candidates[0]
            elif len(candidates) > 1:
                fsize = int(t.get("file_size") or 0)
                size_matches = []
                if fsize > 0:
                    for c in candidates:
                        try:
                            if os.path.getsize(c) == fsize:
                                size_matches.append(c)
                        except OSError:
                            pass
                resolved[tid] = size_matches[0] if size_matches else candidates[0]
        return resolved

    def read_library(self, xml_path: Optional[str] = None, raise_on_error: bool = False) -> List[Dict[str, Any]]:
        """
        Lê todos os database.xml configurados (somente leitura) e retorna faixas deduplicadas.
        database.xml de pen drive / escolhido pelo usuário têm prioridade sobre o local.
        """
        if xml_path is None and self._auto_discover_xml:
            self.refresh_discovered_xml_paths()

        local_index = self._build_local_file_index()
        tracks_by_key: Dict[str, Dict[str, Any]] = {}
        paths_to_read = [xml_path] if xml_path else list(self.xml_paths)
        custom_norm = {os.path.normcase(os.path.abspath(p)) for p in self._custom_xml_paths if p}

        for xp in paths_to_read:
            if not xp or not os.path.isfile(xp):
                if raise_on_error and xml_path:
                    raise FileNotFoundError(f"Arquivo database.xml não encontrado: {xp}")
                continue

            abs_xp = os.path.abspath(xp)
            drive_prefix = os.path.splitdrive(abs_xp)[0].upper()
            is_priority = (
                bool(xml_path)
                or os.path.normcase(abs_xp) in custom_norm
                or (drive_prefix not in ("", "C:"))
            )

            try:
                with open_readonly_binary(xp) as handle:
                    root = ET.parse(handle).getroot()
            except Exception as exc:
                logger.error("Erro ao ler database.xml em modo somente-leitura (%s): %s", xp, exc)
                if raise_on_error:
                    raise
                continue

            for song_el in root.findall("Song"):
                entry = self._parse_song(song_el, local_index, is_priority, xp)
                if entry is None:
                    continue
                self._merge_entry(tracks_by_key, entry)

        self._fill_missing_grids_by_stem(tracks_by_key)
        result = list(tracks_by_key.values())
        result.sort(key=lambda x: (not x["is_available"], x["filename"].lower()))
        return result

    def _parse_song(
        self,
        song_el: ET.Element,
        local_index: Dict[str, List[str]],
        is_priority: bool,
        source_xml: str,
    ) -> Optional[Dict[str, Any]]:
        raw_path = song_el.attrib.get("FilePath", "").strip()
        if not raw_path or raw_path.lower().endswith(".vdjsample"):
            return None
        basename = os.path.basename(raw_path.replace("/", "\\")).split("\\")[-1]
        if not basename:
            return None

        try:
            file_size = int(song_el.attrib.get("FileSize", "0") or 0)
        except ValueError:
            file_size = 0

        tags = song_el.find("Tags")
        infos = song_el.find("Infos")
        scan = song_el.find("Scan")

        def tag(name: str) -> str:
            return tags.attrib.get(name, "").strip() if tags is not None else ""

        artist, title, remix, genre, album = tag("Author"), tag("Title"), tag("Remix"), tag("Genre"), tag("Album")

        bpm = 0.0
        if scan is not None and "Bpm" in scan.attrib:
            bpm = self.spb_or_bpm_to_bpm(scan.attrib.get("Bpm"))
        if bpm <= 0.0 and tags is not None and "Bpm" in tags.attrib:
            bpm = self.spb_or_bpm_to_bpm(tags.attrib.get("Bpm"))

        key_sig = ""
        if scan is not None and "Key" in scan.attrib:
            key_sig = scan.attrib.get("Key", "").strip()
        elif tags is not None and "Key" in tags.attrib:
            key_sig = tags.attrib.get("Key", "").strip()

        duration_ms = 0
        if infos is not None and "SongLength" in infos.attrib:
            try:
                duration_ms = int(round(float(infos.attrib["SongLength"]) * 1000.0))
            except (TypeError, ValueError):
                duration_ms = 0

        first_beat_ms = 0.0
        has_beatgrid = False
        vdj_pois: List[Dict[str, Any]] = []
        raw_bg_markers: List[Dict[str, Any]] = []
        for poi in song_el.findall("Poi"):
            poi_type = poi.attrib.get("Type", "").lower()
            pos_sec: Optional[float]
            try:
                pos_sec = float(poi.attrib["Pos"]) if "Pos" in poi.attrib else None
            except ValueError:
                pos_sec = None
            if poi_type == "beatgrid":
                has_beatgrid = True
                raw_bg_markers.append(
                    {
                        "time_ms": round((pos_sec if pos_sec is not None else 0.0) * 1000.0, 3),
                        "bpm": self.spb_or_bpm_to_bpm(poi.attrib.get("Bpm")),
                        "source": "vdj",
                    }
                )
            elif poi_type in ("cue", "remix") and pos_sec is not None:
                num = poi.attrib.get("Num", "")
                vdj_pois.append(
                    {
                        "type": poi_type,
                        "name": poi.attrib.get("Name", f"Cue {num}").strip(),
                        "pos_ms": int(round(pos_sec * 1000.0)),
                        "num": num,
                    }
                )
        beatgrid: List[Dict[str, Any]] = []
        if raw_bg_markers:
            beatgrid = normalize_beatgrid_markers(
                raw_bg_markers,
                fallback_bpm=bpm,
                fallback_first_beat_ms=0.0,
                filter_micro_variations=True,
            )
            if beatgrid:
                first_beat_ms = round(float(beatgrid[0]["time_ms"]), 3)
                if bpm <= 0.0 and beatgrid[0]["bpm"] > 0.0:
                    bpm = float(beatgrid[0]["bpm"])
            else:
                raw_bg_markers.sort(key=lambda m: m["time_ms"])
                first_beat_ms = round(float(raw_bg_markers[0]["time_ms"]), 3)
        elif scan is not None and "Phase" in scan.attrib:
            try:
                first_beat_ms = round(float(scan.attrib["Phase"]) * 1000.0, 3)
                if bpm > 0.0:
                    beatgrid = [{"time_ms": first_beat_ms, "bpm": bpm, "beat_pos": 0.0, "source": "vdj"}]
            except (TypeError, ValueError):
                pass

        resolved_path = raw_path
        is_available = os.path.isfile(raw_path)
        relocated = False
        ambiguous: List[str] = []
        if not is_available:
            swapped = self.try_resolve_drive_letter_swap(raw_path)
            if swapped:
                resolved_path, is_available, relocated = swapped, True, True
        if not is_available:
            candidates = local_index.get(basename.lower(), [])
            if len(candidates) == 1:
                resolved_path, is_available, relocated = candidates[0], True, True
            elif len(candidates) > 1:
                size_matches = []
                if file_size > 0:
                    for c in candidates:
                        try:
                            if os.path.getsize(c) == file_size:
                                size_matches.append(c)
                        except OSError:
                            pass
                if size_matches:
                    resolved_path, is_available, relocated = size_matches[0], True, True
                    if len(size_matches) > 1:
                        ambiguous = size_matches
                else:
                    resolved_path, is_available, relocated = candidates[0], True, True
                    ambiguous = candidates

        if not title:
            title = os.path.splitext(basename)[0]

        return {
            "filename": basename,
            "vdj_file_path": raw_path,
            "resolved_file_path": resolved_path,
            "is_available": is_available,
            "relocated": relocated,
            "ambiguous_paths": ambiguous,
            "file_size": file_size,
            "artist": artist,
            "title": title,
            "remix": remix,
            "genre": genre,
            "album": album,
            "bpm": bpm,
            "first_beat_ms": first_beat_ms,
            "beatgrid": beatgrid,
            "dynamic_bpm": len(beatgrid) > 1,
            "has_beatgrid": has_beatgrid and bpm > 0,
            "duration_ms": duration_ms,
            "key_sig": key_sig,
            "vdj_pois": vdj_pois,
            "is_priority_xml": is_priority,
            "source_xml": source_xml,
        }

    @staticmethod
    def _entry_score(e: Dict[str, Any]) -> int:
        return (
            (12 if e["bpm"] > 0 else 0)
            + (6 if e["has_beatgrid"] else 0)
            + (8 if (e.get("is_priority_xml") and e["bpm"] > 0) else 0)
            + (10 if e["is_available"] else 0)
        )

    def _merge_entry(self, tracks_by_key: Dict[str, Dict[str, Any]], entry: Dict[str, Any]) -> None:
        """Dedup entre XMLs: prefere pen drive e entradas com BPM/grid, preservando metadados."""
        key = entry["filename"].lower()
        existing = tracks_by_key.get(key)
        if existing is None:
            tracks_by_key[key] = entry
            return

        if (
            existing["is_available"]
            and entry["is_available"]
            and os.path.normcase(existing["resolved_file_path"]) != os.path.normcase(entry["resolved_file_path"])
            and existing["file_size"] > 0
            and entry["file_size"] > 0
            and existing["file_size"] != entry["file_size"]
        ):
            existing["ambiguous_paths"] = list({existing["resolved_file_path"], entry["resolved_file_path"]})

        meta_keys = ("artist", "title", "remix", "genre", "album", "key_sig")
        if self._entry_score(entry) > self._entry_score(existing):
            for k in meta_keys:
                if not entry.get(k) and existing.get(k):
                    entry[k] = existing[k]
            if entry["duration_ms"] <= 0 < existing["duration_ms"]:
                entry["duration_ms"] = existing["duration_ms"]
            if not entry["is_available"] and existing["is_available"]:
                entry["resolved_file_path"] = existing["resolved_file_path"]
                entry["is_available"] = True
            if existing.get("ambiguous_paths") and not entry.get("ambiguous_paths"):
                entry["ambiguous_paths"] = existing["ambiguous_paths"]
            if not entry["vdj_pois"] and existing.get("vdj_pois"):
                entry["vdj_pois"] = existing["vdj_pois"]
            tracks_by_key[key] = entry
        else:
            if existing["bpm"] <= 0 < entry["bpm"]:
                existing["bpm"] = entry["bpm"]
                existing["first_beat_ms"] = entry["first_beat_ms"]
                existing["has_beatgrid"] = entry["has_beatgrid"]
                existing["beatgrid"] = list(entry.get("beatgrid") or [])
                existing["dynamic_bpm"] = bool(entry.get("dynamic_bpm"))
            elif len(entry.get("beatgrid") or []) > len(existing.get("beatgrid") or []):
                existing["beatgrid"] = list(entry["beatgrid"])
                existing["dynamic_bpm"] = len(existing["beatgrid"]) > 1
            for k in meta_keys:
                if not existing.get(k) and entry.get(k):
                    existing[k] = entry[k]
            if existing["duration_ms"] <= 0 < entry["duration_ms"]:
                existing["duration_ms"] = entry["duration_ms"]
            if not existing.get("vdj_pois") and entry.get("vdj_pois"):
                existing["vdj_pois"] = entry["vdj_pois"]

    @staticmethod
    def _fill_missing_grids_by_stem(tracks_by_key: Dict[str, Dict[str, Any]]) -> None:
        """Casa cópias sem análise (ex.: .flac no pen drive) com a versão analisada (.mp3) pelo nome normalizado."""
        analyzed: Dict[str, Dict[str, Any]] = {}
        for item in tracks_by_key.values():
            if item["bpm"] > 0:
                stem = normalize_track_stem(item["filename"])
                if stem:
                    prev = analyzed.get(stem)
                    if prev is None or (item["has_beatgrid"] and not prev["has_beatgrid"]) or item.get("is_priority_xml"):
                        analyzed[stem] = item
        for item in tracks_by_key.values():
            if item["bpm"] <= 0:
                donor = analyzed.get(normalize_track_stem(item["filename"]))
                if donor:
                    item["bpm"] = donor["bpm"]
                    item["first_beat_ms"] = donor["first_beat_ms"]
                    item["has_beatgrid"] = donor["has_beatgrid"]
                    item["beatgrid"] = list(donor.get("beatgrid") or [])
                    item["dynamic_bpm"] = bool(donor.get("dynamic_bpm"))
                    if item["duration_ms"] <= 0 < donor["duration_ms"]:
                        item["duration_ms"] = donor["duration_ms"]
                    if not item["key_sig"] and donor["key_sig"]:
                        item["key_sig"] = donor["key_sig"]
