"""Store the API key with Windows DPAPI when possible.

DPAPI ties the ciphertext to the current Windows user.  The config file never
contains the plaintext API key.  On a non-Windows host the functions simply
return None; the caller keeps the key in memory for this session only.
"""

from __future__ import annotations

import base64
import ctypes
import sys
from typing import Optional

_ENTROPY = b"wuyan-desktop-api-key-v1"
_PREFIX = "dpapi:"


def available() -> bool:
    return sys.platform == "win32"


def _make_blob(data: bytes):
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    buffer = ctypes.create_string_buffer(data, len(data))
    blob = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    return blob, buffer


def _dpapi(data: bytes, encrypt: bool) -> Optional[bytes]:
    if not available():
        return None
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    def make(data: bytes):
        buffer = ctypes.create_string_buffer(data, len(data))
        return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    try:
        in_blob, in_buffer = make(data)
        entropy_blob, entropy_buffer = make(_ENTROPY)
        out_blob = DATA_BLOB()
        if encrypt:
            crypt32.CryptProtectData.argtypes = [
                ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
                ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
            ]
            crypt32.CryptProtectData.restype = wintypes.BOOL
            ok = crypt32.CryptProtectData(
                ctypes.byref(in_blob), "Wuyan API key",
                ctypes.byref(entropy_blob), None, None, 0, ctypes.byref(out_blob),
            )
        else:
            crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(DATA_BLOB),
                ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
            ]
            crypt32.CryptUnprotectData.restype = wintypes.BOOL
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob), None, ctypes.byref(entropy_blob),
                None, None, 0, ctypes.byref(out_blob),
            )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def protect(secret: str) -> Optional[str]:
    if not secret:
        return None
    data = _dpapi(secret.encode("utf-8"), True)
    if not data:
        return None
    return _PREFIX + base64.b64encode(data).decode("ascii")


def unprotect(token: Optional[str]) -> Optional[str]:
    if not token or not token.startswith(_PREFIX):
        return None
    try:
        data = base64.b64decode(token[len(_PREFIX):], validate=True)
    except Exception:
        return None
    result = _dpapi(data, False)
    if result is None:
        return None
    try:
        return result.decode("utf-8")
    except UnicodeDecodeError:
        return None
