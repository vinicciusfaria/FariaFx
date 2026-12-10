"""Ponto de entrada único do FariaFx (Backend Unificado + Janela Desktop Limpa)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

LOG_FILE_PATH = ROOT_DIR / "fariafx.log"
if sys.stdout is None or sys.stderr is None:
    _log_stream = open(LOG_FILE_PATH, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_stream
    if sys.stderr is None:
        sys.stderr = _log_stream

from aiohttp import web  # noqa: E402

from fariafx.config import FariaFxConfig  # noqa: E402
from fariafx.server import FariaFxServer, detect_lan_ip  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [FariaFx] %(levelname)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("FariaFx")


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) == 0


def launch_desktop_window(url: str) -> None:
    """Abre o FariaFx em janela desktop limpa sem barra de endereço (Edge/Chrome --app)."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    profile_dir = ROOT_DIR / ".app_profile_fariafx"

    for exe in candidates:
        if os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [
                        exe,
                        f"--app={url}",
                        f"--user-data-dir={profile_dir}",
                        "--window-size=1440,900",
                        "--disk-cache-size=1",
                        "--no-first-run",
                        "--no-default-browser-check",
                        "--disable-extensions",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except OSError as exc:
                logger.warning("Falha ao abrir janela via %s: %s", exe, exc)

    webbrowser.open(url)


async def run_fariafx(
    *,
    host: str = "0.0.0.0",
    port: int = 8080,
    udp_port: int = 9666,
    open_window: bool = True,
    db_path: str | None = None,
    remote_pin: str | None = None,
    auto_scan_ble: bool = True,
    auto_sync_vdj: bool = True,
) -> None:
    local_url = f"http://127.0.0.1:{port}"

    if is_port_open("127.0.0.1", port):
        logger.info("FariaFx já está em execução em %s. Abrindo janela...", local_url)
        if open_window:
            launch_desktop_window(local_url)
        return

    config = FariaFxConfig(
        host=host,
        port=port,
        udp_port=udp_port,
        db_path=Path(db_path) if db_path else (ROOT_DIR / "data" / "fariafx.db"),
    )
    server = FariaFxServer(config, remote_pin=remote_pin)

    runner = web.AppRunner(server.app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()

    lan_ip = detect_lan_ip()
    logger.info("=" * 64)
    logger.info("FariaFx Desktop:       %s", local_url)
    logger.info("FariaFx Mobile Remote: http://%s:%s/remote (PIN: %s)", lan_ip, port, server.remote_auth.pin)
    logger.info("Modo VirtualDJ:        ESTRITAMENTE SOMENTE LEITURA (O_RDONLY)")
    logger.info("=" * 64)

    if open_window:
        launch_desktop_window(local_url)

    # Tarefas iniciais em segundo plano para abertura instantânea da janela
    if auto_scan_ble:
        asyncio.create_task(server.controller.rescan_devices())

    if auto_sync_vdj:
        async def _bg_vdj_sync() -> None:
            try:
                res = await server.library_service.sync_virtualdj(raise_on_error=False)
                logger.info(
                    "Auto-sync VirtualDJ concluído: %s faixas, %s playlists.",
                    res["vdj_tracks_parsed"],
                    res["playlists_count"],
                )
            except Exception as exc:
                logger.warning("Aviso no auto-sync inicial VirtualDJ: %s", exc)

        asyncio.create_task(_bg_vdj_sync())

    had_desktop_client = False
    empty_since: float | None = None
    started_at = time.monotonic()

    try:
        while True:
            await asyncio.sleep(1.0)
            if open_window:
                active_desktop = len(server.desktop_websockets)
                active_remote = len(server.remote_websockets)
                if active_desktop > 0:
                    had_desktop_client = True
                    empty_since = None
                elif had_desktop_client and active_remote == 0:
                    if empty_since is None:
                        empty_since = time.monotonic()
                    elif (time.monotonic() - empty_since) >= 6.0:
                        logger.info("Janela do FariaFx fechada. Encerrando processo local...")
                        break
                elif not had_desktop_client and active_remote == 0 and (time.monotonic() - started_at) >= 60.0:
                    logger.info("Nenhuma janela conectada após 60s. Encerrando...")
                    break
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Encerrando FariaFx...")
    finally:
        await runner.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description="FariaFx — Sistema Unificado de Iluminação Musical")
    parser.add_argument("--host", default="0.0.0.0", help="Host de escuta (padrão: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="Porta HTTP/WS (padrão: 8080)")
    parser.add_argument("--udp-port", type=int, default=9666, help="Porta UDP VirtualDJ (padrão: 9666)")
    parser.add_argument("--no-window", action="store_true", help="Não abrir janela desktop automaticamente")
    parser.add_argument("--db", default=None, help="Caminho opcional do banco SQLite")
    parser.add_argument("--pin", default=None, help="PIN fixo opcional de 6 dígitos para o Mobile Remote")
    parser.add_argument("--no-ble", action="store_true", help="Não escanear BLE automaticamente ao iniciar")
    parser.add_argument("--no-sync", action="store_true", help="Não sincronizar VirtualDJ ao iniciar")
    args = parser.parse_args()

    try:
        asyncio.run(
            run_fariafx(
                host=args.host,
                port=args.port,
                udp_port=args.udp_port,
                open_window=not args.no_window,
                db_path=args.db,
                remote_pin=args.pin,
                auto_scan_ble=not args.no_ble,
                auto_sync_vdj=not args.no_sync,
            )
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
