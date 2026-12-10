"""Testes de leitura O_RDONLY do VirtualDJ, playlists, árvore de pastas e relocalização de áudio."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from fariafx.audio import AnalysisWorkerPool
from fariafx.library import LibraryService, build_folder_tree, normalize_track_stem
from fariafx.storage import FariaDB


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_normalize_track_stem_and_accent_default(tmp_path: Path) -> None:
    assert normalize_track_stem("[11A, 126] 01. Alok - Around - Copia.flac") == "alok - around"
    assert normalize_track_stem("1-2. Track_Name.mp3") == "track name"

    db = FariaDB(tmp_path / "settings.db")
    assert db.get_setting("accent_color") == "#900CE5"


async def test_virtualdj_sync_readonly_playlists_and_folder_tree(tmp_path: Path) -> None:
    # Monta estrutura simulada de músicas e VirtualDJ
    music_intro = tmp_path / "Music" / "1 - Intro"
    music_techno = tmp_path / "Music" / "2 - Techno"
    music_intro.mkdir(parents=True)
    music_techno.mkdir(parents=True)

    f1 = music_intro / "Alok - Around.wav"
    f2 = music_techno / "Anyma - Syren.flac"
    f1.write_bytes(b"FAKEAUDIO1")
    f2.write_bytes(b"FAKEAUDIO2")

    vdj_root = tmp_path / "VirtualDJ"
    (vdj_root / "History").mkdir(parents=True)
    (vdj_root / "Folders").mkdir(parents=True)

    xml_path = vdj_root / "database.xml"
    xml_path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<VirtualDJ_Database Version="2025">
  <Song FilePath="{f1}" FileSize="{f1.stat().st_size}">
    <Tags Author="Alok" Title="Around" Remix="Intro Edit" Genre="Brazilian Bass" />
    <Infos SongLength="261.5" />
    <Scan Bpm="0.461538" Key="12B" />
    <Poi Pos="0.500" Type="beatgrid" />
    <Poi Pos="30.0" Type="cue" Name="Drop 1" Num="1" />
  </Song>
  <Song FilePath="{f2}" FileSize="{f2.stat().st_size}">
    <Tags Author="Anyma" Title="Syren" Genre="Techno" />
    <Infos SongLength="310.0" />
    <Scan Bpm="0.476190" Key="8A" />
    <Poi Pos="0.250" Type="beatgrid" />
  </Song>
  <Song FilePath="{tmp_path / 'sample.vdjsample'}" FileSize="100" />
</VirtualDJ_Database>
""",
        encoding="utf-8",
    )

    history_m3u = vdj_root / "History" / "2026-12-04.m3u"
    history_m3u.write_text(
        f"#EXTVDJ:<time>20:00</time>\n{f2}\n#EXTVDJ:<time>20:05</time>\n{f1}\n",
        encoding="utf-8",
    )

    vdjfolder = vdj_root / "Folders" / "Set Principal.vdjfolder"
    vdjfolder.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><VirtualFolder><song path="{f1}" /></VirtualFolder>',
        encoding="utf-8",
    )

    # Captura hashes e mtimes antes de qualquer leitura
    watched = [xml_path, history_m3u, vdjfolder, f1, f2]
    hashes_before = {p: _sha256_file(p) for p in watched}
    mtimes_before = {p: os.stat(p).st_mtime_ns for p in watched}

    db = FariaDB(tmp_path / "lib.db")
    pool = AnalysisWorkerPool(max_workers=1)
    service = LibraryService(
        db,
        pool,
        xml_paths=[str(xml_path)],
        search_roots=[str(tmp_path / "Music")],
        playlist_roots=[str(vdj_root)],
        volume_label_resolver=lambda drv: "USB_DJ" if drv else "",
    )
    try:
        res = await service.sync_virtualdj(raise_on_error=True)
        assert res["vdj_readonly"] is True
        assert res["vdj_tracks_parsed"] == 2  # .vdjsample ignorado
        assert res["stats"]["imported"] == 2
        assert res["playlists_count"] == 2

        # BPM convertido de SPB (60 / 0.461538 = 130.0) + POIs de referência do VirtualDJ
        alok_id = db.resolve_track_id("Alok - Around.wav")
        assert alok_id is not None
        alok = db.get_track(alok_id)
        assert alok is not None
        assert alok["bpm"] == 130.0
        assert alok["first_beat_ms"] == 500.0
        assert alok["genre"] == "Brazilian Bass"

        pois = service.get_vdj_pois("Alok - Around.wav")
        assert len(pois) == 1
        assert pois[0]["name"] == "Drop 1"
        assert pois[0]["pos_ms"] == 30000

        # Marca 1 TimeCue no Alok para conferir contadores na árvore
        db.add_timecue(
            alok_id,
            beat_pos=64.0,
            time_ms=30000,
            actions={"stick": {"effect": "BOUNCE", "color": [144, 12, 229]}},
        )

        # Playlists preservam ordem exata
        hist_pl = next(p for p in service.list_playlists() if p.kind == "history")
        ordered_tracks = service.get_tracks_for_playlist(hist_pl.id)
        assert [t["title"] for t in ordered_tracks] == ["Syren", "Around"]

        # Árvore de pastas estilo Rekordbox
        tree = service.get_folder_tree()
        by_id = {n["id"]: n for n in tree}
        assert by_id["all"]["count"] == 2
        assert by_id["with_cues"]["count"] == 1
        assert by_id["without_cues"]["count"] == 1
        assert "group:history" in by_id
        assert "group:folder" in by_id
        assert "group:drives" in by_id

        # Relocalização de áudio movido para outra pasta
        moved_dir = tmp_path / "Nova Pasta"
        moved_dir.mkdir()
        moved_track_id = db.get_or_create_track(
            "lost_track.mp3",
            file_path="Z:\\NaoExiste\\lost_track.mp3",
            file_size=12,
        )
        moved_file = moved_dir / "lost_track.mp3"
        moved_file.write_bytes(b"123456789012")

        loc = await service.locate_missing_audio(
            extra_dirs=[str(moved_dir)], include_external_drives=False
        )
        assert loc["resolved_count"] == 1
        assert moved_track_id in loc["resolved_ids"]
        updated_moved = db.get_track(moved_track_id)
        assert updated_moved is not None and updated_moved["file_path"] == str(moved_file)
    finally:
        pool.shutdown(wait=True)

    # Garantia absoluta: nenhum arquivo do VirtualDJ ou áudio foi tocado
    for p in watched:
        assert _sha256_file(p) == hashes_before[p]
        assert os.stat(p).st_mtime_ns == mtimes_before[p]


def test_folder_tree_handles_drive_labels_and_nested_counts() -> None:
    tracks = [
        {"folder_path": r"E:\Music\1 - Intro", "timecue_count": 2},
        {"folder_path": r"E:\Music\2 - Techno", "timecue_count": 0},
        {"folder_path": r"E:\Music\2 - Techno\Melodico", "timecue_count": 1},
    ]
    tree = build_folder_tree(tracks, volume_label_resolver=lambda d: "USB_DJ" if d == "E:" else "")
    drives = next(n for n in tree if n["id"] == "group:drives")
    e_drive = drives["children"][0]
    assert e_drive["label"] == "USB_DJ (E:)"
    assert e_drive["count"] == 3
    musicas = e_drive["children"][0]
    assert musicas["label"] == "Music"
    assert musicas["count"] == 3
    techno = next(c for c in musicas["children"] if c["label"] == "2 - Techno")
    assert techno["count"] == 2
    assert techno["children"][0]["label"] == "Melodico"
    assert techno["children"][0]["count"] == 1
