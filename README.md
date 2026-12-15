# 电量托盘（Windows 10）

![界面预览](preview.png)

[查看透明条子局部预览](preview-strip.png)（示意图，非 Windows 实机截图）

一个常驻在 Windows 任务栏通知区域左侧的轻量设备电量条。显示窗口是独立的透明 overlay，不向 Explorer 注册托盘图标槽位；程序本身只创建一个控制用通知区图标，用来打开设置和退出。

> 当前交付状态：源码、配置模板、PyInstaller 单文件/onedir spec、Windows 构建脚本、CI 工作流、文档和预览图已包含。此项目是在 Linux 环境生成的，不能在此处产出可运行的 Windows PE EXE；请在 Windows 10/11 x64 或 GitHub Actions 的 Windows runner 上执行 `build_windows.ps1`。不会把 Linux ELF 改名为 `.exe`。

## 功能

- 六个独立设备槽位：鼠标、键盘、Xbox、DS5、耳机、麦克风。Xbox 和 DS5 是完全独立的开关。
- 透明、置顶、无焦点、鼠标点击穿透；定位在主屏 `TrayNotifyWnd` 左侧，不占用 Explorer 的托盘图标槽位。
- 每项为白色 18px 剪影图标 + 14px Bold 百分比；图标/文字间距 4px，项间距 15px，左边距 5px、右边距 15px。
- 电量颜色静态绘制：低于用户设置阈值（20–100%，默认20%）时黄色并描边；20–50% 橙色；其余白色。不闪烁，不为低电量高亮创建定时器。
- 鼠标悬停时在对应项上方显示气泡；默认固定在整项中央，不跟随光标。跨项时立即切换文本。屏幕边缘自动调整位置。
- 气泡跟随鼠标、补充说明、鼠标/键盘独立的上次读数时间开关均默认关闭。
- 全屏前台窗口时隐藏 overlay 并暂停新一轮采集；退出全屏立即补读。Explorer 桌面、任务栏、开始菜单和任务视图进程被排除。
- 空闲超过 5 分钟时跳过采集；重新活动后立即补读。
- 快速采集与慢速 PnP/Bluetooth GATT 采集分离；慢速任务在独立 QThread 中运行，不阻塞快速采集和 UI。HID 枚举结果缓存 2 秒。
- 首次绘制优先读取 `last_devices.json` 快照，再异步更新硬件数据。
- 六行设备设置支持独立勾选和 ↑ / ↓ 排序；刷新间隔 10–300 秒，默认 60 秒。
- 所有设置立即写入程序目录的 `config.json`。
- 开机自启同时设置用户 Startup 文件夹快捷方式和 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，两者都带 `--silent`。单实例互斥量在创建 QApplication 前检查，避免双入口重复启动和第二次闪窗。
- 命令行：`--silent`、`--once`、`--snap <png>`、`--no-activate`、`--settings`。
- 日志 `电量托盘.log`、配置 `config.json`、快照 `last_devices.json` 都位于 EXE 同目录；源码运行时则位于项目根目录。
- 不需要管理员权限；不修改系统级注册表，不安装驱动。

## 设备数据来源与边界

| 设备 | 连接状态 | 电量来源 | 说明 |
|---|---|---|---|
| 鼠标 / 键盘 | HID 枚举 | 标准 BLE Battery Service（0x180F / 0x2A19）；已验证型号的只读厂商 HID 电量查询 | NK mouse NANO `373B:1216` 仅在唯一 `FF05:0001`、输入/输出报告均为 64 字节时使用 ATK BITMOUSE 电量查询；其他未知设备不发送厂商命令。鼠标接收器的辅助键盘接口不会被误判为独立键盘。 |
| Xbox | XInput | XInput 电池等级 | XInput 只返回 EMPTY / LOW / MEDIUM / FULL 四档范围，不是精确百分比；条子用区间中点显示 `≈`，补充说明会注明估算。USB 有线控制器显示 USB。 |
| DS5 | Sony DualSense HID | 输入报告状态字节 | 使用只读 HID 输入报告；按设备报告的 10% 档位中点换算并标记 `≈`。蓝牙 HID 访问受驱动/其他程序占用情况影响。 |
| 耳机 / 麦克风 | Windows 经典蓝牙连接状态、AudioEndpoint / MEDIA / PnP | Windows Hands-Free HFP 电量属性 `{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2`；标准 BLE Battery Service 作为补充 | HFP 电量属性位于 Hands-Free AG/HF PnP 节点，不一定在主蓝牙节点或 AudioEndpoint 上。此属性不提供充电状态。支持 vivo TWS 3、Bose QC35 / QuietComfort 35 等暴露标准 Windows HFP 电量属性的耳机；TWS / Hands-Free Audio 端点可分别识别耳机和麦克风。 |

**明确不支持**：罗技设备；耳机音效模式读取；任何依赖厂商私有/独占通道的假电量实现。不会添加音效模式开关，也不会把耳机模式写成可读状态。

> 电量百分比是否可读取决于设备固件、Windows 驱动、连接类型和 BLE GATT 服务是否可访问。Windows HID 没有覆盖所有品牌外设的统一精确电量接口。未暴露电量的设备会显示 `USB` 或 `电量未知`，不会用上一次其他设备的值冒充。

## 运行

推荐把程序解压到当前用户可写的目录（例如下载或文档目录），使用普通用户权限运行。推荐使用 onedir 版，启动时无需先解压 onefile 临时目录：

1. 解压 `BatteryStrip-onedir.zip`。
2. 双击 `BatteryStrip.exe`，无需管理员权限。
3. 通知区只出现一个程序控制图标；右键选择“设置”可调整设备开关、顺序和刷新间隔。
4. 关闭设置窗口不会退出程序；通知区菜单中选择“退出”才会结束。

