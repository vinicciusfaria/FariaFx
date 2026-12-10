"""Servidor HTTP/WebSocket unificado do FariaFx e controle de acesso LAN."""

from .app import FariaFxServer
from .security import RemoteSessionAuth, build_qr_svg, detect_lan_ip

__all__ = ["FariaFxServer", "RemoteSessionAuth", "build_qr_svg", "detect_lan_ip"]
