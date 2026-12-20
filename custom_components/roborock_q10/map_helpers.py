"""Copy Q10 state on the loop. Process only immutable input in a worker."""

import base64
from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from .rooms import number

MAX_BYTES = 8_000_000
MAX_PIXELS = 12_000_000


@dataclass(frozen=True)
class Frame:
    map_id: str | None
    rooms: tuple
    width: int
    height: int
    pixels: tuple
    grid: bytes
    png: bytes
    native_consistent: bool = True
    packet_verified: bool = False

    @property
    def key(self):
        return self.map_id, self.rooms


def snapshot(api):
    trait = api.map
    packet = getattr(trait, "map_packet", None)
    if packet is None:
        packet = getattr(trait, "_map_packet", None)  # B01 compatibility
    mid = getattr(packet, "map_id", None)
    public = getattr(trait, "map_id", None)
    if public is not None and mid is not None and str(public) != str(mid):
        raise ValueError("Map transition")
    mid = public if mid is None else mid
    if type(mid) not in (int, str) or not str(mid).strip():
        mid = None
    # Keep room IDs, labels and pixel values tied to the same packet as the grid.
    packet_rooms = getattr(packet, "rooms", None)
    native_rooms = getattr(trait, "rooms", None)
    has_both = (getattr(packet, "map_id", None) is not None
                and packet_rooms is not None and native_rooms is not None)
    if packet_rooms is None:
        packet_rooms = native_rooms
    rooms = tuple(packet_rooms or ())
    pairs = tuple(sorted((number(r.id), r.name) for r in rooms))
    if len(dict(pairs)) != len(pairs) or any(
        not isinstance(name, str) or not name.strip() for _, name in pairs
    ):
        raise ValueError("Invalid rooms")
    consistent = True
    if native_rooms is not None and native_rooms is not packet_rooms:
        consistent = pairs == tuple(sorted((number(r.id), r.name) for r in native_rooms))
    width = getattr(packet, "width", 0) or 0
    height = getattr(packet, "height", 0) or 0
    grid = getattr(packet, "grid", None)
    if not isinstance(grid, (bytes, bytearray, memoryview, list, tuple)):
        grid = b""
    if type(width) is not int or type(height) is not int or min(width, height) < 0:
        raise ValueError("Invalid map dimensions")
    if len(grid) > MAX_PIXELS or len(grid) != width * height:
        grid = b""
    pixels = tuple(sorted((number(r.id), getattr(r, "pixel_value", None)) for r in rooms))
    image = getattr(trait, "image_content", None)
    if not isinstance(image, (bytes, bytearray, memoryview)) or len(image) > MAX_BYTES:
        image = b""
    # The trait may expose the very same objects. This verifies consistency,
    # not two independent observations of the robot's physical location.
    verified = bool(mid is not None and has_both and consistent and pairs and width and height)
    return Frame(str(mid) if mid is not None else None, pairs, width, height,
                 pixels, bytes(grid), bytes(image), consistent, verified)


def transform(x, y, w, h, orientation, inverse=False):
    """Map zero-based grid cell centres, counterclockwise then flip."""
    angle, horizontal, vertical = orientation
    if inverse:
        x = w - 1 - x if horizontal else x
        y = h - 1 - y if vertical else y
        angle = -angle
    for _ in range((angle % 360) // 90):
        x, y, w, h = y, w - 1 - x, h, w
    if not inverse:
        x = w - 1 - x if horizontal else x
        y = h - 1 - y if vertical else y
    return x, y, w, h


def centroids(frame):
    totals = {p: [0, 0, 0] for _, p in frame.pixels if isinstance(p, int)}
    for index, value in enumerate(frame.grid):
        if (acc := totals.get(value)) is not None:
            acc[0] += index % frame.width
            acc[1] += index // frame.width
            acc[2] += 1
    result = {}
    for rid, pixel in frame.pixels:
        x, y, count = totals.get(pixel, (0, 0, 0))
        if count:
            result[rid] = round(x / count), round(y / count)
    return result


def render(frame, orientation, previous=None):
    """Return aligned PNG, dimensions, raw centres and storage payload."""
    angle, horizontal, vertical = orientation
    with Image.open(BytesIO(frame.png), formats=["PNG"]) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ValueError("Oversized PNG")
        source.load()
        image = source.rotate(angle, expand=True) if angle else source
        if horizontal:
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if vertical:
            image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        png = frame.png
        if image is not source:
            output = BytesIO()
            image.save(output, format="PNG", compress_level=2)
            png = output.getvalue()
        size = image.size
    centres = (previous[1] if previous and previous[0].grid == frame.grid
               and previous[0].pixels == frame.pixels and previous[0].width == frame.width
               else centroids(frame))
    return png, size, centres, base64.b64encode(frame.png).decode("ascii")


def restore(item):
    raw = item["image"]
    if not isinstance(raw, str) or len(raw) > MAX_BYTES * 4 // 3 + 4:
        raise ValueError("Invalid cache")
    rooms = tuple(sorted((number(r["id"]), r["name"]) for r in item["rooms"]))
    if any(not isinstance(n, str) for _, n in rooms):
        raise ValueError("Invalid cache")
    mid = item.get("map_id")
    if mid is not None and not isinstance(mid, str):
        raise ValueError("Invalid map ID")
    return Frame(mid, rooms, item.get("width", 0),
                 item.get("height", 0), (), b"", base64.b64decode(raw, validate=True))
