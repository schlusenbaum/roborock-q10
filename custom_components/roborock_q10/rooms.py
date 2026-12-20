"""Validate complete selections before issuing any command."""

from collections import Counter
from dataclasses import dataclass


def names(value):
    """Read legacy display values without authorizing legacy selections."""
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value):
        return value
    return []


def number(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value <= 0:
        raise ValueError("Expected a positive room ID")
    return value


def labels(rooms):
    counts = Counter(name for _, name in rooms)
    result = {}
    reserved = {"all", "Alle"}
    for rid, name in rooms:
        label = name
        if counts[name] > 1 or name in reserved:
            label = f"{name} [{rid}]"
        while label in result or (label != name and label in counts):
            label += f" [{rid}]"
        result[label] = rid
    return result


@dataclass(frozen=True)
class Selection:
    key: tuple
    ids: tuple[int, ...]
    entire: bool = False

    def display(self):
        return [label for label, rid in labels(self.key[1]).items() if rid in self.ids]


def resolve(key, fields, previous=None):
    """Key includes the actual map ID and the sorted ID/name pairs."""
    map_id, rooms = key
    if not rooms or map_id is None:
        raise ValueError("A live Q10 map with rooms and map ID is required")
    if "map_id" in fields and str(fields["map_id"]) != map_id:
        raise ValueError("Active Q10 map has changed")
    explicit = fields.keys() & {"room_names", "room_ids", "all_rooms"}
    if not explicit:
        if isinstance(previous, Selection) and previous.key == key and previous.ids:
            return previous
        raise ValueError("Select rooms first or explicitly use all_rooms")
    known = dict(rooms)
    if "all_rooms" in explicit:
        if fields["all_rooms"] is not True or len(explicit) != 1:
            raise ValueError("Use all_rooms: true alone")
        return Selection(key, tuple(known), True)
    ids = []
    for field in ("room_ids", "room_names"):
        if field not in explicit:
            continue
        values = fields[field]
        if not isinstance(values, list):
            values = [values]
        if not values:
            raise ValueError("Empty room selection")
        for value in values:
            if field == "room_names":
                matches = [rid for rid, name in rooms if name == value]
                if len(matches) != 1:
                    raise ValueError("Unknown or ambiguous room name. Use room_ids")
                rid = matches[0]
            else:
                rid = number(value)
            if rid not in known:
                raise ValueError("Unknown room ID for active map")
            if rid not in ids:
                ids.append(rid)
    return Selection(key, tuple(ids))
