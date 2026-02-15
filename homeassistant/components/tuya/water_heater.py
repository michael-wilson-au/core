"""Support for Tuya water heaters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tuya_sharing import CustomerDevice, Manager

from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityDescription,
    WaterHeaterEntityFeature,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TuyaConfigEntry
from .const import (
    CELSIUS_ALIASES,
    FAHRENHEIT_ALIASES,
    TUYA_DISCOVERY_NEW,
    DeviceCategory,
    DPCode,
)
from .entity import TuyaEntity
from .models import (
    DPCodeBooleanWrapper,
    DPCodeEnumWrapper,
    DPCodeIntegerWrapper,
)


@dataclass(frozen=True, kw_only=True)
class TuyaWaterHeaterEntityDescription(WaterHeaterEntityDescription):
    """Describe a Tuya water heater entity."""

    current_temperature_dpcodes: DPCode | tuple[DPCode, ...] = (
        DPCode.TEMP_CURRENT,
        DPCode.UPPER_TEMP,
    )
    target_temperature_dpcode: DPCode | None = DPCode.TEMP_SET
    switch_dpcode: DPCode = DPCode.SWITCH
    mode_dpcode: DPCode | None = DPCode.MODE


WATER_HEATER_DESCRIPTIONS: dict[
    DeviceCategory, TuyaWaterHeaterEntityDescription
] = {
    DeviceCategory.QT: TuyaWaterHeaterEntityDescription(
        key="qt",
        current_temperature_dpcodes=DPCode.TANK_TEMP,
        target_temperature_dpcode=None,
        switch_dpcode=DPCode.HEAT_SET,
        mode_dpcode=None,
    ),
    DeviceCategory.RS: TuyaWaterHeaterEntityDescription(
        key="rs",
    ),
}


def _get_temperature_unit(
    *wrappers: DPCodeIntegerWrapper | None,
) -> UnitOfTemperature:
    """Determine the temperature unit from the available wrappers."""
    for wrapper in wrappers:
        if wrapper is not None and (unit := wrapper.type_information.unit):
            if unit.lower() in FAHRENHEIT_ALIASES:
                return UnitOfTemperature.FAHRENHEIT
            if unit.lower() in CELSIUS_ALIASES:
                return UnitOfTemperature.CELSIUS
    return UnitOfTemperature.CELSIUS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TuyaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Tuya water heater dynamically through Tuya discovery."""
    manager = entry.runtime_data.manager

    @callback
    def async_discover_device(device_ids: list[str]) -> None:
        """Discover and add a discovered Tuya water heater."""
        entities: list[TuyaWaterHeaterEntity] = []
        for device_id in device_ids:
            device = manager.device_map[device_id]
            if device and device.category in WATER_HEATER_DESCRIPTIONS:
                entities.append(
                    TuyaWaterHeaterEntity(
                        device,
                        manager,
                        WATER_HEATER_DESCRIPTIONS[device.category],
                    )
                )
        async_add_entities(entities)

    async_discover_device([*manager.device_map])

    entry.async_on_unload(
        async_dispatcher_connect(hass, TUYA_DISCOVERY_NEW, async_discover_device)
    )


class TuyaWaterHeaterEntity(TuyaEntity, WaterHeaterEntity):
    """Tuya water heater entity."""

    entity_description: TuyaWaterHeaterEntityDescription
    _attr_name = None

    def __init__(
        self,
        device: CustomerDevice,
        device_manager: Manager,
        description: TuyaWaterHeaterEntityDescription,
    ) -> None:
        """Init Tuya water heater."""
        self.entity_description = description
        super().__init__(device, device_manager)

        # Temperature wrappers
        self._current_temperature = DPCodeIntegerWrapper.find_dpcode(
            device, description.current_temperature_dpcodes
        )
        self._set_temperature = (
            DPCodeIntegerWrapper.find_dpcode(
                device, description.target_temperature_dpcode, prefer_function=True
            )
            if description.target_temperature_dpcode
            else None
        )
        self._switch_wrapper = DPCodeBooleanWrapper.find_dpcode(
            device, description.switch_dpcode, prefer_function=True
        )
        self._mode_wrapper = (
            DPCodeEnumWrapper.find_dpcode(
                device, description.mode_dpcode, prefer_function=True
            )
            if description.mode_dpcode
            else None
        )

        # Determine temperature unit
        self._attr_temperature_unit = _get_temperature_unit(
            self._current_temperature, self._set_temperature
        )

        # Set supported features
        if self._set_temperature:
            self._attr_supported_features |= (
                WaterHeaterEntityFeature.TARGET_TEMPERATURE
            )
            self._attr_max_temp = self._set_temperature.max_value
            self._attr_min_temp = self._set_temperature.min_value

        if self._mode_wrapper:
            self._attr_supported_features |= WaterHeaterEntityFeature.OPERATION_MODE
            self._attr_operation_list = self._mode_wrapper.options

        if self._switch_wrapper:
            self._attr_supported_features |= WaterHeaterEntityFeature.ON_OFF

    @property
    def current_temperature(self) -> float | None:
        """Return the current temperature."""
        return self._read_wrapper(self._current_temperature)

    @property
    def target_temperature(self) -> float | None:
        """Return the target temperature."""
        return self._read_wrapper(self._set_temperature)

    @property
    def current_operation(self) -> str | None:
        """Return the current operation mode."""
        return self._read_wrapper(self._mode_wrapper)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        await self._async_send_wrapper_updates(
            self._set_temperature, kwargs[ATTR_TEMPERATURE]
        )

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        """Set new target operation mode."""
        await self._async_send_wrapper_updates(self._mode_wrapper, operation_mode)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the water heater on."""
        await self._async_send_wrapper_updates(self._switch_wrapper, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the water heater off."""
        await self._async_send_wrapper_updates(self._switch_wrapper, False)
