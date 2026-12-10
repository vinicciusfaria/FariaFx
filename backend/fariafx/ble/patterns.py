"""Catálogo de efeitos (Pattern / Field 0x31) validados para JBL PartyLight."""

from enum import IntEnum
from typing import Dict, Tuple


class Pattern(IntEnum):
    """Enumeração oficial dos efeitos do firmware JBL PartyLight."""

    OFF = 0x00
    ROCK = 0x01
    NEON = 0x02
    CLUB = 0x03
    FLOW = 0x04
    RIPPLE = 0x05
    CROSS = 0x06
    FLASH = 0x07
    RANDOM = 0x08
    LOOP = 0x09
    BOUNCE = 0x0A
    TRIM = 0x0B
    SWITCH = 0x0C
    FREEZE = 0x0D
    OCEAN = 0x10
    AURORA = 0x11
    BLOSSOM = 0x12
    SUNRISE = 0x13
    FIREPLACE = 0x14
    STATIC = 0x15
    GRAVITY = 0x16
    LIGHTNING = 0x17
    GLITCH = 0x18
    CAMPFIRE = 0x19
    UNIVERSE = 0x1A
    FIREFLY = 0x1B
    BEER = 0x1F
    STORM = 0x20
    HOVER = 0x21
    SKY = 0x22


PATTERN_NAMES: Dict[int, str] = {pattern.value: pattern.name for pattern in Pattern}

# Efeitos confirmados por modelo de luminária
BEAM_SUPPORTED_EFFECTS: Tuple[str, ...] = (
    "OFF",
    "BOUNCE",
    "LOOP",
    "NEON",
    "TRIM",
    "SWITCH",
    "FREEZE",
    "RANDOM",
)

STICK_SUPPORTED_EFFECTS: Tuple[str, ...] = (
    "OFF",
    "STORM",
    "HOVER",
    "SKY",
    "BEER",
    "BLOSSOM",
    "AURORA",
    "OCEAN",
    "FIREFLY",
    "UNIVERSE",
    "CAMPFIRE",
    "FREEZE",
    "SWITCH",
    "TRIM",
    "BOUNCE",
    "LOOP",
    "NEON",
    "LIGHTNING",
    "GRAVITY",
    "GLITCH",
    "ROCK",
    "CLUB",
    "FLOW",
    "RIPPLE",
    "CROSS",
    "FLASH",
    "RANDOM",
    "SUNRISE",
    "FIREPLACE",
    "STATIC",
)

EFFECT_LABELS_PT: Dict[str, str] = {
    "OFF": "Desligado",
    "STATIC": "Cor Sólida",
    "NEON": "Neon",
    "LOOP": "Loop",
    "BOUNCE": "Bounce",
    "TRIM": "Trim",
    "SWITCH": "Switch",
    "FREEZE": "Freeze",
    "RANDOM": "Aleatório",
    "ROCK": "Rock",
    "CLUB": "Club",
    "FLOW": "Flow",
    "RIPPLE": "Ripple",
    "CROSS": "Cross",
    "FLASH": "Flash",
    "OCEAN": "Oceano",
    "AURORA": "Aurora",
    "BLOSSOM": "Blossom",
    "SUNRISE": "Nascer do Sol",
    "FIREPLACE": "Lareira",
    "GRAVITY": "Gravidade",
    "LIGHTNING": "Relâmpago",
    "GLITCH": "Glitch",
    "CAMPFIRE": "Fogueira",
    "UNIVERSE": "Universo",
    "FIREFLY": "Vagalume",
    "BEER": "Bolhas",
    "STORM": "Tempestade",
    "HOVER": "Hover",
    "SKY": "Céu",
}
