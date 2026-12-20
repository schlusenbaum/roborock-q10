import logging

from homeassistant.components.select import SelectEntity
from homeassistant.components.vacuum import DATA_COMPONENT
from homeassistant.const import EntityCategory
from homeassistant.core import callback

from . import DOMAIN
import asyncio
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from .runtime import runtime, SELECTED
from .rooms import labels


async def send(entity, method, *args, **kwargs):
    device = runtime(entity.hass, entity._vacuum_entity_id)
    if not device.online():
        raise HomeAssistantError("Q10 offline")
    try:
        async with asyncio.timeout(12):
            await method(*args, **kwargs)
    except Exception as exc:
        raise HomeAssistantError("Q10 setting failed") from exc

_LOGGER = logging.getLogger(__name__)

from roborock.data.b01_q10.b01_q10_code_mappings import (
    B01_Q10_DP,
    YXWaterLevel,
    YXFanLevel,
    YXCleanLine,
)


WATER_LEVELS = {
    "off": YXWaterLevel.OFF,
    "low": YXWaterLevel.LOW,
    "medium": YXWaterLevel.MEDIUM,
    "high": YXWaterLevel.HIGH,
}


# Option keys are translated via strings (state.<key>).
FAN_LEVELS = {
    "quiet": YXFanLevel.QUIET,
    "balanced": YXFanLevel.BALANCED,
    "turbo": YXFanLevel.TURBO,
    "max": YXFanLevel.MAX,
    "max_plus": YXFanLevel.MAX_PLUS,
}

# Option values up to 1.0.13, still accepted so existing automations work.
LEGACY_FAN_LEVELS = {
    "Leise": "quiet",
    "Normal": "balanced",
    "Turbo": "turbo",
    "Max": "max",
    "Max+": "max_plus",
}

CLEAN_LINES = {
    "daily": YXCleanLine.DAILY,
    "fast": YXCleanLine.FAST,
    "fine": YXCleanLine.FINE,
}

CLEAN_MODES = {
    "vac_and_mop": 1,
    "vacuum": 2,
    "mop": 3,
    "customized": 4,
    "vacuum_then_mop": 6,
}


async def async_setup_entry(hass, entry, async_add_entities):
    _LOGGER.debug("Q10 SELECT SETUP ENTRY")
    entity_id = entry.data.get("entity_id")

    if not entity_id:
        return

    _LOGGER.debug("Q10 SELECT ADD ENTITIES")

    async_add_entities(
        [
            RoborockQ10WaterLevelSelect(
                hass,
                entity_id,
                entry.entry_id,
            ),
            RoborockQ10RoomSelect(
                hass,
                entity_id,
                entry.entry_id,
            ),
            RoborockQ10CleanModeSelect(
                hass,
                entity_id,
                entry.entry_id,
            ),
            RoborockQ10FanLevelSelect(
                hass,
                entity_id,
                entry.entry_id,
            ),
            RoborockQ10CleanLineSelect(
                hass,
                entity_id,
                entry.entry_id,
            ),
            RoborockQ10MapRotationSelect(hass, entity_id, entry.entry_id),
            RoborockQ10MapMirrorHorizontalSelect(hass, entity_id, entry.entry_id),
            RoborockQ10MapMirrorVerticalSelect(hass, entity_id, entry.entry_id),
        ]
    )


# Option key for "all rooms"; translated via strings (state.all).
ALL_ROOMS = "all"

class RoborockQ10WaterLevelSelect(SelectEntity):

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "water_level"
    _attr_icon = "mdi:water"
    _attr_options = list(WATER_LEVELS)

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        _LOGGER.debug(
            "Q10 ROOM SELECT INIT: %s",
            vacuum_entity_id,
        )
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._config_entry_id = config_entry_id
        self._attr_unique_id = f"{vacuum_entity_id}_water_level"

    @property
    def _vacuum(self):
        return self.hass.data[DATA_COMPONENT].get_entity(
            self._vacuum_entity_id
        )


    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)

        vacuum_entry = registry.async_get(self._vacuum_entity_id)

        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )

        vacuum = self._vacuum

        if vacuum is not None:
            self.async_on_remove(
                vacuum.coordinator.api.status.add_update_listener(
                    self.async_write_ha_state
                )
            )

    @property
    def current_option(self):
        vacuum = self._vacuum

        if vacuum is None:
            return None

        level = vacuum.coordinator.api.status.water_level

        if level is None:
            return None

        for name, mapped_level in WATER_LEVELS.items():
            if mapped_level == level:
                return name

        return None

    async def async_select_option(self, option):
        level = WATER_LEVELS[option]

        await send(self, runtime(self.hass, self._vacuum_entity_id).api.command.send,
            B01_Q10_DP.WATER_LEVEL,
            params=level.code,
        )

        self.async_write_ha_state()



