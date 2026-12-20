# Automations

The Q10 integration can be used in Home Assistant automations through its entities and services.

## Clean Selected Rooms

Example:

```yaml
alias: Clean studio and gallery
sequence:
  - service: roborock_q10.select_rooms
    data:
      entity_id: vacuum.your_q10
      room_names:
        - Studio
        - Gallery

  - service: roborock_q10.clean_rooms
    data:
      entity_id: vacuum.your_q10
```

## Clean Rooms Directly

Room names can also be supplied directly:

```yaml
alias: Clean studio
sequence:
  - service: roborock_q10.clean_rooms
    data:
      entity_id: vacuum.your_q10
      room_names:
        - Studio
```

## Use Room IDs

If stable room IDs are known, they can be used directly:

```yaml
service: roborock_q10.clean_rooms
data:
  entity_id: vacuum.your_q10
  room_ids:
    - 16
```
