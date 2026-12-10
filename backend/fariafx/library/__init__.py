"""Leitura somente-leitura de bibliotecas de DJ (VirtualDJ), playlists e árvore de pastas."""

from .folder_tree import build_folder_tree
from .library_service import LibraryService, scan_virtualdj_library_job
from .playlists import Playlist, discover_virtualdj_playlists, parse_m3u, parse_vdjfolder
from .readonly_io import ReadOnlyViolationError, normalize_track_stem, open_readonly_binary
from .vdj_reader import VDJLibraryReader

__all__ = [
    "LibraryService",
    "Playlist",
    "ReadOnlyViolationError",
    "VDJLibraryReader",
    "build_folder_tree",
    "discover_virtualdj_playlists",
    "normalize_track_stem",
    "open_readonly_binary",
    "parse_m3u",
    "parse_vdjfolder",
    "scan_virtualdj_library_job",
]
