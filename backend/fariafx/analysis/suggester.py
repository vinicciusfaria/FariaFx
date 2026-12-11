"""
Conversor da Estrutura Musical DSP em Sugestões de TimeCues editáveis.

Mapeia eventos estruturais (`drop_onset`, `pre_drop_break`, `buildup_start`,
`breakdown_start`, `cooldown_start`, `outro_start`) para ações iniciais válidas
de JBL PartyLight Stick e Beam — todas totalmente editáveis pelo DJ no Rack do
Modo Studio antes de serem aceitas como TimeCues definitivos.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..ble.patterns import EFFECT_LABELS_PT
from ..core.models import format_beat_to_bars, validate_timecue_actions
from .structure import StructureAnalysisResult, StructuralEvent, StructuralSegment

# Perfis base por tipo de evento (padronizados com JBL One; refinados dinamicamente pelas métricas DSP)
DEFAULT_EVENT_PROFILES: Dict[str, Dict[str, Any]] = {
    "drop_onset": {
        "cue_type": "DROP",
        "label_prefix": "Drop",
        "priority": 100,
        "stick_effect": "GLITCH",
        "beam_effect": "BOUNCE",
        "color": [144, 12, 229],  # Destaque #900CE5
    },
    "pre_drop_break": {
        "cue_type": "TRANSICAO",
        "label_prefix": "Virada Pré-Drop",
        "priority": 82,
        "stick_effect": "SWITCH",
        "beam_effect": "SWITCH",
        "color": [255, 255, 255],
    },
    "buildup_start": {
        "cue_type": "BUILDUP",
        "label_prefix": "Buildup",
        "priority": 85,
        "stick_effect": "GRAVITY",
        "beam_effect": "TRIM",
        "color": [0, 212, 255],
    },
    "breakdown_start": {
        "cue_type": "BREAKDOWN",
        "label_prefix": "Breakdown",
        "priority": 88,
        "stick_effect": "FREEZE",
        "beam_effect": "FREEZE",
        "color": [32, 96, 255],
    },
    "cooldown_start": {
        "cue_type": "COOLDOWN",
        "label_prefix": "Cooldown",
        "priority": 64,
        "stick_effect": "LOOP",
        "beam_effect": "TRIM",
        "color": [166, 44, 247],
    },
    "outro_start": {
        "cue_type": "OUTRO",
        "label_prefix": "Outro",
        "priority": 58,
        "stick_effect": "FREEZE",
        "beam_effect": "FREEZE",
        "color": [0, 184, 255],
    },
}


def _select_contextual_profile(
    ev: StructuralEvent,
    segment: Optional[StructuralSegment],
    base_profile: Dict[str, Any],
    *,
    occurrence_index: int,
    last_drop_stick: Optional[str],
) -> Tuple[Dict[str, Any], str]:
    """
    Escolhe efeitos coerentes de Stick e Beam cruzando métricas acústicas do DSP
    com o comportamento físico documentado das duas luminárias (todas opções editáveis por cor).
    """
    chosen = dict(base_profile)
    metrics = ev.metrics or {}
    seg_energy = float(segment.mean_energy) if segment is not None else 0.5
    seg_tension = float(segment.mean_tension) if segment is not None else float(metrics.get("mean_tension", 0.5))

    et = ev.event_type
    hw_note = ""

    if et == "drop_onset":
        d_low_db = float(metrics.get("delta_low_db", 0.0))
        d_kick = float(metrics.get("delta_kick_4b", 0.0))
        d_low = float(metrics.get("delta_low_4b", 0.0))
        novelty = float(metrics.get("novelty", 0.0))
        heavy_impact = d_low_db >= 5.2 or d_kick >= 0.26 or (d_low >= 0.25 and seg_energy >= 0.62)

        if heavy_impact:
            if last_drop_stick != "GLITCH" and (occurrence_index == 1 or d_low_db >= 6.5):
                chosen.update({"stick_effect": "GLITCH", "beam_effect": "BOUNCE", "color": [144, 12, 229]})
                hw_note = "impacto grave -> Stick Falha (strobo) + Beam Salto (branca ativa)"
            elif last_drop_stick != "LIGHTNING" and (novelty >= 0.55 or d_kick >= 0.30):
                chosen.update({"stick_effect": "LIGHTNING", "beam_effect": "BOUNCE", "color": [255, 30, 86]})
                hw_note = "pico percussivo -> Stick Relâmpago + Beam Salto"
            else:
                chosen.update({"stick_effect": "BOUNCE", "beam_effect": "BOUNCE", "color": [255, 85, 0]})
                hw_note = "groove forte -> Stick Salto + Beam Salto"
        else:
            if last_drop_stick != "NEON" or occurrence_index % 2 == 0:
                chosen.update({"stick_effect": "NEON", "beam_effect": "NEON", "color": [217, 38, 255]})
                hw_note = "drop melódico -> Neon em ambos (Beam pisca multicolorido)"
            else:
                chosen.update({"stick_effect": "BOUNCE", "beam_effect": "NEON", "color": [0, 212, 255]})
                hw_note = "drop fluido -> Stick Salto + Beam Neon"

    elif et == "pre_drop_break":
        dip = float(metrics.get("pre_bar_dip", 0.0))
        onset_high = float(metrics.get("onset_high_rel", 0.0))
        if dip < 0.30 and onset_high >= 0.65:
            chosen.update({"stick_effect": "TRIM", "beam_effect": "SWITCH", "color": [220, 240, 255]})
            hw_note = "virada rítmica -> Stick Ajuste + Beam Mudança (só branca)"
        else:
            chosen.update({"stick_effect": "SWITCH", "beam_effect": "SWITCH", "color": [255, 255, 255]})
            hw_note = "tensão pré-drop -> Beam Mudança só na luz branca"

    elif et == "buildup_start":
        tension = max(seg_tension, float(metrics.get("mean_tension", 0.5)))
        if tension >= 0.55 or occurrence_index % 2 == 1:
            chosen.update({"stick_effect": "GRAVITY", "beam_effect": "TRIM", "color": [0, 212, 255]})
            hw_note = "subida de tensão -> Stick Gravidade (c/ branco) + Beam Ajuste sem estourar"
        else:
            chosen.update({"stick_effect": "TRIM", "beam_effect": "LOOP", "color": [123, 44, 191]})
            hw_note = "construção rítmica -> Stick Ajuste (pinça 2->4) + Beam Repetição"

    elif et == "breakdown_start":
        energy = float(metrics.get("mean_energy", seg_energy))
        if energy <= 0.38:
            chosen.update({"stick_effect": "FREEZE", "beam_effect": "FREEZE", "color": [32, 96, 255]})
            hw_note = "respiro calmo -> Congelar sólido sem reação"
        else:
            chosen.update({"stick_effect": "LOOP", "beam_effect": "TRIM", "color": [58, 134, 255]})
            hw_note = "breakdown melódico -> Stick Repetição + Beam Ajuste (sem branca)"

    elif et == "cooldown_start":
        energy = float(metrics.get("mean_energy", seg_energy))
        if energy <= 0.36:
            chosen.update({"stick_effect": "FREEZE", "beam_effect": "FREEZE", "color": [144, 12, 229]})
        else:
            chosen.update({"stick_effect": "LOOP", "beam_effect": "TRIM", "color": [166, 44, 247]})
        hw_note = "redução gradual após drop"

    elif et == "outro_start":
        energy = float(metrics.get("mean_energy", seg_energy))
        if energy <= 0.35:
            chosen.update({"stick_effect": "FREEZE", "beam_effect": "FREEZE", "color": [0, 150, 255]})
        else:
            chosen.update({"stick_effect": "LOOP", "beam_effect": "TRIM", "color": [0, 184, 255]})
        hw_note = "encerramento suave da faixa"

    return chosen, hw_note


def _build_default_actions(profile: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    color = list(profile["color"])
    return validate_timecue_actions(
        {
            "stick": {
                "enabled": True,
                "effect": profile["stick_effect"],
                "color": color,
                "brightness": None,
                "speed": None,
                "backlight": None,
            },
            "beam": {
                "enabled": True,
                "effect": profile["beam_effect"],
                "color": list(color),
                "brightness": None,
                "speed": None,
            },
        }
    )


def generate_suggestions_from_structure(
    structure: StructureAnalysisResult,
    *,
    existing_beats: Iterable[float] = (),
    max_suggestions: int = 10,
) -> List[Dict[str, Any]]:
    """
    Seleciona e formata até `max_suggestions` sugestões de TimeCue limpas e musicais
    a partir dos eventos estruturais detectados por DSP.
    """
    existing = [float(b) for b in existing_beats]
    ranked: List[Tuple[float, StructuralEvent, Dict[str, Any]]] = []

    for ev in structure.events:
        profile = DEFAULT_EVENT_PROFILES.get(ev.event_type)
        if not profile:
            continue
        # Evita sugerir em cima de um TimeCue manual já existente (±1.5 beats)
        if any(abs(ev.beat_pos - eb) <= 1.5 for eb in existing):
            continue
        rank_score = float(profile["priority"]) * (0.45 + 0.55 * ev.confidence)
        ranked.append((rank_score, ev, profile))

    ranked.sort(key=lambda item: item[0], reverse=True)

    selected: List[Tuple[StructuralEvent, Dict[str, Any]]] = []
    for _score, ev, profile in ranked:
        # Permite pareamento intencional de pre_drop_break 1 beat antes de drop_onset
        conflict = False
        for sel_ev, _ in selected:
            dist = abs(ev.beat_pos - sel_ev.beat_pos)
            paired_pre_drop = (
                {ev.event_type, sel_ev.event_type} == {"drop_onset", "pre_drop_break"}
                and 0.5 <= dist <= 4.0
            )
            if not paired_pre_drop and dist < 3.5:
                conflict = True
                break
        if conflict:
            continue
        selected.append((ev, profile))
        if len(selected) >= max_suggestions:
            break

    # Ordena cronologicamente para numeração limpa (Drop 1, Drop 2, Breakdown 1, ...)
    selected.sort(key=lambda item: (item[0].time_ms, item[0].beat_pos))

    counters: Dict[str, int] = {}
    last_drop_stick: Optional[str] = None
    suggestions: List[Dict[str, Any]] = []
    for ev, base_profile in selected:
        et = ev.event_type
        counters[et] = counters.get(et, 0) + 1
        idx_num = counters[et]
        segment = (
            structure.segments[ev.segment_index]
            if 0 <= ev.segment_index < len(structure.segments)
            else None
        )
        profile, hw_note = _select_contextual_profile(
            ev,
            segment,
            base_profile,
            occurrence_index=idx_num,
            last_drop_stick=last_drop_stick,
        )
        if et == "drop_onset":
            last_drop_stick = str(profile["stick_effect"])

        base_lbl = str(profile["label_prefix"])
        label = f"{base_lbl} {idx_num}" if et in ("drop_onset", "buildup_start", "breakdown_start") else base_lbl

        s_lbl = EFFECT_LABELS_PT.get(str(profile["stick_effect"]), str(profile["stick_effect"]))
        b_lbl = EFFECT_LABELS_PT.get(str(profile["beam_effect"]), str(profile["beam_effect"]))
        reason = ev.evidence
        if hw_note:
            reason = f"{reason} ({hw_note}: Stick {s_lbl} / Beam {b_lbl})" if reason else f"{hw_note}: Stick {s_lbl} / Beam {b_lbl}"
        if ev.is_ambiguous:
            reason = f"[Baixa confiança] {reason}"
        if abs(ev.downbeat_offset_ms) > 130.0:
            reason = f"{reason} (deslocado {ev.downbeat_offset_ms:+.0f} ms da grade)"

        suggestions.append(
            {
                "beat_pos": round(float(ev.beat_pos), 2),
                "bar_label": format_beat_to_bars(ev.beat_pos),
                "time_ms": int(ev.time_ms),
                "label": label,
                "cue_type": str(profile["cue_type"]),
                "event_type": ev.event_type,
                "actions": _build_default_actions(profile),
                "confidence": round(float(ev.confidence), 3),
                "downbeat_offset_ms": round(float(ev.downbeat_offset_ms), 1),
                "is_ambiguous": bool(ev.is_ambiguous),
                "reason": reason,
                "features": {
                    **{k: round(float(v), 3) for k, v in ev.metrics.items()},
                    "acoustic_time_ms": int(ev.acoustic_time_ms),
                    "segment_index": int(ev.segment_index),
                },
            }
        )

    return suggestions
