"""Offline contract tests. HA registration and network I/O use test doubles."""

import asyncio
import datetime
import io
import json
import sys
import time
import tracemalloc
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from PIL import Image


def stub(path, **kw):
    module = sys.modules[path] = MagicMock(**kw)
    if "." in path:
        parent, name = path.rsplit(".", 1)
        setattr(sys.modules[parent], name, module)
    return module


class Error(Exception):
    pass


stub("voluptuous")
stub("homeassistant")
stub("homeassistant.components")
stub("homeassistant.components.vacuum", DATA_COMPONENT="vacuum")
stub("homeassistant.components.image", ImageEntity=type("ImageEntity", (), {"__init__": lambda self, hass: None}))
stub("homeassistant.components.sensor", SensorEntity=object)
stub("homeassistant.components.websocket_api", websocket_command=lambda _: lambda f: f,
     async_response=lambda f: f)
stub("homeassistant.core", callback=lambda f: f)
stub("homeassistant.const", __version__="test")
stub("homeassistant.exceptions", ConfigEntryNotReady=Error, HomeAssistantError=Error,
     ServiceValidationError=Error)
stub("homeassistant.helpers")
stub("homeassistant.helpers.event")
stub("homeassistant.helpers.storage")
stub("homeassistant.util", slugify=str, dt=NS(utcnow=lambda: datetime.datetime.now(datetime.UTC),
                                parse_datetime=datetime.datetime.fromisoformat))

from custom_components import roborock_q10 as q
from custom_components.roborock_q10 import map_helpers as m, rooms, runtime as get_device
from custom_components.roborock_q10.runtime import Device, DOMAIN
from custom_components.roborock_q10.image import RoborockQ10MirroredMapImage
from custom_components.roborock_q10.sensor import RoborockQ10SelectedRoomsSensor


def png(size=(8, 4), color=1):
    out = io.BytesIO()
    image = Image.new("RGB", size, (color, 0, 0))
    image.putpixel((0, 0), (0, 255, 0))
    image.save(out, "PNG")
    return out.getvalue()


def floor(mid=1, size=(8, 4)):
    return NS(_map_packet=NS(map_id=mid, width=4, height=2, grid=bytes(range(8))),
              rooms=[NS(id=i, name=n, pixel_value=i) for i, n in enumerate(
                  ("Studio", "Workshop", "Guest", "Guest", "Office", "Lab"), 1)],
              image_content=png(size, mid), refresh=AsyncMock(), add_update_listener=MagicMock())


class Rooms(unittest.TestCase):
    def test_old(self):
        for bad in (None, [], 42, {}, [None], " "):
            self.assertEqual(rooms.names(bad), [])
        self.assertEqual(rooms.names("Studio"), ["Studio"])
        self.assertEqual(rooms.names(["A", "B"]), ["A", "B"])
        with self.assertRaises(TypeError):
            list({"vacuum": None}.get("vacuum", []))

    def test_validation(self):
        key = m.snapshot(NS(map=floor())).key
        self.assertEqual(rooms.resolve(key, {"room_names": ["Studio", "Workshop"]}).ids, (1, 2))
        self.assertEqual(rooms.resolve(key, {"room_ids": [2, "3", 2]}).ids, (2, 3))
        self.assertEqual(rooms.resolve(key, {"room_ids": "3"}).display(), ["Guest [3]"])
        self.assertTrue(rooms.resolve(key, {"all_rooms": True}).entire)
        for data in ({}, {"room_ids": []}, {"room_ids": True}, {"room_ids": [1, 7]},
                     {"room_names": "Guest"}, {"room_names": "removed"}, {"all_rooms": False},
                     {"room_ids": 1, "map_id": 2}, {"all_rooms": True, "room_ids": 1}):
            with self.assertRaises(ValueError):
                rooms.resolve(key, data)

    def test_coordinates(self):
        frame = m.snapshot(NS(map=floor()))
        for angle in range(0, 360, 90):
            for h in (True, False):
                for v in (True, False):
                    opts = angle, h, v
                    data, size, centres, _ = m.render(frame, opts)
                    self.assertEqual(centres[1], (1, 0))
                    x, y, w, height = m.transform(0, 0, 8, 4, opts)
                    self.assertEqual(size, (w, height))
                    with Image.open(io.BytesIO(data)) as img:
                        self.assertEqual(img.getpixel((x, y)), (0, 255, 0))
                    self.assertEqual(m.transform(x, y, w, height, opts, True), (0, 0, 8, 4))


class RuntimeFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api = NS(map=floor(), vacuum=NS(clean_segments=AsyncMock()))
        self.eid = "vacuum.one"
        self.entity = NS(entity_id=self.eid, coordinator=NS(api=self.api), available=True)
        self.entry = NS(options={}, data={"entity_id": self.eid}, async_on_unload=MagicMock(),
                        async_create_background_task=lambda hass, coro, name: asyncio.create_task(coro))
        self.data = {"devices": {}, "store": MagicMock(), "cache": {}}
        self.hass = NS(loop=asyncio.get_running_loop(), async_add_executor_job=asyncio.to_thread,
                       data={DOMAIN: self.data, "vacuum": NS(get_entity=lambda _: self.entity)},
                       bus=NS(async_fire=MagicMock(), async_listen=MagicMock()),
                       config_entries=NS(async_forward_entry_setups=AsyncMock(),
                                         async_unload_platforms=AsyncMock(return_value=True)))
        self.d = Device(self.hass, self.entry, self.entity)
        self.data["devices"][self.eid] = self.d

    async def asyncTearDown(self):
        await self.d.close()

    async def update(self):
        self.d.changed()
        if self.d.worker:
            await self.d.worker

    async def clean(self, **kw):
        await q.handle_clean_rooms(self.hass, NS(data={"entity_id": self.eid, **kw}))

    def enable_profile_updates(self):
        self.hass.config_entries.async_update_entry = lambda entry, options: setattr(entry, "options", options)
        self.hass.auth = NS(async_get_user=AsyncMock(return_value=NS(is_admin=True)))

    async def profile(self, operation, **fields):
        call = NS(data={"entity_id": self.eid, "operation": operation, **fields},
                  context=NS(user_id="tester"))
        await q.handle_profile(self.hass, call)


