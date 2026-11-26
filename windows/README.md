# EngHelper Windows 版

Windows 端**复用** `desktop/enghelper` 的全部实现（PyQt6 界面、ECDICT 查词、AI 翻译、本地 PP-OCR、词库、同步、管理员），
`windows/` 只放 Windows 需要的那一层：数据目录、任务栏身份、DPI 策略、窗口边框策略和打包脚本。
这样两个平台共用一份代码，修 bug 不会分叉成两份。

```
windows/
├── main.py                 入口：先做 Windows 初始化，再跑 desktop/enghelper 的主窗口
├── platform_win.py         平台层：路径/DPI/任务栏/边框策略
├── requirements.txt        运行时依赖（PyPI）
├── requirements-dev.txt    打包依赖（PyInstaller）
├── setup.ps1               一键装环境（venv + 依赖 + 恢复词典）
├── packaging/
│   ├── enghelper.spec      PyInstaller 构建描述（onedir）
│   ├── enghelper.iss       Inno Setup 安装包（可选）
│   └── make_icon.py        从 PNG 生成 .ico
└── scripts/
    ├── build_exe.ps1       出 exe / 出安装包
    └── ui_smoke.py         离屏冒烟测试 + 截图
```

## 0. 最省事：双击

| 双击 | 作用 |
| --- | --- |
| `windows\setup.cmd` | 首次准备（建 venv、装依赖、恢复词典）；要打包就先运行 `setup.cmd -Dev` |
| `windows\run.cmd` | 启动；优先用已构建的 exe，没有 exe 就用源码 |
| `windows\build.cmd` | 重新构建 `dist\windows\EngHelper\EngHelper.exe` |

桌面和开始菜单里已经有 **EngHelper** 快捷方式（指向打包好的 exe，无控制台窗口），直接双击即可。
想从任意目录启动，在 cmd 里输入：

```
E:\SharkData\projects\enhelper\windows\run.cmd
```

> 注意：这些是 `.cmd`，请在 **cmd / 双击** 里用，不要在 `#` 后面写注释——cmd 不认 `#`，
> 会报「'#' 不是内部或外部命令」。在 cmd 里注释用 `rem`。

## 1. 环境要求

| 项目 | 要求 | 本机已验证 |
| --- | --- | --- |
| 系统 | Windows 10 21H2+ / Windows 11，x64 | Windows（本机） |
| Python | 3.11 及以上，推荐 3.14（与 Fedora 环境一致） | 3.14.7 |
| Git | 任意 2.x | ✓ |
| 磁盘 | 源码 + venv + 构建缓存约 1.5 GB | — |
| 可选 | Inno Setup 6（只做安装包时需要） | 未装 |

实际装出来的版本（清华镜像）：PyQt6 6.12.1、numpy 2.5.5、onnxruntime 1.32.0、
Pillow 13.0.0、requests 2.34.2、PyInstaller 6.22.3。

## 2. 装 Python

```powershell
winget install -e --id Python.Python.3.14
```

