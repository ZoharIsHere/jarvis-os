"""Low-level Windows helpers (ctypes / pywin32). Every import is inside a function."""
from __future__ import annotations

import time

VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B, "cmd": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21,
    "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D,
    "printscreen": 0x2C, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "mute": 0xAD, "volup": 0xAF, "voldown": 0xAE,
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK[_c] = ord(_c.upper())
for _d in "0123456789":
    VK[_d] = ord(_d)

EXTENDED = {0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x5B, 0xB0, 0xB1, 0xB3, 0xAD, 0xAE, 0xAF}


def key_combo(vks: list[int], hold: float = 0.0) -> None:
    import ctypes
    ke = ctypes.windll.user32.keybd_event  # type: ignore[attr-defined]
    for vk in vks:
        ke(vk, 0, 0x0001 if vk in EXTENDED else 0, 0)
    if hold:
        time.sleep(hold)
    for vk in reversed(vks):
        ke(vk, 0, (0x0001 if vk in EXTENDED else 0) | 0x0002, 0)


def type_unicode(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def send(code: int, flags: int) -> None:
        inp = INPUT(1, _U(ki=KEYBDINPUT(0, code, flags, 0, None)))
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))  # type: ignore[attr-defined]

    for ch in text:
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):
            code = int.from_bytes(data[i:i + 2], "little")
            send(code, 0x0004)            # KEYEVENTF_UNICODE
            send(code, 0x0004 | 0x0002)   # | KEYUP
        time.sleep(0.004)


def foreground() -> dict:
    import win32gui, win32process  # type: ignore

    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd) if hwnd else ""
    pid, name = 0, ""
    if hwnd:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            import psutil
            name = psutil.Process(pid).name()
        except Exception:
            name = ""
    return {"hwnd": hwnd, "title": title, "pid": pid, "process": name}


def enum_windows() -> list[dict]:
    import win32gui  # type: ignore

    out: list[dict] = []

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            t = win32gui.GetWindowText(hwnd)
            if t and t not in ("Program Manager",):
                out.append({"hwnd": hwnd, "title": t})
        return True

    win32gui.EnumWindows(cb, None)
    return out
