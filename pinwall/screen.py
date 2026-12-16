"""Detect the primary screen's real pixel size and where the taskbar sits."""

import sys


def enable_dpi_awareness():
    """Ask Windows for real pixel sizes instead of scaled ones (call once at startup)."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def primary_screen():
    """Return {width, height, left, top, right, bottom} in physical pixels.

    left/top/right/bottom are how much of each edge the taskbar covers, so the
    collage can keep clear of it wherever it is docked.
    """
    if sys.platform != "win32":
        return {"width": 1920, "height": 1080, "left": 0, "top": 0, "right": 0, "bottom": 0}
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    rect = wintypes.RECT()
    SPI_GETWORKAREA = 0x0030
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        left, top = rect.left, rect.top
        right, bottom = w - rect.right, h - rect.bottom
    else:
        left = top = right = 0
        bottom = 48
    clamp = lambda v: max(0, min(int(v), 400))
    return {"width": int(w), "height": int(h), "left": clamp(left), "top": clamp(top),
            "right": clamp(right), "bottom": clamp(bottom)}
