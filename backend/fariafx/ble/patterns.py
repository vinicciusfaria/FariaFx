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

# Efeitos confirmados por modelo de luminária (padronizados com JBL One)
BEAM_SUPPORTED_EFFECTS: Tuple[str, ...] = (
    "OFF",
    "NEON",
    "BOUNCE",
    "LOOP",
    "TRIM",
    "SWITCH",
    "FREEZE",
)

STICK_MONO_EFFECTS: Tuple[str, ...] = (
    "LOOP",
    "BOUNCE",
    "TRIM",
    "SWITCH",
    "FREEZE",
)

STICK_SECONDARY_AUTO_EFFECTS: Tuple[str, ...] = (
    "NEON",
    "GLITCH",
    "GRAVITY",
    "LIGHTNING",
)

STICK_CONTROLLABLE_COLOR_EFFECTS: Tuple[str, ...] = (
    *STICK_SECONDARY_AUTO_EFFECTS,
    *STICK_MONO_EFFECTS,
)

STICK_THEMATIC_EFFECTS: Tuple[str, ...] = (
    "CAMPFIRE",
    "UNIVERSE",
    "FIREFLY",
    "OCEAN",
    "AURORA",
    "BLOSSOM",
    "BEER",
    "STORM",
    "HOVER",
    "SKY",
)

STICK_SUPPORTED_EFFECTS: Tuple[str, ...] = (
    "OFF",
    *STICK_CONTROLLABLE_COLOR_EFFECTS,
    *STICK_THEMATIC_EFFECTS,
)

# Normalização para nomes antigos/fantasmas e unificação de STATIC em FREEZE (Congelar)
CANONICAL_EFFECT_ALIASES: Dict[str, str] = {
    "STATIC": "FREEZE",
}

LEGACY_EFFECT_ALIASES: Dict[str, str] = {
    "STATIC": "FREEZE",
    "RANDOM": "NEON",
    "ROCK": "GLITCH",
    "CLUB": "BOUNCE",
    "FLOW": "LOOP",
    "RIPPLE": "GRAVITY",
    "CROSS": "TRIM",
    "FLASH": "SWITCH",
    "SUNRISE": "BLOSSOM",
    "FIREPLACE": "CAMPFIRE",
}


def canonicalize_effect_name(effect_name: str, *, allow_legacy: bool = False) -> str:
    """Normaliza aliases oficiais (ex.: STATIC -> FREEZE) e, opcionalmente, presets legados."""
    eff = str(effect_name or "NEON").upper().strip()
    if allow_legacy and eff in LEGACY_EFFECT_ALIASES:
        return LEGACY_EFFECT_ALIASES[eff]
    return CANONICAL_EFFECT_ALIASES.get(eff, eff)


EFFECT_LABELS_PT: Dict[str, str] = {
    "OFF": "Desligado",
    "NEON": "Neon",
    "GLITCH": "Falha",
    "LIGHTNING": "Relâmpago",
    "GRAVITY": "Gravidade",
    "BOUNCE": "Salto",
    "TRIM": "Ajuste",
    "LOOP": "Repetição",
    "SWITCH": "Mudança",
    "FREEZE": "Congelar",
    "CAMPFIRE": "Fogueira",
    "UNIVERSE": "Universo",
    "FIREFLY": "Vagalume",
    "OCEAN": "Mar",
    "AURORA": "Aurora",
    "BLOSSOM": "Florada",
    "BEER": "Cerveja",
    "STORM": "Tempestade",
    "HOVER": "Flutuar",
    "SKY": "Céu",
}
