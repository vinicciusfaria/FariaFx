"""Montagem e leitura de pacotes binários GATT 0xAA TLV (JBL PartyLight)."""

from __future__ import annotations

from typing import Dict, Iterable, Tuple

from .exceptions import BleProtocolError, ForbiddenCommandError

# UUIDs GATT validados em hardware
SERVICE_UUID = "65786365-6c70-6f69-6e74-2e636f6d0000"
NOTIFY_UUID = "65786365-6c70-6f69-6e74-2e636f6d0001"
WRITE_UUID = "65786365-6c70-6f69-6e74-2e636f6d0002"

# Framing
HEADER_IDENTIFIER = 0xAA
PAYLOAD_START_BYTE = 0x00

# Command IDs confirmados
CMD_REQ_DEV_INFO = 0x11
NOTIFY_DEV_INFO = 0x12
CMD_SET_DEV_INFO = 0x13

CMD_REQ_LIGHT_INFO = 0x31
NOTIFY_LIGHT_INFO = 0x32
CMD_SET_LIGHT_INFO = 0x33

CMD_REQ_BATTERY = 0x9D
NOTIFY_BATTERY = 0x9E

# Faixa estritamente bloqueada: rotinas de atualização de firmware OTA / DFU
FORBIDDEN_DFU_COMMANDS = frozenset(range(0x25, 0x2B))

# Field IDs para AA 33 (ReqSetLightInfo) / AA 32 (PLLightInfo)
FIELD_PATTERN = 0x31
FIELD_COLOR = 0x32
FIELD_LOOPING = 0x36
FIELD_BRIGHTNESS = 0x45
FIELD_SPEED = 0x46
FIELD_STAGE_LIGHT_NUM = 0x48
FIELD_BACKLIGHT = 0x49
FIELD_SUPPORTED_PATTERNS = 0x4A

# Field IDs para AA 13 (ReqSetDevInfo) / AA 12 (DeviceInfo)
FIELD_MAC_ADDRESS = 0x37
FIELD_SERIAL_NUMBER = 0x40
FIELD_FIRMWARE_VERSION = 0x41
FIELD_SOUND_DETECTION = 0x45


def assert_command_allowed(command_id: int) -> None:
    """Impede que comandos de atualização de firmware (DFU 0x25..0x2A) sejam emitidos."""
    if not isinstance(command_id, int) or not (0 <= command_id <= 0xFF):
        raise BleProtocolError(f"Command ID inválido: {command_id!r}")
    if command_id in FORBIDDEN_DFU_COMMANDS:
        raise ForbiddenCommandError(
            f"Comando DFU/OTA 0x{command_id:02X} bloqueado por segurança de hardware."
        )


def build_field(field_id: int, value: bytes) -> bytes:
    """Codifica um campo TLV: [Field ID][Field Len][Value...]."""
    if not isinstance(field_id, int) or not (0 <= field_id <= 0xFF):
        raise BleProtocolError(f"Field ID inválido: {field_id!r}")
    if len(value) > 0xFF:
        raise BleProtocolError(f"Valor TLV excede 255 bytes para campo 0x{field_id:02X}.")
    return bytes([field_id, len(value)]) + value


def build_command(command_id: int, fields_payload: bytes = b"") -> bytes:
    """
    Constrói um frame GATT completo no formato:
    [0xAA] [Command ID] [Payload Length] [0x00] [TLVs...]
    """
    assert_command_allowed(command_id)
    if len(fields_payload) > 250:
        raise BleProtocolError("Payload excede o limite seguro do frame GATT (250 bytes).")
    payload_length = 1 + len(fields_payload)
    return bytes([HEADER_IDENTIFIER, command_id, payload_length, PAYLOAD_START_BYTE]) + fields_payload


def build_set_light_info(fields: Iterable[Tuple[int, bytes]]) -> bytes:
    """Agrupa um ou mais campos TLV de iluminação em um único pacote AA 33."""
    payload = b"".join(build_field(field_id, value) for field_id, value in fields)
    return build_command(CMD_SET_LIGHT_INFO, payload)


def build_set_dev_info(fields: Iterable[Tuple[int, bytes]]) -> bytes:
    """Agrupa um ou mais campos TLV de hardware em um único pacote AA 13."""
    payload = b"".join(build_field(field_id, value) for field_id, value in fields)
    return build_command(CMD_SET_DEV_INFO, payload)


def parse_notification(data: bytes) -> Tuple[int, Dict[int, bytes]]:
    """
    Decodifica um pacote de notificação GATT 0xAA.
    Retorna (command_id, {field_id: value_bytes}).
    """
    if len(data) < 4:
        raise BleProtocolError("Pacote GATT muito curto (< 4 bytes).")
    if data[0] != HEADER_IDENTIFIER:
        raise BleProtocolError(f"Header inválido: 0x{data[0]:02X} (esperado 0xAA).")

    command_id = data[1]
    payload_length = data[2]
    if payload_length < 1 or len(data) < 3 + payload_length:
        raise BleProtocolError("Pacote incompleto em relação ao Payload Length.")
    if data[3] != PAYLOAD_START_BYTE:
        raise BleProtocolError(
            f"Marcador de início inválido: 0x{data[3]:02X} (esperado 0x00)."
        )

    fields: Dict[int, bytes] = {}
    idx = 4
    end_idx = 3 + payload_length

    while idx < end_idx:
        if idx + 1 >= end_idx:
            break
        field_id = data[idx]
        field_len = data[idx + 1]
        if idx + 2 + field_len > end_idx:
            break
        fields[field_id] = data[idx + 2 : idx + 2 + field_len]
        idx += 2 + field_len

    return command_id, fields
