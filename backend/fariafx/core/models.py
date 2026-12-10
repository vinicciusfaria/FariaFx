"""Modelos de TimeCue, validação de ações por dispositivo e matemática de grade musical."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

from ..ble.patterns import BEAM_SUPPORTED_EFFECTS, STICK_SUPPORTED_EFFECTS, Pattern

ANCHOR_MODES = ("beat", "time")
CUE_TYPES = ("", "DROP", "TRANSICAO", "BUILD_BREAK", "GROOVE_INTRO")
SUPPORTED_DEVICES = ("stick", "beam")

_LEGACY_MACRO_MAP: Dict[str, Dict[str, Any]] = {
    "WARMUP": {"stick": "LOOP", "beam": "LOOP", "color": [128, 0, 255]},
    "BUILD": {"stick": "BOUNCE", "beam": "BOUNCE", "color": [0, 100, 255]},
    "DROP": {"stick": "ROCK", "beam": "NEON", "color": [255, 0, 0]},
    "BREAK": {"stick": "FREEZE", "beam": "FREEZE", "color": [0, 255, 100]},
    "BREAK_": {"stick": "FREEZE", "beam": "FREEZE", "color": [0, 255, 100]},
    "CALM": {"stick": "FREEZE", "beam": "LOOP", "color": [50, 0, 100]},
    "RAVE": {"stick": "NEON", "beam": "NEON", "color": [255, 0, 255]},
    "BLACKOUT": {"stick": "OFF", "beam": "OFF", "color": [0, 0, 0]},
    "FUEGO": {"stick": "CAMPFIRE", "beam": "NEON", "color": [255, 60, 0]},
    "STROBO": {"stick": "FLASH", "beam": "SWITCH", "color": [255, 255, 255]},
    "RED": {"stick": "STATIC", "beam": "NEON", "color": [255, 0, 0]},
    "GREEN": {"stick": "STATIC", "beam": "NEON", "color": [0, 255, 0]},
    "BLUE": {"stick": "STATIC", "beam": "NEON", "color": [0, 0, 255]},
}


def validate_rgb(color: Any) -> Tuple[int, int, int]:
    """Valida e normaliza uma cor RGB [R, G, B] com inteiros de 0 a 255."""
    if not isinstance(color, (list, tuple)) or len(color) != 3:
        raise ValueError(f"Cor RGB inválida: {color!r}. Esperado [R, G, B].")
    rgb: List[int] = []
    for channel in color:
        if isinstance(channel, bool) or not isinstance(channel, (int, float)):
            raise ValueError(f"Componente RGB inválido: {channel!r}")
        if math.isnan(channel) or math.isinf(channel):
            raise ValueError(f"Componente RGB não finito: {channel!r}")
        value = int(round(channel))
        if not (0 <= value <= 255):
            raise ValueError(f"Componente RGB fora do intervalo 0..255: {value}")
        rgb.append(value)
    return (rgb[0], rgb[1], rgb[2])


def _validate_optional_percent(val: Any, field_name: str) -> Optional[int]:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field_name} inválido: {val!r}")
    iv = int(round(val))
    if not (0 <= iv <= 100):
        raise ValueError(f"{field_name} fora do intervalo 0..100: {iv}")
    return iv


def validate_device_action(device_kind: str, action: Dict[str, Any]) -> Dict[str, Any]:
    """Valida um bloco de ação de equipamento (módulo do Rack estilo Ableton)."""
    kind = str(device_kind).lower().strip()
    if kind not in SUPPORTED_DEVICES:
        raise ValueError(f"Dispositivo não suportado nesta fase: {device_kind!r}")
    if not isinstance(action, dict):
        raise ValueError(f"Ação do dispositivo '{kind}' deve ser um objeto.")

    enabled = bool(action.get("enabled", True))
    effect = str(action.get("effect", "NEON")).upper().strip()
    allowed_effects = STICK_SUPPORTED_EFFECTS if kind == "stick" else BEAM_SUPPORTED_EFFECTS
    if effect not in allowed_effects:
        raise ValueError(f"Efeito '{effect}' incompatível com JBL {kind.upper()}.")

    color = list(validate_rgb(action.get("color", [255, 0, 0])))
    brightness = _validate_optional_percent(action.get("brightness"), "brightness")
    speed = _validate_optional_percent(action.get("speed"), "speed")

    normalized: Dict[str, Any] = {
        "enabled": enabled,
        "effect": effect,
        "color": color,
        "brightness": brightness,
        "speed": speed,
    }
    if kind == "stick":
        backlight = action.get("backlight")
        if backlight is not None and not isinstance(backlight, bool):
            raise ValueError(f"Campo backlight inválido: {backlight!r}")
        normalized["backlight"] = backlight
    return normalized


def validate_timecue_actions(raw_actions: Union[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Valida e normaliza o payload de ações de um TimeCue.

    Aceita:
    - Novo formato modular: {"stick": {...}, "beam": {...}} (ou apenas um deles)
    - Formato legado JSON do JBLController: {"color": [...], "stick": "...", "beam": "..."}
    - Macros legadas em string: "DROP", "WARMUP", "STROBO", etc.
    """
    if raw_actions is None:
        raise ValueError("Ações do TimeCue não podem ser vazias.")

    data: Any = raw_actions
    if isinstance(raw_actions, str):
        text = raw_actions.strip()
        if not text:
            raise ValueError("Ações do TimeCue vazias.")
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON de TimeCue inválido: {exc}") from exc
        else:
            upper = text.upper()
            if any(ch in upper for ch in ("{", "}", "[", "]")):
                raise ValueError(f"Preset malformado: {text}")
            if upper in _LEGACY_MACRO_MAP:
                macro = _LEGACY_MACRO_MAP[upper]
                return {
                    "stick": validate_device_action(
                        "stick", {"enabled": True, "effect": macro["stick"], "color": macro["color"]}
                    ),
                    "beam": validate_device_action(
                        "beam", {"enabled": True, "effect": macro["beam"], "color": macro["color"]}
                    ),
                }
            stick_eff = upper if upper in STICK_SUPPORTED_EFFECTS else "NEON"
            beam_eff = upper if upper in BEAM_SUPPORTED_EFFECTS else "NEON"
            return {
                "stick": validate_device_action("stick", {"enabled": True, "effect": stick_eff, "color": [255, 0, 0]}),
                "beam": validate_device_action("beam", {"enabled": True, "effect": beam_eff, "color": [255, 0, 0]}),
            }

    if not isinstance(data, dict) or not data:
        raise ValueError("Ações do TimeCue devem ser um objeto JSON não vazio.")

    # Novo formato modular: qualquer valor em formato de objeto (módulo de dispositivo)
    if any(isinstance(v, dict) for v in data.values()):
        normalized: Dict[str, Dict[str, Any]] = {}
        for key, value in data.items():
            if key in SUPPORTED_DEVICES:
                if value is not None:
                    normalized[key] = validate_device_action(key, value)
            else:
                raise ValueError(f"Dispositivo desconhecido ou fora do escopo no TimeCue: {key!r}")
        if not normalized:
            raise ValueError("O TimeCue deve conter ao menos um módulo de equipamento.")
        return normalized

    # Formato legado do JBLController: {"color": [...], "stick": "NEON", "beam": "BOUNCE", ...}
    allowed_legacy_keys = {"color", "stick_color", "beam_color", "stick", "beam", "legacy_preset"}
    unknown_keys = set(data.keys()) - allowed_legacy_keys
    if unknown_keys:
        raise ValueError(f"Chaves desconhecidas no payload do TimeCue: {sorted(unknown_keys)}")

    base_color = list(validate_rgb(data.get("color", data.get("stick_color", [255, 0, 0]))))
    stick_color = list(validate_rgb(data.get("stick_color", base_color)))
    beam_color = list(validate_rgb(data.get("beam_color", base_color)))
    stick_eff = str(data.get("stick", "NEON")).upper().strip()
    beam_eff = str(data.get("beam", "NEON")).upper().strip()

    return {
        "stick": validate_device_action("stick", {"enabled": True, "effect": stick_eff, "color": stick_color}),
        "beam": validate_device_action("beam", {"enabled": True, "effect": beam_eff, "color": beam_color}),
    }


