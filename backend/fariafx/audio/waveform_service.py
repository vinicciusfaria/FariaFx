"""Orquestra o cache de Waveform HD no banco e a geração assíncrona no worker isolado."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, Optional

import numpy as np

from ..storage.database import FariaDB
from .waveform_dsp import (
    WAVEFORM_FORMAT_VERSION,
    AudioDecodeError,
    UnsupportedAudioFormatError,
    build_binary_payload,
    compute_waveform_job,
    unpack_hd_blob,
)
from .worker_pool import AnalysisWorkerPool

logger = logging.getLogger(__name__)


class WaveformService:
    """
    Garante que cada faixa tenha uma Waveform HD em cache, gerando-a fora do processo principal.
    Requisições simultâneas para a mesma faixa compartilham um único job (deduplicação).
    """

    def __init__(
        self,
        db: FariaDB,
        worker_pool: AnalysisWorkerPool,
        *,
        sample_rate: int = 22050,
        bins_per_sec: int = 100,
        overview_bins: int = 320,
    ) -> None:
        self.db = db
        self.worker_pool = worker_pool
        self.sample_rate = int(sample_rate)
        self.bins_per_sec = int(bins_per_sec)
        self.overview_bins = int(overview_bins)
        self._inflight: Dict[int, asyncio.Task] = {}
        self.jobs_started = 0

    def _is_cache_current(self, cached: Optional[Dict[str, Any]]) -> bool:
        return bool(
            cached
            and cached["version"] == WAVEFORM_FORMAT_VERSION
            and cached["bins_per_sec"] == self.bins_per_sec
            and cached["sample_rate"] == self.sample_rate
        )

    @staticmethod
    def _status(track_id: int, status: str, **extra: Any) -> Dict[str, Any]:
        return {"track_id": int(track_id), "status": status, **extra}

    def get_cached_status(self, track_id: int) -> Dict[str, Any]:
        cached = self.db.get_waveform_hd(track_id)
        if self._is_cache_current(cached):
            return self._status(
                track_id,
                "ready",
                bin_count=cached["bin_count"],
                bins_per_sec=cached["bins_per_sec"],
                duration_ms=cached["duration_ms"],
            )
        if int(track_id) in self._inflight:
            return self._status(track_id, "processing")
        return self._status(track_id, "missing")

    async def ensure_waveform(self, track_id: int, force: bool = False) -> Dict[str, Any]:
        """Retorna o status da waveform, gerando-a no worker quando necessário."""
        tid = int(track_id)
        if not force:
            cached = self.db.get_waveform_hd(tid)
            if self._is_cache_current(cached):
                return self.get_cached_status(tid)

        existing = self._inflight.get(tid)
        if existing is not None:
            return await asyncio.shield(existing)

        track = self.db.get_track(tid)
        if not track:
            return self._status(tid, "not_found", error="Faixa não encontrada.")

        file_path = track.get("file_path") or ""
        if not file_path or not os.path.isfile(file_path):
            return self._status(tid, "offline", error="Arquivo de áudio não localizado no disco.")

        task = asyncio.create_task(
            self._generate(tid, file_path, int(track.get("duration_ms") or 0), force=force)
        )
        self._inflight[tid] = task
        try:
            return await asyncio.shield(task)
        finally:
            if task.done():
                self._inflight.pop(tid, None)

    async def _generate(
        self,
        track_id: int,
        file_path: str,
        known_duration_ms: int,
        *,
        force: bool = False,
    ) -> Dict[str, Any]:
        self.jobs_started += 1
        try:
            result = await self.worker_pool.run(
                compute_waveform_job,
                file_path,
                self.sample_rate,
                self.bins_per_sec,
                self.overview_bins,
            )
        except UnsupportedAudioFormatError as exc:
            return self._status(track_id, "unsupported", error=str(exc))
        except (AudioDecodeError, OSError) as exc:
            logger.warning("Falha ao analisar áudio da faixa %s: %s", track_id, exc)
            return self._status(track_id, "error", error=str(exc))
        finally:
            self._inflight.pop(track_id, None)

        self.db.save_waveform_hd(
            track_id,
            bins_per_sec=result["bins_per_sec"],
            duration_ms=result["duration_ms"],
            sample_rate=result["sample_rate"],
            bin_count=result["bin_count"],
            hd_zlib_blob=result["hd_zlib_blob"],
            overview_blob=result["overview_blob"],
            version=result["version"],
        )
        if result["duration_ms"] > 0 and (
            known_duration_ms <= 0 or (force and abs(result["duration_ms"] - known_duration_ms) >= 500)
        ):
            self.db.update_track_grid(track_id, duration_ms=result["duration_ms"])

        return self._status(
            track_id,
            "ready",
            bin_count=result["bin_count"],
            bins_per_sec=result["bins_per_sec"],
            duration_ms=result["duration_ms"],
        )

    def load_hd_array(self, track_id: int) -> Optional[np.ndarray]:
        """Lê a matriz HD (bins x 4 uint8) do cache, sem gerar nada."""
        cached = self.db.get_waveform_hd(track_id)
        if not self._is_cache_current(cached):
            return None
        return unpack_hd_blob(cached["hd_zlib_blob"], cached["bin_count"])

    def get_hd_payload(self, track_id: int) -> Optional[bytes]:
        """Payload binário (cabeçalho + uint8) pronto para `application/octet-stream`."""
        cached = self.db.get_waveform_hd(track_id)
        if not self._is_cache_current(cached):
            return None
        data = unpack_hd_blob(cached["hd_zlib_blob"], cached["bin_count"])
        return build_binary_payload(
            bins_per_sec=cached["bins_per_sec"],
            sample_rate=cached["sample_rate"],
            duration_ms=cached["duration_ms"],
            data=data,
            version=cached["version"],
        )

    def load_ml_peaks(self, track_id: int) -> Optional[np.ndarray]:
        """
        Converte a waveform HD para o formato de features do recomendador:
        float32 (bins x 3) = [pico, grave, agudo] em 0..1.
        """
        data = self.load_hd_array(track_id)
        if data is None:
            return None
        return (data[:, [0, 1, 3]].astype(np.float32) / 255.0)
