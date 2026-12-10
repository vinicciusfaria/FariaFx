"""
Descoberta e leitura somente-leitura de playlists do VirtualDJ.

Formatos:
- .m3u / .m3u8 (Histórico e Playlists): linhas de caminho, com metadados opcionais em `#EXTVDJ:`.
  Validado com o histórico real do usuário (AppData/Local/VirtualDJ/History/*.m3u).
- .vdjfolder (Pastas Virtuais): XML com elementos <song path="..."/>. Leitura tolerante;
  ainda NÃO validado com arquivos reais (as pastas Folders/MyLists do usuário estavam vazias).
"""

from __future__ import annotations

import hashlib
import logging
import ntpath
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable, List

from .readonly_io import open_readonly_binary, read_text_readonly

logger = logging.getLogger(__name__)

# Subpasta do VirtualDJ -> tipo de playlist exibido na árvore
_PLAYLIST_SUBFOLDERS = (
    ("History", "history"),
    ("Playlists", "playlist"),
    ("MyLists", "playlist"),
    ("Folders", "folder"),
)
_PLAYLIST_EXTENSIONS = (".m3u", ".m3u8", ".vdjfolder")


@dataclass
class Playlist:
    """Playlist lida do disco (caminhos na ordem original)."""

    id: str
    name: str
    kind: str
    source_path: str
    entries: List[str] = field(default_factory=list)

    def to_dict(self, include_entries: bool = False) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "source_path": self.source_path,
            "count": len(self.entries),
        }
        if include_entries:
            data["entries"] = list(self.entries)
        return data


def _playlist_id(source_path: str) -> str:
    digest = hashlib.sha1(os.path.normcase(os.path.abspath(source_path)).encode("utf-8")).hexdigest()
    return f"pl:{digest[:12]}"


def _resolve_entry_path(entry: str, base_dir: str) -> str:
    cleaned = entry.strip().strip('"')
    if not cleaned:
        return ""
    if ntpath.isabs(cleaned) or cleaned.startswith("\\\\"):
        return cleaned
    return ntpath.normpath(ntpath.join(base_dir, cleaned))


def parse_m3u(file_path: str) -> List[str]:
    """Lê uma playlist .m3u/.m3u8 (O_RDONLY) e retorna os caminhos na ordem."""
    text = read_text_readonly(file_path)
    base_dir = os.path.dirname(os.path.abspath(file_path))
    entries: List[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        resolved = _resolve_entry_path(stripped, base_dir)
        if resolved:
            entries.append(resolved)
    return entries


def parse_vdjfolder(file_path: str) -> List[str]:
    """Lê uma pasta virtual .vdjfolder (O_RDONLY). Pastas-filtro (sem músicas) retornam lista vazia."""
    with open_readonly_binary(file_path) as handle:
        root = ET.parse(handle).getroot()
    base_dir = os.path.dirname(os.path.abspath(file_path))
    entries: List[str] = []
    for el in root.iter():
        if str(el.tag).lower() != "song":
            continue
        path_value = next((v for k, v in el.attrib.items() if k.lower() == "path"), "")
        resolved = _resolve_entry_path(path_value, base_dir)
        if resolved:
            entries.append(resolved)
    return entries


def discover_virtualdj_playlists(vdj_roots: Iterable[str]) -> List[Playlist]:
    """Varre History/Playlists/MyLists/Folders de cada raiz do VirtualDJ."""
    playlists: List[Playlist] = []
    seen = set()
    for root in vdj_roots:
        if not root or not os.path.isdir(root):
            continue
        for subfolder, kind in _PLAYLIST_SUBFOLDERS:
            base = os.path.join(root, subfolder)
            if not os.path.isdir(base):
                continue
            for dirpath, _dirnames, filenames in os.walk(base):
                for fn in sorted(filenames):
                    ext = os.path.splitext(fn)[1].lower()
                    if ext not in _PLAYLIST_EXTENSIONS:
                        continue
                    full = os.path.join(dirpath, fn)
                    key = os.path.normcase(os.path.abspath(full))
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        entries = parse_vdjfolder(full) if ext == ".vdjfolder" else parse_m3u(full)
                    except (OSError, ET.ParseError, ValueError) as exc:
                        logger.warning("Playlist ignorada (%s): %s", full, exc)
                        continue
                    rel = os.path.relpath(full, base)
                    name = os.path.splitext(rel)[0].replace("\\", " / ")
                    playlists.append(
                        Playlist(id=_playlist_id(full), name=name, kind=kind, source_path=full, entries=entries)
                    )
    return playlists
