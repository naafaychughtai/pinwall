import { DEFAULTS } from "./layout.js";

const $ = (id) => document.getElementById(id);
const send = (msg) => chrome.runtime.sendMessage(msg);
let settings = { ...DEFAULTS };
let chosen = null;      // {url, name} picked in this session, not saved yet
let lastState = {};

const wallpaperApi = () => (globalThis.chrome && chrome.wallpaper) ||
  (globalThis.browser && globalThis.browser.wallpaper) || null;

async function previewBlob() {
  const r = await (await caches.open("pinwall-images")).match("https://pinwall.local/preview.jpg");
  return r ? r.blob() : null;
}

// If the background part couldn't change the wallpaper, try from here (the popup can use
// more of Chrome than the background part can on some devices).
async function applyFromPopup() {
  const { state = {} } = await chrome.storage.local.get("state");
  if (state.wallpaperSet === true || !state.lastLook || state.popupLook === state.lastLook) return;
  const api = wallpaperApi();
  const blob = await previewBlob();
  if (!blob) return;
  let ok = null, error = "";
  if (api) {
    try {
      await api.setWallpaper({ data: await blob.arrayBuffer(), layout: "CENTER_CROPPED", filename: "pinwall" });
      ok = true;
    } catch (e) { ok = false; error = String((e && e.message) || e); }
  }
  const { state: cur = {} } = await chrome.storage.local.get("state");
  cur.popupSet = ok;
  cur.popupError = error;
  cur.popupLook = ok ? cur.lastLook : null;
  await chrome.storage.local.set({ state: cur });
}

async function downloadWallpaper() {
  const blob = await previewBlob();
  if (!blob) { showError("There's no wallpaper yet. Click Save first."); return; }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "pinwall-wallpaper.jpg";
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}

// The wallpaper is drawn at the screen's real pixel size, with room left for the shelf.
function screenInfo() {
  const dpr = window.devicePixelRatio || 1;
  let w = Math.round(screen.width * dpr), h = Math.round(screen.height * dpr);
  let bottom = Math.max(0, Math.round((screen.height - screen.availHeight) * dpr));
  const k = Math.min(1, 3840 / Math.max(w, h));
  return { width: Math.round(w * k), height: Math.round(h * k), bottom: Math.round(bottom * k) };
}

function busy(on, label) {
  for (const b of document.querySelectorAll("button")) b.disabled = on;
  if (label) $("status").textContent = label;
}

function showError(msg) {
  $("error").hidden = !msg;
  $("error").textContent = msg || "";
}

async function showPreview() {
  try {
    const r = await (await caches.open("pinwall-images")).match("https://pinwall.local/preview.jpg");
    if (!r) return;
    const old = $("preview").src;
    $("preview").src = URL.createObjectURL(await r.blob());
    $("preview").hidden = false;
    if (old) URL.revokeObjectURL(old);
  } catch { /* no preview yet */ }
}

function showState(state) {
  if (state) {   // without a state, only refresh the labels below
    lastState = state;
    $("status").textContent = state.status || (settings.boardUrl ? "" : "Pick a board to get started.");
    showError(state.error);
  }
  const st = lastState;
  const done = st.wallpaperSet === true || (st.popupSet === true && st.popupLook === st.lastLook);
  const tried = st.lastLook && (st.wallpaperSet != null || "popupSet" in st);
  $("wall-issue").hidden = done || !tried;
  if (!done && tried) {
    const err = st.popupError || st.wallpaperError;
    $("wall-issue-text").textContent = err
      ? `ChromeOS didn't accept the new wallpaper: ${err}`
      : wallpaperApi() || st.wallpaperSet === false
        ? "Pinwall couldn't change the wallpaper."
        : "This Chrome isn't letting Pinwall change the wallpaper (only Chromebooks allow it). " +
          "On Windows, use the Pinwall app for Windows instead.";
    $("diag").textContent = `Details: ${st.diag || "-"} · popup wallpaper API: ${wallpaperApi() ? "yes" : "missing"}` +
      (st.popupError ? ` · popup error: ${st.popupError}` : "") + ` · v${chrome.runtime.getManifest().version}`;
  }
  $("paused-tag").hidden = !settings.paused;
  $("pause").textContent = settings.paused ? "Resume" : "Pause";
  const cur = chosen || (settings.boardUrl && { name: settings.boardName, url: settings.boardUrl });
  $("board-current").textContent = cur ? `Board: ${cur.name}` : "";
}

function fill() {
  $("username").value = settings.username || "";
  $("photos").value = settings.photos;
  $("photos-val").textContent = settings.photos;
  $("rounded").checked = settings.rounded !== false;
  $("background").value = settings.background;
  $("check").value = String(settings.checkMinutes);
  $("shuffle").value = String(settings.shuffleHours);
}

