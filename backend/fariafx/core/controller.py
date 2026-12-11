"""Estado central do palco (JBL Stick + Beam), fila de cores, looks manuais e TLV batching."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..ble import (
    STICK_CONTROLLABLE_COLOR_EFFECTS,
    PartyLight,
    PartyLightStage,
    Pattern,
    canonicalize_effect_name,
    protocol,
)
from .models import validate_rgb, validate_timecue_actions

logger = logging.getLogger(__name__)

StateUpdateCallback = Callable[[], Awaitable[None]]

# Cenas configuráveis serão gerenciadas pelo usuário em uma etapa futura.
LOOK_DEFINITIONS: Dict[str, Dict[str, Any]] = {}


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

        self.backlight_on: bool = True
        self.sound_reactive_on: bool = True
        self.is_blackout: bool = False
        self.is_rescanning: bool = False
        self._stick_scene_temp_brightness: bool = False
        self.automation_scales: Dict[str, Optional[float]] = {"stick": None, "beam": None}
        self._last_auto_sent_eff: Dict[str, Optional[int]] = {"stick": None, "beam": None}
        self._last_auto_sent_mono: Dict[str, float] = {"stick": 0.0, "beam": 0.0}

        self.color_queue: List[Tuple[int, int, int]] = []
        self.active_look: str = "MANUAL"

        self._fade_task: Optional[asyncio.Task] = None
        self.on_update_callback: Optional[StateUpdateCallback] = None

        for dev in self.stage.devices:
            dev.on_state_change = self._on_device_notification
            dev.on_connected = self._sync_connected_device

    @staticmethod
    def _stick_hardware_effect(effect_name: str) -> str:
        # Envia o ID nativo do catálogo (ex.: FREEZE = 0x0D presente no 0x4A da Stick e no JBL One)
        return canonicalize_effect_name(effect_name, allow_legacy=True)

    def _group_is_off(self, group: str) -> bool:
        eff = self.stick_effect if group == "stick" else self.beam_effect
        return canonicalize_effect_name(eff, allow_legacy=True) == "OFF"

    @property
    def automation_scale(self) -> Optional[float]:
        if self.automation_scales["stick"] is not None:
            return self.automation_scales["stick"]
        return self.automation_scales["beam"]

    @property
    def has_active_automation(self) -> bool:
        return (
            self.automation_scales["stick"] is not None
            or self.automation_scales["beam"] is not None
        )

    def _effective_brightness_for(self, group: str) -> int:
        if self.is_blackout or self._group_is_off(group):
            return 0
        scale = self.automation_scales.get(group)
        if scale is not None:
            return max(0, min(100, int(round(self.brightness * scale))))
        return self.brightness

    def _scaled_brightness(
        self,
        explicit_brightness: Optional[int],
        group: str = "stick",
    ) -> Optional[int]:
        scale = self.automation_scales.get(group)
        if explicit_brightness is None:
            if scale is not None:
                return max(0, min(100, int(round(self.brightness * scale))))
            return None
        val = max(0, min(100, int(explicit_brightness)))
        if scale is not None:
            return max(0, min(100, int(round(val * scale))))
        return val

    def _active_groups(self) -> List[str]:
        return [group for group in ("stick", "beam") if not self._group_is_off(group)]

    async def _sync_connected_device(self, dev: PartyLight) -> None:
        """Sincroniza reação ao som e o estado ativo assim que uma luminária BLE fica pronta."""
        if not dev.is_connected:
            return
        try:
            await dev.set_sound_reactive(self.sound_reactive_on)
            if self.is_blackout:
                await dev.apply_light_state(effect="OFF" if dev.is_stick else "LOOP", brightness=0)
            elif dev.is_stick:
                eff = canonicalize_effect_name(self.stick_effect, allow_legacy=True)
                color_arg = self.stick_color if eff in STICK_CONTROLLABLE_COLOR_EFFECTS else None
                await dev.apply_light_state(
                    effect=self._stick_hardware_effect(eff),
                    color=color_arg,
                    brightness=self._effective_brightness_for("stick"),
                    speed=self.speed,
                    backlight=self.backlight_on,
                    fallback_effect="NEON",
                )
            elif dev.is_beam:
                eff = canonicalize_effect_name(self.beam_effect, allow_legacy=True)
                await dev.apply_light_state(
                    effect=eff,
                    color=self.beam_color if eff != "OFF" else None,
                    brightness=self._effective_brightness_for("beam"),
                    speed=self.speed,
                    fallback_effect="NEON",
                )
        except Exception as exc:
            logger.warning("Aviso ao sincronizar estado inicial de %s: %s", dev.name, exc)
        await self._emit_update()

    async def _emit_update(self) -> None:
        if self.on_update_callback is not None:
            await self.on_update_callback()

    def _on_device_notification(self, device: PartyLight, new_fields: Dict[int, bytes]) -> None:
        updated = False
        if protocol.FIELD_BRIGHTNESS in new_fields and new_fields[protocol.FIELD_BRIGHTNESS]:
            reported_brightness = int(new_fields[protocol.FIELD_BRIGHTNESS][0])
            group = "stick" if device.is_stick else "beam"
            is_group_off = self._group_is_off(group)
            is_scene_temp = device.is_stick and self._stick_scene_temp_brightness
            is_automated = self.automation_scales.get(group) is not None
            # Eco temporário (0% em Blackout/OFF, brasa pré-Fire ou rampa de automação) não altera o brilho mestre
            if not (
                (reported_brightness == 0 and (self.is_blackout or is_group_off))
                or (is_scene_temp and reported_brightness != self.brightness)
                or (is_automated and reported_brightness != self.brightness)
            ):
                self.brightness = reported_brightness
                updated = True
        if protocol.FIELD_SPEED in new_fields and new_fields[protocol.FIELD_SPEED]:
            self.speed = int(new_fields[protocol.FIELD_SPEED][0])
            updated = True
        if updated and self.on_update_callback is not None:
            try:
                asyncio.get_running_loop().create_task(self.on_update_callback())
            except RuntimeError:
                pass

    async def apply_timecue_actions(
        self,
        raw_actions: Any,
        *,
        apply_stick: bool = True,
        apply_beam: bool = True,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Aplica um TimeCue validado nas luminárias enviando 1 único pacote BLE coalescido por grupo.
        Campos opcionais (brightness/speed/backlight) iguais a None preservam o estado Master atual.
        """
        actions = validate_timecue_actions(raw_actions, allow_legacy=True)
        coros = []

        stick_act = actions.get("stick")
        if apply_stick and stick_act and stick_act.get("enabled", True):
            was_stick_dark_or_temp = self._group_is_off("stick") or self._stick_scene_temp_brightness
            self._stick_scene_temp_brightness = False
            s_color = validate_rgb(stick_act["color"])
            s_eff = canonicalize_effect_name(str(stick_act["effect"]), allow_legacy=True)
            if s_eff in STICK_CONTROLLABLE_COLOR_EFFECTS:
                self.stick_color = s_color
                self.current_color = s_color
            self.stick_effect = s_eff
            if stick_act.get("backlight") is not None:
                self.backlight_on = bool(stick_act["backlight"])
            if not self.is_blackout:
                if s_eff == "OFF":
                    s_bright: Optional[int] = 0
                else:
                    s_bright = self._scaled_brightness(stick_act.get("brightness"), "stick")
                    if s_bright is None and was_stick_dark_or_temp:
                        s_bright = self._effective_brightness_for("stick")
                    if s_bright is not None and self.automation_scales.get("stick") is not None:
                        self._last_auto_sent_eff["stick"] = s_bright
                        self._last_auto_sent_mono["stick"] = time.monotonic()
                coros.append(
                    self.stage.apply_to_group(
                        "stick",
                        effect=self._stick_hardware_effect(s_eff),
                        color=s_color if s_eff in STICK_CONTROLLABLE_COLOR_EFFECTS else None,
                        brightness=s_bright,
                        speed=stick_act.get("speed"),
                        backlight=stick_act.get("backlight"),
                        fallback_effect="NEON",
                    )
                )

        beam_act = actions.get("beam")
        if apply_beam and beam_act and beam_act.get("enabled", True):
            was_beam_off = self._group_is_off("beam")
            b_color = validate_rgb(beam_act["color"])
            b_eff = canonicalize_effect_name(str(beam_act["effect"]), allow_legacy=True)
            if b_eff != "OFF":
                self.beam_color = b_color
            self.beam_effect = b_eff
            if not self.is_blackout:
                if b_eff == "OFF":
                    b_bright: Optional[int] = 0
                else:
                    b_bright = self._scaled_brightness(beam_act.get("brightness"), "beam")
                    if b_bright is None and was_beam_off:
                        b_bright = self._effective_brightness_for("beam")
                    if b_bright is not None and self.automation_scales.get("beam") is not None:
                        self._last_auto_sent_eff["beam"] = b_bright
                        self._last_auto_sent_mono["beam"] = time.monotonic()
                coros.append(
                    self.stage.apply_to_group(
                        "beam",
                        effect=b_eff,
                        color=b_color if b_eff != "OFF" else None,
                        brightness=b_bright,
                        speed=beam_act.get("speed"),
                        fallback_effect="NEON",
                    )
                )

        if (apply_stick and stick_act and stick_act.get("enabled", True)) or (
            apply_beam and beam_act and beam_act.get("enabled", True)
        ):
            self.active_look = "TIMECUE"
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)
        await self._emit_update()
        return actions

    def snapshot_stick_state(self) -> Dict[str, Any]:
        """Captura o estado atual da JBL Stick antes da entrada em uma Cena temporária."""
        return {
            "stick_effect": canonicalize_effect_name(self.stick_effect, allow_legacy=True),
            "stick_color": list(self.stick_color),
            "active_look": self.active_look,
        }

    async def _apply_stick_scene_hardware(
        self,
        effect_name: str,
        *,
        brightness: Optional[int],
        color: Optional[Tuple[int, int, int]] = None,
        active_look: str = "CENA",
        temp_brightness_flag: bool = False,
        persist_color: bool = True,
    ) -> None:
        """Atualiza o JBL Stick durante passos de Cena ou restauração sem alterar a JBL Beam nem self.brightness."""
        eff = canonicalize_effect_name(effect_name, allow_legacy=True)
        resolved_color = validate_rgb(color) if color is not None else self.stick_color
        if eff in STICK_CONTROLLABLE_COLOR_EFFECTS and color is not None and persist_color:
            self.stick_color = resolved_color
            self.current_color = resolved_color
        self.stick_effect = eff
        self.active_look = active_look
        self._stick_scene_temp_brightness = bool(temp_brightness_flag)
        if not self.is_blackout:
            if eff == "OFF":
                await self.stage.apply_to_group("stick", effect="OFF", color=None, brightness=0)
            else:
                color_arg = resolved_color if eff in STICK_CONTROLLABLE_COLOR_EFFECTS else None
                await self.stage.apply_to_group(
                    "stick",
                    effect=self._stick_hardware_effect(eff),
                    color=color_arg,
                    brightness=brightness,
                    fallback_effect="NEON",
                )
        await self._emit_update()

    async def trigger_stick_effect_pulse(self, effect_name: str = "CAMPFIRE") -> None:
        """Dispara pulso de efeito (ex.: CAMPFIRE) garantindo restauração do brilho mestre ou automação da Stick."""
        stick_scale = self.automation_scales.get("stick")
        eff_bright = (
            max(0, min(100, int(round(self.brightness * stick_scale))))
            if stick_scale is not None
            else self.brightness
        )
        if stick_scale is not None:
            self._last_auto_sent_eff["stick"] = eff_bright
            self._last_auto_sent_mono["stick"] = time.monotonic()
        await self._apply_stick_scene_hardware(
            effect_name,
            brightness=eff_bright,
            active_look="CENA",
            temp_brightness_flag=False,
        )

    async def trigger_stick_scene_ember_prime(
        self,
        color: Tuple[int, int, int] = (255, 0, 0),
        brightness: int = 15,
        effect_name: str = "FREEZE",
    ) -> None:
        """Prepara o Stick com cor brasa vermelha em brilho reduzido (15%) antes do próximo disparo de Fogueira."""
        prime_bright = max(0, min(100, int(brightness)))
        stick_scale = self.automation_scales.get("stick")
        if stick_scale is not None and stick_scale <= 0.01:
            prime_bright = 0
        await self._apply_stick_scene_hardware(
            effect_name,
            brightness=prime_bright,
            color=color,
            active_look="CENA",
            temp_brightness_flag=True,
            persist_color=False,
        )

    async def restore_stick_state(self, snapshot: Optional[Dict[str, Any]]) -> None:
        """Restaura o efeito, a cor e o brilho mestre da JBL Stick após sair do intervalo de uma Cena."""
        if not snapshot:
            return
        eff = canonicalize_effect_name(str(snapshot.get("stick_effect", "NEON")), allow_legacy=True)
        color = validate_rgb(snapshot.get("stick_color", list(self.stick_color)))
        await self._apply_stick_scene_hardware(
            eff,
            brightness=0 if eff == "OFF" else self._effective_brightness_for("stick"),
            color=color,
            active_look=str(snapshot.get("active_look") or "TIMECUE"),
            temp_brightness_flag=False,
        )

    def stage_automation_scales(
        self, scales: Optional[Dict[str, Optional[float]]]
    ) -> bool:
        """Atualiza em memória as escalas por grupo (`stick`, `beam`) para coalescing no mesmo tick."""
        src = scales or {}
        changed_presence = False
        for group in ("stick", "beam"):
            raw_val = src.get(group)
            next_val = None if raw_val is None else max(0.0, min(1.0, float(raw_val)))
            if (self.automation_scales[group] is None) != (next_val is None):
                changed_presence = True
            self.automation_scales[group] = next_val
        return changed_presence

    def stage_automation_scale(self, scale: Optional[float]) -> bool:
        """Compatibilidade para aplicar uma mesma escala em Stick e Beam."""
        return self.stage_automation_scales({"stick": scale, "beam": scale})

    async def flush_automation_brightness(self, *, force: bool = False, emit_state: bool = False) -> bool:
        """Envia o brilho escalado independente para Stick e Beam com quantização e proteção contra gargalo BLE."""
        now = time.monotonic()
        coros = []
        sent_any = False

        for group in ("stick", "beam"):
            scale = self.automation_scales.get(group)
            group_off = self._group_is_off(group)
            temp_lock = group == "stick" and self._stick_scene_temp_brightness

            if scale is None:
                had_prev = self._last_auto_sent_eff[group] is not None
                if not had_prev and not force:
                    continue
                self._last_auto_sent_eff[group] = None
                if had_prev and not self.is_blackout and not group_off and not temp_lock:
                    coros.append(self.stage.set_brightness(self.brightness, group=group))
                    sent_any = True
                continue

            target_eff = max(0, min(100, int(round(self.brightness * scale))))
            if self.is_blackout or group_off or temp_lock:
                self._last_auto_sent_eff[group] = target_eff
                continue

            prev_eff = self._last_auto_sent_eff[group]
            if prev_eff == target_eff and not force:
                continue
            is_edge = target_eff == 0 or target_eff == self.brightness
            delta_ok = prev_eff is None or abs(target_eff - prev_eff) >= 2
            time_ok = (now - self._last_auto_sent_mono[group]) >= 0.065
            if not force and prev_eff is not None and not is_edge and not (delta_ok and time_ok):
                continue

            self._last_auto_sent_eff[group] = target_eff
            self._last_auto_sent_mono[group] = now
            coros.append(self.stage.set_brightness(target_eff, group=group))
            sent_any = True

        if coros:
            await asyncio.gather(*coros, return_exceptions=True)
        if emit_state or sent_any:
            if emit_state:
                await self._emit_update()
        return sent_any

    async def apply_automation_scales(
        self, scales: Optional[Dict[str, Optional[float]]], *, force: bool = False
    ) -> bool:
        """Define e aplica escalas independentes para Stick e Beam respeitando o limite BLE."""
        was_empty = not self.has_active_automation
        changed_presence = self.stage_automation_scales(scales)
        has_now = self.has_active_automation
        return await self.flush_automation_brightness(
            force=force or (was_empty and has_now) or changed_presence,
            emit_state=changed_presence,
        )

    async def apply_automation_scale(self, scale: Optional[float], *, force: bool = False) -> bool:
        """Compatibilidade para aplicar uma escala única em Stick e Beam."""
        return await self.apply_automation_scales(
            None if scale is None else {"stick": scale, "beam": scale},
            force=force,
        )

    async def set_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.current_color = rgb
        self.stick_color = rgb
        self.beam_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            coros = [self.stage.set_color(*rgb, group=group) for group in self._active_groups()]
            if coros:
                await asyncio.gather(*coros, return_exceptions=True)
        await self._emit_update()

    async def set_stick_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.stick_color = rgb
        self.current_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout and not self._group_is_off("stick"):
            await self.stage.set_color(*rgb, group="stick")
        await self._emit_update()

    async def set_beam_color(self, r: int, g: int, b: int) -> None:
        rgb = validate_rgb([r, g, b])
        self.beam_color = rgb
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout and not self._group_is_off("beam"):
            await self.stage.set_color(*rgb, group="beam")
        await self._emit_update()

    async def set_stick_effect(self, effect_name: str) -> None:
        eff = canonicalize_effect_name(effect_name)
        self._stick_scene_temp_brightness = False
        self.stick_effect = eff
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            if eff == "OFF":
                await self.stage.apply_to_group("stick", effect="OFF", color=None, brightness=0)
            else:
                color_arg = self.stick_color if eff in STICK_CONTROLLABLE_COLOR_EFFECTS else None
                await self.stage.apply_to_group(
                    "stick",
                    effect=self._stick_hardware_effect(eff),
                    color=color_arg,
                    brightness=self.brightness,
                    fallback_effect="NEON",
                )
        await self._emit_update()

    async def set_beam_effect(self, effect_name: str) -> None:
        eff = canonicalize_effect_name(effect_name)
        self.beam_effect = eff
        self.active_look = "PERSONALIZADO"
        if not self.is_blackout:
            if eff == "OFF":
                await self.stage.apply_to_group("beam", effect="OFF", color=None, brightness=0)
            else:
                await self.stage.apply_to_group(
                    "beam",
                    effect=eff,
                    color=self.beam_color,
                    brightness=self.brightness,
                    fallback_effect="NEON",
                )
        await self._emit_update()

    async def set_brightness(self, level: int) -> None:
        clamped = max(0, min(100, int(level)))
        self.brightness = clamped
        self._stick_scene_temp_brightness = False
        if not self.is_blackout:
            coros = [
                self.stage.set_brightness(self._effective_brightness_for(group), group=group)
                for group in self._active_groups()
            ]
            if coros:
                await asyncio.gather(*coros, return_exceptions=True)
        await self._emit_update()

    async def set_speed(self, level: int) -> None:
        clamped = max(0, min(100, int(level)))
        self.speed = clamped
        if not self.is_blackout:
            await self.stage.set_speed(clamped, group="all")
        await self._emit_update()

    async def apply_look(self, look_name: str) -> None:
        """Dispara uma cena personalizada quando houver cenas configuradas."""
        key = str(look_name).upper().strip()
        spec = LOOK_DEFINITIONS.get(key)
        if not spec:
            raise ValueError(f"Nenhuma cena configurada com o nome {look_name!r}.")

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
            self._stick_scene_temp_brightness = False
            self.active_look = "PERSONALIZADO"
            stick_eff = canonicalize_effect_name(self.stick_effect, allow_legacy=True)
            beam_eff = canonicalize_effect_name(self.beam_effect, allow_legacy=True)
            stick_color = self.stick_color if stick_eff in STICK_CONTROLLABLE_COLOR_EFFECTS else None
            beam_color = self.beam_color if beam_eff != "OFF" else None
            await asyncio.gather(
                self.stage.apply_to_group(
                    "stick",
                    effect=self._stick_hardware_effect(stick_eff),
                    color=stick_color,
                    brightness=self._effective_brightness_for("stick"),
                    speed=self.speed,
                    fallback_effect="NEON",
                ),
                self.stage.apply_to_group(
                    "beam",
                    effect=beam_eff,
                    color=beam_color,
                    brightness=self._effective_brightness_for("beam"),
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
            coros = [self.stage.set_brightness(self.brightness, group=group) for group in self._active_groups()]
            if coros:
                await asyncio.gather(*coros, return_exceptions=True)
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
                    light.on_connected = self._sync_connected_device
                    self.stage.devices.append(light)
                    asyncio.create_task(self._connect_discovered_device(light))
                    added += 1
        except Exception as exc:
            logger.warning("Erro ao escanear dispositivos BLE: %s", exc)
        finally:
            self.is_rescanning = False
            await self._emit_update()
        return added

    async def _connect_discovered_device(self, light: PartyLight) -> None:
        try:
            await light.connect()
        except Exception as exc:
            logger.warning("Falha ao conectar luminária %s (%s): %s", light.name, light.address, exc)
            await self._emit_update()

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
            "automation_scale": self.automation_scale,
            "automation_scales": dict(self.automation_scales),
            "effective_stick_brightness": self._effective_brightness_for("stick"),
            "effective_beam_brightness": self._effective_brightness_for("beam"),
            "effective_brightness": self._effective_brightness_for("stick")
            if not self._group_is_off("stick")
            else self._effective_brightness_for("beam"),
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
