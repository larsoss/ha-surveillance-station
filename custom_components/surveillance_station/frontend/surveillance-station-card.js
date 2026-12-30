/* Surveillance Station card: live view + scrollable timeline like DS cam. */
const SS_CARD_VERSION = "0.4.10";
// English defaults. Translations live in ./translations/<language>.json (contributions welcome).
const SS_EN = {
  title: "Camera",
  loading: "Loading…",
  entity_missing: "Entity not found",
  choose_time: "Pick a time on the timeline",
  play_pause: "Play/pause",
  speed: "Speed",
  zoom_in: "Zoom in",
  zoom_out: "Zoom out",
  fullscreen: "Full screen",
  exit_fullscreen: "Exit full screen",
  live: "LIVE",
  last_event: "Last event",
  next_event: "Next event",
  back_10: "10 s back",
  forward_10: "10 s forward",
  timeline_failed: "Loading the timeline failed",
  sign_failed: "Could not sign the playback URL",
  fetching: "Fetching recording…",
  no_recording: "No recording at this time",
  play_failed: "This piece of the recording could not be played (error {code})",
  not_found: "{entity} not found",
  unmute: "Tap for sound",
  sound: "Sound on/off",
  reset_zoom: "Reset zoom",
  ptz_up: "Up",
  ptz_down: "Down",
  ptz_left: "Left",
  ptz_right: "Right",
  ptz_home: "Home position",
  ptz_zoom_in: "Zoom in (camera)",
  ptz_zoom_out: "Zoom out (camera)",
  ptz_preset: "Preset…",
  ptz_failed: "PTZ command failed",
  days: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
};
const SS_BASE = new URL(".", import.meta.url).pathname;
const SS_LANG_CACHE = {};
async function ssLoadLang(lang) {
  if (!lang || lang === "en") return SS_EN;
  const code = lang.toLowerCase();
  if (!SS_LANG_CACHE[code]) {
    SS_LANG_CACHE[code] = (async () => {
      for (const c of [code, code.split("-")[0]]) {
        try {
          const r = await fetch(`${SS_BASE}translations/${c}.json?v=${SS_CARD_VERSION}`);
          if (r.ok) return { ...SS_EN, ...(await r.json()) };
        } catch (e) { /* fall back */ }
      }
      return SS_EN;
    })();
  }
  return SS_LANG_CACHE[code];
}
const SS_STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200];
const SS_ZOOMS = [300, 900, 1800, 3600, 7200, 14400, 28800, 43200, 86400];
const SS_FETCH_PAD = 6 * 3600;

const ssEsc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ssPad = (n) => String(n).padStart(2, "0");
function ssClock(t, sec = true) {
  const d = new Date(t * 1000);
  return `${ssPad(d.getHours())}:${ssPad(d.getMinutes())}${sec ? ":" + ssPad(d.getSeconds()) : ""}`;
}
function ssDate(t, days = SS_EN.days) {
  const d = new Date(t * 1000);
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return "";
  return `${days[d.getDay()]} ${d.getDate()}-${d.getMonth() + 1} `;
}

const ICONS = {
  play: "M8 5v14l11-7z",
  pause: "M6 19h4V5H6v14zm8-14v14h4V5h-4z",
  prevEvent: "M13 3a9 9 0 0 0-9 9H1l3.9 3.9L8.9 12H6a7 7 0 1 1 2.05 4.95l-1.42 1.42A9 9 0 1 0 13 3zm-1 5v5l4.25 2.52.77-1.28-3.52-2.09V8z",
  nextEvent: "M11 3a9 9 0 0 1 9 9h3l-3.9 3.9L15.1 12H18a7 7 0 1 0-2.05 4.95l1.42 1.42A9 9 0 1 1 11 3zm1 5v5l-4.25 2.52-.77-1.28 3.52-2.09V8z",
  back: "M12.5 3a9 9 0 1 1-8.95 10h2.02a7 7 0 1 0 1.48-5.14L9.5 10.3H3V3.8l2.62 2.62A8.97 8.97 0 0 1 12.5 3z",
  fwd: "M11.5 3a9 9 0 1 0 8.95 10h-2.02a7 7 0 1 1-1.48-5.14L14.5 10.3H21V3.8l-2.62 2.62A8.97 8.97 0 0 0 11.5 3z",
  plus: "M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z",
  minus: "M19 13H5v-2h14v2z",
  fullscreen: "M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z",
  exitFullscreen: "M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z",
  volumeHigh: "M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 7.97v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z",
  volumeOff: "M16.5 12A4.5 4.5 0 0 0 14 7.97v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51A8.8 8.8 0 0 0 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3 3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06a8.99 8.99 0 0 0 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4 9.91 6.09 12 8.18V4z",
  up: "M7.41 15.41 12 10.83l4.59 4.58L18 14l-6-6-6 6z",
  down: "M7.41 8.59 12 13.17l4.59-4.58L18 10l-6 6-6-6z",
  left: "M15.41 16.59 10.83 12l4.58-4.59L14 6l-6 6 6 6z",
  right: "M8.59 16.59 13.17 12 8.59 7.41 10 6l6 6-6 6z",
  home: "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
};
const svg = (p) => `<svg viewBox="0 0 24 24"><path d="${p}"/></svg>`;

class SurveillanceStationCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Set 'entity' (the sensor.<camera>_last_event entity of this integration)");
    }
    // English options; the Dutch names of version 0.2 are still accepted.
    this._config = {
      zoom: 7200,
      chunk: 60,
      ...config,
      muted: config.muted ?? config.gedempt ?? false,
      ptz: config.ptz ?? true,
      transparent: config.transparent ?? config.transparant ?? false,
      aspect_ratio: config.aspect_ratio ?? config.verhouding ?? "4 / 3",
    };
    this._t = SS_EN;
    this._span = this._config.zoom;
    this._recs = [];
    this._events = [];
    this._loaded = null;
    this._mode = "idle";
    this._cursor = Date.now() / 1000;
    this._signed = new Map();
    this._speed = 1;
    this._z = { s: 1, x: 0, y: 0 };
    this._pv = null;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._built = false;
  }

  set hass(hass) {
    const lang = hass.locale?.language || hass.language || "en";
    if (lang !== this._lang) {
      this._lang = lang;
      ssLoadLang(lang).then((t) => {
        const rebuild = this._built && t !== this._t;
        this._t = t;
        if (rebuild) {
          this._built = false;
          const h = this._hass;
          this._hass = undefined;
          this._evKey = undefined;
          this.hass = h;
        }
      });
    }
    const first = !this._hass;
    this._hass = hass;
    if (!this._built) this._build();
    if (this._liveEl) this._liveEl.hass = hass;
    const st = hass.states[this._config.entity];
    if (!st) {
      this._setMsg(this._t.entity_missing);
      return;
    }
    this._entryId = st.attributes.entry_id;
    this._updatePtz();
    this._cameraId = st.attributes.camera_id;
    const evKey = `${st.attributes.event_id}|${st.attributes.active}`;
    if (first || evKey !== this._evKey) {
      const wasSet = this._evKey !== undefined;
      this._evKey = evKey;
      if (this._entryId && this._cameraId !== undefined) {
        if (!wasSet) {
          this._loadAround(this._cursor, true);
          if (this._config.live_entity) this._goLive();
          else this._setMsg(this._t.choose_time);
        } else {
          this._refreshTail();
        }
      }
    }
  }

  connectedCallback() {
    this._onFsChange = this._onFsChange || (() => this._updateFsButton());
    document.addEventListener("fullscreenchange", this._onFsChange);
    document.addEventListener("webkitfullscreenchange", this._onFsChange);
    this._timer = setInterval(() => this._tick(), 1000);
    this._tailTimer = setInterval(() => this._refreshTail(), 30000);
    this._ro = new ResizeObserver(() => this._draw());
    if (this._canvas) this._ro.observe(this._canvas);
    if (this._ro2 && this._stage) this._ro2.observe(this._stage);
  }

  disconnectedCallback() {
    this._restorePopupAfterFullscreen();

    if (this._onFsChange) {
      document.removeEventListener("fullscreenchange", this._onFsChange);
      document.removeEventListener("webkitfullscreenchange", this._onFsChange);
    }
    clearInterval(this._timer);
    clearInterval(this._tailTimer);
    if (this._ro) this._ro.disconnect();
    if (this._pv) this._pv.pause();
    if (this._ro2) this._ro2.disconnect();
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  static getStubConfig(hass) {
    const ent = Object.keys(hass.states).find(
      (e) => e.startsWith("sensor.") && hass.states[e].attributes?.camera_id !== undefined && hass.states[e].attributes?.entry_id
    );
    return { entity: ent || "sensor.camera_last_event" };
  }

  // ------------------------------------------------------------ build
  _build() {
    this._built = true;
    this._z = { s: 1, x: 0, y: 0 };
    const c = this._config;
    const T = this._t;
    const glass = c.transparent ? "ha-card{background:none;box-shadow:none;border:none;}" : "";
    this.shadowRoot.innerHTML = `
      <style>
        ${glass}
        ha-card{overflow:hidden;color:var(--primary-text-color);}
        .head{display:flex;align-items:center;justify-content:space-between;padding:12px 16px 8px;}
        .title{font-weight:600;font-size:16px;}
        .sub{font-size:12px;color:var(--secondary-text-color);}
        .stage{position:relative;aspect-ratio:${c.aspect_ratio};background:#000;margin:0 12px;border-radius:var(--ha-card-border-radius,16px);overflow:hidden;}
        .stage{touch-action:pan-y;user-select:none;-webkit-user-select:none;}
        .stage.zoomed{touch-action:none;cursor:grab;}
        .view{position:absolute;inset:0;transform-origin:0 0;will-change:transform;}
        .view video,.view img,.view ha-camera-stream{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block;}
        .view video[hidden]{display:none;}
        .ovl{position:absolute;z-index:3;border:none;cursor:pointer;color:#fff;background:rgba(0,0,0,.55);font:600 12px system-ui,sans-serif;}
        .ovl[hidden]{display:none;}
        .unmute{left:50%;bottom:12px;transform:translateX(-50%);border-radius:18px;padding:7px 14px;display:flex;align-items:center;gap:6px;}
        .unmute svg{width:18px;height:18px;fill:currentColor;}
        .zoomind{right:10px;bottom:10px;border-radius:10px;padding:3px 9px;}
        .ptz{position:absolute;z-index:3;left:10px;bottom:10px;display:grid;grid-template-columns:repeat(3,34px);grid-template-rows:repeat(3,34px);gap:3px;}
        .ptz[hidden]{display:none;}
        .ptz button{border:none;border-radius:50%;background:rgba(0,0,0,.5);color:#fff;cursor:pointer;display:flex;align-items:center;justify-content:center;padding:0;font:700 16px system-ui,sans-serif;}
        .ptz button svg{width:22px;height:22px;fill:currentColor;}
        .ptz select{grid-column:1 / span 3;border:none;border-radius:8px;background:rgba(0,0,0,.55);color:#fff;font:12px system-ui,sans-serif;height:28px;}
        .ptz.with-presets{grid-template-rows:repeat(3,34px) 28px;}
        .stage.pseudo-fs{position:fixed;inset:0;z-index:9999;margin:0;border-radius:0;aspect-ratio:auto;}
        .stage:fullscreen{border-radius:0;aspect-ratio:auto;}
        .fsbtn{position:absolute;top:8px;right:8px;z-index:3;width:36px;height:36px;border:none;border-radius:50%;cursor:pointer;
          background:rgba(0,0,0,.5);color:#fff;display:flex;align-items:center;justify-content:center;}
        .fsbtn svg{width:22px;height:22px;fill:currentColor;}
        /* full screen on phones with a notch / status bar: keep the controls in the safe area */
        .stage.pseudo-fs .fsbtn,.stage:fullscreen .fsbtn{top:calc(8px + env(safe-area-inset-top,0px));right:calc(8px + env(safe-area-inset-right,0px));}
        .stage.pseudo-fs .badge,.stage:fullscreen .badge{top:calc(10px + env(safe-area-inset-top,0px));left:calc(10px + env(safe-area-inset-left,0px));}
        .stage.pseudo-fs .ptz,.stage:fullscreen .ptz{left:calc(10px + env(safe-area-inset-left,0px));bottom:calc(10px + env(safe-area-inset-bottom,0px));}
        .stage.pseudo-fs .zoomind,.stage:fullscreen .zoomind{right:calc(10px + env(safe-area-inset-right,0px));bottom:calc(10px + env(safe-area-inset-bottom,0px));}
        .stage.pseudo-fs .unmute,.stage:fullscreen .unmute{bottom:calc(12px + env(safe-area-inset-bottom,0px));}
        .msg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;text-align:center;padding:16px;color:#ccc;font-size:14px;}
        .badge{position:absolute;top:10px;left:10px;padding:3px 9px;border-radius:10px;font-size:12px;font-weight:700;color:#fff;background:rgba(0,0,0,.55);z-index:2;}
        .badge.live{background:#e53935;}
        .msg[hidden],.badge[hidden]{display:none;}
        .bar{display:flex;align-items:center;gap:8px;padding:10px 12px 6px;}
        .bar .sp{flex:1;}
        .btn{border:none;border-radius:8px;padding:6px 10px;min-width:36px;height:32px;cursor:pointer;font-size:13px;font-weight:600;
          display:flex;align-items:center;justify-content:center;gap:4px;
          background:var(--secondary-background-color,rgba(127,127,127,.2));color:var(--primary-text-color);}
        .btn svg{width:18px;height:18px;fill:currentColor;}
        .btn.live{background:#1976d2;color:#fff;}
        .btn.live.off{background:var(--secondary-background-color,rgba(127,127,127,.2));color:var(--secondary-text-color);}
        .btn[disabled]{opacity:.35;cursor:default;}
        .tl{position:relative;margin:2px 12px 0;}
        .tl canvas{display:block;width:100%;height:76px;touch-action:none;cursor:grab;}
        .tl canvas.drag{cursor:grabbing;}
        .bubble{position:absolute;top:-6px;left:50%;transform:translateX(-50%);background:#eee;color:#1565c0;font-weight:700;
          font-size:14px;padding:4px 10px;border-radius:8px;pointer-events:none;white-space:nowrap;font-variant-numeric:tabular-nums;}
        .bubble:after{content:"";position:absolute;left:50%;bottom:-6px;transform:translateX(-50%);border:6px solid transparent;border-top-color:#eee;border-bottom:0;}
        .actions{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;padding:10px 12px 14px;}
        .act{border:none;background:none;color:var(--primary-text-color);cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:4px;font-size:12px;padding:4px;}
        .act svg{width:30px;height:30px;fill:currentColor;}
        .act[disabled]{opacity:.35;cursor:default;}
        .act .n{font-size:9px;font-weight:700;margin-top:-26px;margin-bottom:12px;}
      </style>
      <ha-card>
        <div class="head"><div class="title">${ssEsc(c.title || T.title)}</div><div class="sub"></div></div>
        <div class="stage">
          <div class="view"></div>
          <div class="badge" hidden></div>
          <div class="msg">${ssEsc(T.loading)}</div>
          <button class="ovl unmute" hidden>${svg(ICONS.volumeOff)}<span>${ssEsc(T.unmute)}</span></button>
          <button class="ovl zoomind" hidden title="${ssEsc(T.reset_zoom)}"></button>
          <div class="ptz" hidden>
            <button class="pz-zi" data-dir="zoom_in" title="${ssEsc(T.ptz_zoom_in)}">+</button>
            <button data-dir="up" title="${ssEsc(T.ptz_up)}">${svg(ICONS.up)}</button>
            <button class="pz-zo" data-dir="zoom_out" title="${ssEsc(T.ptz_zoom_out)}">−</button>
            <button data-dir="left" title="${ssEsc(T.ptz_left)}">${svg(ICONS.left)}</button>
            <button data-dir="home" title="${ssEsc(T.ptz_home)}">${svg(ICONS.home)}</button>
            <button data-dir="right" title="${ssEsc(T.ptz_right)}">${svg(ICONS.right)}</button>
            <span></span>
            <button data-dir="down" title="${ssEsc(T.ptz_down)}">${svg(ICONS.down)}</button>
            <span></span>
            <select hidden></select>
          </div>
        </div>
        <div class="bar">
          <button class="btn play" title="${ssEsc(T.play_pause)}">${svg(ICONS.play)}</button>
          <button class="btn speed" title="${ssEsc(T.speed)}">1.0x</button>
          <button class="btn snd" title="${ssEsc(T.sound)}">${svg(this._config.muted ? ICONS.volumeOff : ICONS.volumeHigh)}</button>
          <span class="sp"></span>
          <button class="btn zoomout" title="${ssEsc(T.zoom_out)}">${svg(ICONS.minus)}</button>
          <button class="btn zoomin" title="${ssEsc(T.zoom_in)}">${svg(ICONS.plus)}</button>
          <button class="btn fs" title="${ssEsc(T.fullscreen)}">${svg(ICONS.fullscreen)}</button>
          <button class="btn live off" title="${ssEsc(T.live)}">${ssEsc(T.live)}</button>
        </div>
        <div class="tl"><div class="bubble"></div><canvas></canvas></div>
        <div class="actions">
          <button class="act prev">${svg(ICONS.prevEvent)}<span>${ssEsc(T.last_event)}</span></button>
          <button class="act next">${svg(ICONS.nextEvent)}<span>${ssEsc(T.next_event)}</span></button>
          <button class="act back">${svg(ICONS.back)}<span>${ssEsc(T.back_10)}</span></button>
          <button class="act fwd">${svg(ICONS.fwd)}<span>${ssEsc(T.forward_10)}</span></button>
        </div>
      </ha-card>`;
    const $ = (s) => this.shadowRoot.querySelector(s);
    this._stage = $(".stage");
    this._view = $(".view");
    this._badge = $(".badge");
    this._msg = $(".msg");
    this._unmute = $(".unmute");
    this._zoomInd = $(".zoomind");
    this._ptz = $(".ptz");
    if (this._pv) this._view.appendChild(this._pv);
    this._unmute.addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._userUnmuted = true;
      this._userMuted = false;
      this._unmute.hidden = true;
      if (this._pv) {
        this._pv.muted = false;
        this._pv.play().catch(() => {});
      }
    });
    this._zoomInd.addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._resetZoom();
    });
    this._bindPtz();
    this._bindStageZoom();
    this._canvas = $("canvas");
    this._bubble = $(".bubble");
    this._sub = $(".sub");
    this._btnPlay = $(".play");
    this._btnSpeed = $(".speed");
    this._btnSnd = $(".snd");
    this._btnSnd.disabled = true;
    this._btnSnd.addEventListener("click", () => this._toggleSound());
    this._btnLive = $(".live");
    if (this._ro) this._ro.observe(this._canvas);
    if (!this._config.live_entity) this._btnLive.style.display = "none";

    this._btnPlay.addEventListener("click", () => this._togglePlay());
    this._btnSpeed.addEventListener("click", () => this._cycleSpeed());
    this._btnLive.addEventListener("click", () => this._goLive());
    $(".fs").addEventListener("click", () => this._toggleFullscreen());
    this._stage.addEventListener("dblclick", (ev) => {
      if (ev.target.closest && ev.target.closest(".ovl,.ptz,.fsbtn")) return;
      // a double tap was already handled by the touch code in _bindStageZoom
      if (Date.now() - (this._dblTapAt || 0) < 700) return;
      this._onDoubleTap();
    });
    $(".zoomin").addEventListener("click", () => this._zoom(-1));
    $(".zoomout").addEventListener("click", () => this._zoom(1));
    $(".prev").addEventListener("click", () => this._jumpEvent(-1));
    $(".next").addEventListener("click", () => this._jumpEvent(1));
    $(".back").addEventListener("click", () => this._playAt(this._cursor - 10));
    $(".fwd").addEventListener("click", () => this._playAt(this._cursor + 10));
    this._bindTimeline();
    this._draw();
  }

  // ------------------------------------------------------------ data
  async _ws(start, end) {
    return this._hass.callWS({
      type: "surveillance_station/timeline",
      entry_id: this._entryId,
      camera_id: this._cameraId,
      start,
      end,
    });
  }

  _merge(data) {
    const rk = new Map(this._recs.map((r) => [Math.round(r[0]), r]));
    for (const r of data.recordings) rk.set(Math.round(r[0]), r);
    this._recs = [...rk.values()].sort((a, b) => a[0] - b[0]);
    // replace events inside the fetched range
    const keep = this._events.filter((e) => e.end < data.start || e.start > data.end);
    this._events = [...keep, ...data.events].sort((a, b) => a.start - b.start);
    this._preRoll = data.pre_roll ?? 5;
    this._now = data.now;
    this._loaded = this._loaded
      ? { start: Math.min(this._loaded.start, data.start), end: Math.max(this._loaded.end, data.end) }
      : { start: data.start, end: data.end };
  }

  async _loadAround(t, force = false) {
    if (!this._hass || this._entryId === undefined) return;
    const now = Date.now() / 1000;
    const needStart = t - this._span;
    const needEnd = Math.min(now, t + this._span);
    if (!force && this._loaded && needStart >= this._loaded.start && needEnd <= this._loaded.end) return;
    if (this._loading) return;
    if (!force && this._lastLoad && Date.now() - this._lastLoad < 5000) return;
    this._lastLoad = Date.now();
    this._loading = true;
    try {
      let start = needStart - SS_FETCH_PAD;
      let end = Math.min(now, needEnd + SS_FETCH_PAD);
      if (!force && this._loaded) {
        if (needStart < this._loaded.start) end = this._loaded.start + 60;
        else start = this._loaded.end - 60;
      }
      this._merge(await this._ws(start, end));
    } catch (err) {
      this._sub.textContent = this._t.timeline_failed;
      console.warn("surveillance-station-card", err);
    } finally {
      this._loading = false;
      this._draw();
    }
  }

  async _refreshTail() {
    if (!this._hass || this._entryId === undefined || !this._loaded) return;
    const now = Date.now() / 1000;
    try {
      this._merge(await this._ws(Math.max(this._loaded.start, now - 7200), now));
      this._draw();
    } catch (err) {
      /* next attempt */
    }
  }

  async _sign(path) {
    const hit = this._signed.get(path);
    if (hit && hit.exp > Date.now()) return hit.url;
    const res = await this._hass.callWS({ type: "auth/sign_path", path, expires: 3600 });
    this._signed.set(path, { url: res.path, exp: Date.now() + 50 * 60 * 1000 });
    if (this._signed.size > 200) this._signed.clear();
    return res.path;
  }

  _playPath(t) {
    return `/api/surveillance_station/play/${this._entryId}/${this._cameraId}/${Math.floor(t)}_${this._config.chunk}.mp4`;
  }

  // the piece to load: repaired straight away once a repair turned out to be needed
  _piecePath(t) {
    return this._repairAll ? `${this._playPath(t)}?repair=1` : this._playPath(t);
  }

  // ------------------------------------------------------------ view
  _showMsg(text) {
    if (!this._msg) return;
    this._msg.textContent = text || "";
    this._msg.hidden = !text;
  }

  _setBadge(text, live = false) {
    if (!this._badge) return;
    this._badge.textContent = text || "";
    this._badge.hidden = !text;
    this._badge.classList.toggle("live", live);
  }

  _setMsg(text) {
    this._stopVideo();
    this._setBadge("");
    this._showMsg(text);
    this._updatePtz();
    this._updateFsButton();
  }

  _clearLive() {
    if (!this._view) return;
    for (const el of [...this._view.children]) {
      if (el !== this._pv) el.remove();
    }
    this._liveEl = null;
  }

  _stopVideo() {
    // The <video> element stays: browsers (and the Companion app) only allow
    // autoplay with sound on an element the user has already started.
    if (this._pv) {
      this._pv.pause();
      this._pv.removeAttribute("src");
      this._pv.load();
      this._pv.hidden = true;
    }
    this._video = null;
    this._curUrl = null;
    if (this._unmute) this._unmute.hidden = true;
    this._clearLive();
  }

  _goLive() {
    const ent = this._config.live_entity;
    if (!ent || !this._hass) return;
    const stateObj = this._hass.states[ent];
    this._stopVideo();
    this._mode = "live";
    this._cursor = Date.now() / 1000;
    this._setBadge(`● ${this._t.live}`, true);
    this._showMsg("");
    if (!stateObj) {
      this._showMsg(this._t.not_found.replace("{entity}", ent));
    } else if (customElements.get("ha-camera-stream")) {
      const el = document.createElement("ha-camera-stream");
      el.hass = this._hass;
      el.stateObj = stateObj;
      // live starts muted (browsers block autoplay with sound); the sound button unmutes it
      el.muted = this._liveMuted !== false;
      el.controls = false;
      el.allowExoPlayer = true;
      this._view.appendChild(el);
      this._liveEl = el;
    } else {
      const img = document.createElement("img");
      img.src = `/api/camera_proxy_stream/${ent}?token=${stateObj.attributes.access_token}`;
      this._view.appendChild(img);
    }
    this._btnLive.classList.remove("off");
    this._btnPlay.innerHTML = svg(ICONS.pause);
    this._btnPlay.disabled = true;
    this._btnSpeed.disabled = true;
    if (this._btnSnd) this._btnSnd.disabled = !this._liveEl;
    this._syncSound();
    this._updatePtz();
    this._updateFsButton();
    this._draw();
  }

  _ensureVideo() {
    if (this._pv) {
      if (this._view && this._pv.parentNode !== this._view) this._view.appendChild(this._pv);
      return this._pv;
    }
    const video = document.createElement("video");
    video.playsInline = true;
    video.setAttribute("playsinline", "");
    video.setAttribute("webkit-playsinline", "");
    video.preload = "auto";
    video.muted = !!this._config.muted;
    video.hidden = true;
    video.addEventListener("loadedmetadata", () => {
      video.playbackRate = this._speed;
      this._showMsg("");
      // A repaired piece plays where the original didn't (for example HEVC on iOS):
      // ask for repaired pieces straight away from now on.
      if (this._repairTried && this._curUrl && this._curUrl.includes("repair=1")) this._repairAll = true;
    });
    video.addEventListener("timeupdate", () => {
      if (this._dragging || !this._video) return;
      this._cursor = this._chunkStart + video.currentTime;
      this._draw();
      // let the server prepare the next piece
      if (!this._prefetched && video.duration && video.currentTime > video.duration * 0.6) {
        this._prefetched = true;
        const next = this._chunkStart + video.duration;
        if (next < Date.now() / 1000 - 15) {
          this._sign(this._piecePath(next)).then((u) => fetch(u, { headers: { Range: "bytes=0-0" } })).catch(() => {});
        }
      }
    });
    video.addEventListener("play", () => (this._btnPlay.innerHTML = svg(ICONS.pause)));
    video.addEventListener("volumechange", () => this._syncSound());
    video.addEventListener("pause", () => (this._btnPlay.innerHTML = svg(ICONS.play)));
    video.addEventListener("ended", () => {
      if (this._mode !== "playback" || !this._video) return;
      this._prefetched = false;
      this._playAt(this._chunkStart + (video.duration || this._config.chunk), true);
    });
    video.addEventListener("error", async () => {
      const url = this._curUrl;
      const src = video.getAttribute("src");
      // An error of a piece that was already replaced (fast clicking on the timeline)
      // or an aborted load says nothing about the piece that is loading now.
      if (!url || !src || src !== url) return;
      const code = video.error ? video.error.code : 0;
      if (code === 1) return; // MEDIA_ERR_ABORTED
      const t = this._chunkStart;
      // Retry once, with a fresh copy that Home Assistant repairs with ffmpeg: a slow
      // NAS, a dropped connection, broken timestamps from the camera or an audio track
      // the browser doesn't support can make a piece unplayable.
      if (!this._repairTried) {
        this._repairTried = true;
        await new Promise((resolve) => setTimeout(resolve, 1000));
        if (url !== this._curUrl) return;
        let fixed;
        try {
          fixed = await this._sign(`${this._playPath(t)}?repair=1`);
        } catch (e) {
          fixed = url;
        }
        if (url !== this._curUrl) return;
        this._curUrl = fixed;
        video.src = fixed;
        this._startVideo(video);
        return;
      }
      let text = this._t.no_recording;
      try {
        const r = await fetch(url, { headers: { Range: "bytes=0-0" } });
        const ct = r.headers.get("content-type") || "";
        if (r.ok) {
          // The recording is there, but the browser cannot play it.
          text = this._t.play_failed.replace("{code}", code || "?");
        } else if (ct.startsWith("text/plain")) {
          const body = (await r.text()).trim();
          if (body && body.length < 200) text = body;
        }
      } catch (e) { /* ignore */ }
      if (url !== this._curUrl) return;
      video.hidden = true;
      this._setBadge(`${ssDate(t, this._t.days)}${ssClock(t)}`);
      this._showMsg(text);
      this._btnPlay.innerHTML = svg(ICONS.play);
    });
    this._pv = video;
    if (this._view) this._view.appendChild(video);
    return video;
  }

  async _startVideo(video) {
    try {
      await video.play();
    } catch (err) {
      if (err && err.name === "NotAllowedError" && !video.muted) {
        // The Companion app and some browsers block autoplay with sound: play muted
        // and offer a button to turn the sound back on.
        video.muted = true;
        if (this._unmute) this._unmute.hidden = false;
        try {
          await video.play();
          return;
        } catch (e) { /* fall through */ }
      }
      if (err && err.name === "NotAllowedError") this._btnPlay.innerHTML = svg(ICONS.play);
    }
  }

  async _playAt(t, continued = false) {
    if (this._entryId === undefined) return;
    const now = Date.now() / 1000;
    if (t >= now - 5) {
      if (this._config.live_entity) return this._goLive();
      t = now - 30;
    }
    t = Math.max(t, (this._recs[0] && this._recs[0][0]) || t);
    this._mode = "playback";
    this._cursor = t;
    this._chunkStart = Math.floor(t);
    this._btnLive.classList.add("off");
    this._btnPlay.disabled = false;
    this._btnSpeed.disabled = false;
    if (this._btnSnd) this._btnSnd.disabled = false;
    this._loadAround(t);
    this._draw();
    const token = (this._playToken = (this._playToken || 0) + 1);
    this._clearLive();
    this._updatePtz();
    const video = this._ensureVideo();
    video.pause();
    this._setBadge(`${ssDate(t, this._t.days)}${ssClock(t)}`);
    // between chunks the last frame stays visible instead of a message
    if (!continued) {
      video.hidden = true;
      this._showMsg(this._t.fetching);
    }
    let url;
    try {
      url = await this._sign(this._piecePath(this._chunkStart));
    } catch (err) {
      return this._setMsg(this._t.sign_failed);
    }
    if (token !== this._playToken) return;
    if (this._userMuted) video.muted = true;
    else if (this._userUnmuted) video.muted = false;
    this._curUrl = url;
    // a repaired piece that fails is not repaired again
    this._repairTried = !!this._repairAll;
    this._video = video;
    this._prefetched = false;
    video.playbackRate = this._speed;
    video.src = url;
    video.hidden = false;
    this._updateFsButton();
    this._startVideo(video);
  }

  // ------------------------------------------------------------ digital zoom
  _applyZoom() {
    const z = this._z;
    const w = this._stage.clientWidth || 1;
    const h = this._stage.clientHeight || 1;
    z.s = Math.min(8, Math.max(1, z.s));
    z.x = Math.min(0, Math.max(w - w * z.s, z.x));
    z.y = Math.min(0, Math.max(h - h * z.s, z.y));
    const zoomed = z.s > 1.01;
    this._view.style.transform = zoomed ? `translate(${z.x}px, ${z.y}px) scale(${z.s})` : "";
    this._stage.classList.toggle("zoomed", zoomed);
    this._zoomInd.hidden = !zoomed;
    this._zoomInd.textContent = `${z.s.toFixed(1)}× ✕`;
  }

  _zoomAt(factor, cx, cy) {
    // cx/cy: point in stage pixels that stays in place
    const z = this._z;
    const s = Math.min(8, Math.max(1, z.s * factor));
    const k = s / z.s;
    z.x = cx - (cx - z.x) * k;
    z.y = cy - (cy - z.y) * k;
    z.s = s;
    this._applyZoom();
  }

  _resetZoom() {
    this._z = { s: 1, x: 0, y: 0 };
    this._applyZoom();
  }

  _onDoubleTap() {
    // zoomed in: double-click/double-tap resets the zoom, otherwise it toggles full screen
    if (this._z.s > 1.01) this._resetZoom();
    else this._toggleFullscreen();
  }

  _bindStageZoom() {
    const st = this._stage;
    const pts = new Map();
    let pinch = null;
    let pan = null;
    const local = (ev) => {
      const r = st.getBoundingClientRect();
      return { x: ev.clientX - r.left, y: ev.clientY - r.top };
    };
    const skip = (ev) => ev.target.closest && ev.target.closest(".ovl,.ptz,.fsbtn");
    st.addEventListener(
      "wheel",
      (ev) => {
        // full screen, Ctrl (trackpad pinch) or already zoomed: zoom instead of scrolling the page
        if (!(this._isFullscreen() || ev.ctrlKey || this._z.s > 1.01)) return;
        ev.preventDefault();
        const p = local(ev);
        // trackpad pinch sends small deltas, a mouse wheel notch ~100: cap each step
        const dy = Math.max(-50, Math.min(50, ev.deltaY));
        this._zoomAt(Math.exp(-dy * 0.01), p.x, p.y);
      },
      { passive: false }
    );
    // Touch: iOS and the Companion app send no dblclick, so detect a double tap here.
    let tap = null; // the finger that is down now, if it can still become a tap
    let lastTap = null; // the previous tap: time and place
    st.addEventListener("pointerdown", (ev) => {
      if (skip(ev)) return;
      pts.set(ev.pointerId, local(ev));
      tap = ev.pointerType !== "mouse" && pts.size === 1 ? { id: ev.pointerId, t: Date.now(), ...local(ev) } : null;
      if (pts.size === 2) {
        const [a, b] = [...pts.values()];
        pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1 };
        pan = null;
      } else if (pts.size === 1 && this._z.s > 1.01) {
        const p = local(ev);
        pan = { x: p.x, y: p.y, zx: this._z.x, zy: this._z.y };
        st.setPointerCapture?.(ev.pointerId);
      }
    });
    st.addEventListener("pointermove", (ev) => {
      if (!pts.has(ev.pointerId)) return;
      pts.set(ev.pointerId, local(ev));
      if (tap && (pts.size > 1 || Math.hypot(local(ev).x - tap.x, local(ev).y - tap.y) > 12)) tap = null;
      if (pinch && pts.size >= 2) {
        const [a, b] = [...pts.values()];
        const d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
        this._zoomAt(d / pinch.d, (a.x + b.x) / 2, (a.y + b.y) / 2);
        pinch.d = d;
        ev.preventDefault();
      } else if (pan) {
        const p = local(ev);
        this._z.x = pan.zx + (p.x - pan.x);
        this._z.y = pan.zy + (p.y - pan.y);
        this._applyZoom();
      }
    });
    const up = (ev) => {
      if (ev.type === "pointerup" && tap && tap.id === ev.pointerId && pts.size === 1 && Date.now() - tap.t < 300) {
        const now = Date.now();
        if (lastTap && now - lastTap.t < 350 && Math.hypot(tap.x - lastTap.x, tap.y - lastTap.y) < 40) {
          lastTap = null;
          this._dblTapAt = now;
          ev.preventDefault();
          this._onDoubleTap();
        } else {
          lastTap = { t: now, x: tap.x, y: tap.y };
        }
      }
      tap = null;
      pts.delete(ev.pointerId);
      if (pts.size < 2) pinch = null;
      if (pts.size === 0) pan = null;
    };
    st.addEventListener("pointerup", up);
    st.addEventListener("pointercancel", up);
    this._ro2 = new ResizeObserver(() => this._applyZoom());
    this._ro2.observe(st);
  }

  // ------------------------------------------------------------ PTZ
  _bindPtz() {
    for (const btn of this._ptz.querySelectorAll("button[data-dir]")) {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this._ptzCall("ptz_move", { direction: btn.dataset.dir });
      });
      btn.addEventListener("dblclick", (ev) => ev.stopPropagation());
    }
    const sel = this._ptz.querySelector("select");
    sel.addEventListener("change", () => {
      if (sel.value) this._ptzCall("ptz_goto_preset", { preset: sel.value });
      sel.value = "";
    });
  }

  async _ptzCall(service, data) {
    try {
      await this._hass.callService("surveillance_station", service, { camera: String(this._cameraId), ...data });
    } catch (err) {
      console.warn("surveillance-station-card", err);
      this._sub.textContent = `${this._t.ptz_failed}: ${err.message || err}`;
    }
  }

  _updatePtz() {
    if (!this._ptz || !this._hass) return;
    const st = this._hass.states[this._config.entity];
    const show = this._config.ptz !== false && this._mode === "live" && !!st?.attributes?.ptz;
    this._ptz.hidden = !show;
    if (!show) return;
    const presets = st.attributes.ptz_presets || [];
    const sel = this._ptz.querySelector("select");
    const key = presets.join("|");
    if (sel.dataset.key !== key) {
      sel.dataset.key = key;
      sel.innerHTML =
        `<option value="">${ssEsc(this._t.ptz_preset)}</option>` +
        presets.map((p) => `<option value="${ssEsc(p)}">${ssEsc(p)}</option>`).join("");
    }
    sel.hidden = presets.length === 0;
    this._ptz.classList.toggle("with-presets", presets.length > 0);
  }

  _isFullscreen() {
    // inside shadow DOM, document.fullscreenElement is the card itself: ask the shadow root
    const fsEl = this.shadowRoot.fullscreenElement || this.shadowRoot.webkitFullscreenElement;
    return fsEl === this._stage || this._stage.classList.contains("pseudo-fs");
  }

  // Find the surrounding popup dialog across shadow DOM boundaries.
  _findPopupDialog() {
    let el = this;

    while (el) {
      if (
        el instanceof HTMLElement &&
        el.matches("dialog, .popup-card-dialog")
      ) {
        return el;
      }

      if (el.parentElement) {
        el = el.parentElement;
      } else {
        const root = el.getRootNode();
        el = root instanceof ShadowRoot ? root.host : null;
      }
    }

    return null;
  }

  // Pseudo-fullscreen (iPad, iPhone, webviews without element fullscreen) is
  // position:fixed, which a popup dialog keeps inside its own box: let the
  // dialog fill the screen while it lasts.
  _expandPopupForFullscreen() {
    const dialog = this._findPopupDialog();
    if (!dialog) return;

    if (this._fullscreenPopupDialog) return;

    this._fullscreenPopupDialog = dialog;
    this._fullscreenPopupStyle =
      dialog.getAttribute("style");

    const properties = {
      width: "100vw",
      "max-width": "100vw",
      height: "100dvh",
      "max-height": "100dvh",
      margin: "0",
      padding: "0",
      border: "0",
      "border-radius": "0",
      overflow: "hidden",
      "box-sizing": "border-box"
    };

    for (const [property, value] of Object.entries(properties)) {
      dialog.style.setProperty(property, value, "important");
    }
  }

  // Restore the original popup appearance.
  _restorePopupAfterFullscreen() {
    const dialog = this._fullscreenPopupDialog;
    if (!dialog) return;

    if (this._fullscreenPopupStyle === null) {
      dialog.removeAttribute("style");
    } else {
      dialog.setAttribute(
        "style",
        this._fullscreenPopupStyle
      );
    }

    this._fullscreenPopupDialog = null;
    this._fullscreenPopupStyle = null;
  }

  async _toggleFullscreen() {
    const stage = this._stage;

    if (this._isFullscreen()) {

      if (stage.classList.contains("pseudo-fs")) {
        stage.classList.remove("pseudo-fs");
        this._restorePopupAfterFullscreen();

      } else if (document.exitFullscreen) {
        await document.exitFullscreen().catch(() => {});

      } else if (document.webkitExitFullscreen) {
        document.webkitExitFullscreen();
      }

    } else {

      const req =
        stage.requestFullscreen ||
        stage.webkitRequestFullscreen;

      let ok = false;

      if (req) {
        try {
          // some webviews never settle the request: give up after 1.5 s
          await Promise.race([
            req.call(stage),
            new Promise((_, reject) =>
              setTimeout(
                () => reject(new Error("timeout")),
                1500
              )
            )
          ]);

          ok = this._isFullscreen();

        } catch (e) {
          // Fall back to pseudo-fullscreen.
        }
      }

      // iPhone: no element fullscreen. Use the native video player for recordings,
      // otherwise let the video area fill the window.
      if (
        !ok &&
        this._mode === "playback" &&
        this._video &&
        this._video.webkitEnterFullscreen
      ) {
        this._video.webkitEnterFullscreen();
        return;
      }

      if (!ok) {
        this._expandPopupForFullscreen();
        stage.classList.add("pseudo-fs");
      }
    }

    this._updateFsButton();
  }

  _updateFsButton() {
    if (!this._stage) return;
    const on = this._isFullscreen();
    let btn = this._stage.querySelector(".fsbtn");
    if (on && !btn) {
      btn = document.createElement("button");
      btn.className = "fsbtn";
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this._toggleFullscreen();
      });
      this._stage.appendChild(btn);
    }
    if (btn) {
      if (!on) btn.remove();
      else {
        btn.title = this._t.exit_fullscreen;
        btn.innerHTML = svg(ICONS.exitFullscreen);
      }
    }
    const barBtn = this.shadowRoot.querySelector(".btn.fs");
    if (barBtn) {
      barBtn.innerHTML = svg(on ? ICONS.exitFullscreen : ICONS.fullscreen);
      barBtn.title = on ? this._t.exit_fullscreen : this._t.fullscreen;
    }
  }

  _togglePlay() {
    if (this._mode !== "playback") return this._playAt(this._cursor);
    if (!this._video) return this._playAt(this._cursor);
    if (this._video.paused) this._startVideo(this._video);
    else this._video.pause();
  }

  _syncSound() {
    if (!this._btnSnd) return;
    let muted;
    if (this._mode === "live") muted = this._liveEl ? this._liveEl.muted !== false : true;
    else muted = this._pv ? this._pv.muted : !!this._config.muted;
    this._btnSnd.innerHTML = svg(muted ? ICONS.volumeOff : ICONS.volumeHigh);
    if (!muted && this._unmute) this._unmute.hidden = true;
  }

  _toggleSound() {
    if (this._mode === "live") {
      if (!this._liveEl) return;
      this._liveMuted = this._liveEl.muted === false;
      this._liveEl.muted = this._liveMuted;
      this._syncSound();
      return;
    }
    const video = this._pv;
    if (!video) return;
    video.muted = !video.muted;
    // remember the choice for the next pieces (a click is a user gesture, so sound is allowed)
    this._userUnmuted = !video.muted;
    this._userMuted = video.muted;
    if (!video.muted && video.paused && this._video) this._startVideo(video);
    this._syncSound();
  }

  _cycleSpeed() {
    const speeds = [1, 2, 4, 8];
    this._speed = speeds[(speeds.indexOf(this._speed) + 1) % speeds.length];
    this._btnSpeed.textContent = `${this._speed.toFixed(1)}x`;
    if (this._video) this._video.playbackRate = this._speed;
  }

  _zoom(dir) {
    let i = SS_ZOOMS.findIndex((z) => z >= this._span);
    if (i < 0) i = SS_ZOOMS.length - 1;
    i = Math.max(0, Math.min(SS_ZOOMS.length - 1, i + dir));
    this._span = SS_ZOOMS[i];
    this._loadAround(this._cursor);
    this._draw();
  }

  _jumpEvent(dir) {
    const pre = this._preRoll ?? 5;
    const c = this._cursor;
    let target;
    if (dir < 0) {
      // last event before the current position
      for (let i = this._events.length - 1; i >= 0; i--) {
        if (this._events[i].start - pre < c - 3) {
          target = this._events[i];
          break;
        }
      }
    } else {
      target = this._events.find((e) => e.start - pre > c + 3);
    }
    if (target) {
      this._playAt(target.start - pre);
    } else if (dir < 0) {
      this._loadAround(c - this._span * 2);
    }
  }

  _tick() {
    if (this._mode === "live") {
      this._cursor = Date.now() / 1000;
    }
    this._draw();
  }

  // ------------------------------------------------------------ timeline
  _bindTimeline() {
    const cv = this._canvas;
    cv.addEventListener("pointerdown", (ev) => {
      cv.setPointerCapture(ev.pointerId);
      this._dragging = true;
      this._dragMoved = false;
      this._dragX = ev.clientX;
      this._dragCursor = this._cursor;
      cv.classList.add("drag");
    });
    cv.addEventListener("pointermove", (ev) => {
      if (!this._dragging) return;
      const dx = ev.clientX - this._dragX;
      if (Math.abs(dx) > 4) this._dragMoved = true;
      if (!this._dragMoved) return;
      const w = cv.clientWidth || 1;
      const now = Date.now() / 1000;
      this._cursor = Math.min(now, this._dragCursor - (dx * this._span) / w);
      if (this._video && !this._video.paused) this._video.pause();
      this._draw();
    });
    const end = (ev) => {
      if (!this._dragging) return;
      this._dragging = false;
      cv.classList.remove("drag");
      if (!this._dragMoved) {
        const rect = cv.getBoundingClientRect();
        const x = ev.clientX - rect.left;
        this._cursor = this._cursor + ((x - rect.width / 2) * this._span) / rect.width;
      }
      this._playAt(this._cursor);
    };
    cv.addEventListener("pointerup", end);
    cv.addEventListener("pointercancel", () => {
      this._dragging = false;
      cv.classList.remove("drag");
    });
    cv.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        this._zoom(ev.deltaY > 0 ? 1 : -1);
      },
      { passive: false }
    );
  }

  _draw() {
    const cv = this._canvas;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const W = cv.clientWidth;
    const H = cv.clientHeight || 76;
    if (!W) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
      cv.width = Math.round(W * dpr);
      cv.height = Math.round(H * dpr);
    }
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const now = Date.now() / 1000;
    const span = this._span;
    const c = this._cursor;
    const t0 = c - span / 2;
    const x = (t) => ((t - t0) / span) * W;
    const style = getComputedStyle(this);
    const textColor = style.getPropertyValue("--secondary-text-color").trim() || "#aaa";
    const barTop = 40;
    const barH = H - barTop - 4;

    // ticks
    const minPx = 70;
    const step = SS_STEPS.find((s) => (s / span) * W >= minPx) || 43200;
    const tz = new Date().getTimezoneOffset() * 60;
    ctx.fillStyle = textColor;
    ctx.strokeStyle = textColor;
    ctx.font = "600 13px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.lineWidth = 1;
    const first = Math.ceil((t0 - tz) / step) * step + tz;
    for (let t = first; t <= t0 + span; t += step) {
      const px = Math.round(x(t)) + 0.5;
      ctx.globalAlpha = 0.9;
      ctx.fillText(ssClock(t, step < 60), px, 16);
      ctx.beginPath();
      ctx.moveTo(px, 24);
      ctx.lineTo(px, 34);
      ctx.stroke();
      const half = Math.round(x(t + step / 2)) + 0.5;
      ctx.globalAlpha = 0.5;
      ctx.beginPath();
      ctx.moveTo(half, 29);
      ctx.lineTo(half, 34);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // background bar
    ctx.fillStyle = "rgba(127,127,127,0.18)";
    ctx.fillRect(0, barTop, W, barH);

    // recordings
    ctx.fillStyle = "#6e6e73";
    for (const [s, e] of this._recs) {
      if (e < t0 || s > t0 + span) continue;
      const xs = Math.max(0, x(s));
      const xe = Math.min(W, x(Math.min(e, now)));
      if (xe > xs) ctx.fillRect(xs, barTop, Math.max(1, xe - xs), barH);
    }

    // events
    ctx.fillStyle = "#4dd6f5";
    for (const ev of this._events) {
      if (ev.end < t0 || ev.start > t0 + span) continue;
      const xs = Math.max(0, x(ev.start));
      const xe = Math.min(W, x(ev.end));
      ctx.fillRect(xs, barTop, Math.max(3, xe - xs), barH);
    }

    // future (hatched)
    const xn = x(now);
    if (xn < W) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(Math.max(0, xn), barTop, W - Math.max(0, xn), barH);
      ctx.clip();
      ctx.fillStyle = "rgba(80,80,80,0.55)";
      ctx.fillRect(Math.max(0, xn), barTop, W, barH);
      ctx.strokeStyle = "rgba(160,160,160,0.35)";
      ctx.lineWidth = 2;
      for (let i = Math.max(0, xn) - barH; i < W; i += 8) {
        ctx.beginPath();
        ctx.moveTo(i, barTop + barH);
        ctx.lineTo(i + barH, barTop);
        ctx.stroke();
      }
      ctx.restore();
    }

    // cursor
    ctx.fillStyle = "#fff";
    ctx.fillRect(Math.round(W / 2) - 1, barTop - 4, 3, barH + 8);

    this._bubble.textContent = this._mode === "live" ? `● ${ssClock(c)}` : `${ssDate(c, this._t.days)}${ssClock(c)}`;
    const cur = this._events.find((e) => c >= e.start - 1 && c <= e.end + 1);
    this._sub.textContent = cur ? cur.types.join(", ") : this._mode === "live" ? this._t.live : "";

    // lazy load while scrolling
    if (this._loaded && !this._loading && (t0 < this._loaded.start || (t0 + span < now && t0 + span > this._loaded.end))) {
      this._loadAround(c);
    }
  }
}

if (!customElements.get("surveillance-station-card")) {
  customElements.define("surveillance-station-card", SurveillanceStationCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "surveillance-station-card",
    name: "Surveillance Station",
    description: "Live view with a scrollable timeline of Surveillance Station recordings",
    preview: false,
  });
  console.info(`%c SURVEILLANCE-STATION-CARD %c ${SS_CARD_VERSION} `, "background:#1976d2;color:#fff", "");
}
