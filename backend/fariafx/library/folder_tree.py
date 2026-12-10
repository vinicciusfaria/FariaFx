"""Monta a árvore 'Navegar Pastas' (estilo Rekordbox) a partir da biblioteca e playlists."""

from __future__ import annotations

import ntpath
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional

from .playlists import Playlist

VolumeLabelResolver = Callable[[str], str]


def windows_volume_label(drive: str) -> str:
    """Retorna o rótulo do volume (ex.: 'USB_DJ') ou string vazia."""
    if sys.platform != "win32" or not drive:
        return ""
    try:
        import ctypes

        root = drive if drive.endswith("\\") else f"{drive}\\"
        buf = ctypes.create_unicode_buffer(261)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), buf, len(buf), None, None, None, None, 0
        )
        return buf.value.strip() if ok else ""
    except Exception:
        return ""


def _node(node_id: str, label: str, kind: str, count: int, query: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"id": node_id, "label": label, "kind": kind, "count": int(count), "query": query or {}, "children": []}


def _split_folder(folder_path: str):
    norm = folder_path.replace("/", "\\").rstrip("\\")
    drive, rest = ntpath.splitdrive(norm)
    return drive, [p for p in rest.split("\\") if p]


def build_folder_tree(
    tracks: Iterable[Dict[str, Any]],
    playlists: Iterable[Playlist] = (),
    volume_label_resolver: Optional[VolumeLabelResolver] = None,
) -> List[Dict[str, Any]]:
    """
    Constrói a árvore de navegação:
    - Coleções inteligentes (Todas / Com TimeCues / Sem TimeCues)
    - Playlists e Histórico do VirtualDJ
    - Unidades e Pastas físicas (ex.: USB_DJ (E:) > Music > 1 - Intro), com contagem recursiva
    """
    resolver = volume_label_resolver or windows_volume_label
    track_list = list(tracks)
    total = len(track_list)
    with_cues = sum(1 for t in track_list if int(t.get("timecue_count") or 0) > 0)

    tree: List[Dict[str, Any]] = [
        _node("all", "Todas as Faixas", "smart", total, {"filter": "all"}),
        _node("with_cues", "Com TimeCues", "smart", with_cues, {"filter": "with_cues"}),
        _node("without_cues", "Sem TimeCues", "smart", total - with_cues, {"filter": "without_cues"}),
    ]

    grouped: Dict[str, List[Playlist]] = {"playlist": [], "folder": [], "history": []}
    for pl in playlists:
        grouped.setdefault(pl.kind, []).append(pl)

    for kind, group_label in (("playlist", "Playlists VirtualDJ"), ("folder", "Pastas Virtuais VirtualDJ"), ("history", "Histórico VirtualDJ")):
        items = grouped.get(kind) or []
        if not items:
            continue
        ordered = sorted(items, key=lambda p: p.name.casefold(), reverse=(kind == "history"))
        group = _node(f"group:{kind}", group_label, "group", len(ordered))
        group["children"] = [_node(p.id, p.name, kind, len(p.entries), {"playlist_id": p.id}) for p in ordered]
        tree.append(group)

    # Trie de pastas físicas com contagem recursiva
    roots: Dict[str, Dict[str, Any]] = {}
    for t in track_list:
        folder = str(t.get("folder_path") or "").strip()
        if not folder:
            continue
        drive, parts = _split_folder(folder)
        if not drive:
            continue
        drive_key = drive.upper()
        root = roots.get(drive_key)
        if root is None:
            label = resolver(drive_key)
            display = f"{label} ({drive_key})" if label else drive_key
            root = _node(f"folder:{drive_key}\\", display, "drive", 0, {"folder_prefix": f"{drive_key}\\"})
            root["_children_map"] = {}
            roots[drive_key] = root
        root["count"] += 1
        cursor = root
        path_acc = drive_key
        for part in parts:
            path_acc = f"{path_acc}\\{part}"
            child_map = cursor["_children_map"]
            key = part.casefold()
            child = child_map.get(key)
            if child is None:
                child = _node(f"folder:{path_acc}", part, "folder", 0, {"folder_prefix": path_acc})
                child["_children_map"] = {}
                child_map[key] = child
            child["count"] += 1
            cursor = child

    def finalize(node: Dict[str, Any]) -> Dict[str, Any]:
        child_map = node.pop("_children_map", {})
        node["children"] = [finalize(c) for c in sorted(child_map.values(), key=lambda n: n["label"].casefold())]
        return node

    if roots:
        drives_group = _node("group:drives", "Unidades e Pastas", "group", sum(r["count"] for r in roots.values()))
        drives_group["children"] = [finalize(roots[k]) for k in sorted(roots)]
        tree.append(drives_group)

    return tree
