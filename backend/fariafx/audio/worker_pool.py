"""Pool de processos isolado e de baixa prioridade para tarefas pesadas (áudio, biblioteca, ML)."""

from __future__ import annotations

import asyncio
import functools
import logging
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def _lower_worker_priority() -> None:
    """
    Executado ao iniciar cada processo worker: reduz a prioridade de CPU para que
    análises pesadas nunca disputem tempo com o motor de iluminação ao vivo.
    """
    try:
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), _BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.nice(10)
    except Exception:  # Prioridade é otimização, não requisito funcional
        pass


class AnalysisWorkerPool:
    """Envolve um ProcessPoolExecutor (spawn) com integração asyncio."""

    def __init__(self, max_workers: int = 2) -> None:
        self.max_workers = max(1, int(max_workers))
        self._executor: Optional[ProcessPoolExecutor] = None

    @property
    def is_running(self) -> bool:
        return self._executor is not None

    def start(self) -> None:
        if self._executor is None:
            self._executor = ProcessPoolExecutor(
                max_workers=self.max_workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_lower_worker_priority,
            )

    async def run(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Executa `func` (função de nível de módulo, serializável) em um processo worker."""
        if self._executor is None:
            self.start()
        loop = asyncio.get_running_loop()
        call = functools.partial(func, *args, **kwargs)
        return await loop.run_in_executor(self._executor, call)

    def shutdown(self, wait: bool = True) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=wait, cancel_futures=True)
            self._executor = None