class Runtime(RuntimeFixture):
    async def test_safe(self):
        await self.update()
        sensor = RoborockQ10SelectedRoomsSensor(self.hass, self.eid)
        self.assertEqual(sensor.native_value, "")
        for data in ({}, {"room_ids": []}, {"room_names": "Guest"}, {"room_ids": 10}):
            with self.assertRaises(Error):
                await self.clean(**data)
        self.api.vacuum.clean_segments.assert_not_awaited()
        self.d.select(self.d.validate({"all_rooms": True}))
        await self.clean()
        self.api.vacuum.clean_segments.assert_awaited_once_with([1, 2, 3, 4, 5, 6])
        self.entity.async_clean_segments = AsyncMock()
        await self.clean(room_ids=[2, "3"])
        self.entity.async_clean_segments.assert_awaited_once_with(["2", "3"])
        self.api.map = floor(2, (12, 8))
        with self.assertRaises(Error):
            await self.clean()
        await self.update()
        self.assertIsNone(self.d.selection)
        self.assertEqual(self.d.size, (12, 8))
        self.api.map = floor()
        await self.update()
        self.assertEqual(self.d.frame.map_id, "1")

    async def test_coalesce(self):
        waiting, resume = asyncio.Event(), asyncio.Event()
        async def hold(func, *args):
            waiting.set()
            await resume.wait()
            return await asyncio.to_thread(func, *args)
        self.hass.async_add_executor_job = hold
        self.d.changed()
        await waiting.wait()
        for i in range(2, 102):
            self.api.map = floor(i)
            self.d.changed()
        resume.set()
        await self.d.worker
        self.assertEqual(self.d.renders, 2)
        self.assertEqual(self.d.frame.map_id, "101")
        self.assertEqual(self.hass.bus.async_fire.call_count, 2)
        await self.update()
        self.assertEqual(self.d.renders, 2)
        self.entry.options["map_rotation"] = 90
        self.d.reorient()
        await self.d.worker
        self.assertEqual(self.d.size, (4, 8))
        self.assertEqual(self.d.renders, 3)

    async def test_corruption(self):
        self.api.map = NS()
        await self.update()
        self.assertIsNone(self.d.png)
        self.api.map = floor()
        await self.update()
        first = self.d.png
        self.api.map = NS(image_content=b"")
        await self.update()
        self.assertEqual(first, self.d.png)
        self.api.map = floor(2)
        self.api.map.image_content = first = self.d.frame.png
        await self.update()
        await self.update()
        self.assertIsNone(self.d.png)
        self.api.map.image_content = b"invalid"
        await self.update()
        self.assertIsNone(self.d.png)
        self.api.map = floor(2)
        await self.update()
        self.assertIsNotNone(self.d.png)

    async def test_readonly(self):
        await self.update()
        image = RoborockQ10MirroredMapImage.__new__(RoborockQ10MirroredMapImage)
        image.hass, image._vacuum_entity_id = self.hass, self.eid
        images = await asyncio.gather(*(image.async_image() for _ in range(40)))
        self.assertTrue(all(i is self.d.png for i in images))
        con = MagicMock()
        await q.websocket_diagnostics(self.hass, con, {"id": 1, "entity_id": self.eid})
        self.assertNotIn("Studio", json.dumps(con.send_result.call_args.args[1]))
        self.assertEqual(len(self.d.response()["rooms"]), 6)
        self.assertEqual(self.d.requests, 0)
        self.assertEqual(self.d.renders, 1)

    async def test_requests(self):
        await asyncio.gather(*(self.d.request() for _ in range(20)))
        self.api.map.refresh.assert_awaited_once()
        self.d.last_request = -100
        self.api.map.refresh.side_effect = ConnectionError()
        with self.assertRaises(Error):
            await self.d.request()
        self.assertFalse(self.d.requesting)
        self.entity.available = False
        with self.assertRaises(Error):
            await self.d.request()

    async def test_reload(self):
        self.data["devices"].clear()
        for _ in range(4):
            await q.async_setup_entry(self.hass, self.entry)
            d = get_device(self.hass, self.eid)
            await q.async_unload_entry(self.hass, self.entry)
            self.assertTrue(d.initial.done() and d.worker.done())
            self.assertFalse(self.data["devices"])
        self.assertEqual(self.api.map.add_update_listener.return_value.call_count, 4)

    async def test_cache(self):
        await self.update()
        other = Device(self.hass, self.entry, NS(entity_id="vacuum.two", coordinator=NS(api=NS(map=floor(2)))))
        other.changed()
        await other.worker
        self.assertEqual(other.frame.map_id, "2")
        self.assertEqual(self.d.frame.map_id, "1")
        await other.close()
        self.api.map = NS(add_update_listener=MagicMock(), refresh=AsyncMock())
        self.d = Device(self.hass, self.entry, self.entity)
        await self.d.start()
        await self.d.worker
        self.assertEqual(self.d.source, "cached")
        with self.assertRaises(Error):
            self.d.validate({"room_ids": 1})

    async def test_late_unload(self):
        started = asyncio.Event()
        async def hold(*args):
            started.set()
            await asyncio.Event().wait()
        self.hass.async_add_executor_job = hold
        self.d.changed()
        await started.wait()
        await self.d.close()
        self.d.changed()
        self.assertTrue(self.d.worker.done())
        self.hass.bus.async_fire.assert_not_called()

    async def test_timeout_no_retry(self):
        await self.update()
        self.entity.async_clean_segments = AsyncMock(side_effect=TimeoutError)
        with self.assertRaises(Error):
            await self.clean(room_ids=2)
        self.api.vacuum.clean_segments.assert_not_awaited()

    async def test_reported_conflict(self):
        map_a, map_b = "101", "202"
        down = ["Atrium", "Studio", "Library", "Workshop", "Pantry", "Gallery"]
        up = ["Pantry", "Office", "Guest", "Loft", "Library", "Guest"]

        def packet(mid, names):
            width, height = (160, 120) if mid == map_a else (192, 128)
            trait = floor(1 if mid == map_a else 2, (width * 4, height * 4))
            for room, name in zip(trait.rooms, names):
                room.name = name
            trait._map_packet = NS(map_id=mid, width=width, height=height,
                                   rooms=trait.rooms, grid=bytes(width * height))
            return trait

        self.api.map = packet(map_b, down)
        await self.update()
        self.api.map = packet(map_a, down)
        await self.update()
        data = self.d.response()
        self.assertEqual(self.d.conflicts, {map_a, map_b})
        self.assertEqual(data["rooms"], [])
        self.assertTrue(all(not row["rooms"] for row in data["maps"]))
        self.assertEqual(self.d.floors[map_b].size, (768, 512))
        self.assertEqual(self.d.floors[map_a].size, (640, 480))
        for args in ({"room_ids": 2}, {"room_names": "Studio"}, {"all_rooms": True}):
            with self.assertRaises(Error):
                await self.clean(**args)
        self.api.vacuum.clean_segments.assert_not_awaited()

        # Legacy cache has no flag. Startup on the opposite floor
        # must still detect the duplicate lists without any manual deletion.
        self.data["cache"][self.eid].pop("rooms_recheck")
        self.api.map = packet(map_b, down)
        restored = Device(self.hass, self.entry, self.entity)
        await restored.start()
        await restored.worker
        self.assertEqual(restored.conflicts, {map_a, map_b})
        self.assertEqual(restored.response()["room_status"], "conflict")
        await restored.close()

        self.api.map = packet(map_b, up)
        await self.update()
        self.assertEqual(self.d.recheck, {map_a})
        self.assertEqual(self.d.validate({"room_ids": 6}).ids, (6,))
        with self.assertRaises(Error):
            self.d.validate({"room_names": "Guest"})
        self.api.map = packet(map_a, down)
        await self.update()
        self.assertFalse(self.d.recheck)
        self.assertEqual(self.d.validate({"room_names": "Gallery"}).ids, (6,))
        self.assertEqual(self.d.response()["room_status"], "live")

    async def test_packet_bound_rooms(self):
        self.api.map._map_packet.rooms = [NS(id=3, name="Guest", pixel_value=3)]
        await self.update()
        self.assertEqual(self.d.rooms, [{"id": 3, "name": "Guest"}])
        self.assertFalse(self.d.room_commands_allowed)
        with self.assertRaises(Error):
            await self.clean(room_ids=3)
        self.api.map._map_packet.rooms = []
        with self.assertRaises(Error):
            await self.clean(room_ids=3)
        self.api.vacuum.clean_segments.assert_not_awaited()

    async def test_floor_cache(self):
        self.hass.config_entries.async_update_entry = lambda entry, options: setattr(entry, "options", options)
        await self.update()
        self.d.configure("map_rotation", 90)
        await self.d.worker
        first = self.d.png
        self.api.map = floor(2, (16, 8))
        await self.update()
        self.assertEqual(self.d.orientation, (180, False, False))
        self.assertEqual(self.d.floors["1"].png, first)
        self.assertEqual(len(self.d.response()["maps"]), 2)
        self.api.map = NS(add_update_listener=MagicMock(), refresh=AsyncMock())
        restored = Device(self.hass, self.entry, self.entity)
        await restored.start()
        await restored.worker
        self.assertEqual(restored.source, "cached")
        self.assertEqual(restored.floors["1"].png, first)
        self.assertEqual(restored.floors["2"].size, (16, 8))
        self.api.map = floor()
        restored.changed()
        await restored.worker
        self.assertEqual(restored.orientation, (90, False, False))
        self.assertEqual(restored.size, (4, 8))
        await restored.close()

    async def test_floor_discovery(self):
        from custom_components.roborock_q10.image import async_setup_entry

        await self.update()
        added = []
        await async_setup_entry(self.hass, self.entry, added.extend)
        discover = self.hass.bus.async_listen.call_args.args[1]
        event = NS(data={"entity_id": self.eid})
        discover(event)
        self.assertEqual(len(added), 2)
        original = await added[1].async_image()
        self.api.map = floor(2)
        await self.update()
        discover(event)
        discover(event)
        self.assertEqual(len(added), 3)
        self.assertEqual(added[1].extra_state_attributes["source"], "cached")
        self.assertEqual(added[2].extra_state_attributes["source"], "live")
        self.assertEqual(await added[1].async_image(), original)
        self.assertEqual(await added[2].async_image(), self.d.png)
        self.assertEqual(added[2]._attr_unique_id, "vacuum.one_map_2")
        self.assertEqual(self.d.requests, 0)

    async def test_floor_limit(self):
        for mid in range(1, 8):
            self.api.map = floor(mid)
            await self.update()
        self.assertEqual(len(self.d.floors), 4)
        self.assertEqual(self.d.frame.map_id, "7")

    async def test_benchmark(self):
        await asyncio.to_thread(lambda: None)
        for size in [(1024, 768), (2048, 1536)]:
            frames = [floor(i, size) for i in (1, 2)]
            for f in frames:
                f._map_packet = NS(map_id=1, width=256, height=192, grid=bytes([1]) * (256 * 192))
            import os
            if os.environ.get("Q10_TRACE"):
                tracemalloc.start()
            peak_gap = 0
            start = time.perf_counter()
            count = self.d.renders
            for i in range(8):
                self.api.map = frames[i % 2]
                for _ in range(20):
                    self.d.changed()
                while not self.d.worker.done():
                    before = time.perf_counter()
                    await asyncio.sleep(.005)
                    peak_gap = max(peak_gap, time.perf_counter()-before)
                await self.d.worker
                if i == 3:
                    half = tracemalloc.get_traced_memory()[0]
            current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            self.assertEqual(self.d.renders-count, 8)
            print(size, "ms/frame, max tick ms, delta KiB, peak KiB",
                  round((time.perf_counter()-start)*125, 1), round(peak_gap*1000, 1),
                  (current-half)//1024, peak//1024)

    async def test_profile_display_and_interlock(self):
        self.enable_profile_updates()
        down = ["Atrium", "Studio", "Library", "Workshop", "Pantry", "Gallery"]
        up = ["Pantry", "Office", "Guest", "Loft", "Library", "Guest"]
        map_a, map_b = "101", "202"

        def report(mid, names):
            trait = floor(1 if mid == map_a else 2)
            trait._map_packet.map_id = mid
            for room, name in zip(trait.rooms, names):
                room.name = name
            self.api.map = trait

        def rows(names):
            return [{"id": i, "name": name} for i, name in enumerate(names, 1)]

        self.d.references = {map_a: {"map_name": "Alpha", "rooms": rows(down)},
                             map_b: {"map_name": "Beta", "rooms": rows(up)}}
        report(map_a, down)
        await self.update()
        self.assertEqual(self.d.response()["room_status"], "unconfirmed")
        with self.assertRaises(Error):
            await self.profile("confirm_references")
        self.assertEqual(self.entry.options, {})
        report(map_b, down)
        await self.update()
        self.assertEqual(self.d.response()["room_source"], "reference")
        await self.profile("confirm_references")
        state = self.d.response()
        self.assertEqual(state["map_name"], "Beta")
        self.assertEqual(state["room_source"], "confirmed")
        self.assertEqual(state["room_status"], "conflict")
        self.assertFalse(state["room_commands_allowed"])
        self.assertEqual([r["name"] for r in state["rooms"]], up)
        self.assertNotIn("image_x", state["rooms"][0])
        self.assertEqual(state["maps"][1]["reported_rooms"], rows(down))
        self.assertEqual(state["maps"][1]["rooms"], rows(up))
        self.assertEqual(q.summary(self.d)["profile_mismatch_ids"], [map_b])
        self.assertNotIn("Guest", json.dumps(q.summary(self.d)))
        for args in ({"room_names": "Office"}, {"room_ids": 2}, {"all_rooms": True}, {}):
            with self.assertRaises(Error):
                await self.clean(**args)
        self.api.vacuum.clean_segments.assert_not_awaited()

        count = self.d.renders
        report(map_b, up)
        await self.update()
        self.assertEqual(self.d.renders, count)
        self.assertTrue(self.d.room_commands_allowed)
        with self.assertRaises(Error):
            await self.clean(room_names="Guest")
        with self.assertRaises(Error):
            await self.clean(map_id=map_a, room_ids=2)
        await self.clean(map_id=map_b, room_ids=[3, 6])
        self.api.vacuum.clean_segments.assert_awaited_once_with([3, 6])
        self.d.select(self.d.validate({"room_ids": 3}))
        report(map_b, down)
        await self.update()
        self.assertIsNone(self.d.selection)
        self.assertEqual(self.d.rooms, rows(up))
        self.assertFalse(self.d.room_commands_allowed)
        self.assertEqual(self.d.requests, 0)
        self.api.map = NS(add_update_listener=MagicMock(), refresh=AsyncMock())
        restored = Device(self.hass, self.entry, self.entity)
        try:
            await restored.start()
            self.assertEqual(restored.rooms, rows(up))
            self.assertEqual(restored.response()["room_source"], "confirmed")
            self.assertFalse(restored.room_commands_allowed)
            self.assertEqual(restored.display_pairs(map_a)[1], (2, "Studio"))
        finally:
            await restored.close()

    async def test_manual_profile_and_authorization(self):
        self.enable_profile_updates()
        await self.update()
        rows = self.d.rooms
        self.hass.auth.async_get_user.return_value = NS(is_admin=False)
        with self.assertRaises(Error):
            await self.profile("set", map_id=1, rooms=rows)
        self.hass.auth.async_get_user.return_value = NS(is_admin=True)
        for bad in ([], [rows[0], rows[0]], [{"id": True, "name": "Room"}],
                    [{"id": 1, "name": " "}]):
            with self.assertRaises(Error):
                await self.profile("set", map_id=1, rooms=bad)
        self.assertEqual(self.entry.options, {})
        self.entry.options["map_rotation"] = 180
        await self.profile("set", map_id=1, rooms=rows, map_name="Main")
        self.assertEqual(self.d.response()["map_name"], "Main")
        self.assertTrue(self.d.room_commands_allowed)
        self.api.map.rooms[1].name = "Changed"
        with self.assertRaises(Error):
            await self.clean(room_ids=2)
        await self.update()
        self.assertEqual(self.d.response()["room_status"], "mismatch")
        self.assertEqual(self.d.rooms, rows)
        with self.assertRaises(Error):
            await self.clean(room_ids=2)
        self.assertEqual(self.entry.options["map_rotation"], 180)
        await self.profile("remove", map_id="1")
        self.assertEqual(self.d.response()["room_source"], "live")
        self.assertEqual(self.d.rooms[1]["name"], "Changed")

    async def test_image_only_floor(self):
        self.enable_profile_updates()
        await self.update()
        await self.profile("set", map_id=1, rooms=self.d.rooms)
        self.api.map.rooms = []
        self.api.map.image_content = png((14, 8))
        await self.update()
        self.assertEqual(self.d.size, (14, 8))
        self.assertEqual(len(self.d.rooms), 6)
        self.assertEqual(self.d.room_status("1"), "missing")
        self.assertFalse(self.d.room_commands_allowed)
        with self.assertRaises(Error):
            await self.clean(all_rooms=True)
        self.api.vacuum.clean_segments.assert_not_awaited()

    async def test_references_are_device_specific(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from custom_components.roborock_q10.profiles import load_references
        with TemporaryDirectory() as temp:
            path = Path(temp) / "refs.json"
            self.assertEqual(load_references(path), {})
            path.write_text(json.dumps({self.eid: {"1": {"rooms": [{"id": 2, "name": "A"}]}}}))
            self.data["references"] = load_references(path)
            d = Device(self.hass, self.entry, self.entity)
            other = Device(self.hass, self.entry, NS(entity_id="vacuum.other", coordinator=self.entity.coordinator))
            self.assertTrue(d.references)
            self.assertFalse(other.references)
            self.assertIsNone(d.profile("2"))
            path.write_text('{"vacuum.one":{"1":{"rooms":[]}}}')
            with self.assertRaises(ValueError):
                load_references(path)

    async def test_native_change_before_command(self):
        self.api.map._map_packet.rooms = list(self.api.map.rooms)
        await self.update()
        self.assertTrue(self.d.room_commands_allowed)
        self.api.map.rooms = [NS(id=1, name="Unexpected")]
        with self.assertRaises(Error):
            await self.clean(room_ids=1)
        await self.update()
        self.assertFalse(q.summary(self.d)["packet_matches_native"])
        self.assertFalse(self.d.response()["room_commands_allowed"])
        self.api.vacuum.clean_segments.assert_not_awaited()


class ActiveFloorTests(RuntimeFixture):
    """Simulate two synthetic maps reporting identical segments."""

    map_a = "101"
    map_b = "202"
    downstairs = ("Atrium", "Studio", "Library", "Workshop", "Pantry", "Gallery")
    upstairs = ("Pantry", "Office", "Guest", "Loft", "Library", "Guest")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enable_profile_updates()
        self.d.entity.async_clean_segments = AsyncMock()
        self.native = self.d.entity.async_clean_segments
        self.d.references = {
            self.map_a: {"map_name": "Alpha", "rooms": self.rows(self.downstairs)},
            self.map_b: {"map_name": "Beta", "rooms": self.rows(self.upstairs)},
        }
        await self.visit(self.map_b)
        await self.visit(self.map_a)

    @staticmethod
    def rows(names):
        return [{"id": i, "name": n} for i, n in enumerate(names, 1)]

    async def visit(self, mid, names=None):
        trait = floor(1 if mid == self.map_a else 2)
        for room, name in zip(trait.rooms, names or self.downstairs, strict=True):
            room.name = name
        trait._map_packet.map_id = mid
        trait._map_packet.rooms = list(reversed(trait.rooms))
        self.d.api.map = trait
        await self.update()

    async def confirm(self):
        await self.profile("confirm_references")

    async def test_only_confirmed_active_floor_can_clean(self):
        self.assertFalse(self.d.room_commands_allowed)
        await self.confirm()
        state = self.d.response()
        self.assertTrue(state["room_commands_allowed"])
        self.assertEqual(state["room_status"], "live")
        maps = {row["map_id"]: row for row in state["maps"]}
        self.assertTrue(maps[self.map_a]["room_commands_allowed"])
        self.assertFalse(maps[self.map_b]["room_commands_allowed"])
        self.assertEqual(maps[self.map_b]["rooms"], self.rows(self.upstairs))
        diag = q.summary(self.d)
        self.assertTrue(diag["active_profile_resolves_duplicate"])
        self.assertEqual(diag["duplicate_report_map_ids"], [self.map_a, self.map_b])
        for key in ("room_conflict_map_ids", "profile_mismatch_ids", "rooms_recheck"):
            self.assertEqual(diag[key], [self.map_b])
        with self.assertRaises(Error):
            await self.clean(room_ids=[2], map_id=self.map_b)
        self.native.assert_not_awaited()
        await self.clean(room_ids=["2", 3], map_id=self.map_a)
        self.native.assert_awaited_once_with(["2", "3"])
        self.assertEqual(self.d.requests, 0)

    async def test_switch_and_return(self):
        await self.confirm()
        self.d.select(self.d.validate({"room_names": "Studio"}))
        await self.visit(self.map_b)
        self.assertIsNone(self.d.selection)
        self.assertFalse(self.d.room_commands_allowed)
        for args in ({}, {"room_ids": 2}, {"room_names": "Office"}, {"all_rooms": True}):
            with self.assertRaises(Error):
                await self.clean(**args)
        await self.visit(self.map_a)
        self.assertTrue(self.d.room_commands_allowed)
        with self.assertRaises(Error):
            await self.clean()
        self.native.assert_not_awaited()
        await self.clean(room_names="Studio")
        self.native.assert_awaited_once_with(["2"])

    async def test_missing_peer_or_ambiguous_profiles_block(self):
        await self.confirm()
        await self.profile("remove", map_id=self.map_b)
        self.assertFalse(self.d.room_commands_allowed)
        await self.profile("set", map_id=self.map_b, rooms=self.rows(self.downstairs))
        self.assertFalse(self.d.room_commands_allowed)
        with self.assertRaises(Error):
            await self.clean(all_rooms=True)
        self.native.assert_not_awaited()

    async def test_changed_evidence_before_press(self):
        await self.confirm()
        packet = self.d.api.map._map_packet
        self.d.select(self.d.validate({"room_ids": 2}))
        packet.width += 1
        with self.assertRaises(Error):
            await self.clean()
        self.assertIsNone(self.d.selection)
        packet.width -= 1
        del packet.rooms
        with self.assertRaises(Error):
            await self.clean(room_ids=2)
        await self.update()
        self.assertFalse(self.d.room_commands_allowed)
        await self.visit(self.map_a)
        self.d.api.map.rooms = [NS(id=1, name="Unexpected")]
        with self.assertRaises(Error):
            await self.clean(room_ids=2)
        self.native.assert_not_awaited()

    async def test_reverse_case_has_no_hardcoded_floor(self):
        await self.confirm()
        await self.visit(self.map_a, self.upstairs)
        self.assertFalse(self.d.room_commands_allowed)
        await self.visit(self.map_b, self.upstairs)
        self.assertTrue(self.d.room_commands_allowed)
        self.assertEqual(self.d.conflicts, {self.map_a})
        with self.assertRaises(Error):
            await self.clean(room_names="Guest")
        await self.clean(room_ids=[3, 6], map_id=self.map_b)
        self.native.assert_awaited_once_with(["3", "6"])

    async def test_cache_alone_cannot_resolve_conflict(self):
        await self.confirm()
        self.d.api.map = NS(add_update_listener=MagicMock(), refresh=AsyncMock())
        restored = Device(self.d.hass, self.d.entry, self.d.entity)
        try:
            await restored.start()
            self.assertEqual(restored.source, "cached")
            self.assertFalse(restored.room_commands_allowed)
            with self.assertRaises(Error):
                restored.validate({"room_ids": 2})
            await self.visit(self.map_a)
            restored.changed()
            await restored.worker
            self.assertTrue(restored.room_commands_allowed)
            self.assertEqual(restored.conflicts, {self.map_b})
        finally:
            await restored.close()

    async def test_cached_profiles_with_live_map_on_start(self):
        await self.confirm()
        cache = self.data["cache"][self.eid]
        cache["rooms_recheck"] = [self.map_a, self.map_b]
        # Private ZIP defaults are unnecessary once the options have been saved.
        restored = Device(self.hass, self.entry, self.entity)
        try:
            await restored.start()
            await restored.worker
            self.assertFalse(restored.references)
            self.assertTrue(restored.room_commands_allowed)
            self.assertEqual(restored.recheck, {self.map_b})
            self.assertEqual(restored.response()["room_source"], "confirmed")
            self.assertEqual(restored.validate({"room_ids": 3}).ids, (3,))
            self.assertEqual(restored.requests, 0)
            self.entity.available = False
            self.assertFalse(restored.room_commands_allowed)
            with self.assertRaises(Error):
                restored.validate({"room_ids": 3})
        finally:
            await restored.close()
