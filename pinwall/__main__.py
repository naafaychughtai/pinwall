"""Start Pinwall.

    Pinwall.exe                 open the settings window (and the tray icon)
    Pinwall.exe --background    start quietly in the tray (used at Windows sign-in)
    Pinwall.exe --refresh       update the wallpaper once and exit (no window)
    Pinwall.exe --signin        (internal) the "Sign in to Pinterest" window
"""

import argparse
import sys

from . import __version__
from .screen import enable_dpi_awareness


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pinwall", description="Pinterest board wallpaper")
    ap.add_argument("--background", action="store_true", help="start hidden in the tray")
    ap.add_argument("--refresh", action="store_true", help="update the wallpaper once and exit")
    ap.add_argument("--signin", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version=f"Pinwall {__version__}")
    args = ap.parse_args(argv)

    enable_dpi_awareness()

    if args.signin:
        from .signin import run
        return run()

    from . import engine, session, settings
    engine.cookie_provider = session.cookie_header
    if args.refresh:
        from .screen import primary_screen
        s = settings.load()
        if not s["board_url"]:
            print("No board chosen yet. Open Pinwall and pick one first.")
            return 1
        store = engine.Store(settings.data_dir())
        res = engine.refresh(store, settings.engine_config(s, primary_screen()), force=True)
        if res["error"]:
            print(res["error"])
        return 0

    from .system import SingleInstance
    lock = SingleInstance()
    if lock.already_running:
        # ask the copy that's already running to open its window, then step aside
        flag = settings.data_dir() / "show.flag"
        flag.parent.mkdir(parents=True, exist_ok=True)
        if not args.background:
            flag.write_text("show", encoding="utf-8")
        return 0

    from .app import App
    App(start_hidden=args.background).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
