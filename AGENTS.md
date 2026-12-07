# EngHelper 开发约定

仓库是一个 git 仓库，按端分目录：

- `desktop/` 电脑端（PyQt6）
- `windows/` Windows 端（复用 `desktop/enghelper`，见 `windows/README.md`）
- `mobile/` 手机端（Android WebView + 原生桥）
- `server/` 同步服务端
- `data/`、`docs/`、`scripts/` 共享数据、文档与数据管线

## 默认构建桌面安装包（按发行版）

桌面端（`desktop/`）改动完成后，用 `python3 scripts/release.py bump desktop patch -m "一句话说明"`
升版本：它会更新根目录 `version.json`（唯一版本源）并同步 `desktop/enghelper/__init__.py`、
RPM spec（`Version` 与 `%changelog`）、`desktop/packaging/changelog`、`enghelper.1`
和 Windows 的 `MyAppVersion`。

然后按当前 Linux 发行版出包，不要强行跨格式打包：

- **Fedora / RHEL**：运行 `bash desktop/scripts/build_rpm.sh`，产物在
  `dist/enghelper-<version>-1.fc45.x86_64.rpm`；安装命令为
  `sudo dnf upgrade ./dist/enghelper-<version>-1.fc45.x86_64.rpm`。
- **Debian / Ubuntu**：运行 `bash desktop/scripts/build_deb.sh`，产物在
  `dist/enghelper_<version>_all.deb`；安装命令为
  `sudo apt install ./dist/enghelper_<version>_all.deb`。
- 构建机没装对应工具时（例如 Ubuntu 没有 `rpmbuild`），按当前系统能出的格式出包，
  不要为了跨格式临时改系统。

手机端日常改动先用 `bash mobile/scripts/build_apk.sh --dev` 出测试包自测（版本名带
`-dev.<时间戳>`，不升版本）；发版时 `python3 scripts/release.py bump mobile patch`
再 `python3 scripts/release.py build mobile`。完整流程见 `docs/versioning.md`。

Windows 端改动后用 `powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1` 出
`dist\windows\EngHelper\EngHelper.exe`；首次准备环境见 `windows/README.md`（或 `windows\setup.ps1 -Dev`）。
`windows/` 只是平台层，业务代码仍改 `desktop/enghelper`，两端共用。

## 首次拉取

恢复词库（仓库内置 33 MB 压缩快照）：

```bash
python3 scripts/install_ecdict_db.py          # 恢复 data/ecdict.db（771,045 条）并生成 data/fuzzy.bin
python3 scripts/install_ecdict_db.py --check  # 校验数据库与模糊索引
```

不要用 `scripts/build_ecdict_db.py` 从 CSV 重建替代：只有 770,614 条且缺词书标签。

## 测试

`QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s desktop/tests`
（需要 `data/ecdict.db`）。

手机端：

```bash
node mobile/scripts/mobile_sync_test.js
node mobile/scripts/mobile_checkin_test.js
node mobile/scripts/mobile_state_test.js     # 词库存储 v2：迁移/去重/索引/aux 拆分
node mobile/scripts/mobile_phrase_test.js    # OCR 词组候选（缺 phrases.json 时跳过）
node mobile/scripts/mobile_fuzzy_test.js     # 查词模糊匹配（缺 fuzzy.bin 时跳过）
node mobile/scripts/mobile_ocr_fuzzy_test.js # OCR 形近替换 + 模糊匹配
```

## 构建临时目录

`desktop/scripts/build_rpm.sh` 把 rpmbuild 的临时目录放在
`desktop/build/rpm/tmp`，`desktop/scripts/build_deb.sh` 把暂存树放在
`desktop/build/deb`；两者都不写用户目录，沙箱内也能直接构建。

## 密钥与密码

**永远不要提交** SSH 私钥、签名密钥、口令或包含密钥的配置：

- 签名材料在 `mobile/keystore/`（已忽略）
- 本机配置 `config.json`（含 AI API Key，已忽略）
- `.gitignore` 已覆盖 `*.pem`、`*.key`、`id_rsa*`、`*.jks`、`*.p12`、`.env`
