"""Wallpaper engine: pulls a Pinterest board's RSS feed, caches the images, and lays them
out as a masonry collage where every column ends exactly at the bottom edge.

Everything here is UI-free so it can be driven by the tray app, the CLI, or tests.
"""

import datetime as dt
import hashlib
import json
import math
import random
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
FEED_CAP = 25          # a board's RSS feed lists at most this many of its newest pins
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


# ---------------------------------------------------------------- storage
class Store:
    """All files the app keeps for one user, under one folder."""

    def __init__(self, root):
        self.root = Path(root)
        self.img_dir = self.root / "images"
        self.manual_dir = self.img_dir / "my-images"
        self.out_dir = self.root / "output"
        self.state_path = self.root / "state.json"
        self.log_path = self.root / "pinwall.log"
        self._log_lock = threading.Lock()
        for d in (self.root, self.img_dir, self.manual_dir, self.out_dir):
            d.mkdir(parents=True, exist_ok=True)

    def log(self, msg):
        line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        if sys.stdout:
            try:
                print(line)
            except (OSError, ValueError):
                pass
        with self._log_lock:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                lines = self.log_path.read_text(encoding="utf-8").splitlines()
                if len(lines) > 600:
                    self.log_path.write_text("\n".join(lines[-400:]) + "\n", encoding="utf-8")
            except OSError:
                pass

    def load_state(self):
        return load_json(self.state_path, {})

    def save_state(self, state):
        save_json(self.state_path, state)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


# Set by the app to a function returning the user's Pinterest cookie header.
# Pinterest only serves board feeds to signed-in visitors.
cookie_provider = None


def _is_pinterest(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    return host == "pinterest.com" or host.endswith(".pinterest.com")


def http_get(url, timeout=25, headers=None):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if cookie_provider and _is_pinterest(url):
        cookie = cookie_provider()
        if cookie:
            h["Cookie"] = cookie
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- fetch
def rss_url(board_url):
    return board_url.rstrip("/") + ".rss"


def parse_feed(raw):
    """Return list of {id, img, pub} newest-first from RSS bytes."""
    root = ET.fromstring(raw)
    items = []
    for it in root.iter("item"):
        link = (it.findtext("link") or it.findtext("guid") or "").strip()
        desc = it.findtext("description") or ""
        m = re.search(r'src="(https://i\.pinimg\.com/[^"]+)"', desc)
        if not m:
            continue
        img = m.group(1)
        pid_m = re.search(r"/pin/(\d+)", link)
        pid = pid_m.group(1) if pid_m else hashlib.md5(img.encode()).hexdigest()[:16]
        pub = 0.0
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
        except (TypeError, ValueError):
            pass
        items.append({"id": pid, "img": img, "pub": pub})
    return items


def fetch_feed(board_url):
    """RSS: only the board's 25 newest pins. Returns (pins, complete)."""
    items = parse_feed(http_get(rss_url(board_url)))
    return items, len(items) < FEED_CAP


def _resource(name, options, source_url):
    q = urllib.parse.urlencode({
        "source_url": source_url,
        "data": json.dumps({"options": options, "context": {}}, separators=(",", ":")),
    })
    raw = http_get(f"https://www.pinterest.com/resource/{name}/get/?{q}",
                   headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
                            "X-Pinterest-PWS-Handler": "www/[username]/[slug].js"})
    return json.loads(raw).get("resource_response", {})


def _pin_image(p):
    imgs = p.get("images") or {}
    for key in ("736x", "orig", "474x", "236x"):
        if imgs.get(key, {}).get("url"):
            return imgs[key]["url"]
    return None


def fetch_board_pins(board_url, max_pins=400):
    """Every pin on the board, newest first, the way Pinterest's own website loads it
    (needs the user's sign-in). Returns (pins, complete)."""
    path = urllib.parse.urlparse(board_url).path
    parts = [x for x in path.split("/") if x]
    user, slug = parts[0], urllib.parse.unquote(parts[1])
    source = path if path.endswith("/") else path + "/"
    board = _resource("BoardResource", {"username": user, "slug": slug,
                                        "field_set_key": "detailed"}, source).get("data") or {}
    if not board.get("id"):
        raise LookupError("board not found")
    pins, bookmark = [], None
    while len(pins) < max_pins:
        opts = {"board_id": board["id"], "board_url": source, "page_size": 25,
                "field_set_key": "react_grid_pin", "sort": "default", "layout": "default"}
        if bookmark:
            opts["bookmarks"] = [bookmark]
        resp = _resource("BoardFeedResource", opts, source)
        for p in resp.get("data") or []:
            img = _pin_image(p) if isinstance(p, dict) and p.get("type") == "pin" else None
            if img:
                pins.append({"id": str(p["id"]), "img": img, "pub": 0.0})
        bookmark = resp.get("bookmark")
        if not bookmark or bookmark == "-end-" or not resp.get("data"):
            return pins, True
    return pins, False


