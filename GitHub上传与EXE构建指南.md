# GitHub 上传与 Windows EXE 构建指南

本项目包含 Windows GitHub Actions 工作流。把本目录中的**全部内容**上传到 GitHub 仓库根目录后，就可以在 GitHub 的 Windows runner 上构建 EXE。

## 一、下载与解压

1. 下载 `BatteryStrip-GitHub-Upload.zip`。
2. 在 Windows 上右键 ZIP，选择“全部解压”。
3. 解压后进入 `BatteryStrip-GitHub` 文件夹。这里应该直接看到 `main.py`、`battery_strip`、`BatteryStrip-onefile.spec`、`BatteryStrip-onedir.spec`、`build_windows.ps1` 等文件。
4. 特别确认存在隐藏目录 `.github\workflows\windows-build.yml`。它负责启动云端 Windows 构建。

## 二、在 GitHub 创建空仓库

1. 登录 https://github.com/ 。
2. 点击右上角 `+`，选择 `New repository`。
3. Repository name 填 `BatteryStrip`（也可以用其他名称）。
4. 建议选择 `Private`。GitHub Actions 对私有仓库也可运行，但会受账户可用 Actions 分钟数/额度限制。
5. **不要**勾选 `Add a README file`、`.gitignore` 或 License，因为项目文件已经包含这些内容。
6. 点击 `Create repository`。

## 三、用 GitHub Desktop 上传（推荐，能保留 .github 工作流目录）

1. 安装并打开 GitHub Desktop：https://desktop.github.com/ 。
2. 登录刚才使用的 GitHub 账号。
3. 选择 `File` → `Clone repository...`，在 `GitHub.com` 标签中找到刚创建的 `BatteryStrip` 仓库，选择一个本地位置并点击 `Clone`。
4. 在 GitHub Desktop 中选择 `Repository` → `Show in Explorer`，打开刚克隆的本地仓库文件夹。
5. 把解压后的 `BatteryStrip-GitHub` 文件夹**里面的全部内容**复制到这个本地仓库文件夹。不要把外层文件夹再套一层；仓库根目录应直接包含 `main.py`、`battery_strip\` 和 `.github\`。
6. Windows 资源管理器默认可能隐藏以点开头的目录。复制时请确保 `.github` 也被复制。可在资源管理器“查看”中勾选“隐藏的项目”；也可以用 PowerShell（将两个路径替换为你的实际路径）：

   ```powershell
   Copy-Item -Path "C:\路径\BatteryStrip-GitHub\*" -Destination "C:\路径\GitHub\BatteryStrip" -Recurse -Force
   ```

7. 回到 GitHub Desktop，确认变更列表中包含 `.github/workflows/windows-build.yml`、`main.py`、`battery_strip` 等文件。
8. 左下角 Summary 填 `Add BatteryStrip source and Windows build workflow`，点击 `Commit to main`。
9. 点击 `Push origin`，把文件上传到 GitHub。

## 四、在 GitHub Actions 生成 EXE

1. 打开 GitHub 网站上的 `BatteryStrip` 仓库。
2. 点击仓库上方的 `Actions`。
3. 左侧选择 `Windows EXE Build`。
4. 点击右侧 `Run workflow`，分支选 `main`，再次点击绿色的 `Run workflow`。
5. 等待工作流结束。成功时会显示绿色对勾；点进这次运行记录。
6. 在运行记录页面底部 `Artifacts` 区域下载 `BatteryStrip-Windows-x64`。
7. 解压下载的 artifact，里面应有：
   - `BatteryStrip-onefile.zip`：单文件版交付包，解压后运行 `BatteryStrip.exe`。
   - `BatteryStrip-onedir.zip`：onedir 版交付包，解压后运行目录中的 `BatteryStrip.exe`。

## 五、如果 Actions 没有运行或失败

- 如果仓库 `Actions` 页面提示需要启用工作流，点击启用。
- 如果左侧没有 `Windows EXE Build`，通常是 `.github/workflows/windows-build.yml` 没有放在仓库根目录下的正确路径。
- 如果构建失败，点开失败的 job，再展开第一个红色步骤，查看错误日志。把错误日志或截图发给我，我可以据此修改工程。
- 私有仓库的 Actions 额度可能有限；如果额度不足，可在 GitHub 账户的 Billing / Plans / Actions 中查看限制。

## 六、构建产物说明

本仓库工作流使用 `windows-latest`、Python 3.12 x64 和项目内的 `.build-venv`。依赖不会安装到系统 Python。工作流会运行单元测试，再分别构建 onefile 与 onedir，并上传两个 ZIP 作为 Actions artifact。

注意：构建成功只代表打包流程通过。真实设备电量、Windows 任务栏定位、蓝牙驱动、全屏识别和 CPU/内存指标仍需在目标 Windows 10 电脑上实机验收。不要把尚未通过实机验证的性能目标当成已测结果。
