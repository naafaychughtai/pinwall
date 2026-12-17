// Pinwall for ChromeOS: background worker. Checks the board on a timer, caches the
// images, draws the collage and sets it as the ChromeOS wallpaper.

import * as L from "./layout.js";
import * as P from "./pinterest.js";

const CACHE = "pinwall-images";
const PREVIEW_KEY = "https://pinwall.local/preview.jpg";
const ALARM = "pinwall-tick";

// ---------------------------------------------------------------- storage
async function load() {
  const { settings = {}, state = {} } = await chrome.storage.local.get(["settings", "state"]);
  return { settings: { ...L.DEFAULTS, ...settings }, state };
}
const saveState = (state) => chrome.storage.local.set({ state });
const setStatus = async (state, status, error = "") => {
  state.status = status;
  state.error = error;
  await saveState(state);
};

// ---------------------------------------------------------------- images
async function imageBlob(url) {
  const cache = await caches.open(CACHE);
  let r = await cache.match(url);
  if (!r) {
    const net = await fetch(url);
    if (!net.ok) throw new Error(`image HTTP ${net.status}`);
    await cache.put(url, net.clone());
    r = net;
  }
  return r.blob();
}

// Download images for pins that don't have them yet, so we know each pin's shape.
async function ensureImages(state, limit) {
  const todo = (state.pins || []).filter((p) => !p.gone && !p.ratio && !p.broken).slice(0, limit);
  let i = 0;
  const worker = async () => {
    while (i < todo.length) {
      const p = todo[i++];
      try {
        const bmp = await createImageBitmap(await imageBlob(p.img));
        p.ratio = bmp.height / bmp.width;
        bmp.close();
      } catch {
        p.broken = (p.broken || 0) + 1;
        if (p.broken < 3) delete p.broken;   // retry a couple of times on later checks
      }
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
}

async function pruneCache(state) {
  const keep = new Set((state.pins || []).filter((p) => !p.gone).map((p) => p.img));
  keep.add(PREVIEW_KEY);
  const cache = await caches.open(CACHE);
  for (const req of await cache.keys()) if (!keep.has(req.url)) await cache.delete(req);
}

// ---------------------------------------------------------------- drawing
function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
  else ctx.rect(x, y, w, h);
}

async function render(cfg, plan, byId) {
  const canvas = new OffscreenCanvas(cfg.width, cfg.height);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = cfg.background;
  ctx.fillRect(0, 0, cfg.width, cfg.height);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";

  if (!plan) {
    ctx.fillStyle = "#c8c8c8";
    ctx.font = `${Math.max(18, Math.round(32 * cfg.scale))}px sans-serif`;
    ctx.textAlign = "center";
    ctx.fillText("Save some pins to your board", cfg.width / 2, cfg.height / 2);
  } else {
    for (const t of L.planTiles(cfg, plan, byId)) {
      const bmp = await createImageBitmap(await imageBlob(byId[t.id].img));
      // crop to the tile's shape like Pillow's ImageOps.fit, centred a bit above middle
      const ir = bmp.width / bmp.height, tr = t.w / t.h;
      let sw, sh, sx, sy;
      if (ir > tr) { sh = bmp.height; sw = sh * tr; sx = (bmp.width - sw) / 2; sy = 0; }
      else { sw = bmp.width; sh = sw / tr; sx = 0; sy = (bmp.height - sh) * 0.45; }
      ctx.save();
      if (cfg.cornerRadius > 0) { roundRect(ctx, t.x, t.y, t.w, t.h, cfg.cornerRadius); ctx.clip(); }
      ctx.drawImage(bmp, sx, sy, sw, sh, t.x, t.y, t.w, t.h);
      ctx.restore();
      bmp.close();
    }
  }
  return canvas.convertToBlob({ type: "image/jpeg", quality: 0.92 });
}

// Chrome 148+ also offers extension APIs under `browser`, so look in both places.
const wallpaperApi = () => (globalThis.chrome && chrome.wallpaper) ||
  (globalThis.browser && globalThis.browser.wallpaper) || null;

async function platformOs() {
  try { return (await chrome.runtime.getPlatformInfo()).os; } catch { return "?"; }
}

// Returns {ok, error}. ok=null means this context has no wallpaper API at all.
async function setWallpaper(blob) {
  const cache = await caches.open(CACHE);
  await cache.put(PREVIEW_KEY, new Response(blob, { headers: { "Content-Type": "image/jpeg" } }));
  const api = wallpaperApi();
  if (!api) return { ok: null, error: "" };
  try {
    await api.setWallpaper({ data: await blob.arrayBuffer(), layout: "CENTER_CROPPED", filename: "pinwall" });
    return { ok: true, error: "" };
  } catch (e) {
    return { ok: false, error: String((e && e.message) || e) };
  }
}

// ---------------------------------------------------------------- the main job
let running = null;

function refresh(opts = {}) {
  // one refresh at a time; a forced one waits for the current one, then runs
  const go = () => doRefresh(opts).catch(async (e) => {
    const { state } = await load();
    await setStatus(state, "Something went wrong.", String(e && e.message || e));
  });
  running = (running || Promise.resolve()).then(go, go);
  const mine = running;
  mine.finally(() => { if (running === mine) running = null; });
  return mine;
}

async function doRefresh({ force = false, fetchNow = false } = {}) {
  const { settings, state } = await load();
  if (!settings.boardUrl) return setStatus(state, "Pick a board to get started.");
  if (settings.paused && !force) return;

  const now = Date.now() / 1000;
  const due = now - (state.lastFetch || 0) >= settings.checkMinutes * 60 - 30;
  if (fetchNow || force || due || state.boardUrl !== settings.boardUrl) {
    if (state.boardUrl !== settings.boardUrl) {   // new board: start fresh
      for (const k of Object.keys(state)) delete state[k];
      state.boardUrl = settings.boardUrl;
    }
    await setStatus(state, "Checking your board…");
    try {
      const { pins, complete } = await P.fetchPins(settings.boardUrl);
      L.mergePins(state, pins, complete, now);
      state.lastFetch = now;
      state.error = "";
    } catch (e) {
      state.lastFetch = now;
      state.error = P.friendlyError(e);
      if (!(state.pins || []).length) return setStatus(state, "Couldn't load the board.", state.error);
    }
  }

  const cfg = L.engineConfig(settings);
  await ensureImages(state, cfg.poolSize + 10);
  const pool = L.buildPool(state, cfg);
  const seed = L.shuffleSeed(cfg, state, now);
  const plan = L.currentPlan(cfg, state, pool, seed, now);
  const look = JSON.stringify([plan, cfg.background, cfg.cornerRadius, cfg.width, cfg.height]);

  if (force || look !== state.lastLook) {
    const byId = Object.fromEntries(state.pins.map((p) => [p.id, p]));
    const res = await setWallpaper(await render(cfg, plan, byId));
    if (plan) L.markShown(state, plan, now);
    state.lastLook = look;
    state.lastSet = now;
    state.wallpaperSet = res.ok;            // true, false (error) or null (no API here)
    state.wallpaperError = res.error;
    state.diag = `os=${await platformOs()} · background wallpaper API: ${wallpaperApi() ? "yes" : "missing"}` +
      (res.error ? ` · error: ${res.error}` : "");
  }
  const count = plan ? 1 + plan.columns.flat().length : 0;
  const total = (state.pins || []).filter((p) => !p.gone).length;
  const status = plan ? `Showing ${count} photos from ${total} pins.` : "That board has no pins yet.";
  await setStatus(state, status, state.error || "");
  pruneCache(state).catch(() => {});
}

// ---------------------------------------------------------------- timers & messages
async function schedule() {
  const { settings } = await load();
  // tick at least hourly so rearrangements happen on time; fetching follows checkMinutes
  const period = Math.max(5, Math.min(settings.checkMinutes, 60));
  await chrome.alarms.create(ALARM, { periodInMinutes: period, delayInMinutes: 1 });
}

chrome.runtime.onInstalled.addListener(() => { schedule(); refresh(); });
chrome.runtime.onStartup.addListener(() => { schedule(); refresh(); });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === ALARM) refresh(); });

