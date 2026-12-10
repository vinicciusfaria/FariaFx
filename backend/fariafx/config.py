"""Configurações centrais e caminhos padrão do FariaFx."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "fariafx.db"
DEFAULT_FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


@dataclass(frozen=True)
class FariaFxConfig:
    """Configuração de execução do servidor e motor FariaFx."""

    host: str = "0.0.0.0"
    port: int = 8080
    udp_host: str = "127.0.0.1"
    udp_port: int = 9666
    db_path: Path = field(default_factory=lambda: DEFAULT_DB_PATH)
    frontend_dist_dir: Path = field(default_factory=lambda: DEFAULT_FRONTEND_DIST)
    engine_tick_hz: float = 50.0
    waveform_bins_per_sec: int = 100
    waveform_sample_rate: int = 22050
    waveform_overview_bins: int = 320
    worker_max_processes: int = 2

    def ensure_data_dir(self) -> None:
        """Cria a pasta do banco local se ainda não existir."""
        if str(self.db_path) != ":memory:":
            os.makedirs(self.db_path.parent, exist_ok=True)