def build_timecue_actions_json(
    *,
    stick: Optional[Dict[str, Any]] = None,
    beam: Optional[Dict[str, Any]] = None,
) -> str:
    """Serializa ações validadas de Stick e/ou Beam em JSON compacto."""
    payload: Dict[str, Dict[str, Any]] = {}
    if stick is not None:
        payload["stick"] = validate_device_action("stick", stick)
    if beam is not None:
        payload["beam"] = validate_device_action("beam", beam)
    if not payload:
        raise ValueError("Informe ao menos uma ação de dispositivo (stick ou beam).")
    return json.dumps(payload, separators=(",", ":"))


@dataclass
class TimeCue:
    """Representa um TimeCue musical/temporal na linha do tempo de uma faixa."""

    id: int
    track_id: int
    beat_pos: float
    time_ms: int
    actions: Dict[str, Dict[str, Any]]
    anchor_mode: str = "beat"
    label: str = ""
    cue_type: str = ""
    enabled: bool = True
    source: str = "manual"
    created_at: float = 0.0
    updated_at: float = 0.0
    bar_label: str = field(init=False)

    def __post_init__(self) -> None:
        self.bar_label = format_beat_to_bars(self.beat_pos)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "track_id": self.track_id,
            "beat_pos": self.beat_pos,
            "bar_label": self.bar_label,
            "time_ms": self.time_ms,
            "timecode": format_ms_to_timecode(self.time_ms),
            "anchor_mode": self.anchor_mode,
            "label": self.label,
            "cue_type": self.cue_type,
            "actions": self.actions,
            "enabled": self.enabled,
            "source": self.source,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# --- Matemática de Grade Musical (Compatível com Plugin C++ VirtualDJ) ---


