# Surveillance Station for Home Assistant

[![Validate](https://github.com/larsoss/ha-surveillance-station/actions/workflows/validate.yml/badge.svg)](https://github.com/larsoss/ha-surveillance-station/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/larsoss/ha-surveillance-station)](https://github.com/larsoss/ha-surveillance-station/releases)

Browse your **Synology Surveillance Station** recordings in Home Assistant with a **DS cam style timeline**: a scrollable bar with recordings (grey) and events (blue). Drag to any moment and the recording plays from there, straight from your NAS.

<p align="center">
  <img src="docs/images/card-playback.png" alt="Surveillance Station card: playback with timeline" width="420">
</p>

Home Assistant does **not** record anything itself and does not store copies of your recordings. Clips are cut from the Surveillance Station recording when you play them.

## Screenshots

| Playback from the timeline | Live view (light theme) | 24 hour overview |
|---|---|---|
| <img src="docs/images/card-playback.png" width="260"> | <img src="docs/images/card-live-light.png" width="260"> | <img src="docs/images/card-timeline-24h.png" width="260"> |

*The camera image in these screenshots is an illustration.*

## Features

- **Timeline card** (`custom:surveillance-station-card`)
  - live view of any camera entity
  - scrollable, zoomable timeline (5 minutes to 24 hours) with recordings and events
  - drag or tap to play from any moment; pieces are chained automatically
  - *Last event* / *Next event*, 10 s back / forward, pause, 1x–8x speed, LIVE
  - full screen button (or double-tap the video); on iPhone recordings open in the native player
  - loaded automatically, no dashboard resource needed
- **Events from your own sensors**: pick binary sensors per camera (for example the person/visitor/pet sensors of a Reolink camera). Their history becomes the blue blocks on the timeline, so events from *before* you installed the integration show up as far back as your recorder goes.
- **Motion events from Surveillance Station**: the motion and detection marks that Surveillance Station puts on its own timeline (the markers you see in DS cam) become events too, also for cameras that record continuously. This is on by default and works without any extra sensor.
- **Entities per camera**
  - `sensor.<camera>_last_event`: time of the last event, with `types`, `duration`, `active`, `clip`, `thumbnail` and a list of recent `events`
  - `image.<camera>_last_event`: thumbnail of the last event
  - `sensor.<camera>_events_today`
- **Media browser**: *Media → Surveillance Station → camera → events*
- **Automation event** `surveillance_station_event` with `phase: start` / `end`, including `clip` and `thumbnail` URLs
- English, Dutch and German, [more languages welcome](CONTRIBUTING.md)

## Requirements

- Home Assistant 2024.12 or newer
- Synology DSM with Surveillance Station, recording the cameras **continuously** (the timeline plays any moment, so there must be a recording)
- A DSM account with access to Surveillance Station (see below)
- Optional: binary sensors that detect events for each camera (motion, person, visitor, ...), for example from the Reolink, ONVIF or Frigate integration

## Installation

### Marketplace (recommended)

1. Open **Settings → Marketplace**.
2. Search for **Surveillance Station** and install it.
   *Not in the catalog yet?* Choose **⋮ → Add from link** and enter `https://github.com/larsoss/ha-surveillance-station` (type: integration).
3. Restart Home Assistant.

### Manual

Copy `custom_components/surveillance_station` into `/config/custom_components/` and restart Home Assistant.

## Configuration

### 1. Create a DSM account

Create a dedicated user in DSM, for example `homeassistant`:

- DSM: allow only the **Surveillance Station** application, and do not enable 2-step verification for this account.
- Surveillance Station → **Privilege settings**: give it a profile that allows **live view** and **playback / download** of the cameras you want to use. Also allow **Audio in** if you want sound: without it, Surveillance Station leaves the audio out of the recordings it hands over.

### 2. Add the integration

**Settings → Devices & services → Add integration → Surveillance Station**

| Field | Value |
|---|---|
| Host | IP address or host name of the NAS |
| Port | `5001` (HTTPS) or `5000` (HTTP) |
| Use HTTPS | on |
| Verify SSL certificate | off for the default self-signed DSM certificate |
| Username / password | the account from step 1 |

All cameras of Surveillance Station are added as devices.

### 3. Choose the event sensors per camera

**Configure → choose a camera**

| Option | Description |
|---|---|
| Trigger sensors | Binary sensors that start an event, e.g. `binary_sensor.front_door_person`, `binary_sensor.front_door_visitor` |
| Pre-roll | Seconds before the event that *Last/Next event* and clips start (default 5) |
| Post-roll | Seconds after the event that a clip ends (default 5) |
| Motion and detection events from Surveillance Station | On by default: import the motion/detection marks of Surveillance Station as events (checked every minute, the last 24 hours at start-up). Moments already covered by a trigger sensor are not added twice |

Sensors that switch on within 20 seconds of each other are merged into one event.

### 4. Add the card

```yaml
type: custom:surveillance-station-card
entity: sensor.front_door_last_event
live_entity: camera.front_door
title: Front door
zoom: 7200
chunk: 60
muted: false
ptz: true
transparent: false
aspect_ratio: 4 / 3
```

| Option | Default | Description |
|---|---|---|
| `entity` | – | **Required.** The *Last event* sensor of the camera |
| `live_entity` | – | Camera entity for the live view and the LIVE button |
| `title` | `Camera` | Card title |
| `zoom` | `7200` | Visible timeline span in seconds |
| `chunk` | `60` | Seconds of recording fetched per piece (5–300). Each piece is cut on the server and only sent once it is complete, so a longer piece means a longer wait before the first frame |
| `muted` | `false` | Start playback muted. The live view always starts muted; the sound button unmutes it when the camera stream has audio. The sound button in the control bar switches sound on and off during playback. When the browser or the Companion app blocks autoplay with sound, playback starts muted anyway and a *Tap for sound* button appears on the video |
| `ptz` | `true` | Show pan/tilt/zoom controls and presets in the live view, for cameras with PTZ control in Surveillance Station |
| `transparent` | `false` | No card background, border or shadow |
| `aspect_ratio` | `4 / 3` | Aspect ratio of the video area |

**Using the timeline**: drag the bar to scroll through time and release to play from the white line, or tap a spot. Use the mouse wheel or the + / − buttons to zoom. Use the full screen button or double-tap the video to view it full screen.

**Zooming into the video**: pinch with two fingers, or use the mouse wheel in full screen (Ctrl + wheel, or a trackpad pinch, outside full screen). Drag to move around the zoomed image, and double-tap or tap the zoom badge to reset. This digital zoom works for both live view and playback.

**PTZ cameras**: for cameras with PTZ control in Surveillance Station, the live view shows arrows, a home button, optical zoom + / − and a list of presets. Set `ptz: false` to hide them.

**Home button**: Surveillance Station has no home position of its own. If the camera has a preset named **Home** in Surveillance Station, the home button goes there. Otherwise it uses the camera's own home position, which only works if your camera model has one; many cameras don't. To be sure it works, add a preset called *Home* in Surveillance Station's Live View (PTZ panel → presets).

The controls only appear when Surveillance Station reports PTZ for the camera: check that the *Last event* sensor has the attribute `ptz: true` (Developer tools → States). If it says `false`, enable PTZ for the camera in Surveillance Station (**IP camera → Edit**), or use the PTZ controls of another integration such as ONVIF.

**Step size**: each tap on an arrow moves the camera for half a second (`duration` in the action below). How far it turns in that time depends on the camera and its PTZ speed setting in Surveillance Station (**IP camera → Edit → PTZ**). If one tap moves too far, lower the speed there.

**Presets**: the list shows the presets Surveillance Station knows for the camera. Some cameras (for example some Tapo models) don't pass their presets on to Surveillance Station; add them in Surveillance Station's own Live View and they appear here too. New or renamed presets are picked up within 10 minutes, and `ptz_goto_preset` finds a new preset right away.

The PTZ services are actions, so they go in a button, script or automation, not in the card itself. For example a button that turns the camera left:

```yaml
type: button
name: Left
icon: mdi:arrow-left
tap_action:
  action: perform-action
  perform_action: surveillance_station.ptz_move
  data:
    camera: Driveway
    direction: left
    duration: 0.5
```

## Automations

`surveillance_station_event` is fired when an event starts and ends:

```yaml
triggers:
  - trigger: event
    event_type: surveillance_station_event
    event_data:
      camera: Front door
      phase: start
```

Event data: `phase`, `camera`, `camera_id`, `event_id`, `start`, `end`, `types`, `clip`, `thumbnail`. See [`examples/`](examples) for a notification with a thumbnail.

## Services

| Service | Description |
|---|---|
| `surveillance_station.list_recordings` | Returns the raw recording list of a camera (troubleshooting) |
| `surveillance_station.ptz_move` | Pan, tilt or zoom a PTZ camera for a short time (`direction`: `up`, `down`, `left`, `right`, `home`, `zoom_in`, `zoom_out`; `duration` in seconds). `home` goes to the preset named *Home*, or else to the camera's own home position |
| `surveillance_station.ptz_goto_preset` | Move a PTZ camera to a preset, by name or id |
| `surveillance_station.api_call` | Read-only call to any `SYNO.SurveillanceStation.*` API (only `List`/`Get`/`Query`/... methods). Administrators only. |

## How it works

| What | Where it comes from |
|---|---|
| Grey blocks | `SYNO.SurveillanceStation.Event` list of recordings |
| Blue blocks | Recorder history of your trigger sensors, motion/detection marks of Surveillance Station (`SYNO.SurveillanceStation.RecordingPicker`) and events stored by the integration |
| Playback | `SYNO.SurveillanceStation.Recording` download with an offset, cut to the requested piece |
| Live view | Your camera entity in Home Assistant |

### Storage

- Events: `.storage/surveillance_station.<entry_id>`, 30 days, at most 500 per camera
- Thumbnails: `/config/surveillance_station/thumbs`, a snapshot at the start of each event, removed after 30 days
- Clips: only temporarily in `/tmp/surveillance_station` (at most 8 pieces, removed after 15 minutes), needed so browsers and iOS can seek

## Troubleshooting

- **Entities show *unavailable***: Home Assistant can't reach the NAS. The integration checks this every minute, logs one line when the NAS can't be reached and one when it's back, and the entities return by themselves.
- **"Custom element doesn't exist: surveillance-station-card"**: reload the page with Ctrl+Shift+R, or clear the frontend cache in the companion app.
- **"No recording at this time"**: the camera was not recording at that moment, or the account lacks playback/download permission. Since 0.4.7 the card tries a piece once more before showing this, and the Home Assistant log contains a warning with the reason when Surveillance Station refused the piece. When the recording is there but the browser can't play it, the card fetches the piece once more and lets Home Assistant repair it with ffmpeg (new timestamps, audio converted to AAC, HEVC tagged `hvc1` for Safari and iOS); only when that fails too does it show *could not be played* with an error code. The Home Assistant log then says what ffmpeg found in the piece. Also check in Surveillance Station under **Recording → Advanced → Recording file** that the download file format is **.mp4** (not .avi), and try **Recording index → Start** there when recordings and their times don't match.
- **No blue blocks**: Surveillance Station did not detect motion (check motion detection under **IP camera → Edit → Event detection**), the option *Motion and detection events from Surveillance Station* is off for the camera, or no trigger sensors are configured.
- **Playback stops after every piece in the Companion app, or only shows a play button**: the app's built-in browser blocks autoplay with sound until you tap the video. Since 0.4.0 the card reuses one video element and falls back to muted playback with a *Tap for sound* button, so pieces keep playing. On older versions, set `muted: true` on the card.
- **Playback shows a different time than the one you picked on the timeline**: Surveillance Station stamps recordings with the clock of the NAS. When that clock drifts (for example because the NAS cannot reach its NTP server), the timeline and the video no longer match. The integration compares the NAS clock with Home Assistant every 15 minutes, corrects timestamps when they differ by more than 10 seconds, and shows a repair issue under **Settings → System → Repairs** from a difference of one minute. Fix the cause in DSM under **Control Panel → Regional Options → Time** (enable **Synchronize with NTP server**). The measured difference is also in the diagnostics download. If the clock is fine but the difference varies, open the same moment in Surveillance Station's own player, the Surveillance Station Client or DS cam: when they show the same difference, the timestamps are already off in the recording itself (some cameras send irregular RTSP timestamps), and the integration can't correct that. For such cameras (reported for Aqara), set the frame time correction in Surveillance Station from **by streaming** to **by time received** (in the camera's settings under **IP Camera → Edit**). New recordings then match the timeline and play normally.
- **Debug logging**:

  ```yaml
  logger:
    logs:
      custom_components.surveillance_station: debug
  ```

  The diagnostics download of the integration contains the camera list, the available Surveillance Station APIs and the measured difference between the NAS clock and Home Assistant (credentials are redacted).

## Removing the integration

1. **Settings → Devices & services → Surveillance Station → ⋮ → Delete**. This removes the cameras' devices and entities from Home Assistant. Nothing changes in Surveillance Station: recordings and settings stay on the NAS.
2. Remove the card from your dashboards.
3. If you installed it from the Marketplace, remove it there too; otherwise delete `custom_components/surveillance_station`. Restart Home Assistant.
4. Optional: delete the folder `surveillance_station` in your Home Assistant configuration folder (thumbnails and cached pieces of recordings), and the DSM account you created for the integration.

## Contributing and translations

Bug reports, ideas and pull requests are welcome. Adding a language only takes two JSON files, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Disclaimer

This is a community project and is not affiliated with or endorsed by Synology. Synology and Surveillance Station are trademarks of Synology Inc.

## License

[MIT](LICENSE)
