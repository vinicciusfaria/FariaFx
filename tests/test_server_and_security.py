"""Testes de integração do servidor unificado (HTTP, Range O_RDONLY, Waveform HD, WS e Segurança LAN)."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from fariafx.audio import parse_binary_payload
from fariafx.config import FariaFxConfig
from fariafx.server import FariaFxServer


def _write_test_wav(path: Path, sample_rate: int = 22050, seconds: float = 1.5) -> None:
    t = np.arange(int(sample_rate * seconds), dtype=np.float32) / float(sample_rate)
    sig = 0.7 * np.sin(2.0 * np.pi * 120.0 * t)
    pcm16 = np.round(sig * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


@pytest.fixture
async def local_and_lan_clients(tmp_path: Path):
    """Cria um servidor real com controle de IP simulado via cabeçalho exclusivo de teste."""
    cfg = FariaFxConfig(
        db_path=tmp_path / "server_test.db",
        frontend_dist_dir=tmp_path / "empty_dist",
        worker_max_processes=1,
    )

    def test_ip_resolver(req):
        return req.headers.get("X-Test-Client-IP", "127.0.0.1")

    server = FariaFxServer(
        cfg,
        remote_pin="123456",
        start_udp=False,
        start_engine=False,
        ip_resolver=test_ip_resolver,
        library_xml_paths=[],
        library_search_roots=[],
        library_playlist_roots=[],
    )
    async with TestClient(TestServer(server.app)) as client:
        yield server, client


async def test_desktop_api_waveform_hd_audio_range_timecues_and_settings(
    local_and_lan_clients, tmp_path: Path
) -> None:
    server, client = local_and_lan_clients
    wav_path = tmp_path / "set_track.wav"
    _write_test_wav(wav_path)

    tid = server.db.get_or_create_track(
        str(wav_path),
        title="Set Track",
        artist="DJ Faria",
        file_path=str(wav_path),
        bpm=128.0,
        first_beat_ms=0.0,
    )

    # 1. Waveform HD binária (payload FFXW via worker isolado)
    wf_resp = await client.get(f"/api/waveform/{tid}/hd")
    assert wf_resp.status == 200
    assert wf_resp.content_type == "application/octet-stream"
    meta, arr = parse_binary_payload(await wf_resp.read())
    assert meta["bins_per_sec"] == 100
    assert meta["channels"] == 4
    assert arr.shape[0] == 150

    # 2. Streaming de áudio O_RDONLY com HTTP 206 Partial Content
    range_resp = await client.get(f"/api/audio/{tid}", headers={"Range": "bytes=0-99"})
    assert range_resp.status == 206
    assert range_resp.headers["Content-Range"].startswith("bytes 0-99/")
    assert len(await range_resp.read()) == 100

    # 3. CRUD TimeCue + Snap + Grid
    snap_resp = await client.post(
        f"/api/tracks/{tid}/snap", json={"time_ms": 2005.0, "snap_step": 1.0}
    )
    assert snap_resp.status == 200
    snap_data = await snap_resp.json()
    assert snap_data["ok"] is True

    add_resp = await client.post(
        f"/api/tracks/{tid}/timecues",
        json={
            "bar_str": "17.1",
            "label": "Drop Principal",
            "cue_type": "DROP",
            "actions": {
                "stick": {"effect": "STATIC", "color": [144, 12, 229]},
                "beam": {"effect": "BOUNCE", "color": [255, 255, 255]},
            },
        },
    )
    assert add_resp.status == 200
    add_data = await add_resp.json()
    cue_id = add_data["timecue"]["id"]
    assert add_data["timecue"]["beat_pos"] == 64.0
    assert add_data["timecue"]["bar_label"] == "17.1"

    upd_resp = await client.put(
        f"/api/timecues/{cue_id}",
        json={"label": "Drop Editado", "enabled": False},
    )
    assert upd_resp.status == 200
    assert (await upd_resp.json())["timecue"]["enabled"] is False

    del_resp = await client.delete(f"/api/timecues/{cue_id}")
    assert del_resp.status == 200
    assert (await del_resp.json())["timecues"] == []

    # 4. Settings: alternância Colorida (rgb) <-> Neutra (mono) + destaque #900CE5
    st_get = await (await client.get("/api/settings")).json()
    assert st_get["settings"]["waveform_color_mode"] == "rgb"
    assert st_get["settings"]["accent_color"] == "#900CE5"
    assert st_get["settings"]["confirm_timecue_delete"] is True

    st_put = await client.put(
        "/api/settings",
        json={"waveform_color_mode": "mono", "confirm_timecue_delete": False},
    )
    assert st_put.status == 200
    st_put_data = await st_put.json()
    assert st_put_data["settings"]["waveform_color_mode"] == "mono"
    assert st_put_data["settings"]["confirm_timecue_delete"] is False

    # 5. QR Code SVG + PIN disponíveis apenas em localhost
    qr_resp = await client.get("/api/remote/qr")
    assert qr_resp.status == 200
    qr_data = await qr_resp.json()
    assert qr_data["pin"] == "123456"
    assert "<svg" in qr_data["qr_svg"]
    assert "/remote?pin=123456" in qr_data["url"]


async def test_lan_security_blocks_library_and_allows_authenticated_mobile_remote(
    local_and_lan_clients,
) -> None:
    server, client = local_and_lan_clients
    lan_headers = {"X-Test-Client-IP": "192.168.1.42"}

    # Rotas locais estritamente bloqueadas (403) para qualquer IP da rede Wi-Fi
    for forbidden_path in (
        "/",
        "/api/library",
        "/api/library/tree",
        "/api/tracks/1",
        "/api/audio/1",
        "/api/waveform/1/hd",
        "/api/settings",
        "/api/remote/qr",
        "/ws",
    ):
        resp = await client.get(forbidden_path, headers=lan_headers)
        assert resp.status == 403, f"Rota {forbidden_path} deveria ser bloqueada para LAN"

    # /api/remote/info liberado sem vazar o PIN
    info_resp = await client.get("/api/remote/info", headers=lan_headers)
    assert info_resp.status == 200
    info_data = await info_resp.json()
    assert info_data["requires_pin"] is True
    assert "pin" not in info_data

    # Autenticação por PIN: errado -> 401; correto -> 200 + token
    bad_auth = await client.post("/api/remote/auth", json={"pin": "000000"}, headers=lan_headers)
    assert bad_auth.status == 401
    ok_auth = await client.post("/api/remote/auth", json={"pin": "123456"}, headers=lan_headers)
    assert ok_auth.status == 200
    token = (await ok_auth.json())["token"]

    # /ws/remote rejeita sem credencial
    unauth_ws = await client.get("/ws/remote", headers=lan_headers)
    assert unauth_ws.status == 401

    # /ws/remote autenticado controla o palco mas NÃO consegue executar comandos exclusivos do desktop
    async with client.ws_connect(f"/ws/remote?token={token}", headers=lan_headers) as ws:
        first_msg = json.loads(await ws.receive_str())
        assert first_msg["type"] == "state"
        assert "diagnostics" not in first_msg["state"]  # Payload reduzido de palco

        # Comando de palco permitido
        await ws.send_str(json.dumps({"action": "toggle_blackout", "value": True}))
        upd = json.loads(await ws.receive_str())
        assert upd["state"]["controller"]["is_blackout"] is True

        # Comando exclusivo do desktop (desarmar LIVE ARM) deve ser silenciosamente ignorado
        await ws.send_str(json.dumps({"action": "set_live_armed", "value": False}))
        await ws.send_str(json.dumps({"action": "set_brightness", "level": 60}))
        upd2 = json.loads(await ws.receive_str())
        assert upd2["state"]["controller"]["brightness"] == 60
        assert server.engine.live_armed is True

    # Rotacionar PIN em localhost invalida o PIN antigo
    rot_resp = await client.post("/api/remote/regenerate-pin")
    assert rot_resp.status == 200
    new_pin = (await rot_resp.json())["pin"]
    assert new_pin != "123456"
    assert (await client.post("/api/remote/auth", json={"pin": "123456"}, headers=lan_headers)).status == 401


async def test_compiled_spa_serves_desktop_on_localhost_and_remote_on_lan(tmp_path: Path) -> None:
    """Confirma que o bundle compilado em frontend/dist é servido corretamente em / e /remote."""
    dist_dir = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if not (dist_dir / "index.html").is_file():
        pytest.skip("frontend/dist ainda não compilado.")

    cfg = FariaFxConfig(
        db_path=tmp_path / "spa_test.db",
        frontend_dist_dir=dist_dir,
        worker_max_processes=1,
    )
    server = FariaFxServer(
        cfg,
        remote_pin="654321",
        start_udp=False,
        start_engine=False,
        ip_resolver=lambda req: req.headers.get("X-Test-Client-IP", "127.0.0.1"),
        library_xml_paths=[],
        library_search_roots=[],
        library_playlist_roots=[],
    )
    async with TestClient(TestServer(server.app)) as client:
        # Desktop em localhost
        r_desk = await client.get("/")
        assert r_desk.status == 200
        html = await r_desk.text()
        assert "<div id=\"root\"></div>" in html

        # Mobile Remote na LAN
        lan = {"X-Test-Client-IP": "192.168.1.99"}
        r_rem = await client.get("/remote", headers=lan)
        assert r_rem.status == 200
        assert "<div id=\"root\"></div>" in (await r_rem.text())

        # Desktop bloqueado na LAN
        assert (await client.get("/", headers=lan)).status == 403


async def test_desktop_track_scene_http_routes_and_lan_block(local_and_lan_clients) -> None:
    """Valida endpoints HTTP de TrackScene (/api/tracks/{id}/scenes e /api/scenes/{id}) e bloqueio LAN."""
    server, client = local_and_lan_clients
    tid = server.db.get_or_create_track("scene_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)

    # Criar Cena usando notation de compassos (7.1 = beat 24.0 -> 12.1 = beat 44.0) com default 1 Bar (4.0 beats)
    create_resp = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={
            "start_bar_str": "7.1",
            "end_bar_str": "12.1",
            "label": "Fogueira Drop",
            "enabled": True,
        },
    )
    assert create_resp.status == 200
    created_data = await create_resp.json()
    scene = created_data["scene"]
    assert scene["start_beat"] == 24.0
    assert scene["end_beat"] == 44.0
    assert scene["start_ms"] == 12000
    assert scene["end_ms"] == 22000
    assert scene["step_beats"] == 4.0

    # Detalhe da track expõe a lista de scenes
    track_resp = await client.get(f"/api/tracks/{tid}")
    assert track_resp.status == 200
    track_payload = (await track_resp.json())["track"]
    assert len(track_payload["scenes"]) == 1
    assert track_payload["scenes"][0]["id"] == scene["id"]

    # Redimensionar e alterar cadência para 2 Bars (8.0 beats) e 4 Bars (16.0 beats) via PUT /api/scenes/{scene_id}
    upd_resp = await client.put(
        f"/api/scenes/{scene['id']}",
        json={"end_bar_str": "12.4", "step_beats": 8.0, "enabled": False},
    )
    assert upd_resp.status == 200
    upd_scene = (await upd_resp.json())["scene"]
    assert upd_scene["end_beat"] == 47.0
    assert upd_scene["step_beats"] == 8.0
    assert upd_scene["enabled"] is False

    upd_4bars = await client.put(
        f"/api/scenes/{scene['id']}",
        json={"step_beats": 16.0},
    )
    assert upd_4bars.status == 200
    assert (await upd_4bars.json())["scene"]["step_beats"] == 16.0

    upd_half_bar = await client.put(
        f"/api/scenes/{scene['id']}",
        json={"step_beats": 2.0},
    )
    assert upd_half_bar.status == 200
    assert (await upd_half_bar.json())["scene"]["step_beats"] == 2.0

    # Cadência inválida retorna HTTP 400; 1/4 Bar (1.0 beat) deve ser aceita
    ok_quarter = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={"start_beat": 0.0, "end_beat": 8.0, "step_beats": 1.0},
    )
    assert ok_quarter.status == 200
    assert (await ok_quarter.json())["scene"]["step_beats"] == 1.0
    await client.delete(f"/api/scenes/{(await ok_quarter.json())['scene']['id']}")

    for bad_step in (0.5, 3.0):
        bad_resp = await client.post(
            f"/api/tracks/{tid}/scenes",
            json={"start_beat": 0.0, "end_beat": 16.0, "step_beats": bad_step},
        )
        assert bad_resp.status == 400

    # Acesso de LAN bloqueado nas rotas desktop de Cena
    lan = {"X-Test-Client-IP": "192.168.1.99"}
    assert (await client.get(f"/api/tracks/{tid}/scenes", headers=lan)).status == 403
    assert (
        await client.post(
            f"/api/tracks/{tid}/scenes",
            json={"start_beat": 0.0, "end_beat": 4.0},
            headers=lan,
        )
    ).status == 403

    # Exclusão limpa
    del_resp = await client.delete(f"/api/scenes/{scene['id']}")
    assert del_resp.status == 200
    del_data = await del_resp.json()
    assert del_data["deleted_id"] == scene["id"]
    assert del_data["scenes"] == []


async def test_desktop_timecue_batch_update_and_delete_routes(local_and_lan_clients) -> None:
    """Valida endpoints HTTP de edição/exclusão em lote de TimeCues selecionados e bloqueio LAN."""
    server, client = local_and_lan_clients
    tid = server.db.get_or_create_track("batch_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    c1 = server.db.add_timecue(
        tid,
        beat_pos=4.0,
        time_ms=2000,
        actions={"stick": {"enabled": True, "effect": "FREEZE", "color": [255, 0, 0]}},
    )
    c2 = server.db.add_timecue(
        tid,
        beat_pos=8.0,
        time_ms=4000,
        actions={"stick": {"enabled": True, "effect": "NEON", "color": [0, 255, 0]}},
    )

    batch_resp = await client.put(
        f"/api/tracks/{tid}/timecues/batch",
        json={"cue_ids": [c1.id, c2.id], "patch": {"stick_patch": {"effect": "LIGHTNING"}}},
    )
    assert batch_resp.status == 200
    bdata = await batch_resp.json()
    assert bdata["updated_count"] == 2
    assert bdata["timecues"][0]["actions"]["stick"]["effect"] == "LIGHTNING"
    assert bdata["timecues"][0]["actions"]["stick"]["color"] == [255, 0, 0]
    assert bdata["timecues"][1]["actions"]["stick"]["effect"] == "LIGHTNING"
    assert bdata["timecues"][1]["actions"]["stick"]["color"] == [0, 255, 0]

    # LAN bloqueado
    lan = {"X-Test-Client-IP": "192.168.1.99"}
    assert (
        await client.put(
            f"/api/tracks/{tid}/timecues/batch",
            json={"cue_ids": [c1.id], "patch": {"enabled": False}},
            headers=lan,
        )
    ).status == 403

    # Colagem em lote em outra faixa via batch-add + bloqueio LAN
    dest_tid = server.db.get_or_create_track("paste_dest_http.mp3", bpm=128.0, first_beat_ms=500.0, duration_ms=180000)
    assert (
        await client.post(
            f"/api/tracks/{dest_tid}/timecues/batch-add",
            json={"items": [{"beat_pos": 0.0, "actions": {"stick": {"effect": "FREEZE", "color": [144, 12, 229]}}}]},
            headers=lan,
        )
    ).status == 403
    add_batch_resp = await client.post(
        f"/api/tracks/{dest_tid}/timecues/batch-add",
        json={
            "items": [
                {"beat_pos": 16.0, "label": "C1", "actions": {"stick": {"effect": "FREEZE", "color": [144, 12, 229]}}},
                {"beat_pos": 32.0, "label": "C2", "actions": {"beam": {"effect": "BOUNCE", "color": [0, 255, 128]}}},
            ]
        },
    )
    assert add_batch_resp.status == 200
    adata = await add_batch_resp.json()
    assert len(adata["created"]) == 2
    assert len(adata["timecues"]) == 2
    assert adata["timecues"][0]["actions"]["stick"]["effect"] == "FREEZE"

    del_resp = await client.post(
        f"/api/tracks/{tid}/timecues/batch-delete",
        json={"cue_ids": [c1.id, c2.id]},
    )
    assert del_resp.status == 200
    ddata = await del_resp.json()
    assert ddata["deleted_count"] == 2
    assert ddata["timecues"] == []


async def test_desktop_track_scene_exit_mode_routes(local_and_lan_clients) -> None:
    """Valida exit_mode (restore vs hold_until_cue) e HTTP 400 para valores inválidos nas rotas de Cena."""
    server, client = local_and_lan_clients
    tid = server.db.get_or_create_track("scene_exit_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)

    create_default = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={"start_beat": 0.0, "end_beat": 8.0, "label": "Voltar"},
    )
    assert create_default.status == 200
    default_scene = (await create_default.json())["scene"]
    assert default_scene["exit_mode"] == "restore"

    create_hold = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={
            "start_beat": 16.0,
            "end_beat": 24.0,
            "label": "Segurar",
            "exit_mode": "hold_until_cue",
        },
    )
    assert create_hold.status == 200
    hold_scene = (await create_hold.json())["scene"]
    assert hold_scene["exit_mode"] == "hold_until_cue"

    toggled = await client.put(
        f"/api/scenes/{hold_scene['id']}",
        json={"exit_mode": "restore"},
    )
    assert toggled.status == 200
    assert (await toggled.json())["scene"]["exit_mode"] == "restore"

    bad_post = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={"start_beat": 28.0, "end_beat": 32.0, "exit_mode": "unknown_exit"},
    )
    assert bad_post.status == 400

    bad_put = await client.put(
        f"/api/scenes/{hold_scene['id']}",
        json={"exit_mode": "unknown_exit"},
    )
    assert bad_put.status == 400


async def test_desktop_studio_snapshot_undo_redo_and_lan_block(local_and_lan_clients) -> None:
    """Valida endpoint HTTP atômico de Undo/Redo (TimeCues, Cenas, sugestões) e bloqueio LAN."""
    server, client = local_and_lan_clients
    tid = server.db.get_or_create_track("undo_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    cue = server.db.add_timecue(
        tid,
        beat_pos=4.0,
        time_ms=2000,
        label="Cue Inicial",
        actions={"stick": {"enabled": True, "effect": "NEON", "color": [144, 12, 229]}},
    )
    scene = server.db.add_track_scene(
        tid, start_beat=8.0, end_beat=16.0, start_ms=4000, end_ms=8000, label="Fogueira"
    )
    [sug] = server.db.save_suggestions(
        tid,
        [
            {
                "beat_pos": 20.0,
                "time_ms": 10000,
                "label": "Sugestao Drop",
                "cue_type": "DROP",
                "actions": {"stick": {"enabled": True, "effect": "GLITCH", "color": [255, 0, 0]}},
            }
        ],
    )

    before_cues = [cue.to_dict()]
    before_scenes = [scene.to_dict()]
    before_sugs = [sug]

    # Simula alterações no Studio (exclui cue e rejeita sugestão)
    assert (await client.delete(f"/api/timecues/{cue.id}")).status == 200
    assert (
        await client.post(
            f"/api/suggestions/{sug['id']}/feedback",
            json={"decision": "rejected"},
        )
    ).status == 200

    # Undo via POST /studio-snapshot
    undo_resp = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={
            "timecues": before_cues,
            "scenes": before_scenes,
            "pending_suggestions": before_sugs,
        },
    )
    assert undo_resp.status == 200
    undo_data = await undo_resp.json()
    assert len(undo_data["timecues"]) == 1
    assert undo_data["timecues"][0]["id"] == cue.id
    assert len(undo_data["scenes"]) == 1
    assert [g["id"] for g in undo_data["suggestions"]] == [sug["id"]]

    # Redo via POST /studio-snapshot
    redo_resp = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={
            "timecues": [],
            "scenes": before_scenes,
            "pending_suggestions": [],
            "resolved_suggestions": [{"id": sug["id"], "status": "rejected"}],
        },
    )
    assert redo_resp.status == 200
    redo_data = await redo_resp.json()
    assert redo_data["timecues"] == []
    assert redo_data["suggestions"] == []

    # Payload inválido (400), faixa inexistente (404) e bloqueio LAN (403)
    bad_resp = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={"timecues": "invalido", "scenes": []},
    )
    assert bad_resp.status == 400

    missing_resp = await client.post(
        "/api/tracks/999999/studio-snapshot",
        json={"timecues": [], "scenes": []},
    )
    assert missing_resp.status == 404

    lan = {"X-Test-Client-IP": "192.168.1.99"}
    lan_resp = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={"timecues": [], "scenes": []},
        headers=lan,
    )
    assert lan_resp.status == 403


async def test_desktop_grid_dynamic_beatgrid_batch_shift_and_custom_colors(local_and_lan_clients) -> None:
    """Valida HTTP para studio_custom_colors, beatgrid dinâmico (preserve_cue_time) e batch beat_delta."""
    server, client = local_and_lan_clients

    # 1. Cores personalizadas do Studio via /api/settings
    bad_colors = await client.put("/api/settings", json={"studio_custom_colors": [[255, 0]]})
    assert bad_colors.status == 400
    ok_colors = await client.put(
        "/api/settings",
        json={"studio_custom_colors": [[12, 240, 180], [12, 240, 180], [255, 110, 0]]},
    )
    assert ok_colors.status == 200
    sdata = await ok_colors.json()
    assert sdata["settings"]["studio_custom_colors"] == [[12, 240, 180], [255, 110, 0]]

    # 2. Grade dinâmica + preserve_cue_time via POST /api/tracks/{id}/grid
    tid = server.db.get_or_create_track("dyn_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)
    c1 = server.db.add_timecue(
        tid, beat_pos=8.0, time_ms=4000, actions={"stick": {"effect": "NEON", "color": [144, 12, 229]}}
    )
    c2 = server.db.add_timecue(
        tid, beat_pos=24.0, time_ms=12000, actions={"stick": {"effect": "FREEZE", "color": [0, 255, 128]}}
    )

    grid_resp = await client.post(
        f"/api/tracks/{tid}/grid",
        json={
            "beatgrid": [
                {"time_ms": 0.0, "bpm": 120.0, "source": "manual"},
                {"time_ms": 10000.0, "bpm": 150.0, "source": "manual"},
            ],
            "preserve_cue_time": True,
        },
    )
    assert grid_resp.status == 200
    gdata = await grid_resp.json()
    assert gdata["track"]["dynamic_bpm"] is True
    assert len(gdata["track"]["beatgrid"]) == 2
    assert gdata["track"]["timecues"][1]["time_ms"] == 12000  # Preservado no áudio
    assert round(gdata["track"]["timecues"][1]["beat_pos"], 2) == 25.0  # beat 20 @10s + 2s @150bpm (5 beats)

    lib_resp = await client.get("/api/library")
    lib_track = next(t for t in (await lib_resp.json())["tracks"] if t["id"] == tid)
    assert lib_track["dynamic_bpm"] is True

    # 3. Shift em lote (Ctrl+Arrastar) via PUT /api/tracks/{id}/timecues/batch
    shift_resp = await client.put(
        f"/api/tracks/{tid}/timecues/batch",
        json={"cue_ids": [c1.id, c2.id], "patch": {"beat_delta": 2.0}},
    )
    assert shift_resp.status == 200
    shdata = await shift_resp.json()
    assert shdata["updated_count"] == 2
    assert shdata["timecues"][0]["beat_pos"] == 10.0 and shdata["timecues"][0]["time_ms"] == 5000
    assert round(shdata["timecues"][1]["beat_pos"], 2) == 27.0 and shdata["timecues"][1]["time_ms"] == 12800

    bad_shift = await client.put(
        f"/api/tracks/{tid}/timecues/batch",
        json={"cue_ids": [c1.id], "patch": {"beat_delta": "nao_numero"}},
    )
    assert bad_shift.status == 400


async def test_brightness_automation_endpoint_and_lan_block(local_and_lan_clients) -> None:
    """Valida PUT /api/tracks/{id}/automation (3 camadas), cadência 1/4 Bar em cena, Undo/Redo e LAN 403."""
    server, client = local_and_lan_clients
    tid = server.db.get_or_create_track("auto_http.mp3", bpm=120.0, first_beat_ms=0.0, duration_ms=180000)

    bad_list = await client.put(f"/api/tracks/{tid}/automation", json={"lanes": "invalido"})
    assert bad_list.status == 400

    bad_lane = await client.put(
        f"/api/tracks/{tid}/automation",
        json={"lane": "dmx", "points": []},
    )
    assert bad_lane.status == 400

    missing = await client.put(
        "/api/tracks/999999/automation",
        json={"lanes": {"global": [], "stick": [], "beam": []}},
    )
    assert missing.status == 404

    lanes = {
        "global": [
            {"beat_pos": 0.0, "value": 10.0, "curve": 0.65},
            {"beat_pos": 8.0, "value": 100.0, "curve": 0.0},
        ],
        "stick": [{"beat_pos": 4.0, "value": 50.0, "curve": 0.0}],
        "beam": [],
    }
    ok_resp = await client.put(f"/api/tracks/{tid}/automation", json={"lanes": lanes})
    assert ok_resp.status == 200
    odata = await ok_resp.json()
    assert odata["track_id"] == tid
    assert odata["brightness_automation"]["global"][0]["curve"] == 0.65
    assert odata["brightness_automation"]["stick"] == [{"beat_pos": 4.0, "value": 50.0, "curve": 0.0}]
    assert odata["brightness_automation"]["beam"] == []

    # Atualização parcial só da camada Beam preserva Global e Stick
    beam_resp = await client.put(
        f"/api/tracks/{tid}/automation",
        json={"lane": "beam", "points": [{"beat_pos": 0.0, "value": 30.0, "curve": 0.0}]},
    )
    assert beam_resp.status == 200
    bdata = await beam_resp.json()
    assert len(bdata["brightness_automation"]["global"]) == 2
    assert len(bdata["brightness_automation"]["stick"]) == 1
    assert bdata["brightness_automation"]["beam"] == [{"beat_pos": 0.0, "value": 30.0, "curve": 0.0}]

    track_resp = await client.get(f"/api/tracks/{tid}")
    tdata = await track_resp.json()
    assert tdata["track"]["brightness_automation"] == bdata["brightness_automation"]

    # Criação de Cena Fogueira com cadência 1/4 Bar (step_beats = 1.0)
    sc_resp = await client.post(
        f"/api/tracks/{tid}/scenes",
        json={"start_beat": 4.0, "end_beat": 8.0, "step_beats": 1.0, "label": "Fire 1/4"},
    )
    assert sc_resp.status in (200, 201)
    assert (await sc_resp.json())["scene"]["step_beats"] == 1.0

    # Studio snapshot Undo/Redo limpa e restaura as 3 camadas
    empty_lanes = {"global": [], "stick": [], "beam": []}
    snap_undo = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={"timecues": [], "scenes": [], "brightness_automation": empty_lanes},
    )
    assert snap_undo.status == 200
    assert (await snap_undo.json())["brightness_automation"] == empty_lanes

    snap_redo = await client.post(
        f"/api/tracks/{tid}/studio-snapshot",
        json={"timecues": [], "scenes": [], "brightness_automation": bdata["brightness_automation"]},
    )
    assert snap_redo.status == 200
    assert (await snap_redo.json())["brightness_automation"] == bdata["brightness_automation"]

    # LAN bloqueada (403)
    lan = {"X-Test-Client-IP": "192.168.1.99"}
    lan_resp = await client.put(
        f"/api/tracks/{tid}/automation",
        json={"lanes": empty_lanes},
        headers=lan,
    )
    assert lan_resp.status == 403