const handlers = {
  async whoami() { return { username: await P.signedInUser() }; },
  async boards({ username }) { return { boards: await P.listBoards(username) }; },
  async checkLink({ link }) {
    const url = await P.boardUrlFromLink(link);
    let pins;
    try { ({ pins } = await P.fetchPins(url)); } catch (e) { throw new P.BoardError(P.friendlyError(e)); }
    if (!pins.length) throw new P.BoardError("That board looks empty, or Pinterest wouldn't show it.");
    return { url, name: P.nameFromUrl(url), pins: pins.length };
  },
  async save({ settings }) {
    const { settings: old } = await load();
    await chrome.storage.local.set({ settings: { ...old, ...settings } });
    await schedule();
    await refresh({ force: true });
    return {};
  },
  async refreshNow() { await refresh({ force: true, fetchNow: true }); return {}; },
  async shuffle() {
    const { state } = await load();
    state.shuffleSalt = (state.shuffleSalt || 0) + 1;
    await saveState(state);
    await refresh({ force: true });
    return {};
  },
};

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  const h = handlers[msg && msg.type];
  if (!h) return false;
  h(msg).then((r) => reply({ ok: true, ...r }),
    (e) => reply({ ok: false, error: e instanceof P.BoardError ? e.message : P.friendlyError(e) }));
  return true;
});

// test hook (used only by the automated tests)
globalThis.__pinwall = { P, L, refresh, load };
