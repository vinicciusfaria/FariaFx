"""Exceções específicas da camada BLE JBL PartyLight."""


class FariaBleError(Exception):
    """Exceção base para erros de comunicação e protocolo BLE."""


class BleConnectionError(FariaBleError):
    """Erro ao conectar ou manter conexão BLE com uma luminária."""


class BleProtocolError(FariaBleError):
    """Erro ao montar ou decodificar pacotes binários GATT 0xAA."""


class ForbiddenCommandError(BleProtocolError):
    """Bloqueio de segurança para comandos proibidos (ex.: DFU/OTA 0x25..0x2A)."""


class UnsupportedFeatureError(FariaBleError):
    """Recurso ou efeito não suportado pelo modelo físico da luminária."""


class InvalidValueError(FariaBleError):
    """Parâmetro fora dos limites válidos do protocolo (RGB, brilho, velocidade)."""
