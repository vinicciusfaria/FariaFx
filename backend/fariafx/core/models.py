"""Modelos de TimeCue, validação de ações por dispositivo e matemática de grade musical."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from ..ble.patterns import (
    BEAM_SUPPORTED_EFFECTS,
    STICK_SUPPORTED_EFFECTS,
    Pattern,
    canonicalize_effect_name,
)

ANCHOR_MODES = ("beat", "time")
CUE_TYPES = ("", "DROP", "TRANSICAO", "BUILD_BREAK", "GROOVE_INTRO")
SUPPORTED_DEVICES = ("stick", "beam")
SCENE_MODES = ("stick_campfire_pulse",)
SCENE_EXIT_MODES = ("restore", "hold_until_cue")
SCENE_STEP_BEATS_OPTIONS = (1.0, 2.0, 4.0, 8.0, 16.0)
AUTOMATION_LANES = ("global", "stick", "beam")


def validate_scene_exit_mode(exit_mode: Any) -> str:
    """Valida o comportamento do JBL Stick ao terminar uma Cena ('restore' ou 'hold_until_cue')."""
    mode = str(exit_mode or "restore").strip()
    if mode not in SCENE_EXIT_MODES:
        raise ValueError(f"exit_mode inválido: {mode!r}. Esperado {SCENE_EXIT_MODES}.")
    return mode


def validate_scene_step_beats(step_beats: Any) -> float:
    """Valida a cadência em batidas (1/4 Bar = 1, 1/2 Bar = 2, 1 Bar = 4, 2 Bars = 8, 4 Bars = 16) dentro de uma Cena."""
    if isinstance(step_beats, bool) or not isinstance(step_beats, (int, float)):
        raise ValueError(f"Cadência de cena inválida: {step_beats!r}")
    val = round(float(step_beats), 2)
    if val not in SCENE_STEP_BEATS_OPTIONS:
        raise ValueError(f"step_beats deve ser um de {SCENE_STEP_BEATS_OPTIONS} (1/4, 1/2, 1, 2 ou 4 Bars): recebido {val}")
    return val

_LEGACY_MACRO_MAP: Dict[str, Dict[str, Any]] = {
    "WARMUP": {"stick": "LOOP", "beam": "LOOP", "color": [128, 0, 255]},
    "BUILD": {"stick": "GRAVITY", "beam": "TRIM", "color": [0, 100, 255]},
    "DROP": {"stick": "GLITCH", "beam": "BOUNCE", "color": [255, 0, 0]},
    "BREAK": {"stick": "FREEZE", "beam": "FREEZE", "color": [0, 255, 100]},
    "BREAK_": {"stick": "FREEZE", "beam": "FREEZE", "color": [0, 255, 100]},
    "CALM": {"stick": "FREEZE", "beam": "LOOP", "color": [50, 0, 100]},
    "RAVE": {"stick": "NEON", "beam": "NEON", "color": [255, 0, 255]},
    "BLACKOUT": {"stick": "OFF", "beam": "OFF", "color": [0, 0, 0]},
    "FUEGO": {"stick": "CAMPFIRE", "beam": "NEON", "color": [255, 60, 0]},
    "STROBO": {"stick": "SWITCH", "beam": "SWITCH", "color": [255, 255, 255]},
    "RED": {"stick": "FREEZE", "beam": "NEON", "color": [255, 0, 0]},
    "GREEN": {"stick": "FREEZE", "beam": "NEON", "color": [0, 255, 0]},
    "BLUE": {"stick": "FREEZE", "beam": "NEON", "color": [0, 0, 255]},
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


def validate_device_action(
    device_kind: str,
    action: Dict[str, Any],
    *,
    allow_legacy: bool = False,
) -> Dict[str, Any]:
    """Valida um bloco de ação de equipamento (módulo do Rack estilo Ableton)."""
    kind = str(device_kind).lower().strip()
    if kind not in SUPPORTED_DEVICES:
        raise ValueError(f"Dispositivo não suportado nesta fase: {device_kind!r}")
    if not isinstance(action, dict):
        raise ValueError(f"Ação do dispositivo '{kind}' deve ser um objeto.")

    enabled = bool(action.get("enabled", True))
    effect = canonicalize_effect_name(str(action.get("effect", "NEON")), allow_legacy=allow_legacy)
    allowed_effects = STICK_SUPPORTED_EFFECTS if kind == "stick" else BEAM_SUPPORTED_EFFECTS
    if effect not in allowed_effects:
        if allow_legacy:
            effect = "NEON"
        else:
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


def validate_timecue_actions(
    raw_actions: Union[str, Dict[str, Any]],
    *,
    allow_legacy: bool = False,
) -> Dict[str, Dict[str, Any]]:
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
                        "stick", {"enabled": True, "effect": macro["stick"], "color": macro["color"]}, allow_legacy=True
                    ),
                    "beam": validate_device_action(
                        "beam", {"enabled": True, "effect": macro["beam"], "color": macro["color"]}, allow_legacy=True
                    ),
                }
            canon = canonicalize_effect_name(upper, allow_legacy=True)
            stick_eff = canon if canon in STICK_SUPPORTED_EFFECTS else "NEON"
            beam_eff = canon if canon in BEAM_SUPPORTED_EFFECTS else "NEON"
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
                    normalized[key] = validate_device_action(key, value, allow_legacy=allow_legacy)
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
    stick_eff = canonicalize_effect_name(str(data.get("stick", "NEON")), allow_legacy=True)
    beam_eff = canonicalize_effect_name(str(data.get("beam", "NEON")), allow_legacy=True)

    return {
        "stick": validate_device_action(
            "stick", {"enabled": True, "effect": stick_eff, "color": stick_color}, allow_legacy=True
        ),
        "beam": validate_device_action(
            "beam", {"enabled": True, "effect": beam_eff, "color": beam_color}, allow_legacy=True
        ),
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


@dataclass
class TrackScene:
    """Região de timeline com duração (start_beat -> end_beat) que dispara ações contínuas por beat."""

    id: int
    track_id: int
    start_beat: float
    end_beat: float
    start_ms: int
    end_ms: int
    label: str = "Cena"
    scene_mode: str = "stick_campfire_pulse"
    step_beats: float = 4.0
    exit_mode: str = "restore"
    enabled: bool = True
    created_at: float = 0.0
    updated_at: float = 0.0
    start_bar_label: str = field(init=False)
    end_bar_label: str = field(init=False)

    def __post_init__(self) -> None:
        self.start_bar_label = format_beat_to_bars(self.start_beat)
        self.end_bar_label = format_beat_to_bars(self.end_beat)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "track_id": self.track_id,
            "start_beat": self.start_beat,
            "end_beat": self.end_beat,
            "start_bar_label": self.start_bar_label,
            "end_bar_label": self.end_bar_label,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "start_timecode": format_ms_to_timecode(self.start_ms),
            "end_timecode": format_ms_to_timecode(self.end_ms),
            "label": self.label,
            "scene_mode": self.scene_mode,
            "step_beats": self.step_beats,
            "exit_mode": self.exit_mode,
            "enabled": self.enabled,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# --- Matemática de Grade Musical (Compatível com Plugin C++ VirtualDJ) ---


DEFAULT_DYNAMIC_BPM_THRESHOLD = 0.5


def normalize_beatgrid_markers(
    raw_markers: Optional[Iterable[Dict[str, Any]]],
    *,
    fallback_bpm: float = 0.0,
    fallback_first_beat_ms: float = 0.0,
    filter_micro_variations: bool = True,
    min_bpm_delta: float = DEFAULT_DYNAMIC_BPM_THRESHOLD,
) -> List[Dict[str, Any]]:
    """
    Normaliza marcadores de grade/BPM (VirtualDJ ou manual) para uma sequência estritamente crescente.
    Quando `filter_micro_variations=True`, descarta variações menores que `min_bpm_delta` (padrão 0,5 BPM)
    para evitar falsos positivos de BPM dinâmico em faixas de tempo fixo.
    """
    parsed: List[Dict[str, Any]] = []
    for raw in raw_markers or ():
        if not isinstance(raw, dict):
            continue
        raw_t = raw.get("time_ms", raw.get("pos_ms"))
        if raw_t is None:
            continue
        try:
            t_ms = float(raw_t)
        except (TypeError, ValueError):
            continue
        if math.isnan(t_ms) or math.isinf(t_ms):
            continue
        raw_b = raw.get("bpm", 0.0)
        try:
            b_val = float(raw_b or 0.0)
        except (TypeError, ValueError):
            b_val = 0.0
        if math.isnan(b_val) or math.isinf(b_val):
            b_val = 0.0
        item: Dict[str, Any] = {"time_ms": round(t_ms, 3), "bpm": b_val}
        if raw.get("source"):
            item["source"] = str(raw["source"]).strip()
        parsed.append(item)

    parsed.sort(key=lambda m: m["time_ms"])

    fb_bpm = float(fallback_bpm or 0.0)
    seed_bpm = next((m["bpm"] for m in parsed if m["bpm"] > 0.0), fb_bpm)
    if seed_bpm <= 0.0:
        return []

    resolved: List[Dict[str, Any]] = []
    cur_bpm = seed_bpm
    for m in parsed:
        eff_bpm = m["bpm"] if m["bpm"] > 0.0 else cur_bpm
        cur_bpm = eff_bpm
        if eff_bpm <= 0.0:
            continue
        entry: Dict[str, Any] = {"time_ms": m["time_ms"], "bpm": round(eff_bpm, 4)}
        if "source" in m:
            entry["source"] = m["source"]
        if resolved and abs(entry["time_ms"] - resolved[-1]["time_ms"]) < 15.0:
            resolved[-1] = entry
        else:
            resolved.append(entry)

    if not resolved:
        return [
            {
                "time_ms": round(float(fallback_first_beat_ms or 0.0), 3),
                "bpm": round(seed_bpm, 4),
                "beat_pos": 0.0,
            }
        ]

    accepted: List[Dict[str, Any]] = [resolved[0]]
    for cand in resolved[1:]:
        prev = accepted[-1]
        is_manual = cand.get("source") == "manual"
        if filter_micro_variations and not is_manual and abs(cand["bpm"] - prev["bpm"]) < float(min_bpm_delta):
            continue
        accepted.append(cand)

    accepted[0]["beat_pos"] = 0.0
    for idx in range(1, len(accepted)):
        prev = accepted[idx - 1]
        cur = accepted[idx]
        dt_ms = cur["time_ms"] - prev["time_ms"]
        elapsed = (dt_ms / 60000.0) * prev["bpm"]
        if elapsed <= 0.5:
            p_i = prev["beat_pos"] + max(0.01, elapsed)
        else:
            p_i = float(max(int(round(prev["beat_pos"])) + 1, int(round(prev["beat_pos"] + elapsed))))
        cur["beat_pos"] = round(p_i, 6)

    return accepted


def _build_beatgrid_pieces(markers: List[Dict[str, Any]]) -> List[Tuple[float, float, float, float]]:
    pieces: List[Tuple[float, float, float, float]] = []
    for idx in range(len(markers) - 1):
        a = markers[idx]
        b = markers[idx + 1]
        t_a = float(a["time_ms"])
        t_b = float(b["time_ms"])
        if t_b <= t_a:
            continue
        p_a = float(a["beat_pos"])
        p_b = float(b["beat_pos"])
        bpm_a = float(a["bpm"])
        if p_b - p_a <= 1.0 + 1e-9 or bpm_a <= 0.0:
            pieces.append((t_a, t_b, p_a, p_b))
            continue
        p_mid = p_b - 1.0
        t_mid = t_a + ((p_mid - p_a) * 60000.0) / bpm_a
        if t_mid <= t_a + 1e-3 or t_mid >= t_b - 1e-3:
            pieces.append((t_a, t_b, p_a, p_b))
        else:
            pieces.append((t_a, t_mid, p_a, p_mid))
            pieces.append((t_mid, t_b, p_mid, p_b))
    return pieces


def _prep_markers(
    bpm: float,
    first_beat_ms: float = 0.0,
    beatgrid: Optional[Iterable[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    if beatgrid:
        markers = normalize_beatgrid_markers(
            beatgrid,
            fallback_bpm=bpm,
            fallback_first_beat_ms=first_beat_ms,
            filter_micro_variations=False,
        )
        if markers:
            return markers
    eff_bpm = float(bpm or 0.0)
    if eff_bpm <= 0 or math.isnan(eff_bpm) or math.isinf(eff_bpm):
        raise ValueError("BPM deve ser maior que zero para conversão musical.")
    return [{"time_ms": float(first_beat_ms or 0.0), "bpm": eff_bpm, "beat_pos": 0.0}]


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


def time_ms_to_beat_track(
    time_ms: float,
    bpm: float,
    first_beat_ms: float = 0.0,
    beatgrid: Optional[Iterable[Dict[str, Any]]] = None,
) -> float:
    """Converte tempo em ms para beat_pos respeitando múltiplos marcadores de BPM dinâmico."""
    markers = _prep_markers(bpm, first_beat_ms, beatgrid)
    if len(markers) == 1:
        return time_ms_to_beat(time_ms, markers[0]["bpm"], markers[0]["time_ms"])
    t = float(time_ms)
    first = markers[0]
    if t <= first["time_ms"]:
        return float(first["beat_pos"]) + ((t - first["time_ms"]) / 60000.0) * first["bpm"]
    last = markers[-1]
    if t >= last["time_ms"]:
        return float(last["beat_pos"]) + ((t - last["time_ms"]) / 60000.0) * last["bpm"]
    for t0, t1, b0, b1 in _build_beatgrid_pieces(markers):
        if t <= t1 + 1e-9:
            ratio = (t - t0) / max(1e-6, t1 - t0)
            return b0 + ratio * (b1 - b0)
    return float(last["beat_pos"])


def beat_to_time_ms_track(
    beat_pos: float,
    bpm: float,
    first_beat_ms: float = 0.0,
    beatgrid: Optional[Iterable[Dict[str, Any]]] = None,
) -> int:
    """Converte beat_pos para milissegundos respeitando múltiplos marcadores de BPM dinâmico."""
    markers = _prep_markers(bpm, first_beat_ms, beatgrid)
    if len(markers) == 1:
        return beat_to_time_ms(beat_pos, markers[0]["bpm"], markers[0]["time_ms"])
    b = float(beat_pos)
    first = markers[0]
    if b <= first["beat_pos"]:
        return int(round(first["time_ms"] + ((b - first["beat_pos"]) * 60000.0) / first["bpm"]))
    last = markers[-1]
    if b >= last["beat_pos"]:
        return int(round(last["time_ms"] + ((b - last["beat_pos"]) * 60000.0) / last["bpm"]))
    for t0, t1, b0, b1 in _build_beatgrid_pieces(markers):
        if b <= b1 + 1e-9:
            ratio = (b - b0) / max(1e-9, b1 - b0)
            return int(round(t0 + ratio * (t1 - t0)))
    return int(round(last["time_ms"]))


def get_bpm_at_time_ms(
    time_ms: float,
    bpm: float,
    beatgrid: Optional[Iterable[Dict[str, Any]]] = None,
) -> float:
    """Retorna o BPM instantâneo ativo no instante `time_ms`."""
    if not beatgrid:
        return float(bpm or 0.0)
    markers = normalize_beatgrid_markers(beatgrid, fallback_bpm=bpm, filter_micro_variations=False)
    if not markers:
        return float(bpm or 0.0)
    t = float(time_ms)
    active_bpm = float(markers[0]["bpm"])
    for m in markers:
        if t + 1e-6 >= float(m["time_ms"]):
            active_bpm = float(m["bpm"])
        else:
            break
    return active_bpm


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
    beatgrid: Optional[Iterable[Dict[str, Any]]] = None,
) -> Tuple[float, int]:
    """Converte um clique na waveform em (beat_snapped, time_ms_snapped)."""
    raw_beat = time_ms_to_beat_track(click_time_ms, bpm, first_beat_ms, beatgrid=beatgrid)
    snapped_beat = snap_to_nearest_beat(raw_beat, subdivision=subdivision)
    snapped_ms = beat_to_time_ms_track(snapped_beat, bpm, first_beat_ms, beatgrid=beatgrid)
    return snapped_beat, max(0, snapped_ms)


def normalize_automation_points(
    raw_points: Optional[Iterable[Dict[str, Any]]],
) -> List[Dict[str, float]]:
    """
    Normaliza pontos de automação de brilho estilo Ableton Live (`beat_pos`, `value` 0..100, `curve` -1..1).
    Mantém ordenação estável por `beat_pos` e permite até 2 pontos no mesmo beat para degraus instantâneos.
    """
    parsed: List[Tuple[float, int, float, float]] = []
    for idx, raw in enumerate(raw_points or ()):
        if not isinstance(raw, dict):
            continue
        if raw.get("beat_pos") is None or raw.get("value") is None:
            raise ValueError("Cada ponto de automação deve informar beat_pos e value.")
        beat_pos = float(raw["beat_pos"])
        val = float(raw["value"])
        curve = float(raw.get("curve", 0.0) or 0.0)
        if any(math.isnan(x) or math.isinf(x) for x in (beat_pos, val, curve)):
            raise ValueError("Ponto de automação inválido (NaN/Inf).")
        beat_clean = 0.0 if abs(beat_pos) < 1e-9 else round(beat_pos, 4)
        val_clean = round(max(0.0, min(100.0, val)), 2)
        curve_clean = round(max(-1.0, min(1.0, curve)), 4)
        parsed.append((beat_clean, idx, val_clean, curve_clean))

    parsed.sort(key=lambda item: (item[0], item[1]))
    deduped: List[Dict[str, float]] = []
    for beat_clean, _idx, val_clean, curve_clean in parsed:
        if (
            deduped
            and abs(deduped[-1]["beat_pos"] - beat_clean) < 1e-4
            and abs(deduped[-1]["value"] - val_clean) < 1e-2
        ):
            deduped[-1]["curve"] = curve_clean
            continue
        if (
            len(deduped) >= 2
            and abs(deduped[-1]["beat_pos"] - beat_clean) < 1e-4
            and abs(deduped[-2]["beat_pos"] - beat_clean) < 1e-4
        ):
            deduped[-1] = {"beat_pos": beat_clean, "value": val_clean, "curve": curve_clean}
            continue
        deduped.append({"beat_pos": beat_clean, "value": val_clean, "curve": curve_clean})
    return deduped


def evaluate_brightness_automation(
    points: Optional[Iterable[Dict[str, Any]]],
    beat_pos: float,
) -> Optional[float]:
    """
    Avalia a curva de automação de brilho (0..100%) no instante `beat_pos`.
    - `curve > 0` arqueia visualmente para cima; `curve < 0` arqueia para baixo em rampas de subida ou descida.
    - Retorna None quando não há pontos configurados.
    """
    pts = list(points) if points is not None else []
    if not pts:
        return None
    if len(pts) == 1:
        return float(pts[0]["value"])
    b = float(beat_pos)
    if b <= float(pts[0]["beat_pos"]):
        return float(pts[0]["value"])
    if b >= float(pts[-1]["beat_pos"]):
        return float(pts[-1]["value"])

    for idx in range(len(pts) - 1):
        p0 = pts[idx]
        p1 = pts[idx + 1]
        b0 = float(p0["beat_pos"])
        b1 = float(p1["beat_pos"])
        v0 = float(p0["value"])
        v1 = float(p1["value"])
        if b < b0 - 1e-9:
            return v0
        if abs(b1 - b0) <= 1e-7:
            # Degrau vertical: antes de b0 já foi tratado; em b >= b1 segue após o degrau
            if b <= b1 + 1e-9:
                continue
        if b <= b1 + 1e-9:
            u = max(0.0, min(1.0, (b - b0) / max(1e-9, b1 - b0)))
            curve = max(-1.0, min(1.0, float(p0.get("curve", 0.0) or 0.0)))
            if abs(curve) < 1e-4 or abs(v1 - v0) < 1e-6:
                w = u
            else:
                direction = 1.0 if v1 >= v0 else -1.0
                exponent = math.pow(3.5, -(curve * direction))
                w = math.pow(u, exponent)
            return max(0.0, min(100.0, v0 + (v1 - v0) * w))
    return float(pts[-1]["value"])


def empty_automation_lanes() -> Dict[str, List[Dict[str, float]]]:
    """Estrutura vazia das 3 camadas de automação de brilho (Global, Stick, Beam)."""
    return {"global": [], "stick": [], "beam": []}


def normalize_automation_lanes(raw: Any) -> Dict[str, List[Dict[str, float]]]:
    """
    Normaliza as 3 camadas (`global`, `stick`, `beam`) de automação de brilho.
    Aceita lista simples legado convertendo automaticamente para a camada `global`.
    """
    if raw is None:
        return empty_automation_lanes()
    if isinstance(raw, list):
        return {
            "global": normalize_automation_points(raw),
            "stick": [],
            "beam": [],
        }
    if not isinstance(raw, dict):
        raise ValueError("Automação de brilho deve ser um objeto {global, stick, beam}.")
    unknown = set(raw.keys()) - set(AUTOMATION_LANES)
    if unknown:
        raise ValueError(f"Camadas de automação desconhecidas: {sorted(unknown)}")
    out = empty_automation_lanes()
    for lane in AUTOMATION_LANES:
        val = raw.get(lane)
        if val is not None:
            if not isinstance(val, list):
                raise ValueError(f"A camada '{lane}' deve conter uma lista de pontos.")
            out[lane] = normalize_automation_points(val)
    return out


def has_any_automation_points(lanes: Optional[Dict[str, Any]]) -> bool:
    """Indica se ao menos uma das camadas (global/stick/beam) possui pontos configurados."""
    if not isinstance(lanes, dict):
        return False
    return any(bool(lanes.get(lane)) for lane in AUTOMATION_LANES)


def evaluate_device_automation_scales(
    lanes: Optional[Dict[str, Any]],
    beat_pos: float,
) -> Dict[str, Optional[float]]:
    """
    Calcula a escala multiplicativa (0.0..1.0 ou None) para `stick` e `beam`.
    `global` multiplica por cima das curvas individuais `stick` e `beam`.
    """
    if not isinstance(lanes, dict):
        return {"stick": None, "beam": None}
    g_pts = lanes.get("global") or []
    s_pts = lanes.get("stick") or []
    b_pts = lanes.get("beam") or []

    g_val = evaluate_brightness_automation(g_pts, beat_pos) if g_pts else None
    s_val = evaluate_brightness_automation(s_pts, beat_pos) if s_pts else None
    b_val = evaluate_brightness_automation(b_pts, beat_pos) if b_pts else None

    g_factor = (g_val / 100.0) if g_val is not None else 1.0

    stick_scale: Optional[float] = None
    if g_val is not None or s_val is not None:
        s_factor = (s_val / 100.0) if s_val is not None else 1.0
        stick_scale = max(0.0, min(1.0, g_factor * s_factor))

    beam_scale: Optional[float] = None
    if g_val is not None or b_val is not None:
        b_factor = (b_val / 100.0) if b_val is not None else 1.0
        beam_scale = max(0.0, min(1.0, g_factor * b_factor))

    return {"stick": stick_scale, "beam": beam_scale}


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
