from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"


@dataclass(slots=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(slots=True)
class TaskbarLayout:
    x: int
    y: int
    height: int
    screen: Rect
    taskbar: Rect


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT),
                    ("rcWork", _RECT), ("dwFlags", wintypes.DWORD)]

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
    user32.GetLastInputInfo.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    try:
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
    except AttributeError:
        pass
    kernel32.GetTickCount.restype = wintypes.DWORD
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                    wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    MONITOR_DEFAULTTONEAREST = 0x00000002
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000
    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        _GetWindowLongPtr = user32.GetWindowLongPtrW
        _SetWindowLongPtr = user32.SetWindowLongPtrW
        _GetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int]
        _GetWindowLongPtr.restype = ctypes.c_ssize_t
        _SetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        _SetWindowLongPtr.restype = ctypes.c_ssize_t
    else:
        _GetWindowLongPtr = user32.GetWindowLongW
        _SetWindowLongPtr = user32.SetWindowLongW
        _GetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int]
        _GetWindowLongPtr.restype = wintypes.LONG
        _SetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        _SetWindowLongPtr.restype = wintypes.LONG

    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL


def _rect_from_native(rect) -> Rect:
    return Rect(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def set_process_dpi_awareness() -> None:
    """Use per-monitor-v2 awareness so HWND and mouse-hook coordinates are physical."""
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _taskbar_scale(taskbar_hwnd: int | None) -> float:
    if not IS_WINDOWS or not taskbar_hwnd:
        return 1.0
    try:
        dpi = int(user32.GetDpiForWindow(taskbar_hwnd))
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def physical_to_logical(x: int, y: int) -> tuple[int, int]:
    if not IS_WINDOWS:
        return int(x), int(y)
    hwnd = user32.FindWindowW("Shell_TrayWnd", None)
    scale = _taskbar_scale(hwnd)
    return int(round(x / scale)), int(round(y / scale))


def get_last_input_idle_seconds() -> float:
    if not IS_WINDOWS:
        return 0.0
    info = _LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    elapsed_ms = (int(kernel32.GetTickCount()) - int(info.dwTime)) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def _process_name_for_window(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def is_fullscreen_foreground() -> bool:
    """Detect a foreground window covering its monitor; ignore Explorer shell surfaces."""
    if not IS_WINDOWS:
        return False
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    process_name = _process_name_for_window(hwnd)
    shell_processes = {
        "explorer.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
        "searchhost.exe", "searchapp.exe", "textinputhost.exe", "lockapp.exe",
    }
    if process_name in shell_processes:
        return False
    rect = _RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not monitor:
        return False
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    m = info.rcMonitor
    # Allow a small border tolerance for DWM frame rounding.
    return (rect.left <= m.left + 3 and rect.top <= m.top + 3 and
            rect.right >= m.right - 3 and rect.bottom >= m.bottom - 3)


def get_cursor_position() -> tuple[int, int] | None:
    if not IS_WINDOWS:
        return None
    point = _POINT()
    if user32.GetCursorPos(ctypes.byref(point)):
        return int(point.x), int(point.y)
    return None


def get_taskbar_layout(window_width: int) -> TaskbarLayout:
    """Find the primary taskbar's notification area and reserve no shell slot.

    The Win32 rectangles are physical pixels; Qt widget geometry is expressed in
    device-independent pixels. Convert using the taskbar's per-monitor DPI.
    """
    if not IS_WINDOWS:
        return TaskbarLayout(0, 0, 40, Rect(0, 0, 1920, 1080), Rect(0, 1040, 1920, 1080))

    taskbar_hwnd = user32.FindWindowW("Shell_TrayWnd", None)
    scale = _taskbar_scale(taskbar_hwnd)
    taskbar_rect_native = _RECT()
    if taskbar_hwnd and user32.GetWindowRect(taskbar_hwnd, ctypes.byref(taskbar_rect_native)):
        taskbar_rect_physical = _rect_from_native(taskbar_rect_native)
    else:
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        taskbar_rect_physical = Rect(0, sh - 40, sw, sh)

    tray_hwnd = user32.FindWindowExW(taskbar_hwnd, 0, "TrayNotifyWnd", None) if taskbar_hwnd else 0
    tray_rect_native = _RECT()
    if tray_hwnd and user32.GetWindowRect(tray_hwnd, ctypes.byref(tray_rect_native)):
        tray_rect_physical = _rect_from_native(tray_rect_native)
        anchor_left = tray_rect_physical.left
    else:
        anchor_left = taskbar_rect_physical.right - int(240 * scale)

    screen_physical = Rect(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    monitor = user32.MonitorFromWindow(taskbar_hwnd, MONITOR_DEFAULTTONEAREST) if taskbar_hwnd else 0
    if monitor:
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            screen_physical = _rect_from_native(info.rcMonitor)

    height = max(28, int(round(taskbar_rect_physical.height / scale)))
    physical_width = int(round(window_width * scale))
    x = int(round((anchor_left - physical_width) / scale))
    y = int(round(taskbar_rect_physical.top / scale))
    screen = Rect(int(round(screen_physical.left / scale)), int(round(screen_physical.top / scale)),
                  int(round(screen_physical.right / scale)), int(round(screen_physical.bottom / scale)))
    taskbar = Rect(int(round(taskbar_rect_physical.left / scale)), int(round(taskbar_rect_physical.top / scale)),
                   int(round(taskbar_rect_physical.right / scale)), int(round(taskbar_rect_physical.bottom / scale)))
    x = max(screen.left + 2, x)
    return TaskbarLayout(x=x, y=y, height=height, screen=screen, taskbar=taskbar)


def set_clickthrough_topmost(hwnd: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    style = int(_GetWindowLongPtr(wintypes.HWND(hwnd), GWL_EXSTYLE))
    style |= WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    _SetWindowLongPtr(wintypes.HWND(hwnd), GWL_EXSTYLE, style)
    user32.SetWindowPos(wintypes.HWND(hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def set_topmost(hwnd: int) -> None:
    if IS_WINDOWS and hwnd:
        user32.SetWindowPos(wintypes.HWND(hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
