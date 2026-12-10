"""Primitivas de E/S estritamente somente-leitura para arquivos de terceiros (VirtualDJ, áudio)."""

from __future__ import annotations

import os
import re
from typing import BinaryIO

AUDIO_EXTENSIONS = frozenset(
    {".mp3", ".wav", ".flac", ".aif", ".aiff", ".m4a", ".mp4", ".ogg", ".opus", ".webm"}
)


class ReadOnlyViolationError(PermissionError):
    """Levantada se algum código tentar operação de escrita em arquivos protegidos."""


def open_readonly_binary(file_path: str) -> BinaryIO:
    """
    Abre um arquivo com flags de sistema O_RDONLY (| O_BINARY no Windows).
    Garante que o arquivo não pode ser criado, truncado nem escrito por este descritor.
    """
    if not file_path or not isinstance(file_path, str):
        raise FileNotFoundError(f"Caminho inválido: {file_path!r}")
    abs_path = os.path.abspath(file_path)
    if not os.path.isfile(abs_path):
        raise FileNotFoundError(f"Arquivo não encontrado: {abs_path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    fd = os.open(abs_path, flags)
    return os.fdopen(fd, "rb")


def normalize_track_stem(filename: str) -> str:
    """
    Normaliza o nome de uma faixa para casar cópias entre pen drive e disco local
    (remove extensão, prefixos Camelot/BPM, numeração inicial, ' - Copia' e espaços extras).
    """
    if not filename:
        return ""
    base = os.path.basename(filename.replace("/", "\\"))
    base = base.split("\\")[-1]
    stem, ext = os.path.splitext(base)
    if ext.lower() not in AUDIO_EXTENSIONS:
        stem = base
    stem = stem.lower().strip()
    stem = re.sub(r"^\[[^\]]+\]\s*", "", stem)
    stem = re.sub(r"^(?:\d{1,2}-\d{1,2}|\d{1,3})\s*(?:[\.\-_]\s*)+", "", stem)
    stem = re.sub(r"\s*-\s*copia$", "", stem)
    stem = re.sub(r"[\s_]+", " ", stem).strip()
    return stem


def read_text_readonly(file_path: str) -> str:
    """Lê um arquivo de texto (playlist) em O_RDONLY, tentando UTF-8 e depois CP1252."""
    with open_readonly_binary(file_path) as handle:
        raw = handle.read()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
