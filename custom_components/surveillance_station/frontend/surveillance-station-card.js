/* Surveillance Station card: live view + scrollable timeline like DS cam. */
const SS_CARD_VERSION = "0.3.4";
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
  not_found: "{entity} not found",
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
  }

  disconnectedCallback() {
    if (this._onFsChange) {
      document.removeEventListener("fullscreenchange", this._onFsChange);
      document.removeEventListener("webkitfullscreenchange", this._onFsChange);
    }
    clearInterval(this._timer);
    clearInterval(this._tailTimer);
    if (this._ro) this._ro.disconnect();
    if (this._video) this._video.pause();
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
        .stage video,.stage img,.stage ha-camera-stream{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block;}
        .stage.pseudo-fs{position:fixed;inset:0;z-index:9999;margin:0;border-radius:0;aspect-ratio:auto;}
        .stage:fullscreen{border-radius:0;aspect-ratio:auto;}
        .fsbtn{position:absolute;top:8px;right:8px;z-index:3;width:36px;height:36px;border:none;border-radius:50%;cursor:pointer;
          background:rgba(0,0,0,.5);color:#fff;display:flex;align-items:center;justify-content:center;}
        .fsbtn svg{width:22px;height:22px;fill:currentColor;}
        .msg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;text-align:center;padding:16px;color:#ccc;font-size:14px;}
        .badge{position:absolute;top:10px;left:10px;padding:3px 9px;border-radius:10px;font-size:12px;font-weight:700;color:#fff;background:rgba(0,0,0,.55);z-index:2;}
        .badge.live{background:#e53935;}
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
        <div class="stage"><div class="msg">${ssEsc(T.loading)}</div></div>
        <div class="bar">
          <button class="btn play" title="${ssEsc(T.play_pause)}">${svg(ICONS.play)}</button>
          <button class="btn speed" title="${ssEsc(T.speed)}">1.0x</button>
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
    this._canvas = $("canvas");
    this._bubble = $(".bubble");
    this._sub = $(".sub");
    this._btnPlay = $(".play");
    this._btnSpeed = $(".speed");
    this._btnLive = $(".live");
    if (this._ro) this._ro.observe(this._canvas);
    if (!this._config.live_entity) this._btnLive.style.display = "none";

    this._btnPlay.addEventListener("click", () => this._togglePlay());
    this._btnSpeed.addEventListener("click", () => this._cycleSpeed());
    this._btnLive.addEventListener("click", () => this._goLive());
    $(".fs").addEventListener("click", () => this._toggleFullscreen());
    this._stage.addEventListener("dblclick", () => this._toggleFullscreen());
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

  // ------------------------------------------------------------ view
  _setMsg(text) {
    this._stopVideo();
    this._stage.innerHTML = `<div class="msg">${ssEsc(text)}</div>`;
    this._updateFsButton();
  }

  _stopVideo() {
    if (this._video) {
      this._video.pause();
      this._video.removeAttribute("src");
      this._video.load();
      this._video = null;
    }
    this._liveEl = null;
  }

  _goLive() {
    const ent = this._config.live_entity;
    if (!ent || !this._hass) return;
    const stateObj = this._hass.states[ent];
    this._stopVideo();
    this._mode = "live";
    this._cursor = Date.now() / 1000;
    this._stage.innerHTML = `<div class="badge live">● ${ssEsc(this._t.live)}</div>`;
    if (!stateObj) {
      this._stage.insertAdjacentHTML("beforeend", `<div class="msg">${ssEsc(this._t.not_found.replace("{entity}", ent))}</div>`);
    } else if (customElements.get("ha-camera-stream")) {
      const el = document.createElement("ha-camera-stream");
      el.hass = this._hass;
      el.stateObj = stateObj;
      el.muted = true;
      el.controls = false;
      el.allowExoPlayer = true;
      this._stage.appendChild(el);
      this._liveEl = el;
    } else {
      const img = document.createElement("img");
      img.src = `/api/camera_proxy_stream/${ent}?token=${stateObj.attributes.access_token}`;
      this._stage.appendChild(img);
    }
    this._btnLive.classList.remove("off");
    this._btnPlay.innerHTML = svg(ICONS.pause);
    this._btnPlay.disabled = true;
    this._btnSpeed.disabled = true;
    this._updateFsButton();
    this._draw();
  }

  async _playAt(t) {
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
    this._loadAround(t);
    this._draw();
    const token = (this._playToken = (this._playToken || 0) + 1);
    this._stopVideo();
    this._stage.innerHTML = `<div class="badge">${ssDate(t, this._t.days)}${ssClock(t)}</div><div class="msg">${ssEsc(this._t.fetching)}</div>`;
    let url;
    try {
      url = await this._sign(this._playPath(this._chunkStart));
    } catch (err) {
      return this._setMsg(this._t.sign_failed);
    }
    if (token !== this._playToken) return;
    const video = document.createElement("video");
    video.playsInline = true;
    video.setAttribute("playsinline", "");
    video.autoplay = true;
    video.muted = !!this._config.muted;
    video.playbackRate = this._speed;
    video.src = url;
    video.addEventListener("loadedmetadata", () => {
      video.playbackRate = this._speed;
      const msg = this._stage.querySelector(".msg");
      if (msg) msg.remove();
    });
    video.addEventListener("timeupdate", () => {
      if (this._dragging || token !== this._playToken) return;
      this._cursor = this._chunkStart + video.currentTime;
      this._draw();
      // let the server prepare the next piece
      if (!this._prefetched && video.duration && video.currentTime > video.duration * 0.6) {
        this._prefetched = true;
        const next = this._chunkStart + video.duration;
        if (next < Date.now() / 1000 - 15) {
          this._sign(this._playPath(next)).then((u) => fetch(u, { headers: { Range: "bytes=0-0" } })).catch(() => {});
        }
      }
    });
    video.addEventListener("play", () => (this._btnPlay.innerHTML = svg(ICONS.pause)));
    video.addEventListener("pause", () => (this._btnPlay.innerHTML = svg(ICONS.play)));
    video.addEventListener("ended", () => {
      if (token !== this._playToken) return;
      this._prefetched = false;
      this._playAt(this._chunkStart + (video.duration || this._config.chunk));
    });
    video.addEventListener("error", async () => {
      if (token !== this._playToken) return;
      let text = this._t.no_recording;
      try {
        const r = await fetch(url, { headers: { Range: "bytes=0-0" } });
        const ct = r.headers.get("content-type") || "";
        if (!r.ok && ct.startsWith("text/plain")) {
          const body = (await r.text()).trim();
          if (body && body.length < 200) text = body;
        }
      } catch (e) { /* ignore */ }
      this._stage.innerHTML = `<div class="badge">${ssDate(t, this._t.days)}${ssClock(t)}</div><div class="msg">${ssEsc(text)}</div>`;
      this._btnPlay.innerHTML = svg(ICONS.play);
    });
    this._prefetched = false;
    this._stage.appendChild(video);
    this._video = video;
    this._updateFsButton();
  }

  _isFullscreen() {
    // inside shadow DOM, document.fullscreenElement is the card itself: ask the shadow root
    const fsEl = this.shadowRoot.fullscreenElement || this.shadowRoot.webkitFullscreenElement;
    return fsEl === this._stage || this._stage.classList.contains("pseudo-fs");
  }

  async _toggleFullscreen() {
    const stage = this._stage;
    if (this._isFullscreen()) {
      if (stage.classList.contains("pseudo-fs")) stage.classList.remove("pseudo-fs");
      else if (document.exitFullscreen) await document.exitFullscreen().catch(() => {});
      else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
    } else {
      const req = stage.requestFullscreen || stage.webkitRequestFullscreen;
      let ok = false;
      if (req) {
        try {
          // some webviews never settle the request: give up after 1.5 s
          await Promise.race([
            req.call(stage),
            new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), 1500)),
          ]);
          ok = this._isFullscreen();
        } catch (e) { /* fall back below */ }
      }
      // iPhone: no element fullscreen. Use the native video player for recordings,
      // otherwise let the video area fill the window.
      if (!ok && this._mode === "playback" && this._video && this._video.webkitEnterFullscreen) {
        this._video.webkitEnterFullscreen();
        return;
      }
      if (!ok) stage.classList.add("pseudo-fs");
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
    if (this._video.paused) this._video.play();
    else this._video.pause();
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
