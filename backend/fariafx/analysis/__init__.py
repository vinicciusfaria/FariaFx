"""Análise estrutural de músicas eletrônicas baseada em DSP / MIR (Modo Studio)."""

from .evaluator import evaluate_database_tracks, match_events_within_tolerance
from .features import BAND_NAMES, FrameFeatures, SIX_BANDS_HZ, extract_multiresolution_features
from .ingest import ANALYSIS_SAMPLE_RATE, AudioViews, load_and_validate_audio, make_audio_views
from .rhythm import BarFeatures, TempoInfo, aggregate_by_bar, resolve_tempo_grid
from .segmentation import DEFAULT_SSM_WEIGHTS, SegmentationResult, compute_segmentation
from .service import StructureAnalysisService, analyze_track_structure_job
from .structure import (
    ANALYSIS_VERSION,
    SEGMENT_LABELS,
    StructureAnalysisResult,
    StructuralEvent,
    StructuralSegment,
    analyze_structure_from_views,
)
from .suggester import DEFAULT_EVENT_PROFILES, generate_suggestions_from_structure

__all__ = [
    "ANALYSIS_SAMPLE_RATE",
    "ANALYSIS_VERSION",
    "AudioViews",
    "BAND_NAMES",
    "BarFeatures",
    "DEFAULT_EVENT_PROFILES",
    "DEFAULT_SSM_WEIGHTS",
    "FrameFeatures",
    "SEGMENT_LABELS",
    "SIX_BANDS_HZ",
    "SegmentationResult",
    "StructuralEvent",
    "StructuralSegment",
    "StructureAnalysisResult",
    "StructureAnalysisService",
    "TempoInfo",
    "aggregate_by_bar",
    "analyze_structure_from_views",
    "analyze_track_structure_job",
    "compute_segmentation",
    "evaluate_database_tracks",
    "extract_multiresolution_features",
    "generate_suggestions_from_structure",
    "load_and_validate_audio",
    "make_audio_views",
    "match_events_within_tolerance",
    "resolve_tempo_grid",
]
