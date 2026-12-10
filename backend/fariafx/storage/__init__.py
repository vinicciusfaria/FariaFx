"""Camada de persistência SQLite (WAL) e migração segura do banco anterior."""

from .database import FariaDB
from .legacy_importer import ImportReport, import_legacy_jbl_db

__all__ = ["FariaDB", "ImportReport", "import_legacy_jbl_db"]
