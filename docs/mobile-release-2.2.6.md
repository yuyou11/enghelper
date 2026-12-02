# EngHelper 手机版 2.2.6 更新说明

- 版本：**2.2.6（versionCode 65）**
- 学生版：`EngHelper-2.2.6.apk`（`com.enghelper.app`）
- 教师版：`EngHelper-Teacher-2.2.6.apk`（`com.enghelper.app.teacher`）
- 可直接覆盖安装 2.2.5，数据全部保留。

## 修复：同步页状态在「正在检查云端改动…」和「已同步」之间反复闪

2.2.5 修好手机端连接之后，同步页的状态行大约每 1.5 秒就切换一次，`上次同步`
时间也一直在变。原因是一个一直存在的自触发循环：

- `syncCycle()` 拉取完会调用 `applySyncChanges()`，它需要保存 cursor / lastSync，
  于是调用 `persist()`；
- `persist()` 会顺手 `scheduleSyncUpload()`，而这时 `syncBusy` 还是 true，
  于是把 `syncAgain` 置位；
- 本轮结束后 `syncCycle()` 看到 `syncAgain`，50ms 后又跑一轮——又 persist、
  又置位……无限循环。

2.2.6 给 `persist()` 加了 `skipSyncUpload` 参数，同步引擎自己的两次写入
（`applySyncChanges()` 和 `syncPushNow()`）不再触发上传调度；用户编辑仍然照常
防抖上传。

顺带的效果：之前循环时每 1.5 秒就要把整份 state（几百 KB）写一次存储，
2.2.6 之后写盘回到正常节奏，省电也省存储。

## 说明

2.2.5 的网络回退（域名失败自动走免 SNI 的 `101.201.154.91`）保持不变。

## 包校验

| 包 | sha256 |
| --- | --- |
| 学生版 | `b12b78436b0d81fe2f8d859b068c60eae54967f9714cf22457abd810e0b14f1b` |
| 教师版 | `21ce3666b371f2fcaaca6651506aab73e14ce26949a813bc903e8612df5453e9` |

签名与 2.2.5 相同，可直接覆盖安装。
