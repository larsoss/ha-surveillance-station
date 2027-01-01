# Changelog

All notable changes to this integration are listed here. The newest version is at the top.
Each release on GitHub uses the section of its version as release notes.

## [Unreleased]

## [0.5.2] - 2027-01-01

### Fixed
- Event thumbnails made from the recording failed, so `image.*_last_event` showed a broken image and `/thumb/...jpg` returned 404 ([#9](https://github.com/larsoss/ha-surveillance-station/issues/9)). ffmpeg read the Surveillance Station download URL directly, but that download has its `moov` box at the end and Surveillance Station ignores `Range` requests, so ffmpeg couldn't seek in it. The integration now fetches a short piece first, as for playback, and takes the frame from that file. Thanks to [@jrchen982](https://github.com/jrchen982) for the detailed analysis.

### Documentation
- README: allow **Audio in** in the Surveillance Station privilege profile to get sound in recordings ([#9](https://github.com/larsoss/ha-surveillance-station/issues/9)).

## [0.5.1] - 2026-12-31

### Changed
- The PTZ home button (and `ptz_move` with `direction: home`) now goes to a preset named **Home** in Surveillance Station when the camera has one ([#8](https://github.com/larsoss/ha-surveillance-station/issues/8)). Surveillance Station has no home position of its own, and many cameras don't have one either, so the button did nothing on those. Without such a preset, it still uses the camera's own home position. Suggested by [@fosterl2](https://github.com/fosterl2).

### Documentation
- README: how the home button works, and that a camera's own home position only exists on some models.

## [0.5.0] - 2026-12-30

The integration now meets the rules of the **silver** tier of Home Assistant's integration quality scale. See `quality_scale.yaml` for the status per rule.

### Added
- The entities become *unavailable* while Home Assistant can't reach the NAS, and come back by themselves. The NAS is checked every minute; the log gets one line when it can't be reached and one when it's back.
- Every field in the setup and options dialogs has a description, in English, Dutch and German.
- `quality_scale.yaml` with the status of every quality scale rule.

### Changed
- Errors of the actions are translated. A failure on the NAS side is now reported as an error of Home Assistant instead of as invalid input; a wrong camera name, a camera without PTZ, an unknown preset and a write method in `api_call` are still reported as invalid input.
- A request that times out is reported as a connection error, like other network errors.

### Documentation
- README troubleshooting: for cameras with irregular stream timestamps (reported for Aqara), set the frame time correction in Surveillance Station to *by time received*. This fixed both the time difference and the pieces that wouldn't play. Found by [@made1990](https://github.com/made1990) ([#6](https://github.com/larsoss/ha-surveillance-station/issues/6)).
- README: how to remove the integration, and what *unavailable* entities mean.

### Tests
- Test coverage raised from 84% to 96%, with tests for the API client's error handling, the setup and re-authentication flows, the HTTP views, the event manager and the ffmpeg helpers.

## [0.4.10] - 2026-12-30

### Fixed
- HEVC (H.265) recordings didn't play in Safari, Chrome on iOS and the Companion app on iOS, also after the repair from 0.4.9 ([#6](https://github.com/larsoss/ha-surveillance-station/issues/6)). Apple only plays HEVC in mp4 with the `hvc1` codec tag, and Surveillance Station delivers `hev1`. The repair now tags HEVC video as `hvc1`. Thanks to [@dresing](https://github.com/dresing) for finding this.

### Changed
- Once a repaired piece plays where the original didn't, the card asks for repaired pieces straight away, so playback on an iPhone no longer waits for a failed attempt at every piece.
- A repaired piece of a recording that is still running is no longer taken from the cache.

## [0.4.9] - 2026-12-30

### Fixed
- A piece of recording the browser can't play (*could not be played (error 4)*) is now fetched once more and repaired by Home Assistant with ffmpeg before the card gives up ([#6](https://github.com/larsoss/ha-surveillance-station/issues/6)). The repair rebuilds the timestamps, copies the video unchanged and converts the audio to AAC (or leaves it out when that fails). This helps with cameras whose stream has broken timestamps or an audio track the browser doesn't support. Before, the retry got the same unplayable copy from the cache.

### Changed
- When a piece is repaired, the Home Assistant log says so; with debug logging on, it also lists what ffmpeg found in the piece (streams, timestamp problems). When the repair fails, the reason is logged as a warning.

### Documentation
- README troubleshooting: check the download file format (.mp4) and the recording index in Surveillance Station, and compare a varying time difference with Surveillance Station's own players.

## [0.4.8] - 2026-12-30

### Fixed
- Full screen inside a popup (such as popup-card) stayed inside the popup on iPad. The popup now fills the screen while the card is in full screen, and gets its own look back afterwards. By [@hans-kn](https://github.com/hans-kn) ([#7](https://github.com/larsoss/ha-surveillance-station/pull/7)). This also applies to iPhone and other devices where the card uses its own full screen instead of the browser's.

## [0.4.7] - 2026-12-30

### Fixed
- Playback sometimes showed *No recording at this time* although the recording was there: trying again a moment later worked ([#6](https://github.com/larsoss/ha-surveillance-station/issues/6)). The card showed that message for any video error, including an error of a piece that had already been replaced by a newer click on the timeline. It now ignores those errors, tries a piece that fails once more after a second, and only then shows a message. When the recording exists but the browser can't play it, the message says so and gives the error code instead of claiming there is no recording.

### Changed
- When fetching a piece of a recording fails, the reason (for example the Surveillance Station error code) is now written to the Home Assistant log as a warning. With debug logging on, the log also shows when no recording was found for a moment, and when the recording that a piece is cut from stops ([#6](https://github.com/larsoss/ha-surveillance-station/issues/6)).

## [0.4.6] - 2026-12-23

### Changed
- PTZ presets are read again from Surveillance Station every 10 minutes, so presets you add or rename there show up in the card without reloading the integration ([#4](https://github.com/larsoss/ha-surveillance-station/issues/4)). `surveillance_station.ptz_goto_preset` checks for new presets right away when it doesn't know the name.

### Documentation
- README: how the PTZ step size depends on the camera's speed setting in Surveillance Station, and what to do when a camera (such as some Tapo models) doesn't pass its presets on to Surveillance Station ([#4](https://github.com/larsoss/ha-surveillance-station/issues/4)).

## [0.4.5] - 2026-12-23

### Added
- German translation of the integration and the card, by [@hans-kn](https://github.com/hans-kn) ([#5](https://github.com/larsoss/ha-surveillance-station/pull/5)).

### Fixed
- Double-tapping the video on a phone or tablet now enters and leaves full screen, and resets the zoom when zoomed in, just like a double click with the mouse ([#3](https://github.com/larsoss/ha-surveillance-station/issues/3)). iOS and the Companion app send no double-click event for touch, so the card now detects the double tap itself.

## [0.4.4] - 2026-12-23

### Fixed
- PTZ cameras were never recognised: `Camera.List` leaves the PTZ fields out, so `ptz` was always `false` and the PTZ controls and actions never worked ([#4](https://github.com/larsoss/ha-surveillance-station/issues/4)). The integration now reads them with `Camera.GetInfo`. Presets are loaded for every PTZ camera.
- Full screen on iPhone: the exit button, the *Live* badge and the other controls no longer sit under the clock, battery icon or home bar; they keep to the safe area of the screen ([#3](https://github.com/larsoss/ha-surveillance-station/issues/3)).

## [0.4.3] - 2026-12-22

### Added
- The sound button also works in the live view: the live stream still starts muted, and the button turns its sound on and off when the camera stream has audio ([#2](https://github.com/larsoss/ha-surveillance-station/issues/2)). The choice is kept when you go back to live.

### Documentation
- README: when the PTZ controls appear (the `ptz` attribute of the *Last event* sensor), and an example button that calls `surveillance_station.ptz_move` ([#4](https://github.com/larsoss/ha-surveillance-station/issues/4)).

## [0.4.2] - 2026-12-22

### Added
- Sound on/off button in the control bar of the card, next to the speed button ([#2](https://github.com/larsoss/ha-surveillance-station/issues/2)). The *Tap for sound* button on the video only appears when the browser or the Companion app blocks autoplay with sound; this button is always there during playback. Your choice carries over to the next pieces.

## [0.4.1] - 2026-12-22

### Fixed
- Cameras that record continuously showed no events, while DS cam did show motion. The integration now imports the motion and detection marks of Surveillance Station's own timeline (`SYNO.SurveillanceStation.RecordingPicker`), so these cameras get events, a *Last event* and blue blocks on the timeline without any extra sensor. Moments already covered by a trigger sensor are not added twice.
- With *Surveillance Station events* on, every 30-minute piece of a continuous recording showed up as a separate event. These events are removed at start-up and no longer created.

### Changed
- The option *Motion and detection events from Surveillance Station* is on by default for every camera (switch it off per camera under **Configure**).

## [0.4.0] - 2026-12-22

### Added
- Digital zoom in the card, live and during playback ([#3](https://github.com/larsoss/ha-surveillance-station/issues/3)): pinch with two fingers, or the mouse wheel in full screen (Ctrl + wheel or a trackpad pinch outside full screen). Drag to move around, double-tap or tap the zoom badge to reset. Without zoom, double-tap still toggles full screen.
- PTZ control ([#4](https://github.com/larsoss/ha-surveillance-station/issues/4)): new services `surveillance_station.ptz_move` (pan, tilt, optical zoom, home) and `surveillance_station.ptz_goto_preset`, usable by every user. For cameras with PTZ control in Surveillance Station, the live view shows arrows, a home button, zoom + / − and the presets. Card option `ptz: false` hides them.
- The *Last event* sensor has the attributes `camera_name`, `ptz` and `ptz_presets`.

### Fixed
- Playback in the Companion app stopped after every piece and only showed a play button ([#2](https://github.com/larsoss/ha-surveillance-station/issues/2)). The card now reuses one video element for all pieces, and when the app blocks autoplay with sound it plays muted and shows a *Tap for sound* button, so pieces keep playing on their own.

### Changed
- The `chunk` card option goes up to 300 seconds (was 120). A longer piece means a longer wait before the first frame.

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

[Unreleased]: https://github.com/larsoss/ha-surveillance-station/compare/v0.5.2...HEAD
[0.5.2]: https://github.com/larsoss/ha-surveillance-station/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/larsoss/ha-surveillance-station/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.10...v0.5.0
[0.4.10]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.9...v0.4.10
[0.4.9]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.8...v0.4.9
[0.4.8]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.7...v0.4.8
[0.4.7]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.6...v0.4.7
[0.4.6]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.5...v0.4.6
[0.4.5]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/larsoss/ha-surveillance-station/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.5...v0.4.0
[0.3.5]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/larsoss/ha-surveillance-station/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/larsoss/ha-surveillance-station/releases/tag/v0.3.0
