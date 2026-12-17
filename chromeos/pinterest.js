// Reading Pinterest boards, ported from pinwall/engine.py and pinwall/boards.py.
// Requests go out with the browser's own Pinterest sign-in, so the user just needs to be
// signed in to pinterest.com in Chrome. Pinwall never sees their password.

export const SITE = "https://www.pinterest.com";
const FEED_CAP = 25;
const RESERVED = new Set(["pin", "search", "ideas", "today", "settings", "business", "_",
  "resource", "categories", "explore", "login", "signup", "about", "news_hub", "videos"]);

export class BoardError extends Error {}   // message is safe to show the user

let fetcher = (url, init) => fetch(url, init);
export function setFetcher(f) { fetcher = f; }   // tests swap in fake Pinterest data

async function get(url, headers = {}) {
  const r = await fetcher(url, { credentials: "include", headers: { Accept: "*/*", ...headers } });
  if (!r.ok) {
    const e = new Error(`HTTP ${r.status}`);
    e.status = r.status;
    throw e;
  }
  return r;
}

async function resource(name, options, sourceUrl, handler = "www/[username]/[slug].js") {
  const q = new URLSearchParams({
    source_url: sourceUrl,
    data: JSON.stringify({ options, context: {} }),
  });
  const r = await get(`${SITE}/resource/${name}/get/?${q}`, {
    Accept: "application/json",
    "X-Requested-With": "XMLHttpRequest",
    "X-Pinterest-PWS-Handler": handler,
  });
  return (await r.json()).resource_response || {};
}

export function cleanUsername(text) {
  let t = (text || "").trim().replace(/^@+/, "").trim();
  if (t.includes("pinterest.") || t.startsWith("http")) {
    try {
      const u = new URL(t.includes("://") ? t : "https://" + t);
      t = u.pathname.split("/").filter(Boolean)[0] || "";
    } catch { t = ""; }
  }
  t = t.replace(/^\/+|\/+$/g, "");
  if (!/^[A-Za-z0-9_.\-]{1,60}$/.test(t) || RESERVED.has(t.toLowerCase())) return "";
  return t;
}

// Whatever the user pasted -> https://www.pinterest.com/<user>/<board>/
export async function boardUrlFromLink(text) {
  let t = (text || "").trim();
  if (!t) throw new BoardError("Paste a link to one of your boards.");
  if (!t.includes("://")) t = "https://" + t;
  let u;
  try { u = new URL(t); } catch { throw new BoardError("That doesn't look like a Pinterest link."); }
  if (u.hostname.toLowerCase().endsWith("pin.it")) {
    try { u = new URL((await fetcher(u.href, { credentials: "include" })).url); }
    catch { throw new BoardError("Couldn't open that pin.it link. Try copying the board's full link."); }
  }
  if (!u.hostname.toLowerCase().includes("pinterest.")) {
    throw new BoardError("That doesn't look like a Pinterest link.");
  }
  const parts = u.pathname.split("/").filter(Boolean);
  if (parts.length < 2 || RESERVED.has(parts[0].toLowerCase())) {
    throw new BoardError("That's not a board link. Open the board on Pinterest and copy the link " +
      "from the address bar (it looks like pinterest.com/you/board-name).");
  }
  return `${SITE}/${parts[0]}/${parts[1]}/`;
}

export function nameFromUrl(boardUrl) {
  const slug = boardUrl.replace(/\/+$/, "").split("/").pop();
  try { return decodeURIComponent(slug).replace(/-/g, " "); } catch { return slug; }
}

// Username of whoever is signed in to Pinterest in this browser, or "" if nobody.
export async function signedInUser() {
  try {
    const r = await resource("UserSettingsResource", {}, "/settings/", "www/settings.js");
    return (r.data && r.data.username) || "";
  } catch {
    return "";
  }
}

