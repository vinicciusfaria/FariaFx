"""Driver assíncrono para uma luminária JBL PartyLight (Stick ou Beam)."""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Dict, List, Optional, Tuple

from bleak import BleakClient

from . import protocol
from .exceptions import BleConnectionError, BleProtocolError, InvalidValueError, UnsupportedFeatureError
from .patterns import BEAM_SUPPORTED_EFFECTS, PATTERN_NAMES, STICK_SUPPORTED_EFFECTS, Pattern

logger = logging.getLogger(__name__)

SERVICE_UUID = protocol.SERVICE_UUID
WRITE_UUID = protocol.WRITE_UUID
NOTIFY_UUID = protocol.NOTIFY_UUID

StateChangeCallback = Callable[["PartyLight", Dict[int, bytes]], None]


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
        self._intentional_disconnect = False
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
        return bool(self.client and self.client.is_connected)

    async def _send_packet(self, packet: bytes) -> None:
        if self.client and self.client.is_connected:
            try:
                await self.client.write_gatt_char(WRITE_UUID, packet, response=False)
            except Exception as exc:
                logger.error("Erro BLE ao escrever em %s (%s): %s", self.name, self.address, exc)

    async def connect(self) -> None:
        """Conecta na luminária, assina notificações e consulta capacidades."""
        self._intentional_disconnect = False
        if self.is_connected:
            return

        self.client = BleakClient(self.address, disconnected_callback=self._handle_disconnect)
        try:
            await self.client.connect()
        except Exception as exc:
            raise BleConnectionError(f"Falha ao conectar em {self.name} ({self.address}): {exc}") from exc

        await self.client.start_notify(NOTIFY_UUID, self._notification_handler)
        await self.refresh_state()

        try:
            await asyncio.wait_for(self._capabilities_fetched.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            logger.debug("Timeout aguardando AA 32 com supportedPatterns de %s.", self.name)

    def _handle_disconnect(self, _client: BleakClient) -> None:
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
        if self.supported_patterns:
            if pattern_id not in self.supported_patterns:
                name = PATTERN_NAMES.get(pattern_id, f"0x{pattern_id:02X}")
                raise UnsupportedFeatureError(
                    f"Efeito '{name}' não é suportado por {self.name}."
                )
            return

        # Fallback por tipo conhecido quando AA 32 ainda não retornou 0x4A
        name = PATTERN_NAMES.get(pattern_id, "")
        if self.is_beam and name not in BEAM_SUPPORTED_EFFECTS:
            raise UnsupportedFeatureError(f"Efeito '{name}' não é suportado no JBL Beam.")
        if self.is_stick and name not in STICK_SUPPORTED_EFFECTS:
            raise UnsupportedFeatureError(f"Efeito '{name}' não é suportado no JBL Stick.")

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

        if effect is not None:
            try:
                resolved_pattern_id = self.resolve_pattern_id(effect)
            except UnsupportedFeatureError:
                if fallback_effect:
                    resolved_pattern_id = self.resolve_pattern_id(fallback_effect)
                else:
                    raise
            fields.append((protocol.FIELD_PATTERN, bytes([resolved_pattern_id])))

        if color is not None:
            r, g, b = color
            if any(not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 255) for v in (r, g, b)):
                raise InvalidValueError(f"Cor RGB inválida: {color}")
            fields.append((protocol.FIELD_COLOR, bytes([r, g, b])))

        if resolved_pattern_id == Pattern.STATIC.value:
            # Stick exige PatternLooping = 0x01 para manter cor fixa sem ciclar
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