async function findBoards() {
  showError("");
  busy(true, "Looking up boards…");
  const r = await send({ type: "boards", username: $("username").value });
  busy(false);
  if (!r.ok) { showError(r.error); $("status").textContent = ""; return; }
  const sel = $("board");
  sel.innerHTML = "";
  for (const b of r.boards) {
    const o = document.createElement("option");
    o.value = b.url;
    o.textContent = b.pins != null ? `${b.name} (${b.pins} pins)` : b.name;
    o.dataset.name = b.name;
    sel.append(o);
  }
  if (settings.boardUrl && r.boards.some((b) => b.url === settings.boardUrl)) sel.value = settings.boardUrl;
  sel.hidden = false;
  pickFromSelect();
  $("status").textContent = `Found ${r.boards.length} board${r.boards.length === 1 ? "" : "s"}. Pick one, then Save.`;
}

function pickFromSelect() {
  const o = $("board").selectedOptions[0];
  if (o) chosen = { url: o.value, name: o.dataset.name };
  showState();
}

async function useLink() {
  showError("");
  busy(true, "Checking that board…");
  const r = await send({ type: "checkLink", link: $("link").value });
  busy(false);
  if (!r.ok) { showError(r.error); $("status").textContent = ""; return; }
  chosen = { url: r.url, name: r.name };
  $("status").textContent = `Found “${r.name}”. Click Save to use it.`;
  showState();
}

async function save() {
  const board = chosen || (settings.boardUrl && { url: settings.boardUrl, name: settings.boardName });
  if (!board) { showError("Pick a board first."); return; }
  showError("");
  busy(true, "Building your wallpaper… (the first time takes a minute)");
  settings = {
    ...settings,
    username: $("username").value.trim(),
    boardUrl: board.url,
    boardName: board.name,
    photos: Number($("photos").value),
    rounded: $("rounded").checked,
    background: $("background").value,
    checkMinutes: Number($("check").value),
    shuffleHours: Number($("shuffle").value),
    screen: screenInfo(),
  };
  const r = await send({ type: "save", settings });
  if (!r.ok) showError(r.error);
  await applyFromPopup();
  busy(false);
  chosen = null;
  await refreshView();
}

async function action(type, label) {
  busy(true, label);
  const r = await send({ type });
  if (!r.ok) showError(r.error);
  await applyFromPopup();
  busy(false);
  await refreshView();
}

async function togglePause() {
  settings.paused = !settings.paused;
  await chrome.storage.local.set({ settings });
  await refreshView();
}

async function refreshView() {
  const { settings: s = {}, state = {} } = await chrome.storage.local.get(["settings", "state"]);
  settings = { ...DEFAULTS, ...s };
  showState(state);
  await showPreview();
}

async function init() {
  const { settings: s = {} } = await chrome.storage.local.get("settings");
  settings = { ...DEFAULTS, ...s };
  // keep the screen size current (e.g. after plugging in a monitor)
  const scr = screenInfo();
  if (JSON.stringify(scr) !== JSON.stringify(settings.screen)) {
    settings.screen = scr;
    await chrome.storage.local.set({ settings });
  }
  fill();
  await applyFromPopup();   // catch up on any update the background part couldn't apply
  await refreshView();

  $("photos").addEventListener("input", () => { $("photos-val").textContent = $("photos").value; });
  $("find").addEventListener("click", findBoards);
  $("username").addEventListener("keydown", (e) => { if (e.key === "Enter") findBoards(); });
  $("board").addEventListener("change", pickFromSelect);
  $("use-link").addEventListener("click", useLink);
  $("link").addEventListener("keydown", (e) => { if (e.key === "Enter") useLink(); });
  $("save").addEventListener("click", save);
  $("refresh").addEventListener("click", () => action("refreshNow", "Checking your board…"));
  $("shuffle-now").addEventListener("click", () => action("shuffle", "Rearranging…"));
  $("pause").addEventListener("click", togglePause);
  $("download").addEventListener("click", downloadWallpaper);
  $("open-pinterest").addEventListener("click", () => chrome.tabs.create({ url: "https://www.pinterest.com/login/" }));
  chrome.storage.onChanged.addListener((ch) => {
    if (ch.state) { showState(ch.state.newValue); showPreview(); }
  });

  // Who's signed in to Pinterest in this browser? Fill in their name and boards.
  const who = await send({ type: "whoami" });
  if (who.ok && who.username) {
    if (!$("username").value) $("username").value = who.username;
    if (!settings.boardUrl) findBoards();
  } else if (!settings.boardUrl) {
    $("signin").hidden = false;
  }
}

init();
