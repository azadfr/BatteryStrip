# v0.1.4（测试版）

- 包含 v0.1.3 的真实蓝牙连接过滤和主线程合并修复。
- 悬停气泡默认显示实际设备名称；使用 150ms Qt 光标位置检测替代全局鼠标钩子，保持点击穿透、默认固定气泡位置。
- 音频查询失败时清除旧百分比，显示连接状态未知；BLE 单独返回时不误清除音频。
- `--once`、`--diagnose` 与常驻程序统一失败状态处理。
- 无新增依赖；保留可选 EXE-only 更新包，Windows 实机待验证。

# 更新日志

## v0.1.5

- 设置中新增低电量黄字描边阈值，范围20%–100%，默认20%；配置加载和保存都会将低于20%的值钳制为20%。
- 保留低电量描边总开关，阈值修改即时写入 config.json 并即时生效。
- 增加 Bose QC35 / QuietComfort 35 / QC35 II 名称识别与规范化，沿用 Windows 经典蓝牙 HFP 电量属性，不使用厂商私有协议。
- 扩展 Bose QC35 Stereo 端点识别及 HFP 电量映射测试。

## 0.1.3 — 蓝牙连接状态与常驻更新（待 Windows 验证）

- 使用 Windows 原生 BluetoothFindFirstDevice / CfgMgr32 查询已连接经典蓝牙设备及 HFP 电量属性，按远端地址匹配，排除历史配对设备。
- 常驻、--once、--diagnose 统一使用新音频采集路径；诊断输出最终合并读数和耗时。
- 快慢采集结果明确通过 Qt 排队信号在主线程合并，避免覆盖音频读数；记录音频应用日志。
- 已连接但无电量显示电量未知；成功确认断开后清除旧读数，失败保留快照。BLE 音频电量仅用于已确认连接的同名设备。
- 增加可选 EXE-only 更新产物：仅当旧版 _internal 全部 SHA-256 一致时允许替换 EXE，否则下载完整 onedir。
- 保留 0.1.2 已实测的 ATK 鼠标采集及键盘识别，不增加依赖。原生蓝牙调用及 Windows 任务栏效果仍需实机验证。

## 0.1.2 — 实机诊断修复（待 Windows 验证）

- 通过 Windows HidD_GetPreparsedData / HidP_GetCaps 获取 NK 接收器真实报告长度；保留精确接口匹配和 64 字节校验。
- PnP 从三次枚举改为一次，后台 PowerShell 超时放宽至 30 秒；超时仅记简短日志。
- NK 鼠标连接方式标为无线接收器，不再把无电量读数误显示为有线 USB。
- --diagnose 增加版本、实际报告长度并保存 UTF-8 diagnose.txt；--once 在 PnP 失败时明确提示快照状态。
- Actions 分开上传两种构建产物，便于只下载 onedir 测试版。
- 仍需确认 Windows HID 报告长度、鼠标回复、实际耳机电量和性能；未验证充电状态。

## 0.1.1 — 设备兼容性修复（待 Windows 实机验证）

- 为 NK mouse NANO 接收器 `373B:1216` 增加严格匹配 `FF05:0001` / 64 字节输入输出报告的 ATK BITMOUSE 只读电量查询。
- 对 NK mouse NANO 复合 HID 设备进行接口分类，忽略其辅助键盘集合，避免将鼠标接收器误判为实体键盘。
- 增加 Windows Hands-Free AG/HF HFP 电量属性读取，覆盖 Windows 已能显示电量、但不暴露标准 BLE Battery Service 的蓝牙耳机。
- 改进 TWS / Hands-Free AudioEndpoint / MEDIA 类设备的耳机与麦克风识别。
- `--once` 增加当前 Windows HFP 电量读取；新增 `--diagnose` 输出 HID / PnP 诊断信息。
- 增加 ATK HID 回复解析、接收器接口分类和 Windows HFP 属性映射测试。
- 所有新硬件读取仍需在用户的 Windows 10 实机上确认；本版本源码测试不等于鼠标协议已在该台设备实测成功。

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
