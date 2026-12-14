from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal


class GlobalMouseHook(QObject):
    moved = Signal(int, int)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._hook = None
        self._callback = None
        self._last_emit_time = 0.0
        self._last_point: tuple[int, int] | None = None

    def install(self) -> bool:
        if sys.platform != "win32":
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class _MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("pt", _POINT), ("mouseData", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        self._msll_type = _MSLLHOOKSTRUCT
        hook_proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                                            wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_proc_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        def callback(code, wparam, lparam):
            if code >= 0 and int(wparam) == 0x0200:  # WM_MOUSEMOVE
                info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                point = (int(info.pt.x), int(info.pt.y))
                now = time.monotonic()
                moved_far = (self._last_point is not None and
                             abs(point[0] - self._last_point[0]) + abs(point[1] - self._last_point[1]) >= 8)
                if point != self._last_point and (now - self._last_emit_time >= 0.01 or moved_far):
                    self._last_point = point
                    self._last_emit_time = now
                    self.moved.emit(point[0], point[1])
            return user32.CallNextHookEx(self._hook, code, wparam, lparam)

        self._callback = hook_proc_type(callback)
        module = kernel32.GetModuleHandleW(None)
        self._hook = user32.SetWindowsHookExW(14, self._callback, module, 0)  # WH_MOUSE_LL
        return bool(self._hook)

    def uninstall(self) -> None:
        if self._hook and sys.platform == "win32":
            ctypes.WinDLL("user32", use_last_error=True).UnhookWindowsHookEx(self._hook)
            self._hook = None
            self._callback = None
