"""Serviço assíncrono de biblioteca: executa varredura VirtualDJ no worker isolado e monta árvore."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from ..audio.worker_pool import AnalysisWorkerPool
from ..storage.database import FariaDB
from .folder_tree import VolumeLabelResolver, build_folder_tree
from .playlists import Playlist, discover_virtualdj_playlists
from .vdj_reader import VDJLibraryReader, external_virtualdj_roots, local_virtualdj_roots


def scan_virtualdj_library_job(
    xml_paths: Optional[List[str]] = None,
    custom_xml_path: Optional[str] = None,
    search_roots: Optional[List[str]] = None,
    playlist_roots: Optional[List[str]] = None,
    raise_on_error: bool = False,
) -> Dict[str, Any]:
    """
    Job de nível de módulo (serializável) executado dentro do ProcessPoolExecutor.
    Lê database.xml e playlists do VirtualDJ em modo estritamente O_RDONLY sem travar o loop de 50 Hz.
    """
    reader = VDJLibraryReader(xml_paths=xml_paths, search_roots=search_roots)
    if custom_xml_path:
        reader.add_custom_xml_path(custom_xml_path)
    tracks = reader.read_library(raise_on_error=raise_on_error)

    if playlist_roots is None:
        roots = list(external_virtualdj_roots()) + list(local_virtualdj_roots())
        if custom_xml_path:
            custom_root = os.path.dirname(os.path.abspath(custom_xml_path))
            if custom_root not in roots:
                roots.insert(0, custom_root)
    else:
        roots = list(playlist_roots)

    playlists = discover_virtualdj_playlists(roots)
    return {
        "tracks": tracks,
        "xml_paths": list(reader.xml_paths),
        "playlists": [
            {
                "id": p.id,
                "name": p.name,
                "kind": p.kind,
                "source_path": p.source_path,
                "entries": list(p.entries),
            }
            for p in playlists
        ],
    }


def locate_missing_audio_job(
    missing_tracks: List[Dict[str, Any]],
    extra_dirs: Optional[List[str]] = None,
    search_roots: Optional[List[str]] = None,
    include_external_drives: bool = True,
) -> Dict[int, str]:
    """Job executado no worker isolado para localizar áudios movidos ou em pen drives."""
    reader = VDJLibraryReader(xml_paths=[], search_roots=search_roots or [])
    return reader.find_missing_audio_files(
        missing_tracks,
        extra_dirs=extra_dirs,
        include_external_drives=include_external_drives,
    )


class LibraryService:
    """Orquestra sincronização VirtualDJ (O_RDONLY), POIs de referência, playlists e árvore de pastas."""

    def __init__(
        self,
        db: FariaDB,
        worker_pool: AnalysisWorkerPool,
        *,
        xml_paths: Optional[List[str]] = None,
        search_roots: Optional[List[str]] = None,
        playlist_roots: Optional[List[str]] = None,
        volume_label_resolver: Optional[VolumeLabelResolver] = None,
    ) -> None:
        self.db = db
        self.worker_pool = worker_pool
        self._xml_paths = list(xml_paths) if xml_paths is not None else None
        self._search_roots = list(search_roots) if search_roots is not None else None
        self._playlist_roots = list(playlist_roots) if playlist_roots is not None else None
        self._volume_label_resolver = volume_label_resolver

        self.last_xml_paths: List[str] = []
        self._vdj_pois_by_basename: Dict[str, List[Dict[str, Any]]] = {}
        self._playlists: Dict[str, Playlist] = {}

    async def sync_virtualdj(
        self,
        *,
        custom_xml_path: Optional[str] = None,
        raise_on_error: bool = False,
    ) -> Dict[str, Any]:
        """Executa a varredura de database.xml e playlists no worker e sincroniza com o SQLite."""
        result = await self.worker_pool.run(
            scan_virtualdj_library_job,
            self._xml_paths,
            custom_xml_path,
            self._search_roots,
            self._playlist_roots,
            raise_on_error,
        )
        vdj_tracks = result["tracks"]
        self.last_xml_paths = result["xml_paths"]

        for t in vdj_tracks:
            fname = t.get("filename")
            if fname:
                self._vdj_pois_by_basename[fname.lower()] = list(t.get("vdj_pois") or [])

        self._playlists = {
            p["id"]: Playlist(
                id=p["id"],
                name=p["name"],
                kind=p["kind"],
                source_path=p["source_path"],
                entries=p["entries"],
            )
            for p in result["playlists"]
        }

        stats = self.db.sync_vdj_library(vdj_tracks)
        return {
            "stats": stats,
            "vdj_tracks_parsed": len(vdj_tracks),
            "xml_paths": list(self.last_xml_paths),
            "playlists_count": len(self._playlists),
            "vdj_readonly": True,
        }

    async def locate_missing_audio(
        self,
        *,
        extra_dirs: Optional[List[str]] = None,
        include_external_drives: bool = True,
    ) -> Dict[str, Any]:
        """Localiza áudios ausentes no disco em processo separado e atualiza caminhos no FariaDB."""
        missing = self.db.get_tracks_missing_audio()
        if not missing:
            return {"checked": 0, "resolved_count": 0, "resolved_ids": []}

        resolved_map = await self.worker_pool.run(
            locate_missing_audio_job,
            missing,
            extra_dirs,
            self._search_roots,
            include_external_drives,
        )
        for tid, new_path in resolved_map.items():
            self.db.update_track_file_path(int(tid), new_path)
            self.db.add_alias(int(tid), new_path)

        return {
            "checked": len(missing),
            "resolved_count": len(resolved_map),
            "resolved_ids": sorted(int(k) for k in resolved_map),
        }

    def get_vdj_pois(self, filename: str) -> List[Dict[str, Any]]:
        """Retorna os HotCues/POIs originais do VirtualDJ (somente leitura) para guia visual na waveform."""
        if not filename:
            return []
        base = os.path.basename(filename.replace("/", "\\")).lower()
        return list(self._vdj_pois_by_basename.get(base, []))

    def list_playlists(self) -> List[Playlist]:
        return list(self._playlists.values())

    def get_playlist(self, playlist_id: str) -> Optional[Playlist]:
        return self._playlists.get(playlist_id)

    def get_tracks_for_playlist(
        self,
        playlist_id: str,
        *,
        include_overview: bool = False,
    ) -> List[Dict[str, Any]]:
        """Resolve os caminhos da playlist para faixas do FariaDB na ordem original."""
        playlist = self._playlists.get(playlist_id)
        if not playlist:
            return []
        ordered_ids: List[int] = []
        for entry_path in playlist.entries:
            tid = self.db.resolve_track_id(entry_path)
            if tid is not None:
                ordered_ids.append(tid)
        return self.db.get_tracks_by_ids(ordered_ids, include_overview=include_overview)

    def get_folder_tree(self) -> List[Dict[str, Any]]:
        """Constrói a árvore completa 'Navegar Pastas' a partir do banco atual e playlists descobertas."""
        tracks = self.db.get_all_tracks_summary(include_overview=False)
        return build_folder_tree(
            tracks,
            playlists=self._playlists.values(),
            volume_label_resolver=self._volume_label_resolver,
        )
