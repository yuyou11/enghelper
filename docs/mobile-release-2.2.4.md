# EngHelper 手机版 2.2.4 更新说明

- 对比版本：2.2.2（versionCode 61）→ **2.2.4（versionCode 63）**
- 说明：2.2.3（62）是未分发的过渡构建，已作废；直接使用 2.2.4。
- 学生版：`dist/EngHelper-2.2.4.apk`（约 37 MB，Android 10+，`com.enghelper.app`）
- 教师版：`dist/EngHelper-Teacher-2.2.4.apk`（`com.enghelper.app.teacher`）
- 包校验：
  - 学生版 `sha256 906b7b4a3c504b8ac8917b3662e88e0220c7c2f945e53be3f60c2fe3899b82b4`
  - 教师版 `sha256 a7f800a044618aae63da3489beb76d19fc44cd50ab22fc13709397aae36fe72b`
- 日期：2026-12-01

一句话：**同步服务迁到 `api.stushark.cn`，`stushark.cn` 改为官网；旧版客户端继续用 IP 不受影响。**

---

## 一、同步地址改为 api 子域名

- 云端地址从 `101.201.154.91` / 过渡版的 `stushark.cn` 改为 `https://api.stushark.cn`。
- 设置 → 互联网数据同步的服务器标签、账户页说明同步更新。
- 服务器还是同一台、同一个数据库，账号和词库数据不迁移、不丢失。

## 二、证书分层

- **`api.stushark.cn`**：私有 CA `EngHelper Sync CA 2026` 签发的证书，APK 内置这张 CA。
- **`stushark.cn` / `www.stushark.cn`**：Let's Encrypt 公信证书，浏览器正常访问官网。
- **`101.201.154.91`**：保留旧证书，2.2.2 及更早的客户端继续走 IP，功能不变。

2.2.4 只连 `api.stushark.cn`，不再回退到 IP 或 apex；2.2.2 只连 IP，两者可以同时在线。

## 三、升级

```bash
adb install -r dist/EngHelper-2.2.4.apk
# 教师版
adb install -r dist/EngHelper-Teacher-2.2.4.apk
```

升级后首次打开「设置 → 账户」会自动走 `api.stushark.cn`；本机已保存的令牌和词库不需要重新登录或导入。
