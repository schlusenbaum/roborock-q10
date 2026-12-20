"""Local Roborock Q10 companion integration."""

import asyncio
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.vacuum import DATA_COMPONENT
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

from .diagnostics import summary
from .profiles import load_references
from .runtime import DOMAIN, EVENT_MAP_UPDATED, Device, runtime

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = ["switch", "sensor", "select", "button", "image"]
ENTITY = {vol.Required("entity_id"): cv.entity_id}
MODE = {vol.Optional("mode", default="map"): str}
ROOM_FIELDS = {
    vol.Optional("room_ids"): vol.Any(int, str, [vol.Any(int, str)]),
    vol.Optional("room_names"): vol.Any(str, [str]),
    vol.Optional("all_rooms"): bool,
    vol.Optional("map_id"): vol.Any(str, int),
}


def read(hass, fields, diagnostics=False):
    device = runtime(hass, fields["entity_id"])
    if diagnostics:
        if fields.get("mode", "map") not in ("map", "image", "map_store", "grid_rooms"):
            raise ServiceValidationError("Unsupported Q10 diagnostic mode. Use map")
        return summary(device)
    return device.response()


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/diagnostics", **ENTITY, **MODE})
@websocket_api.async_response
async def websocket_diagnostics(hass, connection, msg):
    send(hass, connection, msg, True)


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/get_rooms", **ENTITY})
@websocket_api.async_response
async def websocket_get_rooms(hass, connection, msg):
    send(hass, connection, msg, False)


def send(hass, connection, msg, diagnostics):
    try:
        connection.send_result(msg["id"], read(hass, msg, diagnostics))
    except HomeAssistantError as exc:
        connection.send_error(msg["id"], "invalid_request", str(exc))
    except Exception:
        connection.send_error(msg["id"], "map_error", "Q10 map data unavailable")


async def handle_clean_rooms(hass, call):
    device = runtime(hass, call.data["entity_id"])
    selection = device.validate(call.data, reuse=True)
    native = getattr(device.entity, "async_clean_segments", None)
    try:
        async with asyncio.timeout(15):
            if callable(native):
                await native([str(i) for i in selection.ids])
            else:
                await device.api.vacuum.clean_segments(list(selection.ids))
    except Exception as exc:
        # Never retry a command that might already have reached the robot.
        raise HomeAssistantError("Q10 cleaning command failed. Check robot state") from exc


async def handle_profile(hass, call):
    """Only direct administrator calls may change persistent floor associations."""
    user_id = call.context.user_id
    user = await hass.auth.async_get_user(user_id) if user_id else None
    if not user or not user.is_admin:
        raise ServiceValidationError("Room profiles require an administrator")
    runtime(hass, call.data["entity_id"]).configure_profiles(call.data)


async def async_setup(hass, config):
    if DOMAIN in hass.data and "store" in hass.data[DOMAIN]:
        return True
    store = Store(hass, 1, "roborock_q10.last_map")
    try:
        cache = await store.async_load()
    except Exception:
        cache = None
    try:
        references = await hass.async_add_executor_job(load_references)
    except (OSError, ValueError, TypeError) as err:
        raise HomeAssistantError("Invalid Q10 room reference file") from err
    hass.data[DOMAIN] = {"store": store, "cache": cache if isinstance(cache, dict) else {},
                         "devices": {}, "references": references}

    async def set_profile(call):
        await handle_profile(hass, call)

    hass.services.async_register(
        DOMAIN, "set_room_profile", set_profile,
        schema=vol.Schema({
            **ENTITY,
            vol.Required("operation"): vol.In(["confirm_references", "set", "remove"]),
            vol.Optional("map_id"): vol.Any(str, int),
            vol.Optional("map_name"): str,
            vol.Optional("rooms"): [{vol.Required("id"): vol.Any(int, str), vol.Required("name"): str}],
        }),
    )

    async def get_rooms(call):
        return read(hass, call.data)

    async def diagnose(call):
        return read(hass, call.data, True)

    async def select_rooms(call):
        device = runtime(hass, call.data["entity_id"])
        device.select(None)
        device.select(device.validate(call.data))

    async def clean_rooms(call):
        await handle_clean_rooms(hass, call)

    for name, handler, fields in (("get_rooms", get_rooms, {}), ("diagnose", diagnose, MODE)):
        hass.services.async_register(DOMAIN, name, handler, schema=vol.Schema({**ENTITY, **fields}),
                                     supports_response=SupportsResponse.OPTIONAL)
    for name, handler in (("select_rooms", select_rooms), ("clean_rooms", clean_rooms)):
        hass.services.async_register(DOMAIN, name, handler, schema=vol.Schema({**ENTITY, **ROOM_FIELDS}))
    websocket_api.async_register_command(hass, websocket_get_rooms)
    websocket_api.async_register_command(hass, websocket_diagnostics)
    return True


async def async_setup_entry(hass, entry):
    eid = entry.data["entity_id"]
    component = hass.data.get(DATA_COMPONENT)
    entity = component.get_entity(eid) if component else None
    devices = hass.data[DOMAIN]["devices"]
    if entity is None or eid in devices:
        raise ConfigEntryNotReady("Waiting for native Q10 vacuum")
    device = devices[eid] = Device(hass, entry, entity)
    scheduled = False

    @callback
    def track_native(event):
        nonlocal scheduled
        current = hass.data[DATA_COMPONENT].get_entity(eid)
        if scheduled or device.closed:
            return
        if current is None or not current.available:
            device.select(None)
            if device.source == "live":
                device.invalidate()
            return
        if current is not entity or current.coordinator.api is not device.api:
            scheduled = True
            hass.config_entries.async_schedule_reload(entry.entry_id)
        elif event.data.get("old_state") is None or event.data["old_state"].state == "unavailable":
            device.changed()

    try:
        await device.start()
        entry.async_on_unload(async_track_state_change_event(hass, [eid], track_native))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        devices.pop(eid, None)
        await device.close()
        raise
    return True


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    device = hass.data[DOMAIN]["devices"].pop(entry.data["entity_id"], None)
    if device:
        await device.close()
    return True
