"""Read-only, JSON-safe diagnostics without maps, room names or API internals."""

from importlib.metadata import PackageNotFoundError, version
from homeassistant.const import __version__ as HA_VERSION


def library_version():
    try:
        return version("python-roborock")
    except PackageNotFoundError:
        return None


def summary(device):
    frame = device.frame
    return {
        "home_assistant": HA_VERSION,
        "source": device.source,
        "active_map_id": frame.map_id if frame and device.source == "live" else None,
        "last_update": device.updated,
        "known_map_count": len(device.floors),
        "room_count": len(device.rooms),
        "room_commands_allowed": device.room_commands_allowed,
        "room_source": device.room_info(frame.map_id)["room_source"] if frame else "unavailable",
        "packet_verified": bool(frame and device.source == "live" and frame.packet_verified),
        "packet_matches_native": frame.native_consistent if frame and device.source == "live" else None,
        "reported_room_count": len(frame.rooms) if frame else 0,
        "profile_mismatch_ids": sorted(
            mid for mid in device.floors
            if device.profile(mid) and device.reported(mid) != device.display_pairs(mid)
        ),
        "room_status": device.room_status(frame.map_id) if frame else "unavailable",
        "duplicate_report_map_ids": sorted(device.duplicate_reports),
        "room_conflict_map_ids": sorted(device.conflicts),
        "active_profile_resolves_duplicate": bool(
            frame and frame.map_id in device.duplicate_reports
            and device.room_commands_allowed
        ),
        "rooms_recheck": sorted(device.recheck),
        "selected_room_count": len(device.selected),
        "image_content_size": len(device.png or b""),
        "image_dimensions": device.size,
        "render_ms": device.duration,
        "pending": bool(device.worker and not device.worker.done()),
        "map_events": device.events,
        "renders": device.renders,
        "requests": device.requests,
        "last_error": device.last_error,
    }


async def async_get_config_entry_diagnostics(hass, entry):
    from .runtime import runtime

    result = summary(runtime(hass, entry.data["entity_id"]))
    result["python_roborock"] = await hass.async_add_executor_job(library_version)
    from homeassistant.loader import async_get_integration

    integration = await async_get_integration(hass, "roborock_q10")
    result["integration_version"] = integration.version
    return result
