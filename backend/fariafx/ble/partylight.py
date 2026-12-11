"""Driver assíncrono para uma luminária JBL PartyLight (Stick ou Beam)."""

from __future__ import annotations

import asyncio
import colorsys
import logging
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from bleak import BleakClient

from . import protocol
from .exceptions import BleConnectionError, BleProtocolError, InvalidValueError, UnsupportedFeatureError
from .patterns import (
    BEAM_SUPPORTED_EFFECTS,
    PATTERN_NAMES,
    STICK_SUPPORTED_EFFECTS,
    STICK_THEMATIC_EFFECTS,
    Pattern,
)

logger = logging.getLogger(__name__)

SERVICE_UUID = protocol.SERVICE_UUID
WRITE_UUID = protocol.WRITE_UUID
NOTIFY_UUID = protocol.NOTIFY_UUID

StateChangeCallback = Callable[["PartyLight", Dict[int, bytes]], None]
ConnectedCallback = Callable[["PartyLight"], Awaitable[None]]

MIN_STICK_RIM_SATURATION = 0.80
STICK_RIM_EXACT_THRESHOLD = 0.92
STICK_ACHROMATIC_SAT_MAX = 0.04


def push_stick_color_to_outer_rim(color: Tuple[int, int, int]) -> Tuple[int, int, int]:
    """
    Converte cores cromáticas do centro do círculo (baixa saturação) para a faixa externa
    (0.80..0.92) antes do envio BLE à Stick, mantendo cores já puras (>= 0.92) e Branco (#FFFFFF).
    """
    r, g, b = color
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v <= 0.02 or s <= STICK_ACHROMATIC_SAT_MAX or s >= STICK_RIM_EXACT_THRESHOLD:
        return (r, g, b)
    t = (s - STICK_ACHROMATIC_SAT_MAX) / (STICK_RIM_EXACT_THRESHOLD - STICK_ACHROMATIC_SAT_MAX)
    s_out = MIN_STICK_RIM_SATURATION + (STICK_RIM_EXACT_THRESHOLD - MIN_STICK_RIM_SATURATION) * t
    ro, go, bo = colorsys.hsv_to_rgb(h, s_out, v)
    return (
        max(0, min(255, int(round(ro * 255)))),
        max(0, min(255, int(round(go * 255)))),
        max(0, min(255, int(round(bo * 255)))),
    )


