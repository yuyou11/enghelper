# 版本管理

仓库根目录的 **`version.json` 是唯一版本源**，构建脚本和发版脚本都从这里读：

```json
{
  "mobile": { "name": "2.2.6", "code": 65 },
  "desktop": { "name": "1.0.10" }
}
```

- `mobile.name`：手机端 versionName（`x.y.z`）
- `mobile.code`：手机端 versionCode，只增不减（Android 覆盖安装要求）
- `desktop.name`：桌面端版本号（DEB/RPM/Windows 共用）

不要直接改 `build_apk.sh`、README、spec、changelog 里的版本号——用
`scripts/release.py` 同步，避免各处漂移。

## 版本语义

| 级别 | 用于 | 例子 |
| --- | --- | --- |
| `patch` | 只修 bug，行为不变 | 2.2.6 → 2.2.7 |
| `minor` | 加功能 / 可见行为变化 | 2.2.7 → 2.3.0 |
| `major` | 数据格式或同步协议不兼容 | 2.3.0 → 3.0.0 |

## 日常开发：dev 通道（不升版本）

改完代码先出测试包，装自己手机上验证，**不碰 version.json**：

```bash
bash mobile/scripts/build_apk.sh --dev
# 产物：dist/EngHelper-2.2.6-dev.202612021930.apk
#       版本名带 -dev.<时间戳>，versionCode 仍是 65
```

dev 包和正式包签名相同、versionCode 不降，可以直接覆盖安装。
多个修复可以连续出 dev 包（`-dev.202612021930`、`-dev.202612022015`……），
不需要每个 bug 都发一个正式版本。

发版前跑一遍测试：

```bash
node mobile/scripts/mobile_sync_test.js      # 含“同步完成后状态必须静止”的回归断言
node mobile/scripts/mobile_checkin_test.js
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s desktop/tests
```

## 发版流程（批量）

1. 攒够要发的修复/功能，升版本并同步文档：

   ```bash
   python3 scripts/release.py bump mobile patch -m "修复同步页状态闪烁"
   ```

   这一步会：`version.json` → 2.2.7/66；README / mobile/README 里的 APK 文件名
   和版本号跟着改；生成 `docs/mobile-release-2.2.7.md` 骨架（补完变更内容和 sha256）。

2. 出正式包并记录 sha256：

   ```bash
   python3 scripts/release.py build mobile --variant both
   ```

3. 打 tag、提交：

   ```bash
   python3 scripts/release.py tag mobile
   git add -A && git commit -m "Release mobile 2.2.7"
   ```

## 桌面端

桌面端的版本号也要同步到 `__init__.py`、RPM spec（`Version` + `%changelog`）、
`packaging/changelog`、man page 和 Windows 的 `MyAppVersion`：

```bash
python3 scripts/release.py bump desktop patch -m "修复……"
bash desktop/scripts/build_deb.sh      # 或 build_rpm.sh
```

`release.py sync` 可以在不升版本的情况下，把各处已漂移的版本号拉回
`version.json` 的值（例如 Windows 安装脚本里过期的版本号）。

## 命令速查

```bash
python3 scripts/release.py status                 # 当前版本 / git 状态 / 最近产物
python3 scripts/release.py bump mobile patch      # 升版本并同步
python3 scripts/release.py bump mobile minor
python3 scripts/release.py bump desktop patch -m "说明"
python3 scripts/release.py sync [--dry-run]       # 只同步派生文件
python3 scripts/release.py build mobile --dev     # 测试包
python3 scripts/release.py build mobile --variant both
python3 scripts/release.py notes mobile -m "说明" # 生成发布说明骨架
python3 scripts/release.py tag mobile             # 打 v<version> tag
```

所有写文件的命令都支持 `--dry-run`，先看会改哪些文件再执行。