def fetch_pins(board_url):
    """All of the board's pins if Pinterest allows it, else the 25 newest from RSS."""
    try:
        pins, complete = fetch_board_pins(board_url)
        if pins:
            return pins, complete
    except Exception:
        pass
    return fetch_feed(board_url)


def download_pin(store, pin):
    """Download the best available resolution. Returns local filename or None."""
    dest = store.img_dir / f"{pin['id']}.jpg"
    if dest.exists():
        return dest.name
    src = pin["img"]
    candidates = [re.sub(r"/\d+x(\d+)?/", "/736x/", src, count=1),
                  re.sub(r"/\d+x(\d+)?/", "/originals/", src, count=1),
                  src]
    for url in dict.fromkeys(candidates):
        try:
            data = http_get(url)
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            with Image.open(tmp) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.save(dest, "JPEG", quality=92)
            tmp.unlink(missing_ok=True)
            return dest.name
        except Exception:
            continue
    store.log(f"could not download pin {pin['id']}")
    return None


def visible(p):
    return not p.get("removed_at")


def sync(store, cfg, state, fetch=fetch_pins):
    """Pull the feed, cache new images, hide pins removed from the board.
    Returns (changed, error_message_or_None)."""
    pins = {p["id"]: p for p in state.get("pins", [])}
    before = {k for k, p in pins.items() if visible(p)}
    error = None

    complete = False
    try:
        feed = fetch(cfg["board_url"])
        if isinstance(feed, tuple):
            feed, complete = feed
        else:
            complete = len(feed) < FEED_CAP
        store.log(f"board returned {len(feed)} pins{'' if complete else ' (newest only)'}")
    except Exception as e:
        feed = []
        error = friendly_error(e)
        store.log(f"feed fetch failed: {e!r} (using cached pins)")
    feed_ok = len(feed) > 0          # an empty/failed feed never removes anything

    now = time.time()
    feed_ids = [f["id"] for f in feed]
    board = {k: p for k, p in pins.items() if not k.startswith("manual-")}
    kept = [i for i, fid in enumerate(feed_ids) if fid in board]
    oldest = min((p["first_seen"] for p in board.values()), default=now)

    for i, item in enumerate(feed):
        p = pins.get(item["id"])
        if p:
            p.pop("removed_at", None)
            continue
        fname = download_pin(store, item)
        if not fname:
            continue
        if kept and i > max(kept):
            # slid up from below the feed window because something above it was removed
            first_seen = oldest - 1 - i
        else:
            first_seen = now - i      # genuinely new save (feed is newest-first)
            store.log(f"new pin {item['id']}")
        pins[item["id"]] = {"id": item["id"], "file": fname, "pub": item["pub"],
                            "first_seen": first_seen}

    # A cached pin missing from the feed is REMOVED if we got the whole board, or if an
    # older pin is still in the feed (so it can't have been pushed out of a partial feed).
    # Otherwise it simply aged out below the window and keeps rotating.
    if feed_ok:
        feed_set = set(feed_ids)
        in_feed = [pins[f] for f in feed_ids if f in pins]
        oldest_visible = min(p["first_seen"] for p in in_feed) if in_feed else None
        whole_board = complete
        for pid, p in pins.items():
            if pid.startswith("manual-"):
                continue
            p["in_feed"] = pid in feed_set
            if p["in_feed"] or p.get("removed_at"):
                continue
            if whole_board or (oldest_visible is not None and p["first_seen"] > oldest_visible):
                p["removed_at"] = now
                store.log(f"pin {pid} was removed from the board; hiding it")

    # images dropped into the my-images folder are included too
    seen_manual = set()
    for f in store.manual_dir.iterdir():
        if f.suffix.lower() in IMAGE_EXTS:
            pid = "manual-" + f.stem
            seen_manual.add(pid)
            if pid not in pins:
                pins[pid] = {"id": pid, "file": f"my-images/{f.name}",
                             "pub": f.stat().st_mtime, "first_seen": f.stat().st_mtime}

    pins = {k: v for k, v in pins.items()
            if (store.img_dir / v["file"]).exists()
            and (not k.startswith("manual-") or k in seen_manual)
            and now - v.get("removed_at", now) < 7 * 86400}

    ordered = sorted(pins.values(), key=lambda p: (p["first_seen"], p["pub"]), reverse=True)
    state["pins"] = ordered[:200]
    changed = {p["id"] for p in state["pins"] if visible(p)} != before
    return changed, error


def friendly_error(e):
    code = getattr(e, "code", None)
    if code == 404:
        return ("Pinterest wouldn't show that board. Make sure you're signed in to Pinterest in "
                "Pinwall (your sign-in may have expired) and that the board is public.")
    if code in (403, 429):
        return "Pinterest is limiting requests right now. Pinwall will try again later."
    if isinstance(e, ET.ParseError):
        return "Pinterest sent back something unexpected for that board."
    return "Couldn't reach Pinterest. Check your internet connection."


