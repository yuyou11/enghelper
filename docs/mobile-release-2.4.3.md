# EngHelper 手机版 2.4.3 更新说明

- 版本：**2.4.3（versionCode 71）**
- 学生版：`EngHelper-2.4.3.apk`（`com.enghelper.app`）
- 教师版：`EngHelper-Teacher-2.4.3.apk`（`com.enghelper.app.teacher`）
- 可直接覆盖安装 2.4.2，词库、设置、登录状态和打卡记录保留。

## 一、关于页：新增 ICP 备案信息

「设置 → 关于」新增 ICP 备案一行，显示 **浙ICP备2026111970号**，
点击可在浏览器打开工信部备案查询网站（https://beian.miit.gov.cn/）。

## 二、同步：只连接 `api.stushark.cn`

- 域名备案通过后，`api.stushark.cn` 的 TLS 1.2 / 1.3 连接均已稳定，
  不再需要回退到免 SNI 的 IP 地址；
- 移除同步失败时自动重试 `https://101.201.154.91` 的逻辑及同步页的「备用」提示；
- `network_security_config.xml` 与 APK 中不再包含旧 IP 域名和旧 CA 证书，
  客户端只信任 `api.stushark.cn` 的私有 CA；
- 网络不可用时直接提示失败，恢复后可在「设置 → 互联网数据同步」手动重试。

## 三、兼容性

- 词库存储格式、同步协议均未改动，与 2.4.2 及桌面端 1.1.3 互通，可覆盖安装。
- 教师版仍不包含打卡功能，包名独立，可与学生版同时安装。
- 最低 Android 10（API 29），arm64-v8a / x86_64。

## 包校验

| 包 | sha256 |
| --- | --- |
| 学生版 | `0fcdcfb2f828d6dbf2130649f58c630406130c26da71c4728f259a6ccce92366` |
| 教师版 | `78b61c056f76d96ab85f178aaae0397c076d8c3dfca0ead6ec64c1af59a5b90d` |
