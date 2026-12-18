import ctypes
from ctypes import wintypes
import os
from pathlib import Path

DATA = Path(os.environ["LOCALAPPDATA"]) / "AirportBoardLocal"
DATA.mkdir(parents=True, exist_ok=True)
ENC = DATA / "variflight_key.dpapi"


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]


def crypt(data, encrypt):
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    dst = Blob()
    if encrypt:
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(src), "FlightBoard", None, None, None, 1, ctypes.byref(dst))
    else:
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.data, ctypes.c_void_p))


def save_key(key):
    temp = ENC.with_suffix(".tmp")
    temp.write_bytes(crypt(key.encode("utf-8"), True))
    temp.replace(ENC)


def get_key():
    key = os.environ.get("VARIFLIGHT_KEY", "").strip()
    if key:
        return key
    if ENC.exists():
        return crypt(ENC.read_bytes(), False).decode("utf-8").strip()
    for path in (DATA / "variflight_key.txt", Path(__file__).parent / "variflight_key.txt"):
        if path.exists():
            return path.read_text(encoding="utf-8-sig").strip()
    return ""


AIR_ENC = DATA / "airlabs_key.dpapi"

def save_airlabs_key(key):
    temp = AIR_ENC.with_suffix(".tmp")
    temp.write_bytes(crypt(key.encode("utf-8"), True))
    temp.replace(AIR_ENC)

def get_airlabs_key():
    key = os.environ.get("AIRLABS_KEY", "").strip()
    if key:
        return key
    if AIR_ENC.exists():
        return crypt(AIR_ENC.read_bytes(), False).decode("utf-8").strip()
    return ""


VF2_ENC = DATA / "variflight_key_2.dpapi"

def save_key_2(key):
    temp = VF2_ENC.with_suffix(".tmp")
    temp.write_bytes(crypt(key.encode("utf-8"), True))
    temp.replace(VF2_ENC)

def get_key_2():
    key = os.environ.get("VARIFLIGHT_KEY_2", "").strip()
    if key:
        return key
    if VF2_ENC.exists():
        return crypt(VF2_ENC.read_bytes(), False).decode("utf-8").strip()
    return ""
