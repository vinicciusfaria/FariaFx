"""
Serviço assíncrono de Análise Estrutural DSP para o Modo Studio.

Executa todo o processamento de sinal DENTRO do AnalysisWorkerPool (processo separado
com prioridade baixa), deduplica requisições concorrentes, persiste a estrutura versionada
no SQLite e gera sugestões editáveis de TimeCues.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional

from ..audio.waveform_dsp import AudioDecodeError, UnsupportedAudioFormatError
from ..audio.worker_pool import AnalysisWorkerPool
from ..storage.database import FariaDB
from .ingest import ANALYSIS_SAMPLE_RATE, load_and_validate_audio
from .structure import ANALYSIS_VERSION, StructureAnalysisResult, analyze_structure_from_views
from .suggester import generate_suggestions_from_structure

logger = logging.getLogger(__name__)


def analyze_track_structure_job(
    file_path: str,
    prior_bpm: float = 0.0,
    prior_first_beat_ms: float = 0.0,
    target_sr: int = ANALYSIS_SAMPLE_RATE,
) -> Dict[str, Any]:
    """
    Ponto de entrada serializável executado DENTRO do processo worker (spawn).
    Retorna apenas tipos simples (dict/list/float/int/str).
    """
    t0 = time.perf_counter()
    views = load_and_validate_audio(file_path, target_sr=int(target_sr))
    result: StructureAnalysisResult = analyze_structure_from_views(
        views,
        prior_bpm=float(prior_bpm or 0.0),
        prior_first_beat_ms=float(prior_first_beat_ms or 0.0),
    )
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
    payload = result.to_dict()
    payload["elapsed_ms"] = elapsed_ms
    return payload


class StructureAnalysisService:
    """Coordena cache versionado, worker isolado e sugestões DSP no Modo Studio."""

    def __init__(
        self,
        db: FariaDB,
        worker_pool: AnalysisWorkerPool,
        *,
        sample_rate: int = ANALYSIS_SAMPLE_RATE,
    ) -> None:
        self.db = db
        self.worker_pool = worker_pool
        self.sample_rate = int(sample_rate)
        self._inflight: Dict[int, asyncio.Task[Dict[str, Any]]] = {}

    def get_cached_structure(self, track_id: int) -> Optional[Dict[str, Any]]:
        return self.db.get_track_structure(track_id)

    async def analyze_track(
        self,
        track_id: int,
        *,
        force: bool = False,
        generate_suggestions: bool = True,
        max_suggestions: int = 10,
    ) -> Dict[str, Any]:
        """Analisa a estrutura musical de uma faixa no worker pool e opcionalmente gera sugestões."""
        tid = int(track_id)
        track = self.db.get_track(tid)
        if not track:
            raise ValueError(f"Faixa {tid} não encontrada.")

        file_path = str(track.get("file_path") or "")
        if not file_path or not os.path.isfile(file_path):
            raise FileNotFoundError(
                "Arquivo de áudio offline ou não encontrado. Conecte a unidade da faixa ou clique em Localizar."
            )

        bpm = float(track.get("bpm") or 0.0)
        fb_ms = float(track.get("first_beat_ms") or 0.0)

        cached = None if force else self.db.get_track_structure(tid)
        cache_matches = (
            cached is not None
            and cached.get("analysis_version") == ANALYSIS_VERSION
            and abs(float(cached.get("bpm_used") or 0.0) - bpm) < 0.05
            and abs(float(cached.get("first_beat_ms_used") or 0.0) - fb_ms) < 5.0
        )

        if cache_matches and cached is not None:
            structure_dict = cached
            from_cache = True
        else:
            task = self._inflight.get(tid)
            if task is None or task.done():
                task = asyncio.create_task(
                    self._compute_and_store(tid, file_path, bpm, fb_ms)
                )
                self._inflight[tid] = task
            try:
                structure_dict = await task
                from_cache = False
            finally:
                if self._inflight.get(tid) is task and task.done():
                    self._inflight.pop(tid, None)

        suggestions: List[Dict[str, Any]] = []
        if generate_suggestions:
            existing_cues = self.db.get_timecues(tid)
            existing_beats = [c.beat_pos for c in existing_cues]
            # Reconstrói objetos leves a partir do dicionário serializado para gerar sugestões
            sug_payloads = self._build_suggestions_from_dict(
                structure_dict,
                existing_beats=existing_beats,
                max_suggestions=max_suggestions,
            )
            suggestions = self.db.save_suggestions(
                tid,
                sug_payloads,
                model_version=ANALYSIS_VERSION,
            )
        else:
            suggestions = self.db.get_suggestions(tid, include_resolved=False)

        return {
            "track_id": tid,
            "mode": "dsp",
            "analysis_version": ANALYSIS_VERSION,
            "from_cache": from_cache,
            "structure": structure_dict,
            "suggestions": suggestions,
        }

    async def _compute_and_store(
        self,
        track_id: int,
        file_path: str,
        bpm: float,
        first_beat_ms: float,
    ) -> Dict[str, Any]:
        try:
            payload = await self.worker_pool.run(
                analyze_track_structure_job,
                file_path,
                bpm,
                first_beat_ms,
                self.sample_rate,
            )
        except (UnsupportedAudioFormatError, AudioDecodeError, FileNotFoundError):
            raise
        except Exception as exc:
            logger.exception("Erro inesperado analisando estrutura da faixa %s", track_id)
            raise RuntimeError(f"Falha na análise DSP: {exc}") from exc

        self.db.save_track_structure(
            track_id,
            analysis_version=str(payload["analysis_version"]),
            bpm_used=bpm,
            first_beat_ms_used=first_beat_ms,
            tempo=payload["tempo"],
            segments=payload["segments"],
            events=payload["events"],
            diagnostics=payload["diagnostics"],
        )

        # Atualiza duração se ainda não conhecida
        if int(payload.get("duration_ms") or 0) > 0:
            t = self.db.get_track(track_id)
            if t and int(t.get("duration_ms") or 0) <= 0:
                self.db.update_track_grid(track_id, duration_ms=int(payload["duration_ms"]))

        stored = self.db.get_track_structure(track_id)
        return stored if stored is not None else payload

    @staticmethod
    def _build_suggestions_from_dict(
        structure_dict: Dict[str, Any],
        *,
        existing_beats: List[float],
        max_suggestions: int,
    ) -> List[Dict[str, Any]]:
        from .rhythm import TempoInfo
        from .structure import StructuralEvent, StructuralSegment

        t_raw = structure_dict.get("tempo") or {}
        tempo = TempoInfo(
            bpm=float(t_raw.get("bpm") or 128.0),
            first_beat_ms=float(t_raw.get("first_beat_ms") or 0.0),
            meter=str(t_raw.get("meter") or "4/4"),
            confidence=float(t_raw.get("confidence") or 0.5),
            source=str(t_raw.get("source") or "dsp_estimated"),
            candidates_bpm=[float(c) for c in (t_raw.get("candidates_bpm") or [])],
            half_double_warning=bool(t_raw.get("half_double_warning", False)),
        )
        segments = [
            StructuralSegment(
                index=int(s.get("index", idx)),
                label=str(s.get("label", "core")),
                source_label=s.get("source_label"),
                start_s=float(s.get("start", 0.0)),
                end_s=float(s.get("end", 0.0)),
                start_beat=float(s.get("start_beat", 0.0)),
                end_beat=float(s.get("end_beat", 0.0)),
                start_bar_idx=0,
                end_bar_idx=0,
                confidence=float(s.get("confidence", 0.5)),
                is_ambiguous=bool(s.get("is_ambiguous", False)),
                mean_energy=float(s.get("mean_energy", 0.5)),
                mean_tension=float(s.get("mean_tension", 0.5)),
            )
            for idx, s in enumerate(structure_dict.get("segments") or [])
        ]
        events = [
            StructuralEvent(
                event_type=str(e.get("type", "drop_onset")),
                time_s=float(e.get("time", 0.0)),
                time_ms=int(e.get("time_ms", round(float(e.get("time", 0.0)) * 1000.0))),
                acoustic_time_ms=int(e.get("acoustic_time_ms", e.get("time_ms", 0))),
                beat_pos=float(e.get("beat_pos", 0.0)),
                bar_label=str(e.get("bar_label", "1.1")),
                downbeat_offset_ms=float(e.get("downbeat_offset_ms", 0.0)),
                confidence=float(e.get("confidence", 0.5)),
                is_ambiguous=bool(e.get("is_ambiguous", False)),
                segment_index=int(e.get("segment_index", 0)),
                evidence=str(e.get("evidence", "")),
                metrics={str(k): float(v) for k, v in (e.get("metrics") or {}).items()},
            )
            for e in (structure_dict.get("events") or [])
        ]
        struct_obj = StructureAnalysisResult(
            analysis_version=str(structure_dict.get("analysis_version") or ANALYSIS_VERSION),
            tempo=tempo,
            duration_ms=int(structure_dict.get("duration_ms") or 0),
            segments=segments,
            events=events,
            diagnostics=dict(structure_dict.get("diagnostics") or {}),
        )
        return generate_suggestions_from_structure(
            struct_obj,
            existing_beats=existing_beats,
            max_suggestions=max_suggestions,
        )
