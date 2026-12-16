"""Find a person's public Pinterest boards from their username, or accept a pasted link.

Since December 2026 Pinterest only shows board lists and board RSS feeds to signed-in
visitors, so these requests carry the user's own sign-in (see session.py). Boards come from:
  1. the JSON the Pinterest website itself loads for a profile's board grid
  2. failing that, board links found in the profile page
  3. failing that, the person pastes a board link
Every board is double-checked against its RSS feed before it's used.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .engine import UA, fetch_pins, http_get

SITE = "https://www.pinterest.com"
RESERVED = {"pin", "search", "ideas", "today", "settings", "business", "_", "resource",
            "categories", "explore", "login", "signup", "about", "news_hub", "videos"}


class BoardError(Exception):
    """An error with a message that's safe to show the user as-is."""


def clean_username(text):
    """Accept 'name', '@name', 'pinterest.com/name', or a full profile/board URL."""
    t = (text or "").strip().lstrip("@").strip()
    if "pinterest." in t or t.startswith("http"):
        path = urllib.parse.urlparse(t if "://" in t else "https://" + t).path
        parts = [p for p in path.split("/") if p]
        t = parts[0] if parts else ""
    t = t.strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,60}", t) or t.lower() in RESERVED:
        return ""
    return t


def _final_url(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.geturl()


def board_url_from_link(text):
    """Turn whatever the user pasted into https://www.pinterest.com/<user>/<board>/.
    Handles country domains (pinterest.co.uk, in.pinterest.com) and pin.it short links."""
    t = (text or "").strip()
    if not t:
        raise BoardError("Paste a link to one of your boards.")
    if "://" not in t:
        t = "https://" + t
    host = urllib.parse.urlparse(t).netloc.lower()
    if host.endswith("pin.it"):
        try:
            t = _final_url(t)
        except Exception:
            raise BoardError("Couldn't open that pin.it link. Try copying the board's full link.")
        host = urllib.parse.urlparse(t).netloc.lower()
    if "pinterest." not in host:
        raise BoardError("That doesn't look like a Pinterest link.")
    parts = [p for p in urllib.parse.urlparse(t).path.split("/") if p]
    if len(parts) < 2 or parts[0].lower() in RESERVED:
        raise BoardError("That's not a board link. Open the board on Pinterest and copy "
                         "the link from the address bar (it looks like pinterest.com/you/board-name).")
    user, board = parts[0], parts[1]
    return f"{SITE}/{user}/{board}/"


def _board_from_json(b):
    url = b.get("url") or ""
    if not url.startswith("/") or b.get("privacy", "public") not in ("public", None):
        return None
    if b.get("type") not in (None, "board"):
        return None
    return {"name": (b.get("name") or url.strip("/").split("/")[-1]).strip(),
            "url": SITE + url if url.endswith("/") else SITE + url + "/",
            "pins": b.get("pin_count")}


def _boards_via_resource(username):
    options = {"username": username, "page_size": 100, "privacy_filter": "public",
               "field_set_key": "profile_grid_item", "sort": "last_pinned_to"}
    q = urllib.parse.urlencode({
        "source_url": f"/{username}/_saved/",
        "data": json.dumps({"options": options, "context": {}}, separators=(",", ":")),
    })
    raw = http_get(f"{SITE}/resource/BoardsResource/get/?{q}",
                   headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
                            "X-Pinterest-PWS-Handler": "www/[username]/_saved.js"})
    data = json.loads(raw).get("resource_response", {}).get("data") or []
    return [b for b in (_board_from_json(x) for x in data if isinstance(x, dict)) if b]


def _boards_via_profile_page(username):
    html = http_get(f"{SITE}/{username}/_saved/").decode("utf-8", "replace")
    found = {}
    pattern = rf'"url"\s*:\s*"(/{re.escape(username)}/[^"/]+/)"'
    for m in re.finditer(pattern, html, flags=re.IGNORECASE):
        url = m.group(1)
        slug = url.strip("/").split("/")[-1]
        if slug.lower() in RESERVED or slug.startswith("_"):
            continue
        # look for this board's name nearby in the embedded JSON
        window = html[max(0, m.start() - 600): m.end() + 600]
        nm = re.search(r'"name"\s*:\s*"([^"]{1,120})"', window)
        name = json.loads(f'"{nm.group(1)}"') if nm else urllib.parse.unquote(slug).replace("-", " ")
        found.setdefault(url, {"name": name, "url": SITE + url, "pins": None})
    return list(found.values())


def list_boards(username):
    """Return [{name, url, pins}] for a user's public boards, most recently used first."""
    user = clean_username(username)
    if not user:
        raise BoardError("Enter your Pinterest username (it's in your profile link: "
                         "pinterest.com/username).")
    errors = []
    for finder in (_boards_via_resource, _boards_via_profile_page):
        try:
            boards = finder(user)
            if boards:
                return boards
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise BoardError(f"Pinterest has no account called “{user}”. Check the spelling.")
            if e.code in (401, 403):
                raise BoardError("Pinterest wants you signed in to see boards. Click “Sign in to "
                                 "Pinterest” first (your sign-in may have expired).")
            errors.append(e)
        except Exception as e:
            errors.append(e)
    if errors and all(isinstance(e, (urllib.error.URLError, TimeoutError, OSError))
                      and not isinstance(e, urllib.error.HTTPError) for e in errors):
        raise BoardError("Couldn't reach Pinterest. Check your internet connection.")
    raise BoardError("Couldn't load boards for that account. If it's right, paste a board "
                     "link instead. Only public boards work.")


def check_board(board_url):
    """Make sure a board's public feed works. Returns how many recent pins it lists."""
    try:
        items, _ = fetch_pins(board_url)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise BoardError("Pinterest wouldn't show that board. Sign in to Pinterest first "
                             "(or again, if it's been a while), and check the board is public.")
        raise BoardError("Pinterest didn't let Pinwall read that board right now. Try again soon.")
    except Exception:
        raise BoardError("Couldn't reach Pinterest. Check your internet connection.")
    return len(items)


def name_from_url(board_url):
    slug = board_url.rstrip("/").split("/")[-1]
    return urllib.parse.unquote(slug).replace("-", " ")
