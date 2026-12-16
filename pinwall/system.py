"""Windows bits: start with Windows, one running copy at a time, opening folders."""

import os
import subprocess
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Pinwall"


def launch_command():
    """The command Windows should run at sign-in."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = pyw if pyw.exists() else Path(sys.executable)
    launcher = Path(__file__).resolve().parent.parent / "run_pinwall.pyw"
    return f'"{exe}" "{launcher}" --background'


def set_start_with_windows(enabled):
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, VALUE)
            except FileNotFoundError:
                pass


class SingleInstance:
    """Holds a named Windows mutex. `already_running` is True if another copy has it."""

    def __init__(self, name="Local\\PinwallSingleInstance"):
        self.handle = None
        self.already_running = False
        if sys.platform != "win32":
            return
        import ctypes
        self.handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
        self.already_running = ctypes.windll.kernel32.GetLastError() == 183  # ALREADY_EXISTS


def open_path(path):
    path = str(path)
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - opening the user's own folder
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def running_from_downloads():
    if not getattr(sys, "frozen", False):
        return False
    return "downloads" in [p.lower() for p in Path(sys.executable).parts]
