"""Fontes de telemetria de reprodução (VirtualDJ UDP 30 FPS + modo simulador isolado)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable, Dict, Optional

from .models import format_beat_to_bars

logger = logging.getLogger(__name__)

SyncCallback = Callable[[], Awaitable[None]]


class PlaybackSource(ABC):
    """Contrato desacoplado para fontes de telemetria de DJ (VirtualDJ hoje, Rekordbox no futuro)."""

    @abstractmethod
    def get_current_track(self) -> str:
        """Retorna o nome do arquivo da faixa no Master Deck."""

    @abstractmethod
    def get_position_ms(self) -> int:
        """Retorna a posição atual de reprodução em milissegundos."""

    @abstractmethod
    def get_position_beats(self) -> float:
        """Retorna a posição musical contínua em batidas (suporta valores negativos antes do Bar 1.1)."""

    @abstractmethod
    def is_playing(self) -> bool:
        """Retorna True se o deck ativo estiver tocando."""

    @abstractmethod
    def get_bpm(self) -> float:
        """Retorna o BPM efetivo atual (já incluindo pitch)."""


class VirtualDJSource(PlaybackSource):
    """
    Receptor UDP não-bloqueante compatível com o plugin C++ FariaFX.dll (127.0.0.1:9666).

    Correção arquitetural sobre o protótipo:
    - Separa explicitamente o modo real (`vdj_live`) do modo `simulator`.
    - Quando o VirtualDJ fecha ou para de enviar pacotes UDP (>2.5s), o relógio congela e
      `is_playing()` retorna False, eliminando o antigo bug de "Runaway Mock".
    """

    UDP_LIVE_TIMEOUT_SEC = 2.5
    DECK_ALIVE_TIMEOUT_SEC = 3.0

    def __init__(self) -> None:
        self.mode: str = "vdj_live"  # "vdj_live" ou "simulator"
        self._filename: str = ""
        self._position_ms: int = 0
        self._beat_pos: float = 0.0
        self._playing: bool = False
        self.bpm: float = 0.0
        self.pitch: float = 0.0
        self.length_ms: int = 0
        self.bass_cut: bool = False
        self.on_sync_callback: Optional[SyncCallback] = None

        self.decks: Dict[int, Dict[str, Any]] = {
            1: self._empty_deck(),
            2: self._empty_deck(),
        }
        self.current_master_deck: int = 1
        self.crossfader: float = 0.5
        self.eq_low: Dict[int, float] = {1: 0.5, 2: 0.5}

        self._last_udp_mono: float = 0.0
        self._sim_anchor_mono: float = 0.0
        self._last_sync_mono: float = 0.0
        self.transport: Optional[asyncio.DatagramTransport] = None

    @staticmethod
    def _empty_deck() -> Dict[str, Any]:
        return {
            "track": "",
            "pos_ms": 0,
            "beat_pos": 0.0,
            "playing": False,
            "bpm": 0.0,
            "pitch": 0.0,
            "length_ms": 0,
            "vol": 1.0,
            "last_update": 0.0,
        }

    @property
    def vdj_live(self) -> bool:
        if self._last_udp_mono <= 0.0:
            return False
        return (time.monotonic() - self._last_udp_mono) < self.UDP_LIVE_TIMEOUT_SEC

    async def start_udp_server(self, host: str = "127.0.0.1", port: int = 9666) -> None:
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(
            lambda: VDJUDPProtocol(self),
            local_addr=(host, port),
        )
        logger.info("Receptor UDP VirtualDJ ativo em %s:%s", host, port)

    def stop_udp_server(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None

    def update_from_udp(
        self,
        track_path: str,
        pos_ms: int,
        playing: bool,
        bpm: float = 0.0,
        length_ms: int = 0,
        deck: int = 1,
        vol: float = 0.0,
        cross_result: float = 1.0,
        pitch: float = 0.0,
        eq_low_1: float = 0.5,
        eq_low_2: float = 0.5,
        hr1: int = 0,
        hr2: int = 0,
        filter_1: float = 0.5,
        filter_2: float = 0.5,
        beat_pos: Optional[float] = 0.0,
        vol_1: Optional[float] = None,
        vol_2: Optional[float] = None,
        master_deck: Optional[int] = None,
    ) -> None:
        # Ao receber telemetria real, sai automaticamente do simulador
        self.mode = "vdj_live"
        basename = os.path.basename(track_path.replace("/", "\\")) if track_path else ""
        if beat_pos is None:
            beat_pos = ((pos_ms / 60000.0) * bpm) if (pos_ms > 0 and bpm > 0) else 0.0

        now = time.monotonic()
        needs_sync = False

        self.crossfader = float(cross_result)
        self.eq_low[1] = float(eq_low_1)
        self.eq_low[2] = float(eq_low_2)

        deck_idx = deck
        if deck not in (1, 2):
            if basename and basename == self.decks[1]["track"]:
                deck_idx = 1
            elif basename and basename == self.decks[2]["track"]:
                deck_idx = 2
            elif vol_1 is not None and vol_2 is not None and abs(vol - vol_1) < 0.01 and abs(vol - vol_2) > 0.01:
                deck_idx = 1
            elif vol_1 is not None and vol_2 is not None and abs(vol - vol_2) < 0.01 and abs(vol - vol_1) > 0.01:
                deck_idx = 2
            elif not self.decks[1]["track"]:
                deck_idx = 1
            elif not self.decks[2]["track"]:
                deck_idx = 2
            else:
                candidate = master_deck if master_deck in (1, 2) else self.current_master_deck
                other = 2 if candidate == 1 else 1
                cand = self.decks[candidate]
                cand_alive = (now - cand["last_update"]) < self.DECK_ALIVE_TIMEOUT_SEC
                # Nunca sobrescreve um deck ativo tocando outra faixa com pacote ambíguo (deck=0)
                if cand_alive and cand["playing"] and (not playing or (basename and basename != cand["track"])):
                    deck_idx = other
                else:
                    deck_idx = candidate

        eff_vol_1 = float(vol_1) if vol_1 is not None else (float(vol) if deck_idx == 1 else self.decks[1]["vol"])
        eff_vol_2 = float(vol_2) if vol_2 is not None else (float(vol) if deck_idx == 2 else self.decks[2]["vol"])

        if basename:
            self.decks[deck_idx]["track"] = basename
        self.decks[deck_idx]["pos_ms"] = int(pos_ms)
        self.decks[deck_idx]["beat_pos"] = float(beat_pos)
        self.decks[deck_idx]["playing"] = bool(playing)
        self.decks[deck_idx]["bpm"] = float(bpm)
        self.decks[deck_idx]["pitch"] = float(pitch)
        self.decks[deck_idx]["length_ms"] = int(length_ms)
        self.decks[deck_idx]["last_update"] = now
        self.decks[1]["vol"] = eff_vol_1
        self.decks[2]["vol"] = eff_vol_2

        # Árbitro de Master Deck em 5 níveis (inclui EQ Low Bass-Swap)
        d1, d2 = self.decks[1], self.decks[2]
        d1_alive = (now - d1["last_update"]) < self.DECK_ALIVE_TIMEOUT_SEC and bool(d1["track"])
        d2_alive = (now - d2["last_update"]) < self.DECK_ALIVE_TIMEOUT_SEC and bool(d2["track"])
        p1 = bool(d1["playing"]) and d1_alive
        p2 = bool(d2["playing"]) and d2_alive
        v1, v2, cross = d1["vol"], d2["vol"], self.crossfader

        target_master = self.current_master_deck
        if p1 and not p2:
            target_master = 1
        elif p2 and not p1:
            target_master = 2
        elif p1 and p2:
            if self.current_master_deck == 1 and v1 < 0.15 and v2 >= 0.20:
                target_master = 2
            elif self.current_master_deck == 2 and v2 < 0.15 and v1 >= 0.20:
                target_master = 1
            elif v2 >= (v1 + 0.20):
                target_master = 2
            elif v1 >= (v2 + 0.20):
                target_master = 1
            elif v1 > 0.4 and v2 > 0.4 and cross <= 0.35:
                target_master = 1
            elif v1 > 0.4 and v2 > 0.4 and cross >= 0.65:
                target_master = 2
            elif v1 > 0.5 and v2 > 0.5 and 0.35 <= cross <= 0.65:
                if self.eq_low[2] >= (self.eq_low[1] + 0.15):
                    target_master = 2
                elif self.eq_low[1] >= (self.eq_low[2] + 0.15):
                    target_master = 1

        if target_master != self.current_master_deck:
            logger.info(
                "[VDJ MASTER] Deck %s -> Deck %s: %s",
                self.current_master_deck,
                target_master,
                self.decks[target_master]["track"],
            )
            self.current_master_deck = target_master
            needs_sync = True

        # Detector de Bass Cut (EQ Low + Filtro High-Pass)
        low_val = float(eq_low_1 if target_master == 1 else eq_low_2)
        flt_val = float(filter_1 if target_master == 1 else filter_2)
        if p1 and p2 and v1 > 0.2 and v2 > 0.2 and 0.3 <= cross <= 0.7:
            eff_low_1 = min(eq_low_1, max(0.0, 1.0 - (filter_1 - 0.5) * 2.0) if filter_1 >= 0.5 else eq_low_1)
            eff_low_2 = min(eq_low_2, max(0.0, 1.0 - (filter_2 - 0.5) * 2.0) if filter_2 >= 0.5 else eq_low_2)
            actual_low = max(eff_low_1, eff_low_2)
        else:
            eff_low_flt = max(0.0, 1.0 - (flt_val - 0.5) * 2.0) if flt_val >= 0.5 else low_val
            actual_low = min(low_val, eff_low_flt)
        old_bass_cut = self.bass_cut
        self.bass_cut = actual_low < 0.15
        if old_bass_cut != self.bass_cut:
            needs_sync = True

        active = self.decks[self.current_master_deck]
        if deck_idx == self.current_master_deck or needs_sync:
            old_fn, old_play, old_pos = self._filename, self._playing, self._position_ms
            self._filename = active["track"]
            self._position_ms = active["pos_ms"]
            self._beat_pos = active["beat_pos"]
            self._playing = active["playing"]
            self.bpm = active["bpm"]
            self.pitch = active["pitch"]
            self.length_ms = active["length_ms"]
            if old_fn != self._filename or old_play != self._playing or abs(self._position_ms - old_pos) >= 40 and not self._playing:
                needs_sync = True

        self._last_udp_mono = now
        sync_interval = 0.08 if self._playing else 0.4
        if (now - self._last_sync_mono) > sync_interval:
            needs_sync = True

        if needs_sync and self.on_sync_callback is not None:
            self._last_sync_mono = now
            try:
                asyncio.get_running_loop().create_task(self.on_sync_callback())
            except RuntimeError:
                pass

    # --- Controles explícitos do Simulador (somente para testes / operação sem VDJ) ---

    def simulator_load(self, track: str, bpm: float = 128.0, length_ms: int = 240000) -> None:
        self.mode = "simulator"
        self._filename = os.path.basename(track.replace("/", "\\")) if track else ""
        self._position_ms = 0
        self._beat_pos = 0.0
        self._playing = False
        self.bpm = float(bpm if bpm > 0 else 128.0)
        self.pitch = 0.0
        self.length_ms = int(length_ms)
        self.decks[self.current_master_deck]["track"] = self._filename
        self.decks[self.current_master_deck]["bpm"] = self.bpm

    def simulator_seek(self, position_ms: int) -> None:
        self.mode = "simulator"
        self._position_ms = max(0, int(position_ms))
        eff_bpm = self.bpm if self.bpm > 0 else 120.0
        self._beat_pos = (self._position_ms / 60000.0) * eff_bpm
        self._sim_anchor_mono = time.monotonic()

    def simulator_set_playing(self, playing: bool) -> None:
        self.mode = "simulator"
        now = time.monotonic()
        if playing and not self._playing:
            self._sim_anchor_mono = now
        elif not playing and self._playing:
            self._position_ms = self.get_position_ms()
            self._beat_pos = self.get_position_beats()
        self._playing = bool(playing)

    # --- Interface PlaybackSource ---

    def get_current_track(self) -> str:
        return self._filename

    def get_bpm(self) -> float:
        return self.bpm if self.bpm > 0 else 120.0

    def is_playing(self) -> bool:
        if self.mode == "simulator":
            return self._playing
        # Em modo real, nunca assume que está tocando se o UDP expirou
        return self._playing and self.vdj_live

    def get_position_ms(self) -> int:
        if self.mode == "simulator" and self._playing:
            elapsed_ms = (time.monotonic() - self._sim_anchor_mono) * 1000.0
            pitch_mult = 1.0 + (self.pitch / 100.0)
            return int(self._position_ms + elapsed_ms * pitch_mult)
        return self._position_ms

    def get_position_beats(self) -> float:
        if self.mode == "simulator" and self._playing:
            elapsed_ms = (time.monotonic() - self._sim_anchor_mono) * 1000.0
            beats_per_ms = self.get_bpm() / 60000.0
            return self._beat_pos + elapsed_ms * beats_per_ms
        return self._beat_pos

    def get_telemetry(self) -> Dict[str, Any]:
        beat_pos = self.get_position_beats()
        return {
            "mode": self.mode,
            "vdj_live": self.vdj_live,
            "track": self.get_current_track(),
            "position_ms": self.get_position_ms(),
            "beat_pos": round(beat_pos, 4),
            "bar_label": format_beat_to_bars(beat_pos),
            "is_playing": self.is_playing(),
            "bpm": round(self.bpm, 2),
            "pitch": round(self.pitch, 2),
            "length_ms": self.length_ms,
            "master_deck": self.current_master_deck,
            "bass_cut": self.bass_cut,
            "decks": {
                "1": {
                    "track": self.decks[1]["track"],
                    "playing": self.decks[1]["playing"],
                    "bpm": round(self.decks[1]["bpm"], 2),
                    "vol": round(self.decks[1]["vol"], 2),
                },
                "2": {
                    "track": self.decks[2]["track"],
                    "playing": self.decks[2]["playing"],
                    "bpm": round(self.decks[2]["bpm"], 2),
                    "vol": round(self.decks[2]["vol"], 2),
                },
            },
        }


class VDJUDPProtocol(asyncio.DatagramProtocol):
    """Handler de datagramas UDP recebidos do plugin C++ FariaFX.dll."""

    def __init__(self, source: VirtualDJSource) -> None:
        self.source = source

    def datagram_received(self, data: bytes, _addr: tuple) -> None:
        try:
            payload = json.loads(data.decode("utf-8"))
            if not isinstance(payload, dict):
                return
            self.source.update_from_udp(
                str(payload.get("track", "")),
                int(payload.get("pos", 0)),
                bool(payload.get("play", False)),
                float(payload.get("bpm", 0.0)),
                int(payload.get("length_ms", 0)),
                int(payload.get("deck", 1)),
                float(payload.get("vol", 0.0)),
                float(payload.get("cross_result", 1.0)),
                float(payload.get("pitch", 0.0)),
                float(payload.get("eq_low_1", 0.5)),
                float(payload.get("eq_low_2", 0.5)),
                int(payload.get("hr1", 0)),
                int(payload.get("hr2", 0)),
                float(payload.get("filter_1", 0.5)),
                float(payload.get("filter_2", 0.5)),
                payload.get("beat", 0.0),
                vol_1=payload.get("vol_1"),
                vol_2=payload.get("vol_2"),
                master_deck=payload.get("master_deck"),
            )
        except Exception as exc:
            logger.debug("Pacote UDP VirtualDJ ignorado: %s", exc)
