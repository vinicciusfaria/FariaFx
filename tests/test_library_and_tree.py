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


async def test_vdj_dynamic_bpm_detection_and_micro_variation_filter(tmp_path: Path) -> None:
    """
    Detecta faixas com BPM dinâmico no database.xml e descarta micro-variações (< 0,5 BPM)
    para não marcar músicas de andamento fixo como dinâmicas.
    """
    music_dir = tmp_path / "Music"
    music_dir.mkdir()
    for name in ("afraid_dyn.mp3", "micro_fixed.mp3", "phase_only.mp3"):
        (music_dir / name).write_bytes(b"FAKEAUDIO")

    xml_path = tmp_path / "database.xml"
    xml_path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<VirtualDJ_Database Version="2025">
  <Song FilePath="{music_dir / 'afraid_dyn.mp3'}" FileSize="9">
    <Tags Title="Afraid Dynamic" Author="LF" />
    <Infos SongLength="290.0" />
    <Scan Bpm="0.4687" />
    <Poi Pos="0.200" Type="beatgrid" Bpm="128.01" />
    <Poi Pos="43.500" Type="beatgrid" Bpm="100.00" />
    <Poi Pos="92.800" Type="beatgrid" Bpm="128.03" />
    <Poi Pos="210.700" Type="beatgrid" Bpm="128.00" />
  </Song>
  <Song FilePath="{music_dir / 'micro_fixed.mp3'}" FileSize="9">
    <Tags Title="Micro Drift Fixed" Author="Cassian" />
    <Infos SongLength="340.0" />
    <Scan Bpm="0.4918" />
    <Poi Pos="0.395" Type="beatgrid" Bpm="122.00" />
    <Poi Pos="332.850" Type="beatgrid" Bpm="121.99" />
  </Song>
  <Song FilePath="{music_dir / 'phase_only.mp3'}" FileSize="9">
    <Tags Title="Phase Anchor Only" Author="MJ" />
    <Infos SongLength="240.0" />
    <Scan Bpm="0.5120" />
    <Poi Pos="1.650" Type="beatgrid" Bpm="117.19" />
    <Poi Pos="129.150" Type="beatgrid" />
  </Song>
</VirtualDJ_Database>
""",
        encoding="utf-8",
    )

    db = FariaDB(tmp_path / "dyn_vdj.db")
    pool = AnalysisWorkerPool(max_workers=1)
    service = LibraryService(
        db,
        pool,
        xml_paths=[str(xml_path)],
        search_roots=[str(music_dir)],
        playlist_roots=[],
    )
    try:
        res = await service.sync_virtualdj()
        assert res["vdj_tracks_parsed"] == 3

        by_name = {t["filename"]: t for t in db.get_all_tracks_summary()}
        assert by_name["afraid_dyn.mp3"]["dynamic_bpm"] is True
        assert by_name["afraid_dyn.mp3"]["beatgrid_count"] == 3  # 128.03 -> 128.00 (<0.5 BPM) filtrada
        assert by_name["micro_fixed.mp3"]["dynamic_bpm"] is False
        assert by_name["micro_fixed.mp3"]["beatgrid_count"] == 1
        assert by_name["phase_only.mp3"]["dynamic_bpm"] is False
        assert by_name["phase_only.mp3"]["beatgrid_count"] == 1

        dyn_detail = db.get_track(by_name["afraid_dyn.mp3"]["id"])
        assert dyn_detail is not None
        assert [round(m["bpm"], 2) for m in dyn_detail["beatgrid"]] == [128.01, 100.0, 128.03]

        # Edição manual no Studio deve sobreviver a um novo Sync VDJ
        db.update_track_grid(
            dyn_detail["id"],
            bpm=128.0,
            first_beat_ms=200.0,
            beatgrid=[
                {"time_ms": 200.0, "bpm": 128.0, "source": "manual"},
                {"time_ms": 40000.0, "bpm": 96.0, "source": "manual"},
            ],
        )
        await service.sync_virtualdj()
        after_resync = db.get_track(dyn_detail["id"])
        assert after_resync is not None
        assert [round(m["bpm"], 1) for m in after_resync["beatgrid"]] == [128.0, 96.0]
    finally:
        pool.shutdown(wait=True)