或用 [python.org](https://www.python.org/downloads/windows/) 的安装包，安装时勾选 **Add python.exe to PATH**。

验证：

```powershell
python -V          # Python 3.14.7
```

> **不要用 `python3`**：Windows 自带的 `python3.exe` 是 Microsoft Store 的占位别名，运行会直接退出
> （本机实测：无输出、exit code 1）。仓库文档里写 `python3` 是 Linux 习惯；在 Windows 上请用
> `python` 或 `py -3.14`。

## 3. 取代码并恢复词典

```powershell
git clone https://gitee.com/yu-xinzhe-shark/enhelper.git
cd enhelper

python scripts\install_ecdict_db.py        # 33 MB xz -> 118 MB，771,045 条
python scripts\install_ecdict_db.py --check
```

词典是仓库里的压缩快照；**不要**用 `scripts/build_ecdict_db.py` 从 CSV 重建（只有 770,614 条且缺词书标签）。

## 4. 一键装依赖

```powershell
powershell -ExecutionPolicy Bypass -File windows\setup.ps1 -Dev
```

`setup.ps1` 依次做四件事：

1. 找 Python：`py -3.14` → `3.13` → `3.12` → `3.11` → `python`，要求 ≥ 3.11；
2. 建虚拟环境 `windows\.venv`（已存在则复用，`-Recreate` 重建）；
3. `pip install -r windows\requirements.txt`（`-Dev` 再加 PyInstaller），默认清华镜像；
4. 词典缺失时自动跑 `scripts/install_ecdict_db.py`，最后自检 import。

常用参数：

```powershell
-Dev           # 额外装 PyInstaller（要打包就必须加）
-Mirror ""     # 走官方 PyPI，不用清华镜像
-Recreate      # 删掉 windows\.venv 重装
-SkipDb        # 跳过词典恢复
-Python "C:\Python314\python.exe"   # 指定解释器
```

不脚本化、手工装也行：

```powershell
python -m venv windows\.venv
windows\.venv\Scripts\python.exe -m pip install -U pip
windows\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r windows\requirements.txt pyinstaller
```

## 5. 运行

```powershell
windows\.venv\Scripts\python.exe windows\main.py
```

首次启动会在项目根目录生成 `config.json`（权限规则见根目录 `README.md` 的「安全」一节）；
AI API Key 在「设置 → AI 服务」里填，也可以直接编辑 `config.json`。

窗口边框策略可切换（默认 `shadow`）：

| 值 | 效果 |
| --- | --- |
| `shadow`（默认） | DWM 原生阴影 + Windows 11 圆角，客户端铺满整个窗口 |
| `painted` | 应用自己画阴影（Linux 的回退方案），带 24/18/24/30 px 透明边 |
| `off` | 自绘 10 px 圆角、无阴影 |
| `native` | 完全用系统标题栏和系统阴影 |

```powershell
windows\.venv\Scripts\python.exe windows\main.py --frame native    # 系统标题栏
$env:ENGHELPER_WIN_FRAME = "painted"; windows\.venv\Scripts\python.exe windows\main.py
```

`shadow` 的原理见 [shadow_win.py](shadow_win.py)：Qt 的无边框窗口是 `WS_POPUP`，Windows 不给
popup 画阴影（这就是最开始"没有阴影"的原因）；把 `WS_THICKFRAME` 加回去，再用
`WM_NCCALCSIZE` 把客户区拉满整个窗口，DWM 就会按普通窗口画阴影和圆角，同时保留 Aero Snap、
Win+方向键和双击标题栏最大化。自检脚本：

```powershell
windows\.venv\Scripts\python.exe windows\scripts\shadow_check.py              # 截屏看阴影
windows\.venv\Scripts\python.exe windows\scripts\shadow_check.py --maximized  # 最大化不盖任务栏
```

## 6. 打包

```powershell
powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1            # 只要 exe
powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1 -Installer # exe + 安装包
```

- 产物：`dist\windows\EngHelper\EngHelper.exe`（onedir，词典和 OCR 模型在 `_internal\` 里；
  单文件模式每次启动都要解压 150 MB，不做）。整个目录约 **300 MB**：Qt 运行时 + numpy +
  onnxruntime + 118 MB 词典
- 装 Inno Setup 6 并加 `-Installer`：`dist\EngHelper-Setup-<version>.exe`，按用户安装
  （`PrivilegesRequired=lowest`），数据写 `%APPDATA%\EngHelper`
- 发布前升版本号：`desktop\enghelper\__init__.py`、`windows\packaging\enghelper.iss` 的
  `MyAppVersion`，以及 `desktop\packaging\` 下的 RPM/DEB 文件（`AGENTS.md` 的约定）

## 7. Windows 与 Linux 版的差异

| 方面 | Linux（desktop/） | Windows（windows/） |
| --- | --- | --- |
| 窗口阴影 | KWin 合成器 `KWindowShadow` | DWM 原生边框阴影：`WS_THICKFRAME` + `WM_NCCALCSIZE` 拉满客户区，圆角由 Windows 11 绘制 |
| 标题栏 | 标签行即标题栏 | 同左；拖拽走 Qt `startSystemMove`，缩放走 `startSystemResize` |
| 打包 | RPM / DEB | PyInstaller onedir + Inno Setup |
| 配置位置（打包后） | `~/.config/enghelper` + `/usr/share/enghelper` | `%APPDATA%\EngHelper\config.json` + `%LOCALAPPDATA%\EngHelper\data` |
| 配置位置（源码） | 仓库根 `config.json` / `data/` | 同左（两边共用工作树） |
| 字体 | Noto Sans CJK | 微软雅黑（样式表里已列出） |
| 高 DPI | Wayland/X11 缩放 | `PassThrough` 策略，125% 保持 1.25 不被凑整到 1.5 |

功能层面没有差异：查词、翻译、手写建库、词库、记词、打卡、账户、同步、管理员都走同一份代码。

## 8. 自检

```powershell
# 无窗口：建真实主窗口、渲染一帧、截图
windows\.venv\Scripts\python.exe windows\scripts\ui_smoke.py

# 真窗口：跑 0.7 秒后自动关闭
windows\.venv\Scripts\python.exe windows\scripts\ui_smoke.py --visible
```

输出：`windows\build\smoke.png`，以及版本、边框策略、标签页、查词结果、词库数、窗口尺寸。

桌面端原有测试（179 个）在 Windows 上现在**全部通过**：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
windows\.venv\Scripts\python.exe -m unittest discover -s desktop\tests
```

为了让它跑通，动了 `desktop/tests/` 里四处只影响测试的地方（业务代码没改）：

| 位置 | 原因 |
| --- | --- |
| `helpers.temp_dir()` | Windows 上 SQLite 文件未释放时 `TemporaryDirectory.cleanup()` 抛 `PermissionError`，改为忽略清理错误 |
| `test_account` / `test_config` / `test_sync` 的 `0o600` 断言 | Windows 没有 POSIX 权限位，只在 `os.name == "posix"` 时断言 |
| `test_config.test_paths_resolve_relative_to_project` | 用 `"/tmp/books"` 做绝对路径在 Windows 上不是绝对路径，改用平台临时目录 |
| `test_wordbook` 的 `read_text()` | 漏写 `encoding="utf-8"`，中文词库名在 GBK 代码页下读成乱码 |

## 9. 常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| `python3` 没反应、直接退出 | Store 别名，用 `python` 或 `py -3.14` |
| `ModuleNotFoundError: PyQt6` | 用了系统 Python；必须用 `windows\.venv\Scripts\python.exe` |
| pip 下载慢 / 超时 | 默认清华镜像；仍慢就换 `-Mirror ""` 或公司代理 |
| 控制台中文乱码 | PowerShell 代码页问题，`chcp 65001`；不影响界面 |
| 窗口阴影很淡 / 看不到 | Windows 11 的 DWM 阴影本来就浅，浅色壁纸上不明显；想更立体用 `--frame painted` |
| 本地 OCR 不可用 | 缺 `onnxruntime`；`pip install onnxruntime` 即可，其余功能不受影响 |
| 杀软报 PyInstaller 产物 | 未签名的自制 exe 常见误报，加白名单或后续做代码签名 |
| 打包后找不到词典 | `data\ecdict.db` 必须在构建前存在；`build_exe.ps1` 会自动恢复 |

## 10. 后续可做

- 安装包代码签名（避免 SmartScreen 提示）
- 任务栏跳转列表、开机自启
- 深浅色主题跟随系统（现在固定浅色）
