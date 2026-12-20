"""Bounded local snapshots. A map ID always comes from a Q10 packet."""

from dataclasses import dataclass

from .map_helpers import render, restore

LIMIT = 4


@dataclass(frozen=True)
class Floor:
    record: dict
    png: bytes
    size: tuple
    orientation: tuple


def load_floor(mid, record, orientation):
    """Called sequentially in the executor during setup."""
    frame = restore(record)
    if not mid or frame.map_id != mid or not record.get("updated_at"):
        raise ValueError("Invalid cached floor")
    png, size, _, _ = render(frame, orientation)
    return Floor(record, png, size, orientation)


def room_signature(record):
    """Compare entire ID/name mappings, ignoring order, never just counts."""
    return tuple(sorted((int(r["id"]), r["name"]) for r in record["rooms"]))


def describe(mid, floor):
    """Do not return encoded images to callers."""
    return {
        "map_id": mid,
        "map_width": floor.record.get("width"),
        "map_height": floor.record.get("height"),
        "image_width": floor.size[0],
        "image_height": floor.size[1],
        "rotation": floor.orientation[0],
        "mirror_horizontal": floor.orientation[1],
        "mirror_vertical": floor.orientation[2],
        "updated_at": floor.record["updated_at"],
    }
