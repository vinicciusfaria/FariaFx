"""
Ingestão e pré-processamento estritamente somente-leitura para análise estrutural DSP.

Regras da pesquisa técnica aplicadas:
- Leitura exclusiva com os.O_RDONLY via open_readonly_binary (jamais toca no arquivo original).
- Decodificação float32 preservando dinâmica real (sem normalização global destrutiva).
- Verificação de correlação de fase L/R e canais Mid/Side para evitar cancelamento de fase.
- Registro explícito de metadados, pico máximo e razão de saturação/clipping.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Any

import numpy as np

from ..audio.waveform_dsp import (
    AudioDecodeError,
    MAX_SOURCE_BYTES,
    UnsupportedAudioFormatError,
)
from ..library.readonly_io import open_readonly_binary

ANALYSIS_SAMPLE_RATE = 22050
_CLIP_THRESHOLD = 0.995
_EPS = 1e-9


@dataclass(frozen=True)
class AudioViews:
    """Representações padronizadas do áudio decodificado para todas as trilhas DSP."""

    mono_safe: np.ndarray  # float32 1D protegido contra cancelamento de fase
    mid: np.ndarray  # float32 1D (L + R) / 2
    side: np.ndarray  # float32 1D (L - R) / 2 (zeros se mono)
    sample_rate: int
    duration_ms: int
    original_channels: int
    original_sample_rate: int
    peak_abs: float
    clipped_ratio: float
    lr_correlation: float
    stereo_width_ratio: float
    phase_cancellation_warning: bool

    def metadata_dict(self) -> Dict[str, Any]:
        return {
            "sample_rate": self.sample_rate,
            "original_sample_rate": self.original_sample_rate,
            "original_channels": self.original_channels,
            "duration_ms": self.duration_ms,
            "peak_abs": round(self.peak_abs, 4),
            "clipped_ratio": round(self.clipped_ratio, 6),
            "lr_correlation": round(self.lr_correlation, 4),
            "stereo_width_ratio": round(self.stereo_width_ratio, 4),
            "phase_cancellation_warning": self.phase_cancellation_warning,
        }


def make_audio_views(
    samples: np.ndarray,
    sample_rate: int,
    *,
    original_channels: int = 1,
    original_sample_rate: int = 0,
) -> AudioViews:
    """
    Constrói `AudioViews` a partir de um array float32 mono (N,) ou multicanal (N, C),
    verificando correlação estéreo e protegendo contra cancelamento de fase em L+R.
    """
    arr = np.asarray(samples, dtype=np.float32)
    if arr.size == 0:
        raise AudioDecodeError("Áudio vazio para análise estrutural.")
    arr = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=-1.0)

    if arr.ndim == 1:
        n_samples = int(arr.shape[0])
        mid = arr
        side = np.zeros(n_samples, dtype=np.float32)
        mono_safe = mid
        lr_corr = 1.0
        phase_warn = False
        stereo_width = 0.0
        peak_abs = float(np.max(np.abs(mid)))
        clipped_ratio = float(np.mean(np.abs(mid) >= _CLIP_THRESHOLD))
        orig_ch = max(1, int(original_channels))
    elif arr.ndim == 2:
        n_samples, ch = int(arr.shape[0]), int(arr.shape[1])
        orig_ch = max(ch, int(original_channels))
        if ch == 1:
            return make_audio_views(
                arr[:, 0],
                sample_rate,
                original_channels=orig_ch,
                original_sample_rate=original_sample_rate,
            )

        left = arr[:, 0]
        right = arr[:, 1]
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)

        peak_abs = float(max(np.max(np.abs(left)), np.max(np.abs(right))))
        clipped_ratio = float(np.mean((np.abs(left) >= _CLIP_THRESHOLD) | (np.abs(right) >= _CLIP_THRESHOLD)))

        # Correlação L/R apenas em amostras ativas para evitar distorção por silêncios longos
        active = (np.abs(left) + np.abs(right)) > 1e-4
        if int(np.sum(active)) >= 128:
            la = left[active] - float(np.mean(left[active]))
            ra = right[active] - float(np.mean(right[active]))
            denom = float(np.sqrt(np.sum(la * la) * np.sum(ra * ra))) + _EPS
            lr_corr = float(np.clip(np.sum(la * ra) / denom, -1.0, 1.0))
        else:
            lr_corr = 1.0

        rms_mid = float(np.sqrt(np.mean(mid * mid)))
        rms_side = float(np.sqrt(np.mean(side * side)))
        rms_lr = float(np.sqrt(0.5 * (np.mean(left * left) + np.mean(right * right))))
        stereo_width = float(rms_side / (rms_mid + rms_side + _EPS))

        # Proteção contra cancelamento de fase: se L+R perder energia crítica em relação a L/R
        phase_warn = bool((lr_corr < -0.15) or (rms_lr > 1e-4 and rms_mid < 0.45 * rms_lr))
        if phase_warn:
            # Se o sinal estiver invertido em fase (L ≈ -R), o canal Side recupera a energia integral
            mono_safe = side if rms_side >= rms_mid else left
        else:
            mono_safe = mid
    else:
        raise ValueError(f"Formato de amostras não suportado: ndim={arr.ndim}")

    duration_ms = int(round((float(n_samples) / float(sample_rate)) * 1000.0))
    return AudioViews(
        mono_safe=np.ascontiguousarray(mono_safe, dtype=np.float32),
        mid=np.ascontiguousarray(mid, dtype=np.float32),
        side=np.ascontiguousarray(side, dtype=np.float32),
        sample_rate=int(sample_rate),
        duration_ms=duration_ms,
        original_channels=orig_ch,
        original_sample_rate=int(original_sample_rate or sample_rate),
        peak_abs=peak_abs,
        clipped_ratio=clipped_ratio,
        lr_correlation=lr_corr,
        stereo_width_ratio=stereo_width,
        phase_cancellation_warning=phase_warn,
    )


def load_and_validate_audio(
    file_path: str,
    *,
    target_sr: int = ANALYSIS_SAMPLE_RATE,
) -> AudioViews:
    """
    Lê e decodifica o arquivo de áudio com O_RDONLY via miniaudio (float32, preservando estéreo).
    """
    import miniaudio

    if not file_path or not os.path.isfile(file_path):
        raise FileNotFoundError(f"Arquivo de áudio não encontrado: {file_path}")

    size = os.path.getsize(file_path)
    if size <= 0:
        raise AudioDecodeError("Arquivo de áudio está vazio (0 bytes).")
    if size > MAX_SOURCE_BYTES:
        raise AudioDecodeError(
            f"Arquivo muito grande para análise segura ({size / 1_048_576:.0f} MB > "
            f"{MAX_SOURCE_BYTES / 1_048_576:.0f} MB)."
        )

    with open_readonly_binary(file_path) as handle:
        raw_bytes = handle.read()

    # Primeiro descobre a taxa original se possível (sem tocar no disco, via decodificação nativa)
    try:
        decoded = miniaudio.decode(
            raw_bytes,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=2,  # Decodifica estéreo preservando correlação L/R e Mid/Side
            sample_rate=int(target_sr),
        )
    except miniaudio.DecodeError as exc:
        ext = os.path.splitext(file_path)[1].lower() or "(sem extensão)"
        raise UnsupportedAudioFormatError(
            f"Formato {ext} não suportado pelo decodificador local: {exc}"
        ) from exc

    flat = np.frombuffer(decoded.samples, dtype=np.float32)
    if flat.size == 0:
        raise AudioDecodeError("Áudio decodificado está vazio.")

    nch = max(1, int(decoded.nchannels))
    n_frames = flat.size // nch
    if n_frames <= 0:
        raise AudioDecodeError("Áudio decodificado sem amostras úteis.")

    trimmed = flat[: n_frames * nch]
    reshaped = trimmed.reshape((n_frames, nch)) if nch > 1 else trimmed
    return make_audio_views(
        reshaped,
        int(decoded.sample_rate),
        original_channels=nch,
        original_sample_rate=int(decoded.sample_rate),
    )
