from __future__ import annotations

APP_NAME = "电量托盘"
APP_MUTEX_NAME = r"Local\BatteryStrip.Singleton"
HOST_WINDOW_TITLE = "BatteryStrip.Host"
WM_APP_ACTIVATE_SETTINGS = 0x8000 + 0x351

ICON_PX = 18
PERCENT_FONT_PX = round(ICON_PX * 0.78)  # 14 px
DETAIL_FONT_PX = round(ICON_PX * 0.72)   # 13 px
ICON_TEXT_GAP = 4
ITEM_GAP = 15
LEFT_PADDING = 5
RIGHT_PADDING = 15

DEVICE_ORDER = ("mouse", "keyboard", "xbox", "ds5", "headset", "microphone")
DEVICE_LABELS = {
    "mouse": "鼠标",
    "keyboard": "键盘",
    "xbox": "Xbox 手柄",
    "ds5": "DS5 手柄",
    "headset": "耳机",
    "microphone": "麦克风",
}
DEVICE_SHORT_LABELS = {
    "mouse": "鼠标",
    "keyboard": "键盘",
    "xbox": "Xbox",
    "ds5": "DS5",
    "headset": "耳机",
    "microphone": "麦克风",
}

BATTERY_SERVICE_UUID = "0000180f-0000-1000-8000-00805f9b34fb"
BATTERY_LEVEL_UUID = "00002a19-0000-1000-8000-00805f9b34fb"

LOG_NAME = "电量托盘.log"
CONFIG_NAME = "config.json"
SNAPSHOT_NAME = "last_devices.json"
