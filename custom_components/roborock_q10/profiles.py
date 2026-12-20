"""Display references and operator-confirmed room mappings. Never send commands."""

import json
from pathlib import Path

from .catalog import LIMIT
from .rooms import number

OPTION = "q10_room_profiles"


def normalize(record):
    """Validate all rows, preserving duplicate names but rejecting duplicate IDs."""
    if not isinstance(record, dict):
        raise ValueError("Invalid room profile")
    name = record.get("map_name", "")
    if not isinstance(name, str) or len(name) > 100:
        raise ValueError("Invalid map name")
    rows = record.get("rooms")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 128:
        raise ValueError("Provide the complete room list")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected id and name for each room")
        rid = number(row.get("id"))
        label = row.get("name")
        if rid in result or not isinstance(label, str) or not label.strip() or len(label) > 120:
            raise ValueError("Duplicate ID or invalid room name")
        result[rid] = label.strip()
    return {"map_name": name.strip(),
            "rooms": [{"id": rid, "name": label} for rid, label in sorted(result.items())]}


def load_references(path=None):
    """Read optional, private installation data once in the executor."""
    if path is None:
        path = Path(__file__).with_name("room_references.json")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    if len(raw) > 262144:
        raise ValueError("Reference file too large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected a mapping per vacuum")
    result = {}
    for eid, maps in data.items():
        if not eid.startswith("vacuum.") or not isinstance(maps, dict) or len(maps) > LIMIT:
            raise ValueError("Invalid vacuum or map list")
        result[eid] = {mid: normalize(record) for mid, record in maps.items()}
    return result


def updated_profiles(device, data):
    """Build a complete replacement first. Never partly apply invalid requests."""
    profiles = dict(device.entry.options.get(OPTION, {}))
    action = data["operation"]
    fields = set(data) - {"entity_id", "operation"}
    if action == "confirm_references":
        if fields or not device.references:
            raise ValueError("Expected bundled references and no additional fields")
        for mid, record in device.references.items():
            if mid not in device.floors:
                raise ValueError("Visit both referenced maps before confirming")
            if mid in profiles and profiles[mid] != record:
                raise ValueError("Existing manual profile differs. Edit it explicitly")
            profiles[mid] = normalize(record)
    elif action == "set":
        mid = str(data.get("map_id", ""))
        if mid not in device.floors:
            raise ValueError("Unknown map ID")
        profiles[mid] = normalize(data)
    elif action == "remove":
        mid = str(data.get("map_id", ""))
        if fields != {"map_id"} or mid not in profiles:
            raise ValueError("Supply the map_id of a saved profile")
        del profiles[mid]
    else:
        raise ValueError("Unknown operation")
    if len(profiles) > LIMIT:
        raise ValueError("Room profile limit reached")
    return profiles