def time_ms_to_beat(time_ms: float, bpm: float, first_beat_ms: float = 0.0) -> float:
    """Converte tempo em ms para posição em batidas relativa ao first_beat_ms."""
    if bpm is None or bpm <= 0 or math.isnan(bpm) or math.isinf(bpm):
        raise ValueError("BPM deve ser maior que zero para conversão musical.")
    return ((float(time_ms) - float(first_beat_ms or 0.0)) / 60000.0) * float(bpm)


def beat_to_time_ms(beat_pos: float, bpm: float, first_beat_ms: float = 0.0) -> int:
    """Converte posição musical em batidas para milissegundos."""
    if bpm is None or bpm <= 0 or math.isnan(bpm) or math.isinf(bpm):
        raise ValueError("BPM deve ser maior que zero para conversão temporal.")
    ms = float(first_beat_ms or 0.0) + (float(beat_pos) * 60000.0) / float(bpm)
    return int(round(ms))


def snap_to_nearest_beat(beat_pos: float, subdivision: float = 1.0) -> float:
    """Ajusta uma posição de batida para a subdivisão de grade mais próxima."""
    if math.isnan(beat_pos) or math.isinf(beat_pos):
        raise ValueError("Posição de batida inválida (NaN/Inf).")
    if subdivision <= 0:
        subdivision = 1.0
    snapped = round(float(beat_pos) / subdivision) * subdivision
    return 0.0 if abs(snapped) < 1e-9 else float(snapped)


def click_time_to_snapped_beat(
    click_time_ms: float,
    bpm: float,
    first_beat_ms: float = 0.0,
    subdivision: float = 1.0,
) -> Tuple[float, int]:
    """Converte um clique na waveform em (beat_snapped, time_ms_snapped)."""
    raw_beat = time_ms_to_beat(click_time_ms, bpm, first_beat_ms)
    snapped_beat = snap_to_nearest_beat(raw_beat, subdivision=subdivision)
    snapped_ms = beat_to_time_ms(snapped_beat, bpm, first_beat_ms)
    return snapped_beat, max(0, snapped_ms)


def format_beat_to_bars(beat_pos: float) -> str:
    """
    Formata beat_pos no padrão DJ Bar.Beat (4/4):
      0.0 -> "1.1" | 4.0 -> "2.1" | 64.0 -> "17.1" | -4.0 -> "-2.1"
    """
    if beat_pos is None or math.isnan(beat_pos):
        return "1.1"
    is_neg = beat_pos < -1e-6
    abs_beat = abs(round(float(beat_pos)))
    bars = int(abs_beat // 4) + 1
    beats = int(abs_beat % 4) + 1
    return f"{'-' if is_neg else ''}{bars}.{beats}"


def parse_bars_to_beat(bar_str: str) -> float:
    """Converte string Bar.Beat ('17.1', '-2.1') ou número simples em beat_pos."""
    if bar_str is None:
        raise ValueError("String de Bar.Beat vazia.")
    cleaned = str(bar_str).strip()
    if not cleaned:
        raise ValueError("String de Bar.Beat vazia.")
    if "." not in cleaned:
        return float(cleaned)

    is_neg = cleaned.startswith("-")
    if is_neg:
        cleaned = cleaned[1:].strip()

    parts = cleaned.split(".")
    if len(parts) != 2:
        raise ValueError(f"Formato Bar.Beat inválido: {bar_str}")

    bars = int(parts[0])
    beats = int(parts[1])
    if bars < 1 or not (1 <= beats <= 4):
        raise ValueError(f"Valores Bar.Beat fora do padrão (Bar >= 1, Beat 1..4): {bar_str}")

    total_beats = float((bars - 1) * 4 + (beats - 1))
    return -total_beats if is_neg else total_beats


def format_ms_to_timecode(ms: int, include_ms: bool = False) -> str:
    """Formata milissegundos em mm:ss.d (ou mm:ss.mmm)."""
    safe_ms = max(0, int(ms))
    total_sec, rem_ms = divmod(safe_ms, 1000)
    minutes, seconds = divmod(total_sec, 60)
    if include_ms:
        return f"{minutes:02d}:{seconds:02d}.{rem_ms:03d}"
    tenths = rem_ms // 100
    return f"{minutes:02d}:{seconds:02d}.{tenths}"
