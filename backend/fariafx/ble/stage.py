"""Orquestração de grupo de luminárias JBL PartyLight (Stick e Beam) no palco."""

from __future__ import annotations

import asyncio
import logging
from typing import Iterable, List, Optional, Tuple

from bleak import BleakScanner

from .partylight import PartyLight
from .patterns import Pattern

logger = logging.getLogger(__name__)


class PartyLightStage:
    """Gerencia descoberta, conexão e comandos simultâneos para Stick e Beam."""

    def __init__(self, devices: Optional[Iterable[PartyLight]] = None) -> None:
        self.devices: List[PartyLight] = list(devices or [])

    @staticmethod
    async def discover_partylights(timeout: float = 5.0) -> List[PartyLight]:
        """Escaneia luminárias JBL PartyLight próximas via BLE."""
        found = await BleakScanner.discover(timeout=timeout)
        results: List[PartyLight] = []
        seen_addr = set()
        for dev in found:
            name = (dev.name or "").strip()
            if "partylight" in name.lower() and dev.address not in seen_addr:
                seen_addr.add(dev.address)
                results.append(PartyLight(address=dev.address, name=name))
        return results

    def devices_for_group(self, group: str = "all") -> List[PartyLight]:
        """Retorna dispositivos filtrados por grupo ('stick', 'beam' ou 'all')."""
        key = group.lower().strip()
        if key == "all":
            return list(self.devices)
        if key == "stick":
            return [d for d in self.devices if d.is_stick]
        if key == "beam":
            return [d for d in self.devices if d.is_beam]
        return []

    async def connect_all(self) -> None:
        if not self.devices:
            return
        results = await asyncio.gather(*(d.connect() for d in self.devices), return_exceptions=True)
        for dev, res in zip(self.devices, results):
            if isinstance(res, Exception):
                logger.warning("Não foi possível conectar %s: %s", dev.name, res)

    async def disconnect_all(self) -> None:
        if not self.devices:
            return
        await asyncio.gather(*(d.disconnect() for d in self.devices), return_exceptions=True)

    async def apply_to_group(
        self,
        group: str,
        *,
        effect: Optional[str] = None,
        color: Optional[Tuple[int, int, int]] = None,
        brightness: Optional[int] = None,
        speed: Optional[int] = None,
        backlight: Optional[bool] = None,
        fallback_effect: Optional[str] = None,
    ) -> None:
        """Aplica um estado composto em pacote TLV único a todas as luminárias do grupo."""
        targets = self.devices_for_group(group)
        if not targets:
            return
        coros = [
            dev.apply_light_state(
                effect=effect,
                color=color,
                brightness=brightness,
                speed=speed,
                backlight=backlight if (backlight is not None and dev.is_stick) else None,
                fallback_effect=fallback_effect,
            )
            for dev in targets
        ]
        results = await asyncio.gather(*coros, return_exceptions=True)
        for dev, res in zip(targets, results):
            if isinstance(res, Exception):
                logger.debug("Aviso ao aplicar estado em %s: %s", dev.name, res)

    async def set_brightness(self, level: int, group: str = "all") -> None:
        await self.apply_to_group(group, brightness=level)

    async def set_color(self, r: int, g: int, b: int, group: str = "all") -> None:
        await self.apply_to_group(group, color=(r, g, b))

    async def set_speed(self, level: int, group: str = "all") -> None:
        await self.apply_to_group(group, speed=level)

    async def set_effect(
        self,
        pattern_name: str,
        group: str = "all",
        fallback_effect: Optional[str] = None,
    ) -> None:
        await self.apply_to_group(group, effect=pattern_name, fallback_effect=fallback_effect)

    async def set_backlight(self, on: bool) -> None:
        await self.apply_to_group("stick", backlight=on)

    async def set_sound_reactive(self, on: bool, group: str = "all") -> None:
        targets = self.devices_for_group(group)
        if not targets:
            return
        await asyncio.gather(*(d.set_sound_reactive(on) for d in targets), return_exceptions=True)

    async def apply_stage_look(self, look_name: str) -> None:
        """Aplica looks prontos de palco em pacote único por dispositivo."""
        key = look_name.upper().strip()
        if key == "WARMUP":
            await self.apply_to_group("all", effect="LOOP", color=(128, 0, 255), brightness=40, speed=20)
        elif key == "BUILD":
            await self.apply_to_group(
                "all", effect="BOUNCE", color=(0, 100, 255), brightness=75, speed=60, fallback_effect="NEON"
            )
        elif key == "DROP":
            await self.apply_to_group(
                "all", effect="GLITCH", color=(255, 0, 0), brightness=100, speed=100, fallback_effect="BOUNCE"
            )
        elif key == "BREAK":
            await self.apply_to_group("all", effect="FREEZE", color=(0, 255, 100), brightness=30, speed=10)
        elif key == "CALM":
            await self.apply_to_group(
                "all", effect="FREEZE", color=(50, 0, 100), brightness=40, speed=5, fallback_effect="LOOP"
            )
        elif key == "RAVE":
            await self.apply_to_group("all", effect="NEON", color=(255, 0, 255), brightness=100, speed=90)
        elif key == "FUEGO":
            coros = []
            for dev in self.devices:
                eff = "CAMPFIRE" if (dev.is_stick or Pattern.CAMPFIRE.value in dev.supported_patterns) else "NEON"
                coros.append(
                    dev.apply_light_state(
                        effect=eff,
                        color=(255, 60, 0),
                        brightness=100,
                        speed=50,
                        fallback_effect="LOOP",
                    )
                )
            if coros:
                await asyncio.gather(*coros, return_exceptions=True)
        elif key == "STROBO":
            await self.apply_to_group(
                "all", effect="SWITCH", color=(255, 255, 255), brightness=100, speed=100, fallback_effect="SWITCH"
            )
