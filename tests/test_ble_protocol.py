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
    STICK_MONO_EFFECTS,
    STICK_SECONDARY_AUTO_EFFECTS,
    STICK_SUPPORTED_EFFECTS,
    UnsupportedFeatureError,
    protocol,
    push_stick_color_to_outer_rim,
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


async def test_stick_allows_static_and_all_stick_effects_even_when_0x4a_omits_them() -> None:
    """Mesmo quando AA 32 (0x4A) lista apenas modos dinâmicos, Stick trava 0x36=0x01 para cores RGB e 0x36=0x00 em temáticos."""
    only_20_dynamic = [
        0x08, 0x18, 0x16, 0x17, 0x02, 0x09, 0x0A, 0x0B, 0x0C, 0x0D,
        0x19, 0x1A, 0x1B, 0x10, 0x11, 0x12, 0x1F, 0x20, 0x21, 0x22,
    ]
    stick, stick_client = _make_device("JBL PartyLight Stick", only_20_dynamic)

    await stick.apply_light_state(effect="STATIC", color=(144, 12, 229), fallback_effect="NEON")
    await stick.apply_light_state(effect="CAMPFIRE", fallback_effect="NEON")
    await stick.apply_light_state(effect="GLITCH", color=(0, 120, 255))
    assert len(stick_client.writes) == 3
    _, f_static = protocol.parse_notification(stick_client.writes[0][1])
    _, f_camp = protocol.parse_notification(stick_client.writes[1][1])
    _, f_glitch = protocol.parse_notification(stick_client.writes[2][1])
    assert f_static[protocol.FIELD_PATTERN] == bytes([Pattern.STATIC.value])
    assert f_static[protocol.FIELD_LOOPING] == bytes([0x01])
    assert f_camp[protocol.FIELD_PATTERN] == bytes([Pattern.CAMPFIRE.value])
    assert f_camp[protocol.FIELD_LOOPING] == bytes([0x00])
    assert f_glitch[protocol.FIELD_PATTERN] == bytes([Pattern.GLITCH.value])
    assert f_glitch[protocol.FIELD_COLOR] == bytes([0, 120, 255])
    assert f_glitch[protocol.FIELD_LOOPING] == bytes([0x01])

    # Garante ordem TLV canônica: Pattern (0x31) -> Color (0x32) -> Looping (0x36)
    raw_glitch = stick_client.writes[2][1]
    assert raw_glitch.index(b"\x31\x01") < raw_glitch.index(b"\x32\x03") < raw_glitch.index(b"\x36\x01")

    # Modos fantasmas e RANDOM foram removidos tanto da Stick quanto da Beam
    with pytest.raises(UnsupportedFeatureError):
        await stick.apply_light_state(effect="RANDOM")
    with pytest.raises(UnsupportedFeatureError):
        await stick.apply_light_state(effect="FLASH")


async def test_ble_readiness_gates_writes_until_discovery_finishes() -> None:
    """Garante que nenhum pacote é enviado enquanto conexão/descoberta BLE está em andamento."""
    stick, client = _make_device("JBL PartyLight Stick", [Pattern.NEON.value])
    stick._connecting = True
    stick._service_ready = False
    assert stick.is_connected is False
    await stick.apply_light_state(effect="NEON", color=(255, 0, 128))
    assert len(client.writes) == 0

    stick._connecting = False
    stick._service_ready = True
    assert stick.is_connected is True
    await stick.apply_light_state(effect="NEON", color=(255, 0, 128))
    assert len(client.writes) == 1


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


async def test_stick_color_conversion_to_outer_rim_and_effect_split() -> None:
    """Cores lavadas do centro vão para a borda externa (>=0.80) só na Stick, preservando Branco e Beam exatos."""
    import colorsys

    # Partição oficial: 5 monocromáticos + 4 com secundária automática
    assert len(STICK_MONO_EFFECTS) == 5
    assert len(STICK_SECONDARY_AUTO_EFFECTS) == 4
    assert set(STICK_MONO_EFFECTS).isdisjoint(STICK_SECONDARY_AUTO_EFFECTS)

    # Branco puro e cores já na borda externa (>= 0.92) são preservados
    assert push_stick_color_to_outer_rim((255, 255, 255)) == (255, 255, 255)
    assert push_stick_color_to_outer_rim((12, 200, 255)) == (12, 200, 255)

    # Pastel claro no miolo (laranja/pêssego) vai para a faixa externa preservando matiz e nuance
    pastel_low = (255, 225, 190)
    pastel_mid = (255, 175, 110)
    rim_from_low = push_stick_color_to_outer_rim(pastel_low)
    rim_from_mid = push_stick_color_to_outer_rim(pastel_mid)

    h_in, _, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in pastel_low))
    h_out, s_out_low, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in rim_from_low))
    _, s_out_mid, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in rim_from_mid))
    assert abs(h_in - h_out) < 0.02
    assert 0.80 <= s_out_low < s_out_mid <= 0.92

    # Envio BLE: Stick recebe a cor convertida, Beam recebe a cor exata sem conversão
    stick, stick_client = _make_device("JBL PartyLight Stick", [Pattern.NEON.value])
    beam, beam_client = _make_device("JBL PartyLight Beam", [Pattern.NEON.value])
    await stick.apply_light_state(effect="NEON", color=pastel_low)
    await beam.apply_light_state(effect="NEON", color=pastel_low)
    await stick.apply_light_state(effect="FREEZE", color=(255, 255, 255))
    await beam.apply_light_state(effect="FREEZE", color=(255, 255, 255))

    _, f_stick_pastel = protocol.parse_notification(stick_client.writes[0][1])
    _, f_beam_pastel = protocol.parse_notification(beam_client.writes[0][1])
    _, f_stick_freeze = protocol.parse_notification(stick_client.writes[1][1])
    _, f_beam_freeze = protocol.parse_notification(beam_client.writes[1][1])
    assert f_stick_pastel[protocol.FIELD_COLOR] == bytes(rim_from_low)
    assert f_beam_pastel[protocol.FIELD_COLOR] == bytes(pastel_low)
    assert f_stick_freeze[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_stick_freeze[protocol.FIELD_COLOR] == bytes([255, 255, 255])
    assert f_stick_freeze[protocol.FIELD_LOOPING] == bytes([0x01])
    # Beam aceita FREEZE mesmo se 0x4A omitiu 0x0D e trava 0x36=0x01 para impedir color loop
    assert f_beam_freeze[protocol.FIELD_PATTERN] == bytes([Pattern.FREEZE.value])
    assert f_beam_freeze[protocol.FIELD_COLOR] == bytes([255, 255, 255])
    assert f_beam_freeze[protocol.FIELD_LOOPING] == bytes([0x01])
