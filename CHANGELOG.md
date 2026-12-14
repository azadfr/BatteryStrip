# 更新日志

## 0.1.0 — 2026-12-14

- 初始 Windows 10 / PySide6 实现。
- 增加透明置顶、无焦点、鼠标点击穿透的任务栏 overlay。
- 增加六种设备剪影、低电量静态颜色、全局鼠标钩子气泡。
- 增加六行设备开关和 ↑ / ↓ 排序设置。
- 增加快速 HID/XInput worker、独立 PnP/BLE 慢速 worker、2 秒 HID 缓存。
- 增加全屏/空闲暂停、快照优先绘制、原子 config 写入。
- 增加双入口用户级自启、单实例互斥量和命令行参数。
- 增加 PyInstaller onefile / onedir spec、PowerShell 构建脚本和 Windows Actions 工作流。
- 设备电量仅使用可读取的标准接口；不添加罗技、耳机音效模式或厂商私有通道支持。

## 已知待 Windows 实机验收

- DPI 缩放下的任务栏坐标、不同任务栏位置和多显示器边界。
- 各厂商 BLE Battery Service 兼容性与 Windows BLE 连接策略。
- DualSense HID 在不同驱动/游戏占用状态下的报告读取权限。
- 启动速度、常驻 CPU 和内存的实测值。
