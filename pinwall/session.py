"""Keeps the user's Pinterest sign-in so Pinwall can read their boards.

Pinterest only serves board feeds and board lists to signed-in visitors, so Pinwall
stores the cookies from the sign-in window. On Windows they're encrypted with DPAPI,
which ties them to this Windows account: copying the file to another PC is useless.
Pinwall never sees the password; the user types it into Pinterest's own page.
"""

import json
import sys

from .settings import data_dir

KEEP = ("_pinterest_sess", "_auth", "csrftoken", "_b", "_routing_id")


def _path():
    return data_dir() / "session.bin"


def _protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), "Pinwall", None, None,
                                                  None, 0x1, ctypes.byref(dst)):
        raise OSError("Windows couldn't encrypt the sign-in")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def _unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None,
                                                    None, 0x1, ctypes.byref(dst)):
        raise OSError("Windows couldn't decrypt the sign-in")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def save(cookies: dict, username: str = ""):
    data = {"cookies": {k: v for k, v in cookies.items() if k in KEEP}, "username": username}
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(_protect(json.dumps(data).encode()))


def load() -> dict:
    try:
        return json.loads(_unprotect(_path().read_bytes()))
    except (OSError, ValueError):
        return {}


def signed_in() -> bool:
    c = load().get("cookies", {})
    return c.get("_auth") == "1" and bool(c.get("_pinterest_sess"))


def username() -> str:
    return load().get("username", "")


def cookie_header() -> str:
    c = load().get("cookies", {})
    return "; ".join(f"{k}={v}" for k, v in c.items())


def clear():
    try:
        _path().unlink()
    except FileNotFoundError:
        pass
