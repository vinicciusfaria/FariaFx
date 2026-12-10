"""Segurança de rede LAN, PIN de sessão e geração de QR Code SVG para o Mobile Remote."""

from __future__ import annotations

import io
import secrets
import socket
from typing import Callable, Optional

import qrcode
import qrcode.image.svg
from aiohttp import web

RemoteIPResolver = Callable[[web.Request], str]
IS_LOCAL_KEY = web.RequestKey("is_local", bool)

_LOCAL_IPS = frozenset({"127.0.0.1", "::1", "localhost"})

# Rotas permitidas para clientes da rede Wi-Fi (celular Android).
# Biblioteca, áudio, TimeCues, ML e configurações permanecem 100% restritos ao localhost.
_LAN_EXACT_PATHS = frozenset(
    {
        "/remote",
        "/remote/",
        "/favicon.ico",
        "/manifest.json",
        "/api/remote/info",
        "/api/remote/auth",
        "/ws/remote",
    }
)
_LAN_PREFIX_PATHS = (
    "/remote/",
    "/assets/",
    "/static/",
)


def default_remote_ip(request: web.Request) -> str:
    """Obtém o IP real da conexão TCP (nunca confia em cabeçalhos HTTP falsificáveis)."""
    return (request.remote or "").strip()


def is_local_ip(ip: str) -> bool:
    return ip in _LOCAL_IPS


def is_lan_allowed_path(path: str) -> bool:
    if path in _LAN_EXACT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in _LAN_PREFIX_PATHS)


def detect_lan_ip() -> str:
    """Descobre o IP LAN local da máquina para montar a URL do QR Code."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"


def build_qr_svg(payload: str) -> str:
    """Gera um QR Code em SVG vetorial puro (sem dependência de Pillow)."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


class RemoteSessionAuth:
    """Gerencia PIN temporário de 6 dígitos e token de sessão para clientes Mobile Remote."""

    def __init__(self, initial_pin: Optional[str] = None) -> None:
        self.pin: str = initial_pin if initial_pin else self._generate_pin()
        self.token: str = secrets.token_urlsafe(24)

    @staticmethod
    def _generate_pin() -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    def regenerate(self) -> str:
        self.pin = self._generate_pin()
        self.token = secrets.token_urlsafe(24)
        return self.pin

    def verify_pin(self, candidate: Optional[str]) -> bool:
        if not candidate or not isinstance(candidate, str):
            return False
        return secrets.compare_digest(candidate.strip(), self.pin)

    def verify_token(self, candidate: Optional[str]) -> bool:
        if not candidate or not isinstance(candidate, str):
            return False
        return secrets.compare_digest(candidate.strip(), self.token)

    def verify_request_credentials(self, request: web.Request) -> bool:
        """Valida PIN ou token via query string (`?pin=` / `?token=`) ou cabeçalho `X-Remote-Token`."""
        q_pin = request.query.get("pin")
        if q_pin and self.verify_pin(q_pin):
            return True
        q_tok = request.query.get("token")
        if q_tok and self.verify_token(q_tok):
            return True
        h_tok = request.headers.get("X-Remote-Token")
        if h_tok and self.verify_token(h_tok):
            return True
        return False


def create_lan_security_middleware(
    ip_resolver: Optional[RemoteIPResolver] = None,
):
    """
    Middleware aiohttp que bloqueia (403) acesso externo a rotas de biblioteca,
    áudio, TimeCues e configurações, expondo na rede Wi-Fi apenas o Mobile Remote.
    """
    resolve_ip = ip_resolver or default_remote_ip

    @web.middleware
    async def lan_security_middleware(request: web.Request, handler):
        remote_ip = resolve_ip(request)
        is_local = is_local_ip(remote_ip)
        request[IS_LOCAL_KEY] = is_local
        if not is_local and not is_lan_allowed_path(request.path):
            return web.json_response(
                {
                    "ok": False,
                    "error": "Acesso restrito ao computador local. Use /remote no celular.",
                },
                status=403,
            )
        return await handler(request)

    return lan_security_middleware
