"""Testes unitários da camada BLE GATT 0xAA (framing, DFU guard, TLV batching e Stick vs Beam)."""

from __future__ import annotations

from typing import List, Tuple

import pytest

from fariafx.ble import (
    BEAM_SUPPORTED_EFFECTS,
    BleProtocolError,
    ForbiddenCommandError,
    InvalidValueError,
    PartyLight,
    PartyLightStage,
    Pattern,
    STICK_SUPPORTED_EFFECTS,
    UnsupportedFeatureError,
    protocol,
)


class FakeBleakClient:
    """Stub leve de BleakClient que registra todos os pacotes escritos."""

    def __init__(self) -> None:
        self.is_connected = True
        self.writes: List[Tuple[str, bytes, bool]] = []

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool = False) -> None:
        self.writes.append((uuid, bytes(data), response))


def _make_device(name: str, supported: List[int]) -> Tuple[PartyLight, FakeBleakClient]:
    dev = PartyLight(address="00:11:22:33:44:55", name=name)
    client = FakeBleakClient()
    dev.client = client  # type: ignore[assignment]
    dev.supported_patterns = list(supported)
    return dev, client


def test_validated_hardware_hex_packets() -> None:
    """Confere byte a byte os comandos validados fisicamente no protocolo 0xAA."""
    assert protocol.build_set_light_info([(protocol.FIELD_BRIGHTNESS, bytes([0x40]))]) == bytes.fromhex(
        "AA 33 04 00 45 01 40"
    )
    assert protocol.build_set_light_info([(protocol.FIELD_COLOR, bytes([0x00, 0x00, 0xFF]))]) == bytes.fromhex(
        "AA 33 06 00 32 03 00 00 FF"
    )
    assert protocol.build_set_light_info([(protocol.FIELD_BACKLIGHT, bytes([0x01]))]) == bytes.fromhex(
        "AA 33 04 00 49 01 01"
    )
    assert protocol.build_set_dev_info([(protocol.FIELD_SOUND_DETECTION, bytes([0x01]))]) == bytes.fromhex(
        "AA 13 04 00 45 01 01"
    )
    solid_red = protocol.build_set_light_info(
        [
            (protocol.FIELD_PATTERN, bytes([Pattern.STATIC.value])),
            (protocol.FIELD_COLOR, bytes([0xFF, 0x00, 0x00])),
            (protocol.FIELD_LOOPING, bytes([0x01])),
        ]
    )
    assert solid_red == bytes.fromhex("AA 33 0C 00 31 01 15 32 03 FF 00 00 36 01 01")


@pytest.mark.parametrize("dfu_cmd", [0x25, 0x26, 0x27, 0x28, 0x29, 0x2A])
def test_dfu_commands_are_strictly_blocked(dfu_cmd: int) -> None:
    """Garante que nenhum comando OTA/DFU pode ser construído."""
    with pytest.raises(ForbiddenCommandError):
        protocol.build_command(dfu_cmd, b"\x01")


def test_parse_notification_and_errors() -> None:
    # Payload = 0x00 (1) + 45 01 50 (3) + 4A 04 02 09 0A 15 (6) = 10 bytes (0x0A)
    raw = bytes.fromhex("AA 32 0A 00 45 01 50 4A 04 02 09 0A 15")
    cmd_id, fields = protocol.parse_notification(raw)
    assert cmd_id == protocol.NOTIFY_LIGHT_INFO
    assert fields[protocol.FIELD_BRIGHTNESS] == b"\x50"
    assert list(fields[protocol.FIELD_SUPPORTED_PATTERNS]) == [0x02, 0x09, 0x0A, 0x15]

    with pytest.raises(BleProtocolError):
        protocol.parse_notification(b"\xAA\x32")
    with pytest.raises(BleProtocolError):
        protocol.parse_notification(b"\xBB\x32\x01\x00")
    with pytest.raises(BleProtocolError):
        protocol.parse_notification(b"\xAA\x32\x05\x00\x45")
    with pytest.raises(BleProtocolError):
        protocol.parse_notification(b"\xAA\x32\x01\x01")


async def test_apply_light_state_coalesces_into_single_ble_packet() -> None:
    """A transição de um TimeCue completo deve ir em apenas 1 escrita GATT."""
    stick_patterns = [Pattern[name].value for name in STICK_SUPPORTED_EFFECTS]
    stick, client = _make_device("JBL PartyLight Stick", stick_patterns)

    packet = await stick.apply_light_state(
        effect="STATIC",
        color=(255, 0, 128),
        brightness=80,
        speed=65,
        backlight=True,
    )

    assert len(client.writes) == 1
    uuid, sent_bytes, response_flag = client.writes[0]
    assert uuid == protocol.WRITE_UUID
    assert response_flag is False
    assert sent_bytes == packet

    # Decodifica o pacote enviado para validar todos os TLVs coalescidos
    cmd_id, fields = protocol.parse_notification(sent_bytes)
    assert cmd_id == protocol.CMD_SET_LIGHT_INFO
    assert fields[protocol.FIELD_PATTERN] == bytes([Pattern.STATIC.value])
    assert fields[protocol.FIELD_COLOR] == bytes([255, 0, 128])
    assert fields[protocol.FIELD_LOOPING] == bytes([0x01])
    assert fields[protocol.FIELD_BRIGHTNESS] == bytes([80])
    assert fields[protocol.FIELD_SPEED] == bytes([65])
    assert fields[protocol.FIELD_BACKLIGHT] == bytes([0x01])


async def test_beam_rejects_static_and_stage_fuego_is_hardware_aware() -> None:
    stick_patterns = [Pattern[name].value for name in STICK_SUPPORTED_EFFECTS]
    beam_patterns = [Pattern[name].value for name in BEAM_SUPPORTED_EFFECTS]
    stick, stick_client = _make_device("JBL PartyLight Stick", stick_patterns)
    beam, beam_client = _make_device("JBL PartyLight Beam", beam_patterns)

    with pytest.raises(UnsupportedFeatureError):
        await beam.set_solid_color(255, 0, 0)

    # Fallback explícito funciona sem quebrar
    await beam.apply_light_state(effect="CAMPFIRE", color=(255, 60, 0), fallback_effect="NEON")
    assert len(beam_client.writes) == 1
    _, fields = protocol.parse_notification(beam_client.writes[0][1])
    assert fields[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])

    # Stage look FUEGO envia CAMPFIRE ao Stick e NEON ao Beam em 1 pacote cada
    stick_client.writes.clear()
    beam_client.writes.clear()
    stage = PartyLightStage([stick, beam])
    await stage.apply_stage_look("FUEGO")

    assert len(stick_client.writes) == 1
    assert len(beam_client.writes) == 1
    _, stick_fields = protocol.parse_notification(stick_client.writes[0][1])
    _, beam_fields = protocol.parse_notification(beam_client.writes[0][1])
    assert stick_fields[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert beam_fields[protocol.FIELD_PATTERN] == bytes([Pattern.NEON.value])


async def test_invalid_values_rejected_before_ble_write() -> None:
    stick, client = _make_device("JBL PartyLight Stick", [Pattern.NEON.value])
    with pytest.raises(InvalidValueError):
        await stick.set_brightness(101)
    with pytest.raises(InvalidValueError):
        await stick.set_speed(-1)
    with pytest.raises(InvalidValueError):
        await stick.set_color(256, 0, 0)
    with pytest.raises(InvalidValueError):
        await stick.set_brightness(True)  # type: ignore[arg-type]
    assert len(client.writes) == 0
