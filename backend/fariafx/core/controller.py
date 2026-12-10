"""Estado central do palco (JBL Stick + Beam), fila de cores, looks manuais e TLV batching."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..ble import PartyLight, PartyLightStage, Pattern, protocol
from .models import validate_rgb, validate_timecue_actions

logger = logging.getLogger(__name__)

StateUpdateCallback = Callable[[], Awaitable[None]]

LOOK_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "WARMUP": {"stick": "LOOP", "beam": "LOOP", "color": [128, 0, 255], "speed": 25},
    "BUILD": {"stick": "BOUNCE", "beam": "BOUNCE", "color": [0, 100, 255], "speed": 65},
    "DROP": {"stick": "ROCK", "beam": "NEON", "color": [255, 0, 0], "speed": 100},
    "BREAK": {"stick": "FREEZE", "beam": "FREEZE", "color": [0, 255, 100], "speed": 15},
    "CALM": {"stick": "FREEZE", "beam": "LOOP", "color": [90, 0, 180], "speed": 10},
    "RAVE": {"stick": "NEON", "beam": "NEON", "color": [144, 12, 229], "speed": 90},
    "FUEGO": {"stick": "CAMPFIRE", "beam": "NEON", "color": [255, 60, 0], "speed": 50},
    "STROBO": {"stick": "FLASH", "beam": "SWITCH", "color": [255, 255, 255], "speed": 100},
    "SOLID": {"stick": "STATIC", "beam": "FREEZE", "color": None, "speed": None},
}


class ControllerState:
    """
    Controlador de estado do palco com chaves JSON padronizadas (`is_blackout`, `backlight_on`,
    `sound_reactive_on`) e envio em pacote BLE único (TLV batching) por luminária.
    """

    def __init__(self, stage: PartyLightStage) -> None:
        self.stage = stage

        self.current_color: Tuple[int, int, int] = (144, 12, 229)
        self.stick_color: Tuple[int, int, int] = (144, 12, 229)
        self.beam_color: Tuple[int, int, int] = (144, 12, 229)
        self.stick_effect: str = "NEON"
        self.beam_effect: str = "NEON"
        self.brightness: int = 80
        self.speed: int = 75

        self.backlight_on: bool = False
        self.sound_reactive_on: bool = False
        self.is_blackout: bool = False
        self.is_rescanning: bool = False

        self.color_queue: List[Tuple[int, int, int]] = []
        self.active_look: str = "PERSONALIZADO"

        self._fade_task: Optional[asyncio.Task] = None
        self.on_update_callback: Optional[StateUpdateCallback] = None

        for dev in self.stage.devices:
            dev.on_state_change = self._on_device_notification

    async def _emit_update(self) -> None:
        if self.on_update_callback is not None:
            await self.on_update_callback()

    def _on_device_notification(self, _device: PartyLight, new_fields: Dict[int, bytes]) -> None:
        updated = False
        if protocol.FIELD_BRIGHTNESS in new_fields and new_fields[protocol.FIELD_BRIGHTNESS]:
            self.brightness = int(new_fields[protocol.FIELD_BRIGHTNESS][0])
            updated = True
        if protocol.FIELD_SPEED in new_fields and new_fields[protocol.FIELD_SPEED]:
            self.speed = int(new_fields[protocol.FIELD_SPEED][0])
            updated = True
        if updated and self.on_update_callback is not None:
            try:
                asyncio.get_running_loop().create_task(self.on_update_callback())
            except RuntimeError:
                pass

    async def apply_timecue_actions(self, raw_actions: Any) -> Dict[str, Dict[str, Any]]:
        """
        Aplica um TimeCue validado nas luminárias enviando 1 único pacote BLE coalescido por grupo.
        Campos opcionais (brightness/speed/backlight) iguais a None preservam o estado Master atual.
        """
        actions = validate_timecue_actions(raw_actions)
        coros = []

        stick_act = actions.get("stick")
        if stick_act and stick_act.get("enabled", True):
            s_color = validate_rgb(stick_act["color"])
            s_eff = str(stick_act["effect"]).upper()
            self.stick_color = s_color
            self.current_color = s_color
            self.stick_effect = s_eff
            if stick_act.get("backlight") is not None:
                self.backlight_on = bool(stick_act["backlight"])
            if not self.is_blackout:
                coros.append(
                    self.stage.apply_to_group(
                        "stick",
                        effect=s_eff,
                        color=s_color,
                        brightness=stick_act.get("brightness"),
                        speed=stick_act.get("speed"),
                        backlight=stick_act.get("backlight"),
                        fallback_effect="NEON",
                    )
                )

        beam_act = actions.get("beam")
        if beam_act and beam_act.get("enabled", True):
            b_color = validate_rgb(beam_act["color"])
            b_eff = str(beam_act["effect"]).upper()
            self.beam_color = b_color
            self.beam_effect = b_eff
            if not self.is_blackout:
                coros.append(
                    self.stage.apply_to_group(
                        "beam",
                        effect=b_eff,
                        color=b_color,
                        brightness=beam_act.get("brightness"),
                        speed=beam_act.get("speed"),
                        fallback_effect="NEON",
                    )
                )

        self.active_look = "TIMECUE"
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)
        await self._emit_update()
        return actions

    async def set_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.current_color = rgb
        self.stick_color = rgb
        self.beam_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            await self.stage.set_color(*rgb, group="all")
        await self._emit_update()

    async def set_stick_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.stick_color = rgb
        self.current_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            await self.stage.set_color(*rgb, group="stick")
        await self._emit_update()

    async def set_beam_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.beam_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            await self.stage.set_color(*rgb, group="beam")
        await self._emit_update()

    async def set_stick_effect(self, effect_name: str) -> None:
        eff = str(effect_name).upper().strip()
        self.stick_effect = eff
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            color_arg = self.stick_color if eff == "STATIC" else None
            await self.stage.apply_to_group("stick", effect=eff, color=color_arg, fallback_effect="NEON")
        await self._emit_update()

    async def set_beam_effect(self, effect_name: str) -> None:
        eff = str(effect_name).upper().strip()
        self.beam_effect = eff
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            await self.stage.apply_to_group("beam", effect=eff, fallback_effect="NEON")
        await self._emit_update()

    async def set_brightness(self, level: int) -> None:
        clamped = max(0, min(100, int(level)))
        self.brightness = clamped
        if not self.is_blackout:
            await self.stage.set_brightness(clamped, group="all")
        await self._emit_update()

    async def set_speed(self, level: int) -> None:
        clamped = max(0, min(100, int(level)))
        self.speed = clamped
        if not self.is_blackout:
            await self.stage.set_speed(clamped, group="all")
        await self._emit_update()

    async def apply_look(self, look_name: str) -> None:
        """Dispara um look de palco completo (Session View / Mobile Remote) em 1 pacote por grupo."""
        key = str(look_name).upper().strip()
        if key == "BREAK_":
            key = "BREAK"
        spec = LOOK_DEFINITIONS.get(key)
        if not spec:
            raise ValueError(f"Look desconhecido: {look_name!r}")

        self.is_blackout = False
        self.active_look = key
        color = validate_rgb(spec["color"]) if spec["color"] is not None else self.current_color
        self.current_color = color
        self.stick_color = color
        self.beam_color = color
        self.stick_effect = spec["stick"]
        self.beam_effect = spec["beam"]
        if spec["speed"] is not None:
            self.speed = int(spec["speed"])

        await asyncio.gather(
            self.stage.apply_to_group(
                "stick",
                effect=self.stick_effect,
                color=self.stick_color,
                brightness=self.brightness,
                speed=self.speed,
                fallback_effect="NEON",
            ),
            self.stage.apply_to_group(
                "beam",
                effect=self.beam_effect,
                color=self.beam_color,
                brightness=self.brightness,
                speed=self.speed,
                fallback_effect="NEON",
            ),
            return_exceptions=True,
        )
        await self._emit_update()

    # --- Fila de Cores ---

    def add_color_to_queue(self, r: int, g: int, b: int) -> None:
        if len(self.color_queue) < 50:
            self.color_queue.append(validate_rgb([r, g, b]))

    def remove_color_at_index(self, idx: int) -> None:
        if 0 <= idx < len(self.color_queue):
            self.color_queue.pop(idx)

    async def next_color(self) -> None:
        if not self.color_queue:
            return
        next_rgb = self.color_queue.pop(0)
        await self.set_color(*next_rgb)

    # --- Blackout, Hardware Toggles e Faders Start/End Set ---

    def _cancel_fade(self) -> None:
        if self._fade_task is not None and not self._fade_task.done():
            self._fade_task.cancel()

    async def toggle_blackout(self, force: Optional[bool] = None) -> None:
        self._cancel_fade()
        target = (not self.is_blackout) if force is None else bool(force)
        self.is_blackout = target
        if target:
            self.active_look = "BLACKOUT"
            await asyncio.gather(
                self.stage.set_brightness(0, group="stick"),
                self.stage.apply_to_group("beam", brightness=0, effect="LOOP", fallback_effect="NEON"),
                return_exceptions=True,
            )
        else:
            self.active_look = "PERSONALIZADO"
            await asyncio.gather(
                self.stage.apply_to_group(
                    "stick",
                    effect=self.stick_effect,
                    color=self.stick_color,
                    brightness=self.brightness,
                    speed=self.speed,
                    fallback_effect="NEON",
                ),
                self.stage.apply_to_group(
                    "beam",
                    effect=self.beam_effect,
                    color=self.beam_color,
                    brightness=self.brightness,
                    speed=self.speed,
                    fallback_effect="NEON",
                ),
                return_exceptions=True,
            )
        await self._emit_update()

    async def toggle_backlight(self, force: Optional[bool] = None) -> None:
        self.backlight_on = (not self.backlight_on) if force is None else bool(force)
        await self.stage.set_backlight(self.backlight_on)
        await self._emit_update()

    async def toggle_sound_reactive(self, force: Optional[bool] = None) -> None:
        self.sound_reactive_on = (not self.sound_reactive_on) if force is None else bool(force)
        await self.stage.set_sound_reactive(self.sound_reactive_on, group="all")
        await self._emit_update()

    async def _fade_loop(self, target: int, step: int) -> None:
        while (step > 0 and self.brightness < target) or (step < 0 and self.brightness > target):
            self.brightness = max(0, min(100, self.brightness + step))
            await self.stage.set_brightness(self.brightness, group="all")
            await self._emit_update()
            await asyncio.sleep(0.05)

    async def start_set(self) -> None:
        self._cancel_fade()
        self.is_blackout = False
        self.active_look = "START SET"
        self._fade_task = asyncio.create_task(self._fade_loop(100, 4))
        await self._emit_update()

    async def end_set(self) -> None:
        self._cancel_fade()

        async def _finish() -> None:
            await self._fade_loop(0, -4)
            await self.toggle_blackout(force=True)

        self._fade_task = asyncio.create_task(_finish())
        await self._emit_update()

    async def rescan_devices(self, timeout: float = 5.0) -> int:
        """Escaneia novas luminárias JBL PartyLight via BLE sem duplicar já conectadas."""
        if self.is_rescanning:
            return 0
        self.is_rescanning = True
        await self._emit_update()
        added = 0
        try:
            discovered = await PartyLightStage.discover_partylights(timeout=timeout)
            existing = {d.address.upper() for d in self.stage.devices}
            for light in discovered:
                if light.address.upper() not in existing:
                    light.on_state_change = self._on_device_notification
                    self.stage.devices.append(light)
                    asyncio.create_task(light.connect())
                    added += 1
        except Exception as exc:
            logger.warning("Erro ao escanear dispositivos BLE: %s", exc)
        finally:
            self.is_rescanning = False
            await self._emit_update()
        return added

    def get_state_dict(self) -> Dict[str, Any]:
        devices_status = []
        sticks_connected = sticks_total = beam_connected = beam_total = 0

        for dev in self.stage.devices:
            connected = dev.is_connected
            devices_status.append(
                {
                    "name": dev.name,
                    "address": dev.address,
                    "kind": dev.device_kind,
                    "connected": connected,
                }
            )
            if dev.is_stick:
                sticks_total += 1
                if connected:
                    sticks_connected += 1
            elif dev.is_beam:
                beam_total += 1
                if connected:
                    beam_connected += 1

        return {
            "active_look": self.active_look,
            "stick_effect": self.stick_effect,
            "beam_effect": self.beam_effect,
            "color": list(self.current_color),
            "stick_color": list(self.stick_color),
            "beam_color": list(self.beam_color),
            "brightness": self.brightness,
            "speed": self.speed,
            "color_queue": [list(c) for c in self.color_queue],
            "is_blackout": self.is_blackout,
            "backlight_on": self.backlight_on,
            "sound_reactive_on": self.sound_reactive_on,
            "is_rescanning": self.is_rescanning,
            "devices": devices_status,
            "hardware_summary": {
                "sticks_connected": sticks_connected,
                "sticks_total": sticks_total,
                "beam_connected": beam_connected,
                "beam_total": beam_total,
            },
        }