export async function listBoards(username) {
  const user = cleanUsername(username);
  if (!user) {
    throw new BoardError("Enter your Pinterest username (it's in your profile link: pinterest.com/username).");
  }
  try {
    const r = await resource("BoardsResource", {
      username: user, page_size: 100, privacy_filter: "public",
      field_set_key: "profile_grid_item", sort: "last_pinned_to",
    }, `/${user}/_saved/`, "www/[username]/_saved.js");
    const boards = (r.data || [])
      .filter((b) => b && typeof b === "object" && (b.url || "").startsWith("/"))
      .filter((b) => (b.privacy || "public") === "public" && (b.type == null || b.type === "board"))
      .map((b) => ({
        name: (b.name || b.url.split("/").filter(Boolean).pop()).trim(),
        url: SITE + (b.url.endsWith("/") ? b.url : b.url + "/"),
        pins: b.pin_count ?? null,
      }));
    if (boards.length) return boards;
  } catch (e) {
    if (e.status === 404) throw new BoardError(`Pinterest has no account called “${user}”. Check the spelling.`);
    if (e.status === 401 || e.status === 403) {
      throw new BoardError("Pinterest wants you signed in. Sign in at pinterest.com in Chrome, then try again.");
    }
    if (!e.status) throw new BoardError("Couldn't reach Pinterest. Check your internet connection.");
  }
  throw new BoardError("Couldn't load boards for that account. If it's right, paste a board link " +
    "instead. Only public boards work.");
}

function pinImage(p) {
  const imgs = p.images || {};
  for (const k of ["736x", "orig", "474x", "236x"]) if (imgs[k] && imgs[k].url) return imgs[k].url;
  return null;
}

// Every pin on the board, newest first, the way Pinterest's own website loads it.
async function fetchBoardPins(boardUrl, maxPins = 400) {
  const path = new URL(boardUrl).pathname;
  const parts = path.split("/").filter(Boolean);
  const user = parts[0], slug = decodeURIComponent(parts[1]);
  const source = path.endsWith("/") ? path : path + "/";
  const board = (await resource("BoardResource",
    { username: user, slug, field_set_key: "detailed" }, source)).data || {};
  if (!board.id) throw new Error("board not found");
  const pins = [];
  let bookmark = null;
  while (pins.length < maxPins) {
    const opts = { board_id: board.id, board_url: source, page_size: 25,
      field_set_key: "react_grid_pin", sort: "default", layout: "default" };
    if (bookmark) opts.bookmarks = [bookmark];
    const resp = await resource("BoardFeedResource", opts, source);
    for (const p of resp.data || []) {
      const img = p && p.type === "pin" ? pinImage(p) : null;
      if (img) pins.push({ id: String(p.id), img });
    }
    bookmark = resp.bookmark;
    if (!bookmark || bookmark === "-end-" || !(resp.data || []).length) return { pins, complete: true };
  }
  return { pins, complete: false };
}

// RSS fallback: only the board's 25 newest pins. (No DOMParser in service workers.)
export function parseFeed(xml) {
  const items = [];
  for (const m of xml.matchAll(/<item>([\s\S]*?)<\/item>/g)) {
    const it = m[1];
    const img = (it.match(/src="(https:\/\/i\.pinimg\.com\/[^"]+)"/) || [])[1];
    if (!img) continue;
    const id = (it.match(/\/pin\/(\d+)/) || [])[1] || img;
    items.push({ id, img: img.replace("/236x/", "/736x/") });
  }
  return items;
}

async function fetchFeed(boardUrl) {
  const xml = await (await get(boardUrl.replace(/\/+$/, "") + ".rss")).text();
  const pins = parseFeed(xml);
  return { pins, complete: pins.length < FEED_CAP };
}

export async function fetchPins(boardUrl) {
  try {
    const r = await fetchBoardPins(boardUrl);
    if (r.pins.length) return r;
  } catch { /* fall back to the feed */ }
  return fetchFeed(boardUrl);
}

export function friendlyError(e) {
  if (e instanceof BoardError) return e.message;
  if ([401, 403, 404].includes(e.status)) {
    return "Pinterest wouldn't show that board. Make sure you're signed in at pinterest.com in " +
      "Chrome and the board is public.";
  }
  if (e.status) return "Pinterest didn't let Pinwall read the board right now. It'll try again soon.";
  return "Couldn't reach Pinterest. Check your internet connection.";
}