class RoborockQ10RoomSelect(SelectEntity):
    """Select a Q10 room for cleaning."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "clean_room"
    _attr_icon = "mdi:floor-plan"

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._config_entry_id = config_entry_id
        self._attr_unique_id = f"{vacuum_entity_id}_clean_room"
        self._attr_current_option = None

    @property
    def _vacuum(self):
        return self.hass.data[DATA_COMPONENT].get_entity(
            self._vacuum_entity_id
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)

        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )

        for event in (DOMAIN + "_rooms_updated", SELECTED):
            self.async_on_remove(self.hass.bus.async_listen(event, self._handle_map_updated))

    @callback
    def _handle_map_updated(self, event):
        if event.data.get("entity_id") == self._vacuum_entity_id:
            self.async_write_ha_state()

    @property
    def _q10(self):
        return runtime(self.hass, self._vacuum_entity_id)

    @property
    def options(self):
        return [ALL_ROOMS, *labels(self._q10.room_pairs)] if self._q10.room_commands_allowed else []

    @property
    def current_option(self):
        if getattr(self._q10.selection, "entire", False):
            return ALL_ROOMS
        selected = self._q10.selected
        return selected[0] if len(selected) == 1 else None

    async def async_select_option(self, option):
        self._q10.select(None)
        if option in (ALL_ROOMS, "Alle"):
            fields = {"all_rooms": True}
        else:
            pairs = self._q10.room_pairs
            if option not in labels(pairs):
                raise ServiceValidationError("Unknown room")
            fields = {"room_ids": labels(pairs)[option]}
        self._q10.select(self._q10.validate(fields))


class _Q10CleanModeRawListener:
    def __init__(self, callback):
        self._callback = callback

    def update_from_dps(self, dps):
        mode = dps.get(B01_Q10_DP.CLEAN_MODE)
        if mode is None:
            mode = dps.get(B01_Q10_DP.CLEAN_MODE.code)
        if mode is not None:
            self._callback(mode)


class RoborockQ10CleanModeSelect(SelectEntity):
    """Select Q10 cleaning mode."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "clean_mode"
    _attr_icon = "mdi:robot-vacuum"
    _attr_options = list(CLEAN_MODES)

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._config_entry_id = config_entry_id
        self._attr_unique_id = f"{vacuum_entity_id}_clean_mode"
        self._raw_clean_mode = None
        self._raw_clean_mode_listener = None

    @property
    def _vacuum(self):
        return self.hass.data[DATA_COMPONENT].get_entity(
            self._vacuum_entity_id
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)

        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )

        vacuum = self._vacuum
        if vacuum is not None:
            self.async_on_remove(
                vacuum.coordinator.api.status.add_update_listener(
                    self.async_write_ha_state
                )
            )
            api = vacuum.coordinator.api
            self._raw_clean_mode_listener = _Q10CleanModeRawListener(
                self._handle_raw_clean_mode
            )
            self._traits = getattr(api, "_updatable_traits", None)
            if not isinstance(self._traits, list):
                return
            self._traits.append(self._raw_clean_mode_listener)
            self.async_on_remove(self._remove_raw_clean_mode_listener)

    def _handle_raw_clean_mode(self, mode):
        if mode in CLEAN_MODES.values() and mode != self._raw_clean_mode:
            _LOGGER.debug("Q10 SELECT: raw CLEAN_MODE=%r", mode)
            self._raw_clean_mode = mode
            self.async_write_ha_state()

    def _remove_raw_clean_mode_listener(self):
        listener = self._raw_clean_mode_listener
        if listener is not None:
            traits = self._traits
            if listener in traits:
                traits.remove(listener)
        self._raw_clean_mode_listener = None

    @property
    def current_option(self):
        vacuum = self._vacuum

        if vacuum is None:
            return None

        mode = self._raw_clean_mode
        if mode is None:
            mode = vacuum.coordinator.api.status.clean_mode
        _LOGGER.debug("Q10 SELECT: clean_mode=%r type=%s", mode, type(mode))

        for name, mapped_mode in CLEAN_MODES.items():
            if mapped_mode == mode:
                return name

        return None

    async def async_select_option(self, option):
        mode = CLEAN_MODES[option]

        await send(self, runtime(self.hass, self._vacuum_entity_id).api.command.send,
            B01_Q10_DP.CLEAN_MODE,
            params=mode,
        )

        self.async_write_ha_state()


