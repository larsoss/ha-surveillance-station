"""Constants for the Surveillance Station integration."""

from __future__ import annotations

DOMAIN = "surveillance_station"
VERSION = "0.5.1"

CONF_VERIFY_SSL = "verify_ssl"
CONF_CAMERAS = "cameras"
CONF_CAMERA = "camera"
CONF_TRIGGERS = "triggers"
CONF_PRE_ROLL = "pre_roll"
CONF_POST_ROLL = "post_roll"
CONF_SS_EVENTS = "ss_events"

DEFAULT_PORT = 5001
DEFAULT_SSL = True
DEFAULT_VERIFY_SSL = False
DEFAULT_PRE_ROLL = 5
DEFAULT_POST_ROLL = 5

# Events
MERGE_GAP = 20  # s: triggers within this time after the end belong to the same event
MAX_EVENT_SECONDS = 600  # s: an event that stays "on" longer is closed
MAX_CLIP_SECONDS = 180  # s: maximum clip length
KEEP_DAYS = 30  # days to keep events + thumbnails
MAX_EVENTS_PER_CAMERA = 500
ATTR_EVENTS_COUNT = 20  # events in the sensor attributes
SS_POLL_SECONDS = 60
SS_BACKFILL_SECONDS = 24 * 3600  # s: motion history imported at start-up
SS_POLL_OVERLAP = 120  # s: look back a bit further on every poll
SS_SETTLE_SECONDS = 30  # s: a motion period counts as finished this long after its last mark
DEFAULT_SS_EVENTS = True

# NAS clock check: repair issue when the NAS clock differs more than this from Home Assistant
CLOCK_ISSUE_SECONDS = 60
CLOCK_ISSUE_CLEAR_SECONDS = 30  # issue disappears again below this difference
CLOCK_CHECK_MINUTES = 15
# how often Home Assistant checks that the NAS can be reached
AVAILABILITY_CHECK_SECONDS = 60
# how often the PTZ presets are read again from Surveillance Station
PRESET_REFRESH_MINUTES = 10
CLOCK_ISSUE_ID = "clock_offset_{}"  # format with entry_id

# Clip cache (temporary, no duplicate storage)
CLIP_CACHE_MAX_FILES = 8
CLIP_CACHE_MAX_AGE = 15 * 60  # s

# Recording modes treated as "continuous" (mode/reason field).
# Check with the surveillance_station.list_recordings service.

EVENT_NAME = f"{DOMAIN}_event"
SIGNAL_UPDATED = f"{DOMAIN}_updated_{{}}"  # format with entry_id

URL_BASE = "/api/surveillance_station"
STATIC_URL = "/surveillance_station_static"
CARD_FILE = "surveillance-station-card.js"

SERVICE_LIST_RECORDINGS = "list_recordings"
SERVICE_PTZ_MOVE = "ptz_move"
SERVICE_PTZ_GOTO_PRESET = "ptz_goto_preset"
