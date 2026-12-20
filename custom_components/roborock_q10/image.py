import logging


from homeassistant.components.image import ImageEntity
from homeassistant.core import callback
from homeassistant.util import dt as dt_util


from .runtime import EVENT_MAP_UPDATED, runtime
_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the mirrored Q10 map image."""
    entity_id = entry.data.get("entity_id")
    if not entity_id:
        return

    device = runtime(hass, entity_id)
    known = set()

    @callback
    def discover(event=None):
        if device.closed or (event and event.data.get("entity_id") != entity_id):
            return
        added = device.floors.keys() - known
        if added:
            known.update(added)
            async_add_entities([FloorImage(hass, entity_id, mid) for mid in sorted(added)])

    async_add_entities([RoborockQ10MirroredMapImage(hass, entity_id)])
    entry.async_on_unload(hass.bus.async_listen(EVENT_MAP_UPDATED, discover))
    discover()


class RoborockQ10MirroredMapImage(ImageEntity):
    """Display the Q10 map aligned."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_content_type = "image/png"
    _attr_translation_key = "mirrored_map"

    def __init__(self, hass, vacuum_entity_id):
        """Initialize the mirrored Q10 map image."""
        self.hass = hass
        ImageEntity.__init__(self, hass)
        self._vacuum_entity_id = vacuum_entity_id

        object_id = vacuum_entity_id.split(".", 1)[1]

        self._attr_unique_id = f"{vacuum_entity_id}_mirrored_map"
        self.entity_id = f"image.{object_id}_mirrored_map"


    async def async_added_to_hass(self):
        """Register for Q10 map updates."""
        _LOGGER.debug("Q10 MIRRORED MAP async_added_to_hass")
        await super().async_added_to_hass()
        from homeassistant.helpers import entity_registry as er
        registry = er.async_get(self.hass)
        vacuum_entry = registry.async_get(self._vacuum_entity_id)
        if vacuum_entry and vacuum_entry.device_id:
            registry.async_update_entity(
                self.entity_id,
                device_id=vacuum_entry.device_id,
            )
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_MAP_UPDATED,
                self._handle_map_updated,
            )
        )

        self._sync()

    @callback
    def _handle_map_updated(self, event):
        if event.data.get("entity_id") == self._vacuum_entity_id:
            self._sync()
            self.async_write_ha_state()

    def _sync(self):
        device = runtime(self.hass, self._vacuum_entity_id)
        self._attr_available = device.png is not None
        self._attr_image_last_updated = (
            dt_util.parse_datetime(device.updated) if device.updated else None
        )

    @property
    def extra_state_attributes(self):
        device = runtime(self.hass, self._vacuum_entity_id)
        return {"source": device.source, "map_id": device.frame.map_id if device.frame else None}

    async def async_image(self):
        return runtime(self.hass, self._vacuum_entity_id).png


class FloorImage(RoborockQ10MirroredMapImage):
    """Last validated image of a single map, never a command target."""

    _attr_translation_key = "floor_map"

    def __init__(self, hass, eid, mid):
        super().__init__(hass, eid)
        self.mid = mid
        self._attr_translation_placeholders = {"map_id": mid}
        self._attr_unique_id = f"{eid}_map_{mid}"
        from homeassistant.util import slugify

        self.entity_id = f"image.{eid.split('.', 1)[1]}_map_{slugify(mid) or 'floor'}"
        self._last = None
        self._active = False

    def _sync(self):
        floor = runtime(self.hass, self._vacuum_entity_id).floors[self.mid]
        self._last = floor
        self._active = self.active
        self._attr_available = True
        stamp = floor.record["updated_at"]
        self._attr_image_last_updated = dt_util.parse_datetime(stamp) if stamp else None

    @callback
    def _handle_map_updated(self, event):
        if event.data.get("entity_id") != self._vacuum_entity_id:
            return
        device = runtime(self.hass, self._vacuum_entity_id)
        if device.floors[self.mid] is self._last and self._active == self.active:
            return
        self._sync()
        self.async_write_ha_state()

    @property
    def active(self):
        device = runtime(self.hass, self._vacuum_entity_id)
        return device.source == "live" and device.frame.map_id == self.mid

    @property
    def extra_state_attributes(self):
        return {"map_id": self.mid, "source": "live" if self.active else "cached"}

    async def async_image(self):
        return runtime(self.hass, self._vacuum_entity_id).floors[self.mid].png
