"""Pinwall's tray icon and settings window."""

import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import colorchooser

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps

from . import boards, engine, session, settings, system
from .icon import make_icon, save_ico
from .screen import primary_screen

try:
    import pystray
except Exception:          # no tray on this system (e.g. Linux without an indicator)
    pystray = None

SWATCHES = [("Charcoal", "#0f0f10"), ("Black", "#000000"), ("Cream", "#f3eee6"),
            ("White", "#ffffff")]
PREVIEW_BOX = (540, 350)
MUTED = ("gray40", "gray65")
ERROR = ("#c0392b", "#ff7b72")
OK = ("#2e7d32", "#7ee2a8")


class App:
    def __init__(self, start_hidden=False):
        self.settings = settings.load()
        self.draft = dict(self.settings)
        self.store = engine.Store(settings.data_dir())
        self.ui_q = queue.Queue()
        self.worker = ThreadPoolExecutor(max_workers=1)   # one engine job at a time
        self.board_choices = {}
        self.preview_gen = 0
        self.previewed_board = None
        self.debounce = None
        self.refreshing = False
        self.last_light = 0.0
        self.tray = None
        self.status_text = ""
        self.signin_proc = None
        self.tiles, self.wall_size, self.preview_base = [], (1, 1), None
        self.selected = None              # the tile dict the user clicked
        self.edits_pending = False        # edits made since the wallpaper was last set
        engine.cookie_provider = session.cookie_header

        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")
        self.root = ctk.CTk()
        self.root.title("Pinwall")
        self.root.geometry("1040x700")
        self.root.minsize(900, 600)
        self._set_window_icon()
        self.root.protocol("WM_DELETE_WINDOW", self.hide)

        self._build()
        self._start_tray()
        self.root.after(150, self._poll)
        self.root.after(3000, self._tick)

        if start_hidden and self.settings["board_url"]:
            self.root.withdraw()
            self.run_refresh(fetch=True)
        else:
            self.show()
            if self.settings["board_url"]:
                self.schedule_preview(delay=200)

    # ------------------------------------------------------------ window
    def _set_window_icon(self):
        try:
            ico = self.store.root / "pinwall.ico"
            if not ico.exists():
                save_ico(ico)
            self.root.iconbitmap(default=str(ico))
        except Exception:
            pass

    def _section(self, parent, number, title):
        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", padx=4, pady=(0, 12))
        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(head, text=str(number), width=24, height=24, corner_radius=12,
                     fg_color=("gray75", "gray30"), font=ctk.CTkFont(size=12, weight="bold")
                     ).pack(side="left")
        ctk.CTkLabel(head, text=title, font=ctk.CTkFont(size=16, weight="bold")
                     ).pack(side="left", padx=8)
        body = ctk.CTkFrame(frame, fg_color="transparent")
        body.pack(fill="x", padx=16, pady=(0, 14))
        return body

    def _label(self, parent, text, muted=False, **pack):
        lbl = ctk.CTkLabel(parent, text=text, anchor="w", justify="left",
                           text_color=MUTED if muted else None,
                           font=ctk.CTkFont(size=12 if muted else 13), wraplength=380)
        lbl.pack(fill="x", **({"pady": (6, 2)} | pack))
        return lbl

    def _build(self):
        s = self.draft
        self.root.grid_columnconfigure(0, weight=0, minsize=450)
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        left = ctk.CTkScrollableFrame(self.root, width=430, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=16)
        self.left = left

        # 1. board ------------------------------------------------------
        b = self._section(left, 1, "Your board")
        acct = ctk.CTkFrame(b, fg_color="transparent")
        acct.pack(fill="x", pady=(4, 6))
        self.acct_lbl = ctk.CTkLabel(acct, text="", anchor="w")
        self.acct_lbl.pack(side="left", fill="x", expand=True)
        self.signin_btn = ctk.CTkButton(acct, text="", width=170, command=self.signin_clicked)
        self.signin_btn.pack(side="right")
        self._label(b, "Pinterest username")
        row = ctk.CTkFrame(b, fg_color="transparent")
        row.pack(fill="x")
        self.user_entry = ctk.CTkEntry(row, placeholder_text="e.g. pinterest.com/yourname")
        self.user_entry.pack(side="left", fill="x", expand=True)
        if s["username"]:
            self.user_entry.insert(0, s["username"])
        self.user_entry.bind("<Return>", lambda e: self.find_boards())
        self.find_btn = ctk.CTkButton(row, text="Find my boards", width=130,
                                      command=self.find_boards)
        self.find_btn.pack(side="left", padx=(8, 0))

        self._label(b, "Board to show")
        current = s["board_name"] or "Find your boards first"
        self.board_menu = ctk.CTkOptionMenu(b, values=[current], command=self.on_board_pick,
                                            dynamic_resizing=False)
        self.board_menu.set(current)
        self.board_menu.pack(fill="x")
        if not s["board_url"]:
            self.board_menu.configure(state="disabled")

        self.link_toggle = ctk.CTkButton(b, text="Or paste a board link instead", height=22,
                                         fg_color="transparent", hover=False, anchor="w",
                                         text_color=("#1f6aa5", "#6cb4ee"),
                                         command=self.toggle_link_row)
        self.link_toggle.pack(fill="x", pady=(6, 0))
        self.link_row = ctk.CTkFrame(b, fg_color="transparent")
        self.link_entry = ctk.CTkEntry(self.link_row,
                                       placeholder_text="pinterest.com/yourname/board-name")
        self.link_entry.pack(side="left", fill="x", expand=True)
        self.link_entry.bind("<Return>", lambda e: self.use_link())
        ctk.CTkButton(self.link_row, text="Use link", width=90, command=self.use_link
                      ).pack(side="left", padx=(8, 0))
        self._label(b, "You sign in on Pinterest's own page, so Pinwall never sees your password. "
                       "Only public boards can be shown.", muted=True)
        self._update_account()

        # 2. look -------------------------------------------------------
        l = self._section(left, 2, "Look")
        self.photos_lbl = self._label(l, "")
        self.photos = ctk.CTkSlider(l, from_=10, to=24, number_of_steps=14,
                                    command=lambda v: self.on_look_change())
        self.photos.set(min(max(s["photos"], 10), 24))
        self.photos.pack(fill="x")
        self._label(l, "Fewer photos means bigger photos. The layout adjusts to your screen.",
                    muted=True, pady=(2, 0))
        self.rounded = ctk.CTkSwitch(l, text="Rounded corners",
                                     command=self.on_look_change)
        self.rounded.pack(anchor="w", pady=(12, 4))
        if s["rounded"]:
            self.rounded.select()
        self._label(l, "Background")
        sw = ctk.CTkFrame(l, fg_color="transparent")
        sw.pack(fill="x")
        self.swatch_btns = {}
        for name, hexv in SWATCHES:
            btn = ctk.CTkButton(sw, text="", width=34, height=34, corner_radius=17,
                                fg_color=hexv, hover_color=hexv, border_width=2,
                                command=lambda h=hexv: self.set_background(h))
            btn.pack(side="left", padx=(0, 8))
            self.swatch_btns[hexv] = btn
        ctk.CTkButton(sw, text="Custom…", width=80, height=34, fg_color="transparent",
                      border_width=1, text_color=("gray10", "gray90"),
                      command=self.pick_color).pack(side="left")
        self._paint_swatches()
        self._update_look_labels()

        # 3. timing -----------------------------------------------------
        t = self._section(left, 3, "Timing")
        self._label(t, "Check for new pins every")
        check_names = list(settings.CHECK_CHOICES)
        self.check = ctk.CTkSegmentedButton(t, values=check_names)
        self.check.set(_name_for(settings.CHECK_CHOICES, s["check_minutes"], "30 min"))
        self.check.pack(fill="x")
        self._label(t, "Rearrange the photos")
        self.shuffle = ctk.CTkOptionMenu(t, values=list(settings.SHUFFLE_CHOICES),
                                         command=lambda v: self.schedule_preview())
        self.shuffle.set(_name_for(settings.SHUFFLE_CHOICES, s["shuffle_hours"], "Every 3 hours"))
        self.shuffle.pack(fill="x")
        self._label(t, "New pins always get a spot for their first two days.", muted=True)
        self.autostart = ctk.CTkSwitch(t, text="Start Pinwall when Windows starts")
        self.autostart.pack(anchor="w", pady=(12, 0))
        if s["start_with_windows"]:
            self.autostart.select()

        # 4. screen -----------------------------------------------------
        sc = self._section(left, 4, "Screen")
        self.screen_lbl = self._label(sc, "")
        self.custom_var = tk.BooleanVar(value=bool(s["custom_size"]))
        ctk.CTkCheckBox(sc, text="Use a different size", variable=self.custom_var,
                        command=self.toggle_custom).pack(anchor="w", pady=(8, 0))
        self.size_row = ctk.CTkFrame(sc, fg_color="transparent")
        self.w_entry = ctk.CTkEntry(self.size_row, width=90, placeholder_text="width")
        self.w_entry.pack(side="left")
        ctk.CTkLabel(self.size_row, text="×").pack(side="left", padx=8)
        self.h_entry = ctk.CTkEntry(self.size_row, width=90, placeholder_text="height")
        self.h_entry.pack(side="left")
        for e in (self.w_entry, self.h_entry):
            e.bind("<FocusOut>", lambda ev: self.schedule_preview())
            e.bind("<Return>", lambda ev: self.schedule_preview())
        if s["custom_size"]:
            self.w_entry.insert(0, str(s["custom_size"][0]))
            self.h_entry.insert(0, str(s["custom_size"][1]))
        self.toggle_custom(preview=False)

        # right: preview -----------------------------------------------
        right = ctk.CTkFrame(self.root, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=16)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(right, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 6))
        ctk.CTkLabel(head, text="Preview", font=ctk.CTkFont(size=20, weight="bold")
                     ).pack(side="left")
        self.hint = ctk.CTkLabel(head, text="", text_color=MUTED, font=ctk.CTkFont(size=12))
        self.hint.pack(side="left", padx=12, pady=(6, 0))
        self.preview_lbl = ctk.CTkLabel(
            right, text="Sign in to Pinterest and pick a board,\nand your wallpaper will show up here.",
            text_color=MUTED, font=ctk.CTkFont(size=14))
        self.preview_lbl.grid(row=1, column=0, sticky="nsew", padx=20, pady=10)
        self.preview_lbl.bind("<Button-1>", self.on_preview_click)
        self._build_edit_panel(right)
        self.status = ctk.CTkLabel(right, text="", anchor="w", wraplength=520, justify="left")
        self.status.grid(row=3, column=0, sticky="ew", padx=20)
        btns = ctk.CTkFrame(right, fg_color="transparent")
        btns.grid(row=4, column=0, sticky="ew", padx=20, pady=(8, 20))
        self.save_btn = ctk.CTkButton(btns, text="Save & set wallpaper", height=40,
                                      font=ctk.CTkFont(size=14, weight="bold"),
                                      command=self.save_and_apply)
        self.save_btn.pack(side="right")
        ctk.CTkButton(btns, text="Shuffle", height=40, width=100, fg_color="transparent",
                      border_width=1, text_color=("gray10", "gray90"),
                      command=self.shuffle_preview).pack(side="right", padx=8)
        self.reset_btn = ctk.CTkButton(btns, text="Reset photo edits", height=40, width=140,
                                       fg_color="transparent", hover=False,
                                       text_color=("#1f6aa5", "#6cb4ee"),
                                       command=lambda: self._edit("reset", None))
        self.reset_btn.pack(side="left")
        if system.running_from_downloads():
            ctk.CTkLabel(right, text="Tip: move Pinwall.exe out of Downloads (for example into "
                                     "Documents) so it keeps starting with Windows.",
                         text_color=MUTED, wraplength=520, justify="left", anchor="w"
                         ).grid(row=5, column=0, sticky="ew", padx=20, pady=(0, 14))

    def show(self):
        self._update_screen_label()
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def hide(self):
        if self.tray is None:          # no tray icon to come back from, so really quit
            self.quit()
        else:
            self.root.withdraw()

    # ------------------------------------------------------------ helpers
    def say(self, text, kind="info"):
        color = {"error": ERROR, "ok": OK}.get(kind, MUTED)
        self.status.configure(text=text, text_color=color)

    def _update_look_labels(self):
        self.photos_lbl.configure(text=f"About {int(round(self.photos.get()))} photos")

    def _update_screen_label(self):
        sc = primary_screen()
        side = next((k for k in ("bottom", "top", "left", "right") if sc[k]), None)
        bar = f" · taskbar on the {side}" if side else ""
        self.screen_lbl.configure(text=f"Your screen: {sc['width']} × {sc['height']}{bar}")

    def _paint_swatches(self):
        for hexv, btn in self.swatch_btns.items():
            on = hexv.lower() == self.draft["background"].lower()
            btn.configure(border_color=("#1f6aa5", "#6cb4ee") if on else ("gray70", "gray35"),
                          border_width=3 if on else 1)

    def collect(self):
        """Read the window's controls into the draft settings."""
        d = self.draft
        d["username"] = boards.clean_username(self.user_entry.get()) or self.user_entry.get().strip()
        d["photos"] = int(round(self.photos.get()))
        d["rounded"] = bool(self.rounded.get())
        d["check_minutes"] = settings.CHECK_CHOICES.get(self.check.get(), 30)
        d["shuffle_hours"] = settings.SHUFFLE_CHOICES.get(self.shuffle.get(), 3)
        d["start_with_windows"] = bool(self.autostart.get())
        d["custom_size"] = None
        if self.custom_var.get():
            try:
                w, h = int(self.w_entry.get()), int(self.h_entry.get())
                if 320 <= w <= 10000 and 240 <= h <= 10000:
                    d["custom_size"] = [w, h]
            except ValueError:
                pass
        return d

    # ------------------------------------------------------------ pinterest sign-in
    def _update_account(self):
        if session.signed_in():
            name = session.username()
            self.acct_lbl.configure(text=f"✓ Signed in{' as @' + name if name else ''}",
                                    text_color=OK)
            self.signin_btn.configure(text="Sign out", fg_color="transparent", border_width=1,
                                      text_color=("gray10", "gray90"), state="normal")
        else:
            self.acct_lbl.configure(text="Not signed in to Pinterest", text_color=MUTED)
            self.signin_btn.configure(text="Sign in to Pinterest", border_width=0,
                                      fg_color=("#e60023", "#e60023"), text_color="white",
                                      hover_color=("#ad081b", "#ad081b"), state="normal")

    def signin_clicked(self):
        if session.signed_in():
            session.clear()
            self.say("Signed out. Pinwall will keep showing the pins it already has.")
            self._update_account()
            return
        if self.signin_proc and self.signin_proc.poll() is None:
            return
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--signin"]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve().parent.parent / "run_pinwall.pyw"),
                   "--signin"]
        try:
            self.signin_proc = subprocess.Popen(cmd)
        except OSError as e:
            self.say(f"Couldn't open the sign-in window: {e}", "error")
            return
        self.signin_btn.configure(state="disabled", text="Waiting for sign-in…")
        self.say("Sign in to Pinterest in the window that opened. It closes by itself when "
                 "you're in.\nUse your Pinterest email and password, or “Log in with QR code” "
                 "and scan it with the Pinterest app. Google sign-in doesn't work here: Google "
                 "blocks it inside other apps.")

    def _signin_finished(self, code):
        self.signin_proc = None
        self.tiles, self.wall_size, self.preview_base = [], (1, 1), None
        self.selected = None              # the tile dict the user clicked
        self.edits_pending = False        # edits made since the wallpaper was last set
        self._update_account()
        if code != 0 or not session.signed_in():
            self.say("Sign-in window closed before you finished signing in.", "error")
            return
        name = session.username()
        if name and not self.user_entry.get().strip():
            self.user_entry.insert(0, name)
        self.say("Signed in to Pinterest.", "ok")
        if self.user_entry.get().strip():
            self.find_boards()
        elif self.draft["board_url"]:
            self.previewed_board = None
            self.schedule_preview(0)

    # ------------------------------------------------------------ board picking
    def find_boards(self):
        user = boards.clean_username(self.user_entry.get())
        if not user:
            self.say("Enter your Pinterest username. It's the part after pinterest.com/ "
                     "in your profile link.", "error")
            return
        if not session.signed_in():
            self.say("Sign in to Pinterest first. Pinterest only shows boards to signed-in "
                     "people.", "error")
            return
        self.find_btn.configure(state="disabled", text="Looking…")
        self.say(f"Looking up {user}'s public boards…")
        self._submit(boards.list_boards, user, done=self._boards_loaded)

    def _boards_loaded(self, result, error):
        self.find_btn.configure(state="normal", text="Find my boards")
        if error:
            self.say(_msg(error), "error")
            self.toggle_link_row(force_open=True)
            return
        self.board_choices = {}
        for bd in result:
            label = bd["name"] + (f"  ·  {bd['pins']} pins" if bd.get("pins") is not None else "")
            while label in self.board_choices:
                label += " "
            self.board_choices[label] = bd
        labels = list(self.board_choices)
        self.board_menu.configure(values=labels, state="normal")
        pick = next((lb for lb, bd in self.board_choices.items()
                     if bd["url"] == self.draft["board_url"]), labels[0])
        self.board_menu.set(pick)
        self.say(f"Found {len(labels)} public boards. Pick one from the list.", "ok")
        self.on_board_pick(pick)

    def on_board_pick(self, label):
        bd = self.board_choices.get(label)
        if not bd:
            return
        self.draft["board_url"], self.draft["board_name"] = bd["url"], bd["name"]
        self.say(f"Loading pins from “{bd['name']}”…")
        self.schedule_preview(delay=0)

    def toggle_link_row(self, force_open=False):
        if self.link_row.winfo_ismapped() and not force_open:
            self.link_row.pack_forget()
        elif not self.link_row.winfo_ismapped():
            self.link_row.pack(fill="x", pady=(6, 0), after=self.link_toggle)

    def use_link(self):
        text = self.link_entry.get()

        def job():
            url = boards.board_url_from_link(text)
            count = boards.check_board(url)
            return url, count
        self.say("Checking that board…")
        self._submit(job, done=self._link_checked)

    def _link_checked(self, result, error):
        if error:
            self.say(_msg(error), "error")
            return
        url, count = result
        name = boards.name_from_url(url)
        self.draft["board_url"], self.draft["board_name"] = url, name
        user = url.rstrip("/").split("/")[-2]
        if not self.user_entry.get().strip():
            self.user_entry.insert(0, user)
        self.board_choices = {name: {"name": name, "url": url, "pins": None}}
        self.board_menu.configure(values=[name], state="normal")
        self.board_menu.set(name)
        if count == 0:
            self.say("That board works, but it's empty. Save some pins to it first.", "error")
        self.schedule_preview(delay=0)

    # ------------------------------------------------------------ look controls
    def on_look_change(self):
        self._update_look_labels()
        self.draft["rounded"] = bool(self.rounded.get())
        self.schedule_preview()

    def set_background(self, hexv):
        self.draft["background"] = hexv
        self._paint_swatches()
        self.schedule_preview()

    def pick_color(self):
        _, hexv = colorchooser.askcolor(color=self.draft["background"], parent=self.root,
                                        title="Background color")
        if hexv:
            self.set_background(hexv)

    def toggle_custom(self, preview=True):
        if self.custom_var.get():
            self.size_row.pack(anchor="w", pady=(8, 0))
            if not self.w_entry.get():
                sc = primary_screen()
                self.w_entry.insert(0, str(sc["width"]))
                self.h_entry.insert(0, str(sc["height"]))
        else:
            self.size_row.pack_forget()
        if preview:
            self.schedule_preview()

    # ------------------------------------------------------------ preview
    def schedule_preview(self, delay=600):
        if self.debounce:
            self.root.after_cancel(self.debounce)
        self.debounce = self.root.after(delay, self.preview)

    def preview(self):
        self.debounce = None
        d = self.collect()
        if not d["board_url"]:
            return
        self.preview_gen += 1
        gen = self.preview_gen
        cfg = settings.engine_config(d, primary_screen())
        fetch = d["board_url"] != self.previewed_board
        if fetch:
            self.preview_lbl.configure(image=None, text="Downloading your pins…")
        self._submit(engine.refresh, self.store, cfg, fetch=fetch, preview=True,
                     done=lambda r, e: self._preview_done(gen, d["board_url"], r, e))

    def shuffle_preview(self):
        self._submit(engine.bump_shuffle, self.store, done=lambda r, e: self.schedule_preview(0))

    def _preview_done(self, gen, board_url, result, error):
        if error:
            self.say(f"Something went wrong making the preview: {error}", "error")
            return
        if result.get("error"):
            self.say(result["error"], "error")
        else:
            self.previewed_board = board_url
        if gen != self.preview_gen:
            return                     # a newer preview is already on its way
        img = Image.open(result["path"])
        img.load()
        bw, bh = self._preview_box()
        k = min(bw / img.width, bh / img.height)
        size = (max(1, int(img.width * k)), max(1, int(img.height * k)))
        self.preview_base, self.wall_size = img, result["size"]
        self.tiles = result.get("tiles", [])
        self._preview_img = ctk.CTkImage(light_image=img, dark_image=img, size=size)
        self.preview_lbl.configure(image=self._preview_img, text="", cursor="hand2")
        self.hint.configure(text="Click a photo to swap, hide or feature it")
        want = getattr(self, "_reselect", None) or (self.selected or {}).get("id")
        self._reselect = None
        tile = next((t for t in self.tiles if t["id"] == want), None)
        if tile:
            self.select(tile)
        else:
            self.deselect()
        if not result.get("error"):
            saved = self.draft == self.settings and not self.edits_pending
            note = "" if saved else "  Click “Save & set wallpaper” to use it."
            self.say(f"{result['photos']} photos from {result['pins']} pins.{note}")

    # ------------------------------------------------------------ editing photos
    def _build_edit_panel(self, parent):
        p = self.edit_panel = ctk.CTkFrame(parent, corner_radius=10,
                                           fg_color=("gray85", "gray20"))
        p.grid_columnconfigure(1, weight=1)
        self.sel_thumb = ctk.CTkLabel(p, text="", width=64)
        self.sel_thumb.grid(row=0, column=0, rowspan=2, padx=(12, 10), pady=12)
        top = ctk.CTkFrame(p, fg_color="transparent")
        top.grid(row=0, column=1, sticky="ew", pady=(10, 4))
        ctk.CTkLabel(top, text="Selected photo", font=ctk.CTkFont(size=14, weight="bold")
                     ).pack(side="left")
        ctk.CTkButton(top, text="✕", width=28, height=28, fg_color="transparent",
                      text_color=("gray20", "gray80"), hover_color=("gray75", "gray30"),
                      command=self.deselect).pack(side="right", padx=8)
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.grid(row=1, column=1, sticky="ew", pady=(0, 4))
        small = {"height": 30, "font": ctk.CTkFont(size=12)}
        ctk.CTkButton(row, text="Swap…", width=80, command=self.open_swap_picker, **small
                      ).pack(side="left", padx=(0, 6))
        self.feature_btn = ctk.CTkButton(row, text="Make it the big photo", width=150,
                                         command=self.toggle_feature, **small)
        self.feature_btn.pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="Hide", width=70, fg_color=("#b23b3b", "#a83232"),
                      hover_color=("#8f2d2d", "#862626"),
                      command=lambda: self._edit("hide", self.selected["id"]), **small
                      ).pack(side="left", padx=(0, 6))
        foc = ctk.CTkFrame(p, fg_color="transparent")
        foc.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 10))
        self.pin_switch = ctk.CTkSwitch(foc, text="Always show", font=ctk.CTkFont(size=12),
                                        command=self.toggle_pinned)
        self.pin_switch.pack(side="right")
        ctk.CTkLabel(foc, text="If it's trimmed, keep the", font=ctk.CTkFont(size=12)
                     ).pack(side="left")
        ctk.CTkLabel(foc, text="top", font=ctk.CTkFont(size=12), text_color=MUTED
                     ).pack(side="left", padx=(8, 4))
        self.focus = ctk.CTkSlider(foc, from_=0, to=1, number_of_steps=20, width=120,
                                   command=lambda v: self._focus_changed())
        self.focus.pack(side="left")
        ctk.CTkLabel(foc, text="bottom", font=ctk.CTkFont(size=12), text_color=MUTED
                     ).pack(side="left", padx=(4, 0))
        self._focus_after = None

    def _preview_geometry(self):
        """Where the wallpaper image sits inside the preview label, in screen pixels."""
        scale = ctk.ScalingTracker.get_widget_scaling(self.preview_lbl)
        dw, dh = (v * scale for v in self._preview_img.cget("size"))
        lw, lh = self.preview_lbl.winfo_width(), self.preview_lbl.winfo_height()
        return (lw - dw) / 2, (lh - dh) / 2, dw, dh

    def on_preview_click(self, event):
        if not self.tiles or self.preview_base is None:
            return
        ox, oy, dw, dh = self._preview_geometry()
        x = event.x_root - self.preview_lbl.winfo_rootx() - ox
        y = event.y_root - self.preview_lbl.winfo_rooty() - oy
        W, H = self.wall_size
        wx, wy = x / dw * W, y / dh * H
        hit = next((t for t in self.tiles
                    if t["x"] <= wx <= t["x"] + t["w"] and t["y"] <= wy <= t["y"] + t["h"]), None)
        if hit:
            self.select(hit)
        else:
            self.deselect()

    def select(self, tile):
        self.selected = tile
        state = self.store.load_state()
        pr = state.get("pin_prefs", {}).get(tile["id"], {})
        featured = state.get("featured") == tile["id"]
        is_hero = bool(self.tiles) and self.tiles[0]["id"] == tile["id"]
        cfg = settings.engine_config(self.collect(), primary_screen())
        if featured:
            self.feature_btn.configure(text="Stop making it big", state="normal")
        elif is_hero:
            self.feature_btn.configure(text="Already the big photo", state="disabled")
        elif engine.suits_big_spot(self.store, cfg, tile["id"]):
            self.feature_btn.configure(text="Make it the big photo", state="normal")
        else:
            self.feature_btn.configure(text="Too tall for the big spot", state="disabled")
        (self.pin_switch.select if pr.get("pinned") else self.pin_switch.deselect)()
        self.focus.set(pr.get("focus", 0.45))
        thumb = self._thumb(tile["id"], 64, 64)
        if thumb:
            self._sel_thumb_img = thumb
            self.sel_thumb.configure(image=thumb)
        self.edit_panel.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 8))
        self._draw_preview()

    def deselect(self):
        self.selected = None
        self.edit_panel.grid_remove()
        self._draw_preview()

    def _draw_preview(self):
        """Show the preview image, with an outline around the selected photo."""
        if self.preview_base is None:
            return
        img = self.preview_base
        if self.selected:
            img = img.copy()
            t = self.selected
            lw = max(4, img.width // 240)
            ImageDraw.Draw(img).rounded_rectangle(
                (t["x"] - lw, t["y"] - lw, t["x"] + t["w"] + lw, t["y"] + t["h"] + lw),
                radius=max(8, lw * 3), outline="#3b8ed0", width=lw)
        size = self._preview_img.cget("size") if getattr(self, "_preview_img", None) else None
        if not size:
            return
        self._preview_img = ctk.CTkImage(light_image=img, dark_image=img, size=size)
        self.preview_lbl.configure(image=self._preview_img, text="")

    def _thumb(self, pin_id, w, h):
        choice = next((c for c in engine.pin_choices(self.store) if c["id"] == pin_id), None)
        if not choice:
            return None
        with Image.open(choice["path"]) as im:
            im = ImageOps.contain(im.convert("RGB"), (w * 2, h * 2))
        return ctk.CTkImage(light_image=im, dark_image=im,
                            size=(im.width // 2, im.height // 2))

    def _edit(self, action, pin_id, value=None, slot=None):
        cfg = settings.engine_config(self.collect(), primary_screen())
        keep = self.selected["id"] if self.selected and action not in ("hide", "reset") else None
        if action == "swap":
            keep = value
        self._reselect = keep
        prev_pending, self.edits_pending = self.edits_pending, True
        def done(r, e):
            if e:
                self.edits_pending = prev_pending
                msg = str(e) if isinstance(e, engine.EditError) else f"Couldn't do that: {e}"
                self.say(msg, "error")
            else:
                self.schedule_preview(0)
        self._submit(engine.edit_pin, self.store, cfg, action, pin_id, value, slot, done=done)

    def toggle_feature(self):
        featured = self.store.load_state().get("featured") == self.selected["id"]
        self._edit("unfeature" if featured else "feature", self.selected["id"])

    def toggle_pinned(self):
        self._edit("pin" if self.pin_switch.get() else "unpin", self.selected["id"])

    def _focus_changed(self):
        if self._focus_after:
            self.root.after_cancel(self._focus_after)
        pid, val = self.selected["id"], self.focus.get()
        self._focus_after = self.root.after(400, lambda: self._edit("focus", pid, val))

    def open_swap_picker(self):
        if not self.selected:
            return
        tile = self.selected
        shown = {t["id"] for t in self.tiles}
        choices = [c for c in engine.pin_choices(self.store) if c["id"] not in shown]
        if not choices:
            self.say("Every pin on this board is already on the wallpaper.", "error")
            return
        cfg = settings.engine_config(self.collect(), primary_screen())
        try:
            fit = engine.swap_options(self.store, cfg, tile["id"], (tile["w"], tile["h"]))
        except Exception as e:
            self.say(f"Couldn't load the swap options: {e}", "error")
            return
        hidden = {c["id"] for c in choices if c["hidden"]}
        pick = lambda kind: [c for c in choices if fit.get(c["id"]) == kind and c["id"] not in hidden]
        groups = [("Fits this spot exactly", pick("exact"), True),
                  ("Fits with small changes to this column", pick("adjust"), True),
                  ("Hidden pins (picking one brings it back)",
                   [c for c in choices if c["id"] in hidden and fit.get(c["id"]) != "no"], True),
                  ("Won't fit here without heavy cropping", pick("no"), False)]

        win = ctk.CTkToplevel(self.root)
        win.title("Swap photo · Pinwall")
        win.geometry("720x600")
        win.transient(self.root)
        win.after(100, win.grab_set)
        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=12)
        self._picker_imgs = []
        per_row = 5

        def choose(pid):
            win.destroy()
            self._edit("swap", tile["id"], pid, (tile["w"], tile["h"]))

        for title, items, enabled in groups:
            if not items:
                continue
            ctk.CTkLabel(body, text=title, font=ctk.CTkFont(size=14, weight="bold"),
                         anchor="w").pack(fill="x", pady=(8, 4))
            grid = ctk.CTkFrame(body, fg_color="transparent")
            grid.pack(fill="x")
            for i, c in enumerate(items):
                with Image.open(c["path"]) as im:
                    im = ImageOps.fit(im.convert("RGB"), (200, 260), centering=(0.5, 0.45))
                if not enabled:
                    im = Image.blend(im, Image.new("RGB", im.size, (128, 128, 128)), 0.6)
                img = ctk.CTkImage(light_image=im, dark_image=im, size=(96, 125))
                self._picker_imgs.append(img)
                ctk.CTkButton(grid, image=img, text="", width=100, height=129,
                              fg_color="transparent", hover_color=("gray75", "gray30"),
                              state="normal" if enabled else "disabled",
                              command=lambda pid=c["id"]: choose(pid)
                              ).grid(row=i // per_row, column=i % per_row, padx=3, pady=3)

    def _preview_box(self):
        self.root.update_idletasks()
        w = self.preview_lbl.winfo_width() or PREVIEW_BOX[0]
        h = self.preview_lbl.winfo_height() or PREVIEW_BOX[1]
        scale = ctk.ScalingTracker.get_widget_scaling(self.preview_lbl)
        return max(200, int(w / scale) - 8), max(150, int(h / scale) - 8)

    # ------------------------------------------------------------ apply
    def save_and_apply(self):
        d = self.collect()
        if not d["board_url"]:
            self.say("Pick a board first: enter your username and click “Find my boards”.",
                     "error")
            return
        self.settings = dict(d)
        self.draft = dict(d)
        settings.save(self.settings)
        try:
            system.set_start_with_windows(self.settings["start_with_windows"])
        except OSError as e:
            self.say(f"Couldn't change the start-with-Windows setting: {e}", "error")
        self.save_btn.configure(state="disabled", text="Setting wallpaper…")
        self.run_refresh(fetch=True, force=True, announce=True)

    def run_refresh(self, fetch=True, force=False, announce=False):
        if self.refreshing or not self.settings["board_url"]:
            return
        self.refreshing = True
        cfg = settings.engine_config(self.settings, primary_screen())
        self._submit(engine.refresh, self.store, cfg, fetch=fetch, force=force,
                     done=lambda r, e: self._refresh_done(r, e, announce))

    def _refresh_done(self, result, error, announce):
        self.refreshing = False
        if announce and not error:
            self.edits_pending = False
        self.save_btn.configure(state="normal", text="Save & set wallpaper")
        if error:
            self.store.log(f"refresh crashed: {error!r}")
            if announce:
                self.say(f"Couldn't set the wallpaper: {error}", "error")
            return
        if result.get("error") and announce:
            self.say(result["error"], "error")
        elif announce:
            self.say(f"Wallpaper set with {result['photos']} photos. Pinwall keeps it "
                     f"updated from the tray (near the clock).", "ok")
        if result.get("rendered"):
            self.status_text = (f"{result['photos']} photos from “{self.settings['board_name']}” "
                                f"· updated {time.strftime('%I:%M %p').lstrip('0')}")
        self._update_tray_title()

    def _tick(self):
        """Runs every 30 s: look for new pins on schedule, re-render cheaply otherwise
        (catches shuffle time, a new day's message, or a changed screen size)."""
        try:
            s = self.settings
            if s["board_url"] and not s["paused"] and not self.refreshing:
                last = self.store.load_state().get("last_refresh", 0)
                now = time.time()
                if now - last >= s["check_minutes"] * 60:
                    self.run_refresh(fetch=True)
                elif now - self.last_light >= 300:
                    self.last_light = now
                    self.run_refresh(fetch=False)
        finally:
            self.root.after(30_000, self._tick)

    # ------------------------------------------------------------ plumbing
    def _submit(self, fn, *args, done=None, **kwargs):
        fut = self.worker.submit(fn, *args, **kwargs)

        def finished(f):
            err = f.exception()
            res = None if err else f.result()
            if done:
                self.ui_q.put(lambda: done(res, err))
        fut.add_done_callback(finished)
        return fut

    def _poll(self):
        try:
            while True:
                self.ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.signin_proc and self.signin_proc.poll() is not None:
            self._signin_finished(self.signin_proc.returncode)
        flag = self.store.root / "show.flag"       # another launch asked us to show up
        if flag.exists():
            flag.unlink(missing_ok=True)
            self.show()
        self.root.after(150, self._poll)

    # ------------------------------------------------------------ tray
    def _start_tray(self):
        if pystray is None:
            return
        try:
            item = pystray.MenuItem
            post = lambda fn: (lambda icon, it: self.ui_q.put(fn))
            menu = pystray.Menu(
                item("Open Pinwall", post(self.show), default=True),
                item("Refresh now", post(lambda: self.run_refresh(fetch=True, force=True))),
                item("Shuffle now", post(self.tray_shuffle)),
                item("Pause updates", post(self.toggle_pause),
                     checked=lambda it: self.settings["paused"]),
                pystray.Menu.SEPARATOR,
                item("Quit Pinwall", post(self.quit)),
            )
            self.tray = pystray.Icon("Pinwall", make_icon(64), "Pinwall", menu)
            self.tray.run_detached()
        except Exception as e:
            self.store.log(f"tray icon unavailable: {e!r}")
            self.tray = None

    def _update_tray_title(self):
        if self.tray:
            paused = " (paused)" if self.settings["paused"] else ""
            title = f"Pinwall{paused}\n{self.status_text}" if self.status_text else f"Pinwall{paused}"
            self.tray.title = title[:120]

    def tray_shuffle(self):
        self._submit(engine.bump_shuffle, self.store,
                     done=lambda r, e: self.run_refresh(fetch=False, force=True))

    def toggle_pause(self):
        self.settings["paused"] = not self.settings["paused"]
        self.draft["paused"] = self.settings["paused"]
        settings.save(self.settings)
        self._update_tray_title()
        if self.tray:
            self.tray.update_menu()

    def quit(self):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        if self.signin_proc and self.signin_proc.poll() is None:
            self.signin_proc.terminate()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.root.quit()          # ends mainloop(); run() finishes the shutdown

    def _install_ctrl_c(self):
        """Ctrl+C (or Ctrl+Break) in the terminal quits cleanly. Tk only lets Python
        handle signals between events, so the handler just queues a quit for _poll."""
        def handler(signum, frame):
            self.ui_q.put(self.quit)
        signal.signal(signal.SIGINT, handler)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, handler)

    def run(self):
        self._install_ctrl_c()
        if sys.stdout and sys.stdout.isatty():
            print("Pinwall is running. Press Ctrl+C here (or Quit in the tray) to stop it.")
        try:
            self.root.mainloop()
        finally:
            # let a wallpaper update that's mid-way finish (up to 10 s), drop queued ones,
            # then exit for real: the tray icon's thread would otherwise keep Python alive
            t = threading.Thread(target=self.worker.shutdown,
                                 kwargs={"wait": True, "cancel_futures": True}, daemon=True)
            t.start()
            t.join(10)
            try:
                self.root.destroy()
            except Exception:
                pass
            self.store.log("Pinwall quit")
            if sys.stdout:
                try:
                    print("Pinwall stopped.")
                    sys.stdout.flush()
                except Exception:
                    pass
            os._exit(0)


def _name_for(choices, value, default):
    return next((k for k, v in choices.items() if v == value), default)


def _msg(error):
    return str(error) if isinstance(error, boards.BoardError) else f"Something went wrong: {error}"
