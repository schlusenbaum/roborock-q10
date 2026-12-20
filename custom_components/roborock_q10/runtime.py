"""One subscription, one render worker and one pending frame per vacuum."""

import asyncio
import logging
from time import perf_counter

from homeassistant.components.vacuum import DATA_COMPONENT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .catalog import LIMIT, Floor, describe, load_floor, room_signature
from .map_helpers import render, restore, snapshot, transform
from .profiles import OPTION, updated_profiles
from .rooms import Selection, names, resolve

DOMAIN = "roborock_q10"
EVENT_MAP_UPDATED = DOMAIN + "_map_updated"
SELECTED = DOMAIN + "_selected_rooms_updated"
_LOGGER = logging.getLogger(__name__)


def runtime(hass, eid):
    state = hass.data[DOMAIN].get("devices", {}).get(eid)
    if state is None or state.closed:
        raise ServiceValidationError("Q10 entry is not loaded")
    return state


class Device:
    def __init__(self, hass, entry, entity):
        self.hass = hass
        self.entry = entry
        self.entity = entity
        self.eid = entity.entity_id
        self.api = entity.coordinator.api
        self.frame = self.target = self.worker = self.initial = self.published = None
        self.png = self.size = self.updated = self.duration = None
        self.centres = {}
        self.encoded = None
        self.source = "unavailable"
        self.last_error = None
        self.closed = self.requesting = False
        self.last_request = float("-inf")
        self.events = self.renders = self.requests = 0
        self.unsub = None
        self.blocked_png = self.rejected = None
        self.selection = None
        self.floors = {}
        self.references = hass.data[DOMAIN].get("references", {}).get(self.eid, {})
        self.duplicate_reports = set()
        self.conflicts = set()
        self.recheck = set()

    @property
    def orientation(self):
        frame = self.target[0] if self.target else self.frame
        return self.settings(frame.map_id if frame else None)

    def settings(self, mid):
        opts = self.entry.options
        opts = opts.get("q10_floors", {}).get(mid, opts)
        return (int(opts.get("map_rotation", 180)),
                opts.get("map_mirror_horizontal", False),
                opts.get("map_mirror_vertical", False))

    def configure(self, option, value):
        if not self.frame or self.source != "live" or self.frame.map_id not in self.floors:
            raise ServiceValidationError("Wait for a live catalogued map")
        mid = self.frame.map_id
        angle, horizontal, vertical = self.settings(mid)
        settings = {"map_rotation": angle, "map_mirror_horizontal": horizontal,
                    "map_mirror_vertical": vertical}
        settings[option] = value
        floors = dict(self.entry.options.get("q10_floors", {}))
        if mid not in floors and len(floors) >= LIMIT:
            raise ServiceValidationError("Floor settings limit reached")
        floors[mid] = settings
        self.hass.config_entries.async_update_entry(
            self.entry, options={**self.entry.options, "q10_floors": floors}
        )
        self.reorient()

    @property
    def selected(self):
        if isinstance(self.selection, Selection):
            return self.selection.display()
        return names(self.selection)

    def configure_profiles(self, data):
        try:
            profiles = updated_profiles(self, data)
        except (TypeError, ValueError) as err:
            raise ServiceValidationError(str(err)) from err
        self.hass.config_entries.async_update_entry(
            self.entry, options={**self.entry.options, OPTION: profiles}
        )
        self.select(None)
        if self.frame:
            self.check_floors()
        self.notify(DOMAIN + "_rooms_updated")

    def profile(self, mid):
        return self.entry.options.get(OPTION, {}).get(mid) or self.references.get(mid)

    def reported(self, mid):
        if self.frame and self.frame.map_id == mid:
            return self.frame.rooms
        if mid in self.floors:
            return room_signature(self.floors[mid].record)
        return ()

    def room_status(self, mid):
        if mid in self.conflicts:
            return "conflict"
        if mid in self.recheck:
            return "recheck"
        if self.frame and self.frame.map_id == mid and not self.frame.native_consistent:
            return "mismatch"
        reported = self.reported(mid)
        if not reported:
            return "missing"
        if profile := self.profile(mid):
            if room_signature(profile) != reported:
                return "mismatch"
            if mid not in self.entry.options.get(OPTION, {}):
                return "unconfirmed"
        if self.frame and self.frame.map_id == mid:
            return self.source
        return "cached" if mid in self.floors else "unavailable"

    def _unique_live_match(self, frame, peers):
        """Resolve only the active member of an otherwise ambiguous group."""
        mid = frame.map_id
        if (self.source != "live" or not frame.packet_verified
                or mid not in self.floors or mid not in peers):
            return False
        # A reference, a count, or the absence of another known profile
        # cannot establish that the current room IDs belong to this map.
        confirmed = self.entry.options.get(OPTION, {})
        if not peers.issubset(confirmed):
            return False
        matches = {key for key, record in confirmed.items()
                   if room_signature(record) == frame.rooms}
        return matches == {mid}

    def check_floors(self):
        """Keep duplicate observations separate from unresolved conflicts."""
        groups = {}
        for mid, floor in self.floors.items():
            if signature := room_signature(floor.record):
                groups.setdefault(signature, set()).add(mid)
        if self.frame.map_id and self.frame.rooms:
            groups.setdefault(self.frame.rooms, set()).add(self.frame.map_id)
        collisions = {mid for ids in groups.values() if len(ids) > 1 for mid in ids}
        self.duplicate_reports = collisions
        blocked = collisions.copy()
        mid = self.frame.map_id
        if mid in collisions and self._unique_live_match(self.frame, groups[self.frame.rooms]):
            blocked.discard(mid)
        if blocked != self.conflicts:
            _LOGGER.debug("Q10 %s duplicate reports=%s blocked=%s",
                          self.eid, sorted(collisions), sorted(blocked))
        self.conflicts = blocked
        self.recheck.intersection_update(self.floors)
        self.recheck.update(blocked)
        if self.source == "live" and self.frame.rooms and mid not in blocked:
            self.recheck.discard(self.frame.map_id)
        if self.room_status(self.frame.map_id) != "live":
            self.select(None)

    def display_pairs(self, mid):
        if profile := self.profile(mid):
            return room_signature(profile)
        return () if mid in self.recheck else self.reported(mid)

    @property
    def room_pairs(self):
        return self.display_pairs(self.frame.map_id) if self.frame else ()

    @property
    def room_commands_allowed(self):
        return bool(self.frame and self.online() and self.room_status(self.frame.map_id) == "live")

    def room_info(self, mid):
        status = self.room_status(mid)
        profile = self.profile(mid)
        if mid in self.entry.options.get(OPTION, {}):
            source = "confirmed"
        elif profile:
            source = "reference"
        else:
            source = status if status in ("live", "cached") else "unavailable"
        return {
            "room_status": status,
            "duplicate_room_report": mid in self.duplicate_reports,
            "room_source": source,
            "room_commands_allowed": bool(self.frame and self.frame.map_id == mid
                                          and self.room_commands_allowed),
            "map_name": (profile.get("map_name") or None) if profile else None,
            "reported_room_count": len(self.reported(mid)),
        }

    @property
    def rooms(self):
        return [{"id": rid, "name": name} for rid, name in self.room_pairs]

    def notify(self, event=EVENT_MAP_UPDATED):
        self.hass.bus.async_fire(event, {"entity_id": self.eid})

    def select(self, selection):
        if self.selection != selection:
            self.selection = selection
            self.notify(SELECTED)

    def online(self):
        return (not self.closed and self.hass.data[DATA_COMPONENT].get_entity(self.eid)
                is self.entity and self.entity.coordinator.api is self.api
                and self.entity.available)

    def validate(self, fields, reuse=False):
        if not self.online() or self.source != "live" or self.frame is None:
            raise ServiceValidationError("Wait for a live Q10 map")
        status = self.room_status(self.frame.map_id)
        if status != "live":
            raise ServiceValidationError(f"Room commands blocked ({status}). Check live map and profile")
        try:
            current = snapshot(self.api)
            # The packet can change after the last callback but before a
            # service or button press. Do not rely on the displayed state.
            if current.map_id in self.duplicate_reports and (
                not current.packet_verified
                or (current.width, current.height) != (self.frame.width, self.frame.height)
            ):
                self.select(None)
                raise ValueError("Live Q10 floor verification changed. Wait for a new map")
            if (not current.native_consistent or current.key != self.frame.key
                    or not current.png or current.png == self.blocked_png):
                self.select(None)
                raise ValueError("Map changed. Select rooms again")
            return resolve(current.key, fields, self.selection if reuse else None)
        except (ValueError, TypeError, AttributeError) as err:
            raise ServiceValidationError(str(err)) from err

    def error(self, reason):
        if reason != self.last_error:
            _LOGGER.warning("Q10 %s: %s", self.eid, reason)
            self.last_error = reason

    async def start(self):
        item = self.hass.data[DOMAIN]["cache"].get(self.eid)
        if isinstance(item, dict):
            suspect = item.get("rooms_recheck", [])
            if isinstance(suspect, list):
                self.recheck.update(mid for mid in suspect[:LIMIT + 1] if isinstance(mid, str))
            saved = item.get("floors", {})
            if isinstance(saved, dict):
                for mid, record in saved.items():
                    if len(self.floors) >= LIMIT:
                        break
                    try:
                        if not isinstance(mid, str) or not dt_util.parse_datetime(record["updated_at"]):
                            continue
                        self.floors[mid] = await self.hass.async_add_executor_job(
                            load_floor, mid, record, self.settings(mid)
                        )
                    except Exception:
                        self.error("Invalid floor cache")
            try:
                cached = await self.hass.async_add_executor_job(restore, item)
                timestamp = item.get("updated_at")
                if not isinstance(timestamp, str) or not dt_util.parse_datetime(timestamp):
                    timestamp = None
                self.queue(cached, "cached", timestamp)
                # Compare the first live packet with BOTH previously stored
                # floors, even when the last active floor changed while offline.
                await self.worker
            except Exception:
                self.error("Invalid map cache")
        self.unsub = self.api.map.add_update_listener(self.changed)
        _LOGGER.debug("Added map listener %s", self.eid)
        self.changed()
        self.initial = self.entry.async_create_background_task(
            self.hass, self.bootstrap(), f"Q10 startup {self.eid}"
        )

    async def close(self):
        self.closed = True
        if self.unsub:
            try:
                self.unsub()
            except Exception:
                self.error("Map unsubscribe failed")
            self.unsub = None
            _LOGGER.debug("Removed map listener %s", self.eid)
        tasks = [t for t in (self.initial, self.worker) if t and not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.target = None

    async def bootstrap(self):
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(10)
            if self.source == "live" or (self.target and self.target[2] == "live"):
                return
            try:
                await self.request()
            except HomeAssistantError:
                self.error("Initial refresh failed")

    async def request(self):
        if not self.online():
            raise HomeAssistantError("Q10 offline")
        now = self.hass.loop.time()
        if self.requesting or now - self.last_request < 5:
            return
        self.requesting = True
        self.last_request = now
        self.requests += 1
        try:
            async with asyncio.timeout(8):
                refresh = getattr(self.api.map, "refresh", None) or self.api.refresh
                await refresh()
                self.changed()
                if not self.closed and self.source != "live" and not (
                    self.target and self.target[2] == "live"
                ) and hasattr(self.api, "command"):
                    from roborock.data.b01_q10.b01_q10_code_mappings import B01_Q10_DP
                    await self.api.command.send(B01_Q10_DP.COMMON, {"110": 1})
        except Exception as exc:
            raise HomeAssistantError("Q10 refresh failed") from exc
        finally:
            self.requesting = False

    def invalidate(self):
        self.published = self.target = None
        self.frame = self.png = self.size = self.encoded = None
        self.centres = {}
        self.select(None)
        if self.source != "unavailable":
            self.source = "unavailable"
            self.notify()
            self.notify(DOMAIN + "_rooms_updated")

    @callback
    def changed(self, *_):
        if self.closed:
            return
        self.events += 1
        if self.events % 100 == 0:
            _LOGGER.debug("%s received %d events, %d renders", self.eid, self.events, self.renders)
        try:
            frame = snapshot(self.api)
            old = self.target[0] if self.target else self.frame
            if old and frame.map_id is None and frame.rooms and old.rooms != frame.rooms:
                self.invalidate()
                return
            if not frame.png or frame.map_id is None:
                # A trace by itself cannot identify a new floor.
                if old and frame.map_id is not None and (
                    frame.map_id != old.map_id or (frame.rooms and frame.rooms != old.rooms)
                ):
                    self.blocked_png = old.png
                    self.invalidate()
                return
            if old and old.map_id is not None and old.map_id != frame.map_id:
                self.blocked_png = old.png
            if self.blocked_png == frame.png:
                self.invalidate()
                self.error("Waiting for matching map image")
                return
            self.blocked_png = None
            self.queue(frame, "live")
        except Exception as exc:
            self.invalidate()
            self.error(f"Invalid map ({type(exc).__name__})")

    def queue(self, frame, source, timestamp=None):
        key = (frame, self.settings(frame.map_id), source, timestamp)
        if key == self.target or key == self.rejected:
            return
        previous = self.frame
        if (previous and previous.map_id == frame.map_id and self.applied == key[1]
                and previous.png == frame.png and previous.grid == frame.grid
                and previous.pixels == frame.pixels and previous.width == frame.width
                and previous.height == frame.height):
            # A name correction or a cached-to-live transition can leave the
            # entire image unchanged. Supersede any worker still in flight.
            self.target = key
            if previous.rooms != frame.rooms:
                self.select(None)
            self.publish(key, (self.png, self.size, self.centres, self.encoded), image_changed=False)
            return
        if previous and previous.key != frame.key:
            self.invalidate()
        self.target = key
        if self.worker is None or self.worker.done():
            self.worker = self.entry.async_create_background_task(
                self.hass, self.process(), f"Q10 image {self.eid}"
            )

    def reorient(self):
        if self.target:
            frame, _, source, timestamp = self.target
            self.queue(frame, source, timestamp)

    async def process(self):
        while self.target and not self.closed:
            job = self.target
            frame, orientation, source, timestamp = job
            start = perf_counter()
            self.renders += 1
            try:
                result = await self.hass.async_add_executor_job(
                    render, frame, orientation, (self.frame, self.centres) if self.frame else None
                )
            except Exception as exc:
                if job is not self.target:
                    if self.target is self.published:
                        return
                    continue
                self.rejected = job
                self.invalidate()
                self.error(f"Image rejected ({type(exc).__name__})")
                return
            if self.closed:
                return
            if job is not self.target:
                if self.target is self.published:
                    return
                continue
            self.rejected = None
            self.duration = round((perf_counter() - start) * 1000, 2)
            _LOGGER.debug("%s map=%s rooms=%d render=%sms", self.eid, frame.map_id,
                          len(frame.rooms), self.duration)
            self.publish(job, result)
            return

    def publish(self, job, result, image_changed=True):
        frame, orientation, source, timestamp = job
        self.published = job
        room_change = (not self.frame or self.frame.key != frame.key or self.source != source
                       or self.frame.native_consistent != frame.native_consistent
                       or self.frame.packet_verified != frame.packet_verified)
        self.frame, self.source, self.applied = frame, source, orientation
        self.png, self.size, self.centres, self.encoded = result
        self.updated = timestamp if source == "cached" else dt_util.utcnow().isoformat()
        self.last_error = None
        if frame.map_id and (frame.map_id in self.floors or len(self.floors) < LIMIT):
            self.floors[frame.map_id] = Floor(self.record(self.encoded), self.png, self.size, orientation)
        self.check_floors()
        if source == "live":
            try:
                self.save(self.encoded)
            except Exception:
                self.error("Map cache save failed")
        if image_changed or room_change:
            self.notify()
        if room_change:
            self.notify(DOMAIN + "_rooms_updated")

    def record(self, encoded):
        return {
            "map_id": self.frame.map_id, "width": self.frame.width, "height": self.frame.height,
            "rooms": [{"id": rid, "name": name} for rid, name in self.frame.rooms],
            "image": encoded, "updated_at": self.updated,
        }

    def save(self, encoded):
        data = self.hass.data[DOMAIN]
        data["cache"][self.eid] = {
            **self.record(encoded),
            "rooms_recheck": sorted(self.recheck),
            "floors": {mid: floor.record for mid, floor in self.floors.items()
                       if mid != self.frame.map_id},
        }
        data["store"].async_delay_save(lambda: dict(data["cache"]), 30)

    def response(self):
        frame = self.frame
        result = {"entity_id": self.eid, "source": self.source, "rooms": [],
                  "room_commands_allowed": False}
        result["room_status"] = self.room_status(frame.map_id) if frame else "unavailable"
        result["maps"] = []
        for mid, floor in self.floors.items():
            item = describe(mid, floor)
            item.update(self.room_info(mid))
            item["rooms"] = [{"id": rid, "name": name} for rid, name in self.display_pairs(mid)]
            item["reported_rooms"] = [{"id": rid, "name": name} for rid, name in self.reported(mid)]
            result["maps"].append(item)
        if not frame:
            return result
        result.update(self.room_info(frame.map_id))
        result.update(active_map_id=frame.map_id if self.source == "live" else None,
                      map_width=frame.width, map_height=frame.height,
                      image_width=self.size[0], image_height=self.size[1],
                      rotation=self.applied[0], mirror_horizontal=self.applied[1],
                      mirror_vertical=self.applied[2])
        for rid, name in self.room_pairs:
            row = {"id": str(rid), "name": name}
            if result["room_status"] == "live" and rid in self.centres:
                x, y = self.centres[rid]
                u, v, w, h = transform(x, y, frame.width, frame.height, self.applied)
                row.update(x=x, y=y, map_width=frame.width, map_height=frame.height,
                           image_x=(u + .5) * self.size[0] / w - .5,
                           image_y=(v + .5) * self.size[1] / h - .5)
            result["rooms"].append(row)
        return result
