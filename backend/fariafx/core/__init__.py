"""Núcleo de domínio, modelos TimeCue, motor 50Hz e telemetria VirtualDJ."""

from .controller import LOOK_DEFINITIONS, ControllerState
from .engine import FariaEngine
from .models import (
    ANCHOR_MODES,
    CUE_TYPES,
    TimeCue,
    beat_to_time_ms,
    build_timecue_actions_json,
    click_time_to_snapped_beat,
    format_beat_to_bars,
    format_ms_to_timecode,
    parse_bars_to_beat,
    snap_to_nearest_beat,
    time_ms_to_beat,
    validate_device_action,
    validate_rgb,
    validate_timecue_actions,
)
from .playback import PlaybackSource, VDJUDPProtocol, VirtualDJSource

__all__ = [
    "ANCHOR_MODES",
    "CUE_TYPES",
    "ControllerState",
    "FariaEngine",
    "LOOK_DEFINITIONS",
    "PlaybackSource",
    "TimeCue",
    "VDJUDPProtocol",
    "VirtualDJSource",
    "beat_to_time_ms",
    "build_timecue_actions_json",
    "click_time_to_snapped_beat",
    "format_beat_to_bars",
    "format_ms_to_timecode",
    "parse_bars_to_beat",
    "snap_to_nearest_beat",
    "time_ms_to_beat",
    "validate_device_action",
    "validate_rgb",
    "validate_timecue_actions",
]
