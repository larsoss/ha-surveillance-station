# Changelog

All notable changes to this integration are listed here. The newest version is at the top.
Each release on GitHub uses the section of its version as release notes.

## [Unreleased]

### Development
- Tests: `habluetooth` pinned below 10, because version 10 removed a function that the Home Assistant test fixtures still patch.

## [0.3.5] - 2026-12-21

### Fixed
- Playback showed a different moment than the one picked on the timeline when the clock of the NAS drifts, for example when it cannot reach its NTP server ([#2](https://github.com/larsoss/ha-surveillance-station/issues/2)). The integration now measures the NAS clock against Home Assistant from the DSM responses, checks it every 15 minutes, and corrects timestamps from a difference of 10 seconds.

### Added
- Repair issue under **Settings → System → Repairs** while the NAS clock differs one minute or more from Home Assistant. It disappears by itself once the clocks agree again.
- The measured clock difference and the applied correction in the diagnostics download.
- Debug logging of the playback window and the chosen recording.

### Changed
- Log messages are in English.

## [0.3.4] - 2026-12-18

### Security
- The login is sent as a POST form body, so the password is never part of a URL.
- Connection errors and HTTP error statuses no longer include the request URL in logs or error messages, so no password or session id ends up in the logs.
- The session id is removed from ffmpeg output before it is logged.
- `surveillance_station.api_call` can only be called by administrators, and its `params` can no longer override the session id, API version or login fields.

## [0.3.3] - 2026-12-13

### Added
- Full screen view in the timeline card.

## [0.3.2] - 2026-12-13

### Fixed
- Pending event-end timers are cancelled when the integration is unloaded.

## [0.3.1] - 2026-12-13

### Changed
- Manifest category, newer GitHub Actions and a test fix.

## [0.3.0] - 2026-12-13

### Added
- First public release: DS cam style timeline card, playback from any moment, events and clips from Surveillance Station without recording twice.

[Unreleased]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.5...HEAD
[0.3.5]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/larsoss/ha-surveillance-station/releases/tag/v0.3.0