# ---------------------------------------------------------------- render
def rounded(im, radius):
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius, fill=255)
    return mask


def load_font(size):
    for name in ("seguisb.ttf", "segoeui.ttf", "C:/Windows/Fonts/seguisb.ttf",
                 "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def todays_message(cfg):
    lines = [l.strip() for l in cfg.get("messages", [])]
    lines = [l for l in lines if l and not l.startswith("#")]
    if not lines:
        return None
    return lines[dt.date.today().toordinal() % len(lines)]


def draw_message(canvas, text, cfg):
    W, H = canvas.size
    s = cfg.get("scale", 1.0)
    size = max(16, int(30 * s))
    font = load_font(size)
    d = ImageDraw.Draw(canvas)
    tw = d.textlength(text, font=font)
    pad_x, pad_y = int(34 * s), int(18 * s)
    bw, bh = int(tw + pad_x * 2), size + pad_y * 2
    bw = min(bw, W - 40)
    x = (W - bw) // 2
    y = H - cfg["bottom_margin"] - bh - int(30 * s)
    region = canvas.crop((x, y, x + bw, y + bh)).filter(ImageFilter.GaussianBlur(18))
    overlay = Image.new("RGB", region.size, (15, 15, 16))
    region = Image.blend(region, overlay, 0.55)
    canvas.paste(region, (x, y), rounded(region, bh // 2))
    d.text((x + pad_x, y + pad_y - int(4 * s)), text, font=font, fill=(245, 245, 245))


def pin_ratio(store, p):
    """Height/width of a pin's image (cached on the pin), clamped to sane bounds."""
    if "ratio" not in p:
        with Image.open(store.img_dir / p["file"]) as im:
            p["ratio"] = im.height / im.width
    return min(max(p["ratio"], 0.3), 4.0)


def hero_range(cfg, ratio):
    """Heights the big hero tile may take for a pin of this shape: within the crop limit
    of its natural height, and between 30% and 70% of the usable screen height."""
    g = cfg["gutter"]
    col_w, _, T, _, _ = geometry(cfg)
    mc = cfg["max_crop"]
    natural = (col_w * 2 + g) * ratio
    return max(0.3 * T, natural * (1 - mc)), min(0.7 * T, natural / (1 - mc))


def geometry(cfg):
    """Column width, column x positions, usable column height, top y, hero column."""
    W, H, g = cfg["width"], cfg["height"], cfg["gutter"]
    cols = cfg["columns"]
    left, right = cfg.get("left_margin", 0), cfg.get("right_margin", 0)
    top, bottom = cfg.get("top_margin", 0), cfg["bottom_margin"]
    col_w = (W - left - right - g * (cols + 1)) // cols
    col_x = [left + g + i * (col_w + g) for i in range(cols)]
    T = H - top - bottom - 2 * g
    hc = min(max(cfg.get("hero_column", (cols - 2) // 2), 0), cols - 2)
    return col_w, col_x, T, top + g, hc


def plan_layout(store, cfg, hero, others, weights, seed, trials=3000):
    """Search for a set of pins + column assignment where every column ends exactly
    at the bottom edge with as little cropping as possible.
    Returns (hero_height, [[(pin, tile_height), ...] per column])."""
    g, cols = cfg["gutter"], cfg["columns"]
    col_w, _, T, _, hc = geometry(cfg)
    hero_w = col_w * 2 + g
    mc = cfg["max_crop"]
    lo, hi = 1 - mc, 1 / (1 - mc)
    min_n, max_n = cfg["min_photos"], cfg["max_photos"]

    # Every photo keeps its own shape: a column may only be stretched or squashed by the
    # crop limit (15% by default), so text and subjects stay in frame. The photo count
    # bends to fit the shapes, not the other way round.
    h_lo, h_hi = hero_range(cfg, pin_ratio(store, hero))
    if h_lo > h_hi:                                    # no hero shape fits; least-bad size
        h_lo = h_hi = min(max((h_lo + h_hi) / 2, 0.3 * T), 0.7 * T)
    nat = [col_w * pin_ratio(store, p) for p in others]
    rng = random.Random(seed)
    best = (float("inf"), None)

    for _ in range(trials):
        hh = int(rng.uniform(h_lo, h_hi))
        targets = [T] * cols
        targets[hc] = targets[hc + 1] = T - hh - g
        order = sorted(range(len(others)), key=lambda i: rng.random() ** (1 / weights[i]),
                       reverse=True)
        sums = [0.0] * cols
        tiles = [[] for _ in range(cols)]
        placed = 1
        for i in order:
            h = nat[i]
            pick, pick_gain = None, 0.0
            for c in range(cols):
                n = len(tiles[c])
                k_new = (targets[c] - g * n) / (sums[c] + h)
                if k_new < lo:
                    continue
                cur = abs(math.log((targets[c] - g * (n - 1)) / sums[c])) if n else float("inf")
                gain = cur - abs(math.log(k_new))
                if gain > pick_gain:
                    pick, pick_gain = c, gain
            if pick is not None:
                tiles[pick].append(i)
                sums[pick] += h
                placed += 1

        cost = 0.0
        for c in range(cols):
            n = len(tiles[c])
            if not n:
                cost += 1000
                continue
            k = (targets[c] - g * (n - 1)) / sums[c]
            cost += 100 * math.log(k) ** 2
            if k < lo or k > hi:                       # would crop past the limit
                cost += 10_000 + 3000 * abs(math.log(k))
        if placed < min_n:
            cost += 15 * (min_n - placed)
        elif placed > max_n:
            cost += 15 * (placed - max_n)
        used = {i for col in tiles for i in col}
        cost += sum(0.6 * weights[i] for i in range(len(others)) if i not in used)

        if cost < best[0]:
            best = (cost, (hh, targets, [list(col) for col in tiles]))

    hh, targets, tiles = best[1]
    columns = []
    for c in range(cols):
        idxs = tiles[c]
        if not idxs:
            columns.append([])
            continue
        avail = targets[c] - g * (len(idxs) - 1)
        k = avail / sum(nat[i] for i in idxs)
        hs = [int(round(nat[i] * k)) for i in idxs]
        hs[-1] += avail - sum(hs)                      # land exactly on the bottom edge
        columns.append([(others[i], h) for i, h in zip(idxs, hs)])
    return hh, columns


def shuffle_seed(cfg, state, now):
    """Changes every `reshuffle_hours` (or when the user hits Shuffle now)."""
    salt = state.get("shuffle_salt", 0)
    if not cfg.get("reshuffle", True):
        return salt
    return int(now // (cfg["reshuffle_hours"] * 3600)) * 1000 + salt


def pick_and_weigh(store, cfg, pins, ref_time, rng, baseline=0.0, featured=None, boost=None,
                   seed=None):
    """Choose the hero and give every other pin a priority weight.

    `ref_time` is the start of the current arrangement period, so the weights (and the
    layout) don't drift from one minute to the next. `featured` is a pin id the user made
    the big photo; `boost` maps pin ids to weights (pins the user always wants shown)."""
    boost = boost or {}
    new_cut = max(ref_time - cfg["new_pin_hours"] * 3600, baseline + 1)
    period = max(cfg.get("reshuffle_hours", 3), 1) * 3600

    def weight(p):
        if p["id"] in boost:
            return boost[p["id"]]
        if p["first_seen"] >= new_cut:
            return 10.0
        # being shown in *this* arrangement doesn't count, or saving would reshuffle it
        last = p.get("prev_shown") if p.get("shown_seed") == seed else p.get("last_shown")
        if last is None:
            return 4.0
        return 0.5 + min(max(ref_time - last, 0) / (period * 4), 3.0)

    def fits_hero(p):
        a, b = hero_range(cfg, pin_ratio(store, p))
        return a <= b

    newest = pins[0]
    chosen = next((p for p in pins if p["id"] == featured), None)
    if chosen:
        hero = chosen
    elif len(pins) == 1 or (newest["first_seen"] >= new_cut and fits_hero(newest)):
        hero = newest
    else:
        cands = [p for p in pins if fits_hero(p)] or pins
        hero = max(cands, key=lambda p: rng.random() ** (1 / weight(p)))
    others = [p for p in pins if p is not hero]
    return hero, others, [weight(p) for p in others]


def fits_slot(store, cfg, p, w, h):
    """Can pin p fill a w x h tile without cropping past the limit?"""
    natural = w * pin_ratio(store, p)
    return 1 - min(h / natural, natural / h) <= cfg["max_crop"] + 0.01


# ---------------------------------------------------------------- the arrangement ("plan")
# A plan is the saved arrangement: which pin is the big one, how tall it is, and which pins
# sit in each column, top to bottom. Pixel heights are worked out from the pins' shapes when
# drawing. Pinwall keeps the plan until the arrangement period ends, the layout settings
# change, or pins are added to / removed from the board; edits change it in place.

PINNED_WEIGHT = 50.0      # "always show" pins nearly always win a spot


def plan_key(cfg):
    keys = ("width", "height", "columns", "gutter", "left_margin", "top_margin",
            "right_margin", "bottom_margin", "min_photos", "max_photos", "max_crop")
    return [cfg.get(k) for k in keys]


def column_targets(cfg, hero_h):
    g, cols = cfg["gutter"], cfg["columns"]
    _, _, T, _, hc = geometry(cfg)
    targets = [T] * cols
    targets[hc] = targets[hc + 1] = T - hero_h - g
    return targets


def column_scale(store, cfg, ids, target, by_id):
    """How much a column of these pins must be stretched (k > 1) or squashed (k < 1)."""
    if not ids:
        return float("inf")
    col_w = geometry(cfg)[0]
    nat = sum(col_w * pin_ratio(store, by_id[i]) for i in ids)
    return (target - cfg["gutter"] * (len(ids) - 1)) / nat


def column_ok(store, cfg, ids, target, by_id):
    mc = cfg["max_crop"]
    k = column_scale(store, cfg, ids, target, by_id)
    return (1 - mc) - 1e-9 <= k <= 1 / (1 - mc) + 1e-9


def prefs_of(state):
    prefs = state.get("pin_prefs", {})
    return {
        "hidden": {pid for pid, pr in prefs.items() if pr.get("hidden")},
        "focus": {pid: pr["focus"] for pid, pr in prefs.items() if "focus" in pr},
        "boost": {pid: PINNED_WEIGHT for pid, pr in prefs.items() if pr.get("pinned")},
        "featured": state.get("featured"),
    }


def build_pool(state, cfg):
    """Pins the layout may use: on the board, not hidden; asked-for pins always included."""
    pr = prefs_of(state)
    pool = [p for p in state.get("pins", []) if visible(p) and p["id"] not in pr["hidden"]]
    wanted = set(pr["boost"]) | {pr["featured"]}
    keep = [p for p in pool if p["id"] in wanted]
    keep += [p for p in pool if p["id"] not in wanted][: max(cfg["pool_size"] - len(keep), 0)]
    keep.sort(key=lambda p: (p["first_seen"], p["pub"]), reverse=True)
    return keep


def period_start(cfg, now):
    if not cfg.get("reshuffle", True):
        return 0.0
    period = cfg["reshuffle_hours"] * 3600
    return (now // period) * period


def make_plan(store, cfg, state, pool, seed, now):
    pr = prefs_of(state)
    ref = period_start(cfg, now) or now
    hero, others, weights = pick_and_weigh(store, cfg, pool, ref, random.Random(seed),
                                           state.get("baseline", 0.0), pr["featured"],
                                           pr["boost"], seed)
    hero_h, columns = plan_layout(store, cfg, hero, others, weights, seed)
    return {"seed": seed, "key": plan_key(cfg), "pool": sorted(p["id"] for p in pool),
            "hero": hero["id"], "hero_h": int(hero_h),
            "columns": [[p["id"] for p, _ in col] for col in columns]}


def current_plan(store, cfg, state, pool, seed, now):
    """The saved arrangement if it still applies, otherwise a freshly generated one."""
    plan = state.get("plan")
    ids = {p["id"] for p in pool}
    if (plan and plan.get("seed") == seed and plan.get("key") == plan_key(cfg)
            and set(plan.get("pool", [])) == ids):
        return plan
    plan = make_plan(store, cfg, state, pool, seed, now) if pool else None
    state["plan"] = plan
    return plan


def plan_tiles(store, cfg, plan, by_id):
    """Turn a plan into pixel rectangles: [{id, x, y, w, h}], hero first."""
    g = cfg["gutter"]
    col_w, col_x, _, y0, hc = geometry(cfg)
    tiles = [{"id": plan["hero"], "x": col_x[hc], "y": y0, "w": col_w * 2 + g,
              "h": plan["hero_h"]}]
    for c, (ids, target) in enumerate(zip(plan["columns"], column_targets(cfg, plan["hero_h"]))):
        if not ids:
            continue
        avail = target - g * (len(ids) - 1)
        nat = [col_w * pin_ratio(store, by_id[i]) for i in ids]
        k = avail / sum(nat)
        hs = [int(round(n * k)) for n in nat]
        hs[-1] += avail - sum(hs)                      # land exactly on the bottom edge
        y = y0 + (plan["hero_h"] + g if c in (hc, hc + 1) else 0)
        for i, h in zip(ids, hs):
            tiles.append({"id": i, "x": col_x[c], "y": y, "w": col_w, "h": h})
            y += h + g
    return tiles


def render(store, cfg, plan, by_id, out_path, focus=None):
    """Draw the collage for a plan. Returns the tiles drawn."""
    focus = focus or {}
    W, H = cfg["width"], cfg["height"]
    r = cfg["corner_radius"]
    canvas = Image.new("RGB", (W, H), cfg["background"])

    if not plan:
        d = ImageDraw.Draw(canvas)
        font = load_font(max(18, int(32 * cfg.get("scale", 1.0))))
        msg = "Save some pins to your board"
        tw = d.textlength(msg, font=font)
        d.text(((W - tw) // 2, H // 2), msg, font=font, fill=(200, 200, 200))
        canvas.save(out_path, "JPEG", quality=95)
        return []

    tiles = plan_tiles(store, cfg, plan, by_id)
    for t in tiles:
        p = by_id[t["id"]]
        with Image.open(store.img_dir / p["file"]) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im = ImageOps.fit(im, (t["w"], t["h"]), Image.LANCZOS,
                              centering=(0.5, focus.get(p["id"], 0.45)))
        canvas.paste(im, (t["x"], t["y"]), rounded(im, r) if r > 0 else None)

    msg = todays_message(cfg)
    if msg:
        draw_message(canvas, msg, cfg)
    canvas.save(out_path, "JPEG", quality=95)
    return tiles


# ---------------------------------------------------------------- local repairs
class EditError(Exception):
    """An edit that can't be done, with a message that's safe to show the user."""


def repair_column(store, cfg, ids, target, by_id, unused, keep=()):
    """Make one column fit its height again, changing as few photos as possible.
    `keep` are pins that must stay (e.g. the one just swapped in). Pins taken from
    `unused` are removed from it. Returns the new id list, or None if nothing works."""
    if column_ok(store, cfg, ids, target, by_id):
        return ids
    lk = lambda c: abs(math.log(column_scale(store, cfg, c, target, by_id)))
    options = []
    movable = [i for i, x in enumerate(ids) if x not in keep]
    pool = list(unused)
    for i in movable:                                          # drop one
        options.append((1, ids[:i] + ids[i + 1:], []))
    for u in pool:                                             # add one at the bottom
        options.append((1, ids + [u], [u]))
    for i in movable:                                          # replace one
        for u in pool:
            options.append((1, ids[:i] + [u] + ids[i + 1:], [u]))
    best = [(n, c, used) for n, c, used in options
            if c and column_ok(store, cfg, c, target, by_id)]
    if not best:                                               # two changes
        for a in range(len(pool)):
            for b in range(a + 1, len(pool)):
                options.append((2, ids + [pool[a], pool[b]], [pool[a], pool[b]]))
        for i in movable:
            for u in pool:
                for j in movable:
                    if j != i:
                        c = [x for k, x in enumerate(ids) if k != j]
                        c = [u if x == ids[i] else x for x in c]
                        options.append((2, c, [u]))
        best = [(n, c, used) for n, c, used in options
                if c and column_ok(store, cfg, c, target, by_id)]
    if not best:                                               # fill with several pins
        lo = 1 - cfg["max_crop"]
        rng = random.Random(len(ids) * 7919 + len(pool))
        for _ in range(400):
            cand, used, order = list(ids), [], pool[:]
            rng.shuffle(order)
            for u in order:
                if column_scale(store, cfg, cand + [u], target, by_id) >= lo:
                    cand.append(u)
                    used.append(u)
                    if column_ok(store, cfg, cand, target, by_id):
                        break
            if used and column_ok(store, cfg, cand, target, by_id):
                best.append((len(used), cand, used))
    if not best:
        return None
    n, cols, used = min(best, key=lambda o: (o[0], lk(o[1])))
    for u in used:
        unused.remove(u)
    return cols


def _unused(plan, pool):
    used = {plan["hero"]} | {i for col in plan["columns"] for i in col}
    return [p["id"] for p in pool if p["id"] not in used]


def _locate(plan, pin_id):
    if plan["hero"] == pin_id:
        return "hero", None
    for c, col in enumerate(plan["columns"]):
        if pin_id in col:
            return c, col.index(pin_id)
    return None, None


def _repair_all(store, cfg, plan, by_id, unused, cols, keep=()):
    """Repair the given columns. If a column under the big photo can't be fixed, try
    nudging the big photo's height (within its crop limit), which only affects the two
    columns under it. Other columns are never touched."""
    def attempt(hero_h):
        p = json.loads(json.dumps(plan))
        u = list(unused)
        p["hero_h"] = hero_h
        targets = column_targets(cfg, hero_h)
        todo = sorted(set(cols) | (hero_cols if hero_h != plan["hero_h"] else set()))
        for c in todo:
            fixed = repair_column(store, cfg, p["columns"][c], targets[c], by_id, u, keep)
            if fixed is None:
                return None
            p["columns"][c] = fixed
        return p, u

    _, _, _, _, hc = geometry(cfg)
    hero_cols = {hc, hc + 1}
    result = attempt(plan["hero_h"])
    if result is None and hero_cols & set(cols):
        lo, hi = hero_range(cfg, pin_ratio(store, by_id[plan["hero"]]))
        heights = sorted(range(int(lo), int(hi) + 1, 6), key=lambda h: abs(h - plan["hero_h"]))
        for h in heights:
            result = attempt(h)
            if result:
                break
    if result is None:
        return False
    p, u = result
    plan.clear()
    plan.update(p)
    unused[:] = u
    return True


def _set_hero(store, cfg, plan, by_id, unused, new_id):
    """Put new_id in the big spot, keeping the hero height as close as possible."""
    lo, hi = hero_range(cfg, pin_ratio(store, by_id[new_id]))
    if lo > hi:
        raise EditError("This photo's shape doesn't suit the big spot. Try a squarer one.")
    old = plan["hero"]
    c, i = _locate(plan, new_id)
    if isinstance(c, int):
        del plan["columns"][c][i]
    elif new_id in unused:
        unused.remove(new_id)
    plan["hero"] = new_id
    plan["hero_h"] = int(min(max(plan["hero_h"], lo), hi))
    unused.insert(0, old)
    _, _, _, _, hc = geometry(cfg)
    touched = {hc, hc + 1} | ({c} if isinstance(c, int) else set())
    return _repair_all(store, cfg, plan, by_id, unused, sorted(touched))


def edit_pin(store, cfg, action, pin_id, value=None, slot=None):
    """Apply one edit from the preview. Actions:
    hide, unhide, pin, unpin, focus (value 0..1), feature, unfeature,
    swap (value = replacement pin id), reset.
    Edits change only the photos they need to; the rest of the arrangement stays."""
    state = store.load_state()
    _apply_edit(store, cfg, state, action, pin_id, value)
    store.save_state(state)


def swap_options(store, cfg, pin_id, slot):
    """For the swap picker: {candidate_id: "exact" | "adjust" | "no"} for every pin that
    isn't already on the wallpaper, found by trying each swap on a scratch copy."""
    state = store.load_state()
    by_id = {p["id"]: p for p in state.get("pins", []) if visible(p)}
    now = time.time()
    seed = shuffle_seed(cfg, state, now)
    pool = build_pool(state, cfg)
    plan = current_plan(store, cfg, state, pool, seed, now)
    if not plan:
        return {}
    on_wall = {plan["hero"]} | {i for col in plan["columns"] for i in col}
    out = {}
    for cid, p in by_id.items():
        if cid in on_wall:
            continue
        if fits_slot(store, cfg, p, *slot):
            out[cid] = "exact"
            continue
        trial = json.loads(json.dumps(state))
        trial["plan"] = json.loads(json.dumps(plan))
        try:
            _apply_edit(store, cfg, trial, "swap", pin_id, cid)
            out[cid] = "adjust"
        except EditError:
            out[cid] = "no"
    return out


def _apply_edit(store, cfg, state, action, pin_id, value=None):
    if action == "reset":
        state["pin_prefs"], state["featured"], state["plan"] = {}, None, None
        return
    now = time.time()
    seed = shuffle_seed(cfg, state, now)
    pool = build_pool(state, cfg)
    plan = current_plan(store, cfg, state, pool, seed, now)
    if not plan:
        raise EditError("There are no photos to edit yet.")
    by_id = {p["id"]: p for p in state.get("pins", []) if visible(p)}
    prefs = state.setdefault("pin_prefs", {})
    pr = prefs.setdefault(pin_id, {})
    unused = _unused(plan, pool)
    work = json.loads(json.dumps(plan))                 # edit a copy; keep plan if it fails
    ok = True

    if action == "focus":
        pr["focus"] = round(min(max(float(value), 0.0), 1.0), 3)
    elif action == "pin":
        pr["pinned"] = True
    elif action == "unpin":
        pr.pop("pinned", None)
    elif action == "unhide":
        pr.pop("hidden", None)
        work = None                                     # it rejoins at the next arrangement
    elif action == "feature":
        if work["hero"] != pin_id:
            ok = _set_hero(store, cfg, work, by_id, unused, pin_id)
        state["featured"] = pin_id
    elif action == "unfeature":
        state["featured"] = None
    elif action == "hide":
        pr["hidden"] = True
        pr.pop("pinned", None)
        if state.get("featured") == pin_id:
            state["featured"] = None
        where, i = _locate(work, pin_id)
        if where == "hero":
            cands = [u for u in unused if hero_range(cfg, pin_ratio(store, by_id[u]))[0]
                     <= hero_range(cfg, pin_ratio(store, by_id[u]))[1]]
            ok = bool(cands) and _set_hero(store, cfg, work, by_id, unused, cands[0])
            if ok:
                unused.remove(pin_id)
        elif where is not None:
            del work["columns"][where][i]
            ok = _repair_all(store, cfg, work, by_id, unused, [where])
        work["pool"] = sorted(set(work["pool"]) - {pin_id})
    elif action == "swap":
        if value not in by_id:
            raise EditError("That pin isn't on the board anymore.")
        prefs.setdefault(value, {}).pop("hidden", None)
        where, i = _locate(work, pin_id)
        if where == "hero":
            ok = _set_hero(store, cfg, work, by_id, unused, value)
            if state.get("featured") == pin_id:
                state["featured"] = value
        elif where is not None:
            old_c, old_i = _locate(work, value)
            if isinstance(old_c, int):                  # already on the wallpaper: trade places
                work["columns"][old_c][old_i] = pin_id
                work["columns"][where][i] = value
                ok = _repair_all(store, cfg, work, by_id, unused, sorted({where, old_c}),
                                 keep=(value, pin_id))
            else:
                if value in unused:
                    unused.remove(value)
                work["columns"][where][i] = value
                unused.insert(0, pin_id)
                ok = _repair_all(store, cfg, work, by_id, unused, [where], keep=(value,))
        work["pool"] = sorted({p["id"] for p in build_pool(state, cfg)})
    else:
        raise ValueError(action)

    if not ok:
        if action in ("hide",):
            work = None                                  # fall back to a fresh arrangement
        else:
            raise EditError("Pinwall couldn't fit that photo here without cropping it too "
                            "much. Try one from “Fits this spot exactly”.")
    if work is not None:
        work["pool"] = sorted(p["id"] for p in build_pool(state, cfg))
    state["plan"] = work
    state["pin_prefs"] = {k: v for k, v in prefs.items() if v}


def suits_big_spot(store, cfg, pin_id):
    p = next((p for p in store.load_state().get("pins", []) if p["id"] == pin_id), None)
    if not p:
        return False
    lo, hi = hero_range(cfg, pin_ratio(store, p))
    return lo <= hi


def pin_choices(store):
    """Pins the user can swap in: [{id, path, ratio, hidden}] newest first."""
    state = store.load_state()
    prefs = state.get("pin_prefs", {})
    out = []
    for p in state.get("pins", []):
        if not visible(p) or not (store.img_dir / p["file"]).exists():
            continue
        out.append({"id": p["id"], "path": store.img_dir / p["file"],
                    "ratio": pin_ratio(store, p), "hidden": bool(prefs.get(p["id"], {}).get("hidden"))})
    return out


# ---------------------------------------------------------------- wallpaper
def set_wallpaper(store, path):
    if sys.platform != "win32":
        store.log("not on Windows; skipping wallpaper set")
        return False
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "WallpaperStyle", 0, winreg.REG_SZ, "10")  # Fill
        winreg.SetValueEx(k, "TileWallpaper", 0, winreg.REG_SZ, "0")
    SPI_SETDESKWALLPAPER, SPIF_UPDATE = 20, 0x01 | 0x02
    ok = ctypes.windll.user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, str(path), SPIF_UPDATE)
    store.log("wallpaper set" if ok else "SystemParametersInfoW failed")
    return bool(ok)


# ---------------------------------------------------------------- one refresh
def refresh(store, cfg, *, fetch=True, force=False, preview=False, fetcher=fetch_pins):
    """Run one pass: sync the board, then (re)render if anything changed.

    preview=True renders output/preview.jpg and leaves the wallpaper alone.
    Returns a dict: {rendered, path, photos, pins, error, tiles, size}.
    """
    state = store.load_state()
    if state.get("board_url") != cfg["board_url"]:
        # new board: start fresh (cached images are keyed by pin id, so they're reused)
        state = {"board_url": cfg["board_url"], "shuffle_salt": state.get("shuffle_salt", 0)}

    changed, error = (False, None)
    if fetch and cfg["board_url"]:
        changed, error = sync(store, cfg, state, fetch=fetcher)
    if "baseline" not in state and state.get("pins"):
        state["baseline"] = max(p["first_seen"] for p in state["pins"])

    now = time.time()
    seed = shuffle_seed(cfg, state, now)
    pool = build_pool(state, cfg)
    plan = current_plan(store, cfg, state, pool, seed, now)
    by_id = {p["id"]: p for p in state.get("pins", [])}
    focus = prefs_of(state)["focus"]
    render_cfg = {k: v for k, v in cfg.items() if k != "board_name"}
    key = hashlib.md5(json.dumps([plan, todays_message(cfg), render_cfg, focus],
                                 sort_keys=True, default=str).encode()).hexdigest()

    result = {"rendered": False, "path": None, "photos": 0, "pins": len(pool), "error": error,
              "tiles": [], "size": (cfg["width"], cfg["height"])}
    if preview:
        out = store.out_dir / "preview.jpg"
        tiles = render(store, cfg, plan, by_id, out, focus)
        result.update(rendered=True, path=out, photos=len(tiles), tiles=tiles)
    elif force or changed or key != state.get("render_key"):
        name = "wallpaper_b.jpg" if state.get("last_file") == "wallpaper_a.jpg" else "wallpaper_a.jpg"
        out = store.out_dir / name
        tiles = render(store, cfg, plan, by_id, out, focus)
        for t in tiles:
            p = by_id[t["id"]]
            if p.get("shown_seed") != seed:
                p["prev_shown"] = p.get("last_shown")
                p["shown_seed"] = seed
            p["last_shown"] = now
        set_wallpaper(store, out)
        state["render_key"] = key
        state["last_file"] = name
        result.update(rendered=True, path=out, photos=len(tiles), tiles=tiles)
        store.log(f"rendered {name} with {len(tiles)} photos")
    state["last_refresh"] = now if fetch else state.get("last_refresh", 0)
    store.save_state(state)
    return result


def bump_shuffle(store):
    state = store.load_state()
    state["shuffle_salt"] = state.get("shuffle_salt", 0) + 1
    store.save_state(state)