也可以双击单文件版 `BatteryStrip.exe`。onefile 首次启动通常比 onedir 多一步解压，不能承诺 600ms 启动目标。

## 命令行

```powershell
# 静默启动
BatteryStrip.exe --silent

# 打印六类读数并退出（包括当前 Windows HFP 电量属性）
BatteryStrip.exe --once

# 输出 HID 接口与 Windows HFP 电量诊断信息
BatteryStrip.exe --diagnose

# 将当前快照绘制为透明 PNG
BatteryStrip.exe --snap .\strip.png

# 已有实例时不唤起设置窗口
BatteryStrip.exe --no-activate

# 启动后打开设置
BatteryStrip.exe --settings
```

`--once` 输出六类状态；它会执行快速 HID/XInput 读取，并额外查询 Windows AudioEndpoint/HFP PnP 属性。标准 BLE GATT 仍由常驻程序的慢速后台 worker 负责。`--diagnose` 输出 HID VID/PID、Usage Page/Usage、报告长度和 Windows HFP 电量节点，适合反馈硬件兼容性问题。

## 本地构建 Windows EXE

要求 Windows 10/11 x64、Python 3.12 x64。构建依赖只安装在项目内的 `.build-venv`，不污染系统 Python。

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\build_windows.ps1
```

构建产物：

- `dist\onefile\BatteryStrip.exe`
- `dist\onedir\BatteryStrip\BatteryStrip.exe`
- `release\BatteryStrip-onefile.zip`
- `release\BatteryStrip-onedir.zip`

spec 文件：`BatteryStrip-onefile.spec`、`BatteryStrip-onedir.spec`。也可以推送到 GitHub 仓库，在 Actions 中运行 `Windows EXE Build` 工作流并下载构建 ZIP。

## 目录中的运行时文件

```text
BatteryStrip.exe
config.json
last_devices.json
电量托盘.log
```

配置缺失时从内置默认值初始化。修改配置建议通过设置窗口完成；程序写文件使用临时文件 + 原子替换。

## 性能说明

- UI 常驻不做轮询式鼠标跟随；默认气泡固定到槽位。鼠标移动由 `WH_MOUSE_LL` 钩子事件驱动。
- 主刷新时钟为 500ms，仅用于检查全屏/空闲状态和是否到刷新周期；采集间隔按设置值执行。
- HID 枚举缓存 2 秒；Xbox XInput 与 HID 快速读取在独立快速 worker 中。
- PnP PowerShell 查询和 BLE 扫描/GATT 读取位于另一个后台 worker。主线程不等待该 worker。
- NK mouse NANO `373B:1216` 的 ATK BITMOUSE 查询仅针对唯一 `FF05:0001`、64 字节输入/输出集合发送只读电量命令；不发送 DPI、灯光、配对、设置、复位或固件命令。鼠标休眠或接口被其他程序占用时可能暂时没有新回复。
- Windows HFP 电量属性在后台 PnP worker 中读取；`--once` / `--diagnose` 是用户主动调用的命令行诊断模式。
- 快照先画保证启动时有上次读数；新设备第一次慢速 GATT 读取可能超过 2 秒，不能对所有蓝牙设备承诺 2 秒内齐全。
- 0.2% CPU、60–70MB 内存和 600ms 首次显示是目标值，不是当前 Linux 环境下的实测数据。需要在目标 Windows 机器上用任务管理器/Process Explorer 验收；onefile 启动时间尤其受磁盘和杀毒软件影响。

## 测试

```powershell
.build-venv\Scripts\python.exe -m unittest discover -s tests -v
```

当前环境无法替代真实 Windows 外设、全屏窗口、任务栏 DPI、蓝牙栈和自启双入口测试。请按 `使用说明.md` 中的验收清单在 Windows 上验证。


## 多蓝牙耳机与 Windows 默认播放设备（v0.1.7）

当两台或更多蓝牙耳机同时连接，耳机槽位显示 Windows 任务栏音量菜单当前选择的默认播放设备（Core Audio eRender/eConsole）。优先按实际 PnP 父节点的蓝牙地址、设备容器 ID 匹配；必要时使用唯一的实际播放端点/配置文件名称匹配。若切换到非耳机输出或无法确认匹配，显示 `--`；如果已匹配但系统没有电量，则显示电量未知。只连接一台蓝牙耳机时保持旧版的显示行为，麦克风槽位独立。

音频由独立后台工作线程负责，每 2 秒轻量检查默认播放端点 ID，变化时触发重读；常规电量刷新仍按配置间隔执行。全屏或空闲暂停规则仍生效。无需安装额外依赖；切换耗时和 CPU 占用待 Windows 实机测量。`--diagnose` 中的 Windows default output 和 Final merged readings 可用于验证当前耳机及读数。


## RK R75 Pro 键盘（候选兼容，待实机验证）

- 有线连接：正常显示 USB，不从旧无线快照继承电量。
- 2.4G：仅在已知 RK 接收器签名、唯一 FF60:0061 数据接口和双向 33 字节报告符合时，发送 SONiX 只读电量查询。E487 还需精确 RK2.4G Dongle 产品名称及 MI_01；不会访问 DFU 接口或有线 VIA 配置接口。无有效电量回复时不伪造百分比，充电状态未知。
- 蓝牙：识别 R75Pro 等名称，通过标准 BLE 电量服务读取；只有匹配本机已连接的蓝牙键盘才合并电量。实际是否暴露 BAS 需验证。
- 详细边界、引用及验收方法见 `v0.1.7更新说明.md`。若读不到，先提供 `--diagnose` 输出，而不是盲目探测其他厂商命令。
