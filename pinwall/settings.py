"""User-facing settings, and how they turn into the engine's layout config."""

import os
import sys
from pathlib import Path

from .engine import load_json, save_json

APP_NAME = "Pinwall"

DEFAULTS = {
    "username": "",
    "board_url": "",
    "board_name": "",
    "photos": 18,             # roughly how many photos appear
    "rounded": True,
    "background": "#0f0f10",
    "check_minutes": 30,      # how often to look for new pins
    "shuffle_hours": 3,       # how often the layout rearranges (0 = never)
    "custom_size": None,      # [w, h] to override the detected screen size
    "messages": [],           # optional lines; one shows per day at the bottom
    "start_with_windows": True,
    "paused": False,
}

CHECK_CHOICES = {"15 min": 15, "30 min": 30, "1 hour": 60, "3 hours": 180}
SHUFFLE_CHOICES = {"Every hour": 1, "Every 3 hours": 3, "Every 6 hours": 6,
                   "Once a day": 24, "Never": 0}


def data_dir():
    base = os.environ.get("APPDATA") if sys.platform == "win32" else None
    base = Path(base) if base else Path.home() / ".config"
    return base / APP_NAME


def settings_path():
    return data_dir() / "settings.json"


def load():
    s = dict(DEFAULTS)
    s.update(load_json(settings_path(), {}))
    return s


def save(s):
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    save_json(settings_path(), {k: s.get(k, v) for k, v in DEFAULTS.items()})


def columns_for(photos, w, h):
    """Pick a column count that naturally holds about `photos` pins on this screen.
    Each column fits roughly 2-3 pins, a bit more on tall screens."""
    per_col = 3.0 * min(max((h / w) / 0.625, 0.6), 2.2) ** 0.5
    return int(min(max(round((photos + 1) / per_col), 3), 8))


def engine_config(s, screen):
    """Translate friendly settings + detected screen into the engine's layout numbers."""
    if s.get("custom_size"):
        w, h = (int(v) for v in s["custom_size"])
        margins = {"left": 0, "top": 0, "right": 0, "bottom": max(40, int(h * 0.04))}
    else:
        w, h = screen["width"], screen["height"]
        margins = {k: screen[k] for k in ("left", "top", "right", "bottom")}
    scale = min(w, h) / 1200                     # everything was tuned on a 1920x1200 screen
    photos = int(min(max(s["photos"], 6), 40))
    cols = columns_for(photos, w, h)
    shuffle = int(s.get("shuffle_hours", 3))
    return {
        "board_url": s["board_url"],
        "board_name": s.get("board_name", ""),
        "width": w,
        "height": h,
        "scale": round(scale, 3),
        "columns": cols,
        "hero_column": (cols - 2) // 2,
        "gutter": max(6, round(14 * scale)),
        "corner_radius": max(6, round(18 * scale)) if s.get("rounded", True) else 0,
        "background": s.get("background", "#0f0f10"),
        "left_margin": margins["left"],
        "top_margin": margins["top"],
        "right_margin": margins["right"],
        # leave a little breathing room above the taskbar
        "bottom_margin": margins["bottom"] + round(16 * scale) if margins["bottom"] else 0,
        "min_photos": max(cols + 1, photos - 2),
        "max_photos": photos + 2,
        "pool_size": 60,
        "max_crop": 0.15,
        "reshuffle": shuffle > 0,
        "reshuffle_hours": shuffle or 3,
        "new_pin_hours": 48,
        "messages": [],           # daily-message feature is parked for now
    }