class RoborockQ10FanLevelSelect(SelectEntity):
    """Select Q10 vacuum power."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "fan_level"
    _attr_icon = "mdi:fan"

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._config_entry_id = config_entry_id
        self._attr_unique_id = f"{vacuum_entity_id}_fan_level"

    @property
    def _vacuum(self):
        return self.hass.data[DATA_COMPONENT].get_entity(
            self._vacuum_entity_id
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        from homeassistant.helpers import entity_registry as er
        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)
        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )

        vacuum = self._vacuum
        if vacuum is not None:
            self.async_on_remove(
                vacuum.coordinator.api.status.add_update_listener(
                    self.async_write_ha_state
                )
            )

    @property
    def options(self):
        return list(FAN_LEVELS)

    @property
    def current_option(self):
        vacuum = self._vacuum
        if vacuum is None:
            return None
        level = vacuum.coordinator.api.status.fan_level
        for name, value in FAN_LEVELS.items():
            if value == level:
                return name
        return None

    async def async_select_option(self, option):
        option = LEGACY_FAN_LEVELS.get(option, option)
        await send(self, runtime(self.hass, self._vacuum_entity_id).api.vacuum.set_fan_level,
            FAN_LEVELS[option]
        )
        self.async_write_ha_state()


class RoborockQ10CleanLineSelect(SelectEntity):
    """Select Q10 cleaning route."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "clean_line"
    _attr_icon = "mdi:route"

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._config_entry_id = config_entry_id
        self._attr_unique_id = f"{vacuum_entity_id}_clean_line"

    @property
    def _vacuum(self):
        return self.hass.data[DATA_COMPONENT].get_entity(
            self._vacuum_entity_id
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        from homeassistant.helpers import entity_registry as er
        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)
        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )

        # Refresh whenever the robot reports its status, so the shown route
        # follows changes from Home Assistant and from the Roborock app (#7).
        vacuum = self._vacuum
        if vacuum is not None:
            self.async_on_remove(
                vacuum.coordinator.api.status.add_update_listener(
                    self.async_write_ha_state
                )
            )

    @property
    def options(self):
        return list(CLEAN_LINES)

    @property
    def current_option(self):
        vacuum = self._vacuum
        if vacuum is None:
            return None
        line = vacuum.coordinator.api.status.clean_line
        for name, value in CLEAN_LINES.items():
            if value == line:
                return name
        return None

    async def async_select_option(self, option):
        await send(self, runtime(self.hass, self._vacuum_entity_id).api.command.send,
            B01_Q10_DP.COMMON,
            params={"78": CLEAN_LINES[option].code},
        )
        self.async_write_ha_state()


class OrientationSelect(SelectEntity):
    """Keep the original entity IDs and follow active floor changes."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hass, vacuum_entity_id, config_entry_id):
        self.hass = hass
        self._vacuum_entity_id = vacuum_entity_id
        self._attr_unique_id = f"{vacuum_entity_id}_{self._attr_translation_key}"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)
        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(self.entity_id, device_id=vacuum_entry.device_id)
        self.async_on_remove(self.hass.bus.async_listen(DOMAIN + "_rooms_updated", self._changed))

    @callback
    def _changed(self, event):
        if event.data.get("entity_id") == self._vacuum_entity_id:
            self.async_write_ha_state()

    @property
    def current_option(self):
        value = runtime(self.hass, self._vacuum_entity_id).orientation[self.index]
        return str(value) if not self.index else ("on" if value else "off")

    async def async_select_option(self, option):
        value = option == "on" if self.index else int(option)
        runtime(self.hass, self._vacuum_entity_id).configure(self._attr_translation_key, value)
        self.async_write_ha_state()


class RoborockQ10MapRotationSelect(OrientationSelect):
    index = 0
    _attr_translation_key = "map_rotation"
    _attr_icon = "mdi:rotate-right"
    _attr_options = ["0", "90", "180", "270"]


class RoborockQ10MapMirrorHorizontalSelect(OrientationSelect):
    index = 1
    _attr_translation_key = "map_mirror_horizontal"
    _attr_icon = "mdi:flip-horizontal"
    _attr_options = ["off", "on"]


class RoborockQ10MapMirrorVerticalSelect(OrientationSelect):
    index = 2
    _attr_translation_key = "map_mirror_vertical"
    _attr_icon = "mdi:flip-vertical"
    _attr_options = ["off", "on"]
