"""Pilha BLE GATT 0xAA para luminárias JBL PartyLight (Stick e Beam)."""

from .exceptions import (
    BleConnectionError,
    BleProtocolError,
    FariaBleError,
    ForbiddenCommandError,
    InvalidValueError,
    UnsupportedFeatureError,
)
from .partylight import NOTIFY_UUID, SERVICE_UUID, WRITE_UUID, PartyLight, push_stick_color_to_outer_rim
from .patterns import (
    BEAM_SUPPORTED_EFFECTS,
    EFFECT_LABELS_PT,
    LEGACY_EFFECT_ALIASES,
    PATTERN_NAMES,
    STICK_CONTROLLABLE_COLOR_EFFECTS,
    STICK_MONO_EFFECTS,
    STICK_SECONDARY_AUTO_EFFECTS,
    STICK_SUPPORTED_EFFECTS,
    STICK_THEMATIC_EFFECTS,
    Pattern,
    canonicalize_effect_name,
)
from .stage import PartyLightStage

__all__ = [
    "BEAM_SUPPORTED_EFFECTS",
    "BleConnectionError",
    "BleProtocolError",
    "EFFECT_LABELS_PT",
    "FariaBleError",
    "ForbiddenCommandError",
    "InvalidValueError",
    "LEGACY_EFFECT_ALIASES",
    "NOTIFY_UUID",
    "PATTERN_NAMES",
    "PartyLight",
    "PartyLightStage",
    "Pattern",
    "SERVICE_UUID",
    "STICK_CONTROLLABLE_COLOR_EFFECTS",
    "STICK_MONO_EFFECTS",
    "STICK_SECONDARY_AUTO_EFFECTS",
    "STICK_SUPPORTED_EFFECTS",
    "STICK_THEMATIC_EFFECTS",
    "UnsupportedFeatureError",
    "WRITE_UUID",
    "canonicalize_effect_name",
    "push_stick_color_to_outer_rim",
]
