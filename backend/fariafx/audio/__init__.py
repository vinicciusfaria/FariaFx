"""Análise de áudio: Waveform HD (4 bandas) e pool de processos isolado."""

from .waveform_dsp import (
    CHANNEL_NAMES,
    WAVEFORM_FORMAT_VERSION,
    AudioDecodeError,
    UnsupportedAudioFormatError,
    WaveformHD,
    build_binary_payload,
    compute_waveform_from_file,
    compute_waveform_job,
    parse_binary_payload,
    unpack_hd_blob,
)
from .waveform_service import WaveformService
from .worker_pool import AnalysisWorkerPool

__all__ = [
    "AnalysisWorkerPool",
    "AudioDecodeError",
    "CHANNEL_NAMES",
    "UnsupportedAudioFormatError",
    "WAVEFORM_FORMAT_VERSION",
    "WaveformHD",
    "WaveformService",
    "build_binary_payload",
    "compute_waveform_from_file",
    "compute_waveform_job",
    "parse_binary_payload",
    "unpack_hd_blob",
]
