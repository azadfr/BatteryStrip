from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from .constants import APP_MUTEX_NAME, HOST_WINDOW_TITLE, WM_APP_ACTIVATE_SETTINGS


class SingleInstance:
    def __init__(self) -> None:
        self.handle = None
        self.acquired = False

    def acquire(self) -> bool:
        if sys.platform != "win32":
            self.acquired = True
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        self.handle = kernel32.CreateMutexW(None, False, APP_MUTEX_NAME)
        if not self.handle:
            self.acquired = False
            return False
        self.acquired = ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
        return self.acquired

    def notify_existing(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        hwnd = user32.FindWindowW(None, HOST_WINDOW_TITLE)
        if hwnd:
            user32.PostMessageW(hwnd, WM_APP_ACTIVATE_SETTINGS, 0, 0)

    def close(self) -> None:
        if self.handle:
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(self.handle)
            self.handle = None
