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

    st_put = await client.put("/api/settings", json={"waveform_color_mode": "mono"})
    assert st_put.status == 200
    assert (await st_put.json())["settings"]["waveform_color_mode"] == "mono"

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