class PartyLight:
    """Representa uma unidade física JBL PartyLight Stick ou Beam via BLE GATT."""

    def __init__(self, address: str, name: str = "PartyLight") -> None:
        self.address = address
        self.name = name
        self.client: Optional[BleakClient] = None
        self.current_state: Dict[int, bytes] = {}
        self.supported_patterns: List[int] = []
        self._capabilities_fetched = asyncio.Event()
        self.on_state_change: Optional[StateChangeCallback] = None
        self.on_connected: Optional[ConnectedCallback] = None
        self._intentional_disconnect = False
        self._connecting = False
        self._service_ready = True
        self._reconnect_task: Optional[asyncio.Task] = None

    @property
    def device_kind(self) -> str:
        """Classifica a luminária em 'stick', 'beam' ou 'unknown'."""
        lower = self.name.lower()
        if "stick" in lower:
            return "stick"
        if "beam" in lower:
            return "beam"
        if self.supported_patterns:
            if Pattern.STATIC.value in self.supported_patterns:
                return "stick"
            return "beam"
        return "unknown"

    @property
    def is_stick(self) -> bool:
        return self.device_kind == "stick"

    @property
    def is_beam(self) -> bool:
        return self.device_kind == "beam"

    @property
    def is_connected(self) -> bool:
        return bool(
            not self._connecting
            and self._service_ready
            and self.client
            and self.client.is_connected
        )

    async def _send_packet(self, packet: bytes) -> None:
        if not self.is_connected or not self.client:
            return
        try:
            await self.client.write_gatt_char(WRITE_UUID, packet, response=False)
        except Exception as exc:
            if "service discovery" in str(exc).lower():
                self._service_ready = False
            logger.error("Erro BLE ao escrever em %s (%s): %s", self.name, self.address, exc)

    async def connect(self) -> None:
        """Conecta na luminária, assina notificações, consulta capacidades e sinaliza prontidão."""
        self._intentional_disconnect = False
        if self.is_connected:
            return
        if self._connecting:
            return

        self._connecting = True
        self._service_ready = False
        self._capabilities_fetched.clear()
        client = BleakClient(self.address, disconnected_callback=self._handle_disconnect)
        self.client = client
        try:
            await client.connect()
            await client.start_notify(NOTIFY_UUID, self._notification_handler)
            self._service_ready = True
        except Exception as exc:
            self._service_ready = False
            self.client = None
            try:
                if client.is_connected:
                    await client.disconnect()
            except Exception:
                pass
            raise BleConnectionError(f"Falha ao conectar em {self.name} ({self.address}): {exc}") from exc
        finally:
            self._connecting = False

        await self.refresh_state()

        try:
            await asyncio.wait_for(self._capabilities_fetched.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            logger.debug("Timeout aguardando AA 32 com supportedPatterns de %s.", self.name)

        if self.on_connected:
            try:
                await self.on_connected(self)
            except Exception as exc:
                logger.warning("Erro no callback pós-conexão de %s: %s", self.name, exc)

    def _handle_disconnect(self, _client: BleakClient) -> None:
        self._service_ready = False
        self._connecting = False
        if self._intentional_disconnect:
            return
        logger.warning("Conexão BLE perdida com %s (%s). Agendando reconexão...", self.name, self.address)
        if self.on_state_change:
            self.on_state_change(self, {})
        try:
            loop = asyncio.get_running_loop()
            if not self._reconnect_task or self._reconnect_task.done():
                self._reconnect_task = loop.create_task(self._reconnect_loop())
        except RuntimeError:
            pass

    async def _reconnect_loop(self) -> None:
        while not self._intentional_disconnect and not self.is_connected:
            await asyncio.sleep(5.0)
            if self._intentional_disconnect:
                break
            try:
                await self.connect()
                logger.info("%s reconectada com sucesso.", self.name)
                if self.on_state_change:
                    self.on_state_change(self, {})
                break
            except Exception:
                continue

    async def disconnect(self) -> None:
        """Desconecta intencionalmente sem disparar reconexão automática."""
        self._intentional_disconnect = True
        self._service_ready = False
        self._connecting = False
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        if self.client and self.client.is_connected:
            try:
                await self.client.stop_notify(NOTIFY_UUID)
            except Exception:
                pass
            await self.client.disconnect()

    def _notification_handler(self, _sender: object, data: bytearray) -> None:
        try:
            command_id, fields = protocol.parse_notification(bytes(data))
            if command_id == protocol.NOTIFY_LIGHT_INFO:
                self.current_state.update(fields)
                if protocol.FIELD_SUPPORTED_PATTERNS in fields:
                    self.supported_patterns = list(fields[protocol.FIELD_SUPPORTED_PATTERNS])
                    self._capabilities_fetched.set()
                if self.on_state_change:
                    self.on_state_change(self, fields)
        except BleProtocolError:
            pass

    async def refresh_state(self) -> None:
        """Solicita envio imediato do estado de iluminação (AA 31)."""
        if not self.is_connected:
            raise BleConnectionError(f"{self.name} não está conectada.")
        await self._send_packet(protocol.build_command(protocol.CMD_REQ_LIGHT_INFO, b""))

    def resolve_pattern_id(self, effect_name: str) -> int:
        """Converte o nome do efeito em Pattern ID e valida suporte no hardware."""
        normalized = str(effect_name).upper().strip()
        try:
            pattern_id = Pattern[normalized].value
        except KeyError as exc:
            raise InvalidValueError(f"Efeito desconhecido: {effect_name}") from exc

        self._check_pattern_support(pattern_id)
        return pattern_id

    def _check_pattern_support(self, pattern_id: int) -> None:
        name = PATTERN_NAMES.get(pattern_id, "")
        # Beam suporta os 6 efeitos reais + OFF (STATIC e RANDOM excluídos).
        if self.is_beam:
            if name not in BEAM_SUPPORTED_EFFECTS:
                label = name or f"0x{pattern_id:02X}"
                raise UnsupportedFeatureError(f"Efeito '{label}' não é suportado no JBL Beam.")
            if (
                self.supported_patterns
                and pattern_id not in self.supported_patterns
                and pattern_id not in (Pattern.OFF.value, Pattern.FREEZE.value)
            ):
                label = name or f"0x{pattern_id:02X}"
                raise UnsupportedFeatureError(f"Efeito '{label}' não é suportado no JBL Beam.")
            return

        # Stick omite STATIC (0x15) e OFF (0x00) no 0x4A mesmo os aceitando fisicamente via AA 33.
        # Permitimos os 19 efeitos reais do Stick (+ OFF e STATIC legado em baixo nível) e bloqueamos fantasmas/RANDOM.
        if self.is_stick:
            if name in STICK_SUPPORTED_EFFECTS or pattern_id == Pattern.STATIC.value:
                return
            label = name or f"0x{pattern_id:02X}"
            raise UnsupportedFeatureError(f"Efeito '{label}' não é suportado no JBL Stick.")

        if self.supported_patterns and pattern_id not in self.supported_patterns:
            label = name or f"0x{pattern_id:02X}"
            raise UnsupportedFeatureError(f"Efeito '{label}' não é suportado por {self.name}.")

    async def apply_light_state(
        self,
        *,
        effect: Optional[str] = None,
        color: Optional[Tuple[int, int, int]] = None,
        brightness: Optional[int] = None,
        speed: Optional[int] = None,
        backlight: Optional[bool] = None,
        fallback_effect: Optional[str] = None,
    ) -> bytes:
        """
        Envia múltiplos parâmetros de iluminação em um ÚNICO pacote BLE AA 33 (TLV batching).
        Reduz latência e colisões no rádio Bluetooth durante disparos de TimeCues ao vivo.
        Retorna os bytes montados do pacote enviado.
        """
        fields: List[Tuple[int, bytes]] = []
        resolved_pattern_id: Optional[int] = None
        resolved_effect_name = ""

        if effect is not None:
            try:
                resolved_pattern_id = self.resolve_pattern_id(effect)
            except UnsupportedFeatureError:
                if fallback_effect:
                    logger.warning(
                        "Efeito '%s' não aceito por %s; aplicando fallback '%s'.",
                        effect,
                        self.name,
                        fallback_effect,
                    )
                    resolved_pattern_id = self.resolve_pattern_id(fallback_effect)
                else:
                    raise
            resolved_effect_name = PATTERN_NAMES.get(resolved_pattern_id, "")

        # Ordem canônica validada no protocolo AA 32/33: Pattern (0x31) -> Color (0x32) -> Looping (0x36)
        if resolved_pattern_id is not None:
            fields.append((protocol.FIELD_PATTERN, bytes([resolved_pattern_id])))

        if color is not None:
            r, g, b = color
            if any(not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 255) for v in (r, g, b)):
                raise InvalidValueError(f"Cor RGB inválida: {color}")
            sr, sg, sb = push_stick_color_to_outer_rim((r, g, b)) if self.is_stick else (r, g, b)
            fields.append((protocol.FIELD_COLOR, bytes([sr, sg, sb])))

        if self.is_stick:
            if resolved_pattern_id in (Pattern.STATIC.value, Pattern.FREEZE.value):
                fields.append((protocol.FIELD_LOOPING, bytes([0x01])))
            elif resolved_effect_name in STICK_THEMATIC_EFFECTS:
                # Modos temáticos (Fogueira, Aurora, Universo, etc.) usam paleta fixa de fábrica
                fields.append((protocol.FIELD_LOOPING, bytes([0x00])))
            elif color is not None:
                # 0x36=0x01 (STATIC_COLOR) trava a cor RGB escolhida no JBL Stick (0x00 ativa loop arco-íris)
                fields.append((protocol.FIELD_LOOPING, bytes([0x01])))
        elif self.is_beam and resolved_pattern_id == Pattern.FREEZE.value and color is not None:
            # No JBL Beam, AA 32 traz 0x36=0x00 por padrão; trava STATIC_COLOR (0x01) ao congelar cor
            fields.append((protocol.FIELD_LOOPING, bytes([0x01])))

        if brightness is not None:
            if not isinstance(brightness, int) or isinstance(brightness, bool) or not (0 <= brightness <= 100):
                raise InvalidValueError(f"Brilho fora do intervalo 0..100: {brightness}")
            fields.append((protocol.FIELD_BRIGHTNESS, bytes([brightness])))

        if speed is not None:
            if not isinstance(speed, int) or isinstance(speed, bool) or not (0 <= speed <= 100):
                raise InvalidValueError(f"Velocidade fora do intervalo 0..100: {speed}")
            fields.append((protocol.FIELD_SPEED, bytes([speed])))

        if backlight is not None:
            fields.append((protocol.FIELD_BACKLIGHT, bytes([0x01 if backlight else 0x00])))

        if not fields:
            return b""

        packet = protocol.build_set_light_info(fields)
        await self._send_packet(packet)
        return packet

    async def set_brightness(self, level: int) -> bytes:
        return await self.apply_light_state(brightness=level)

    async def set_color(self, r: int, g: int, b: int) -> bytes:
        return await self.apply_light_state(color=(r, g, b))

    async def set_effect(self, pattern_name: str, fallback_effect: Optional[str] = None) -> bytes:
        return await self.apply_light_state(effect=pattern_name, fallback_effect=fallback_effect)

    async def set_solid_color(self, r: int, g: int, b: int) -> bytes:
        return await self.apply_light_state(effect="STATIC", color=(r, g, b))

    async def set_speed(self, level: int) -> bytes:
        return await self.apply_light_state(speed=level)

    async def set_backlight(self, on: bool) -> bytes:
        return await self.apply_light_state(backlight=on)

    async def set_sound_reactive(self, on: bool) -> bytes:
        packet = protocol.build_set_dev_info([(protocol.FIELD_SOUND_DETECTION, bytes([0x01 if on else 0x00]))])
        await self._send_packet(packet)
        return packet
