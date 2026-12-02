# EngHelper 手机版 2.2.5 更新说明

- 版本：**2.2.5（versionCode 64）**
- 学生版：`EngHelper-2.2.5.apk`（`com.enghelper.app`）
- 教师版：`EngHelper-Teacher-2.2.5.apk`（`com.enghelper.app.teacher`）
- 可直接覆盖安装 2.2.4，词库、设置、打卡记录和登录状态保留。

## 一、修复：手机端同步在部分网络下一直失败

2.2.4 把同步地址固定成了 `https://api.stushark.cn`，不再回退。实测发现，
部分网络会按 SNI 重置未备案域名的 **TLS 1.2** 握手（TLS 1.3 与免 SNI 的裸 IP
不受影响），手机端因此只看到 `SocketException: Connection reset`，
打卡和词库都传不上去，而电脑端（TLS 1.3）一切正常。

2.2.5 的处理：

- 主地址仍是 `https://api.stushark.cn`；
- 网络层失败时自动重试一次免 SNI 的 `https://101.201.154.91`（同一台服务器、
  同一个数据库、同一个账号令牌），并在本次运行期间继续使用回退地址；
- 回退地址的旧 CA 已重新打包进 APK，并在 `network_security_config.xml` 中
  只对 `101.201.154.91` 放行；
- 电脑端桌面预览不会触发回退，避免开发预览误连生产 IP。

## 二、长期方案

`stushark.cn` 备案完成后，域名在运营商侧不再被重置，回退逻辑不会生效，
无需再改客户端。

## 包校验

| 包 | sha256 |
| --- | --- |
| 学生版 | `071ed738724f3a1a676796ba679d89c9ed01a1b0908ffda31457def7e485fe34` |
| 教师版 | `94fa16941526ece21c425e542688d05a42458b305c07942fb71fef71c6081b5b` |

签名与 2.2.4 相同（证书 SHA-256 `822f6bd8…ef63`），可直接覆盖安装。
