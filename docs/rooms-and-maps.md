# Rooms and maps

The integration keeps up to four maps per vacuum. The current image follows the active map. Fixed images can show older data. Check `active_map_id`, `source` and `room_commands_allowed` with `roborock_q10.get_rooms`. Each entry in `maps` distinguishes displayed `rooms` from `reported_rooms`.

## Set a room profile

Verify every room ID against the app. As an administrator, enter the complete list. The example uses fictional data.

```yaml
action: roborock_q10.set_room_profile
data:
  entity_id: vacuum.your_q10
  operation: set
  map_id: "101"
  map_name: Example
  rooms:
    - {id: 11, name: Studio}
    - {id: 12, name: Gallery}
```

Use `operation: remove` with the map ID to remove a profile. Keep the optional local file `room_references.json` private. Use `confirm_references` only after verifying every mapping.

## Room cleaning

Pass the corresponding `map_id` to `select_rooms` and `clean_rooms` on fixed cards. This guard does not switch floors. A profile alone cannot enable cleaning. If several maps report identical lists, the live report must uniquely match the confirmed profiles. Check `room_status` and `room_conflict_map_ids` using `roborock_q10.diagnose` in `map` mode. Check the physical location yourself before starting. Without rooms, `clean_rooms` uses the selection. To request all rooms explicitly, use `all_rooms: true`.
