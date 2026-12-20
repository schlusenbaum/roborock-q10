# Roborock Q10 for Home Assistant

[Deutsch](docs/de/README.md) · [Installation](docs/installation.md) · [Room profiles](docs/rooms-and-maps.md) · [Changelog](CHANGELOG.md)

Development fork of [schlusenbaum/roborock-q10](https://github.com/schlusenbaum/roborock-q10) for Q10 vacuums using the B01 protocol. The current build is a prerelease. Back up your existing component before testing.

This integration extends Home Assistant's official Roborock integration with Q10-specific functionality for maps, rooms, cleaning controls, and map orientation.

> **Important:** This integration does not replace the official Home Assistant Roborock integration. It uses an existing Roborock vacuum entity and adds additional entities and services.

## Features

- Read rooms directly from the Q10 map
- Provide room IDs and room names
- Keep separate images for up to four known maps per vacuum
- Confirm per-map room profiles and distinguish displayed rooms from live command targets
- Display the Q10 map as a Home Assistant image entity
- Configure map rotation (0°, 90°, 180°, 270°)
- Configure horizontal and vertical map mirroring
- Refresh the map manually
- Automatically refresh map information every 15 minutes
- Select rooms for cleaning
- Clean selected rooms
- Clean rooms by ID or name using services
- Control fan level
- Control water flow
- Select the cleaning route
- Provide diagnostics and WebSocket functionality

## Requirements

- Home Assistant
- The official Home Assistant Roborock integration
- A Roborock Q10 configured through the official integration

## Documentation

### English

- **[Installation](docs/installation.md)**
- **[Configuration](docs/configuration.md)**
- **[Entities](docs/entities.md)**
- **[Rooms and Maps](docs/rooms-and-maps.md)**
- **[Services](docs/services.md)**
- **[Automations](docs/automations.md)**
- **[Troubleshooting](docs/troubleshooting.md)**
- **[Development](docs/development.md)**

### Deutsch

- **[Deutsche Dokumentation](docs/de/README.md)**
- **[Installation](docs/de/installation.md)**
- **[Konfiguration](docs/de/configuration.md)**
- **[Entities](docs/de/entities.md)**
- **[Räume und Karten](docs/de/rooms-and-maps.md)**
- **[Services](docs/de/services.md)**
- **[Automationen](docs/de/automations.md)**
- **[Fehlerbehebung](docs/de/troubleshooting.md)**
- **[Entwicklung](docs/de/development.md)**

## Technical Overview

The integration builds on the vacuum entity provided by Home Assistant's official Roborock integration.

It adds Q10-specific functionality without replacing or duplicating the existing Roborock integration.

Map orientation is configurable per map because the correct orientation may differ between Q10 variants or individual installations.

The integration currently provides independent controls for rotation, horizontal mirroring, and vertical mirroring. These settings are applied directly to the generated map image.

## Before cleaning

A stored map can be displayed while cleaning is blocked. Check `room_commands_allowed` and the physical location of the vacuum. Pass the expected `map_id` for floor-specific actions. Empty selections are rejected. Use `all_rooms: true` alone for an explicit full room selection.

## License

[MIT](LICENSE). Original project by [schlusenbaum](https://github.com/schlusenbaum/roborock-q10).
