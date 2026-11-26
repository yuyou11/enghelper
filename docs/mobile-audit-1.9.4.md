# EngHelper 手机版缺陷审计与修复记录（1.9.3 → 1.9.4）

- 审计日期：2026-11-21
- 范围：`mobile/www/app.js`（6,224 行）、`index.html`、`style.css`、`bridge-mock.js`、
  `mobile/android/src/com/enghelper/app/*.java`（3 个文件）、`AndroidManifest.xml`、
  `res/xml/network_security_config.xml`
- 方法：全量通读 + 静态分析 + JS↔Java 桥契约逐项比对 + 无头 Chromium 动态复现 +
  现有 UI 回归
- 结论：**P0 3 项、P1 15 项、P2 8 项、P3 15 项，共 41 项，已在 1.9.4 全部修复**

**证据等级说明**

- `已复现`：在无头 Chromium + `bridge-mock.js` 上跑出了可观察结果；
- `已验证代码`：逐行核对确认，但触发依赖特定条件（断网、越权、超大数据等）；
- `待真机`：依赖 Android 真机/ROM 行为，桌面环境无法确认。

> 审计行号对应 1.9.3（提交 `406b37a` 之后）。下面的「修复状态」记录 1.9.4 的实际改动。

## 修复状态（1.9.4）

| 编号 | 修复方式 | 验证 |
|---|---|---|
| P0-1 | `loadData()` 读失败改为抛异常；`boot()` 停止启动并保留原文件，提供「从备份恢复 / 重置」；保存时轮转 `enghelper.json.bak` | 损坏场景复现：文件原样保留 + 恢复面板出现 |
| P0-2 | `persist()` 检查 `saveData` 布尔返回值并提示；切后台/`pagehide` 强制落盘 | 代码审查 + 回归 |
| P0-3 | 载入时过滤非法 `books/entries`、归一化 `word` 与时间戳 | 代码审查 |
| P1-1 | 相机回调按发起 id 回传，`onSaveInstanceState` 恢复；JS 90s 超时 | 代码审查 + 回归 |
| P1-2 | 本地 OCR 120s 超时并清理 pending | 回归脚本 |
| P1-3 | 导出互斥、5 分钟超时；原生空内容判失败 | 回归脚本 |
| P1-4 | 导入按小写去重、过滤空词、上限 5 万、时间戳归一 | 回归脚本（3 词去重） |
| P1-5 | 只标记真正加入/已存在的候选，未勾选保持「新词」 | 回归脚本 |
| P1-6 | 切方向清空旧译文与候选 | 回归脚本 |
| P1-7 | `syncHttp` 统一处理 401，自动登出并提示 | 代码审查 |
| P1-8 | 退出清空 `account`；仅同账号迁移头像/创建时间 | 代码审查 |
| P1-9 | 同步改名冲突自动加序号 | 代码审查 |
| P1-10 | 推送按 4,000 条分批 | 代码审查 |
| P1-11 | 词典分页达上限时保留 `since`，下次续传 | 代码审查 |
| P1-12 | 删除当前词库后回到书架并清筛选 | 代码审查 |
| P1-13 | 「清空」同时清译文、候选与计数 | 回归脚本 |
| P1-14 | `boot()` 成功后移除 `#fatalBox` | 代码审查 |
| P1-15 | 同步进行中置 `syncAgain`，结束后立即补传 | 代码审查 |
| P2-1 | 调试开关仅 `debuggable` 构建开启；`usesCleartextTraffic=false` | 构建产物核对 |
| P2-2 | 自签 CA 收窄为仅 `101.201.154.91` 域 | 构建产物核对 |
| P2-3 | 相机解码/旋转/压缩移到后台线程，捕获 `Throwable` 并回收位图 | 编译 + 代码审查 |
| P2-4 | 导出状态丢失时报错，不再写出 0 字节文件 | 代码审查 |
| P2-5 | MediaStore 插入加异常保护 | 代码审查 |
| P2-6 | 导出写盘移到后台线程；输出流为空报错 | 代码审查 |
| P2-7 | `onDestroy` 按顺序停止 WebView、移除接口并清理回调 | 代码审查 |
| P2-8 | 新增 `onRenderProcessGone`，渲染进程崩溃后自动重建 | 代码审查 |
| P3 | 大小写匹配、时间戳归一、墓碑上限、导出文件名、复制反馈、调试接口仅 HTTP、LRU、空识别提示、选图提示等 | 回归 + 代码审查 |

**额外修复**：`stripTranslationLabel` 处理 `**译文：**` 形式；`extractWords` 拆分连字符词并去所有格；保存设置时合并且清理百度 token 缓存；`Recite.showPos` 持久化；`onBackPressed` 在页面未加载完成时不再退出；API 29 的 IME inset 误判。

**仍需真机确认**：API 29 键盘 inset 的像素表现、各家 ROM 的文件选择器 MIME、SAF 二进制写入、相机 OOM 概率。修复已包含在 `dist/EngHelper-1.9.4.apk`（versionCode 43），建议安装后重点回归拍照、识别、导入和导出。

---

---

## P0 数据丢失

### P0-1. 状态文件损坏时被静默清空并覆盖，词库永久丢失（已复现）

**位置**：`app.js:405-417`、`app.js:434-437`、`app.js:453`；`WebBridge.java:68-79`

```js
// app.js
raw = await Bridge.loadData();            // 读失败同样只得到 ""
...
} catch (error) {
  console.warn("state json invalid", error);   // 解析失败只打日志
}
...
if (!state.books.length) state.books.push(createBook("默认词库"));
persist();                                     // 120ms 后覆盖原文件
```

```java
// WebBridge.java
public String loadData() {
    ...
    } catch (Exception error) {
        Log.w(TAG, "loadData failed", error);
        return "";                     // 与"没有数据"不可区分
    }
}
```

**触发**：`enghelper.json` 被写坏、超过 32 MB（`WebBridge.java:74` 的读取上限）、
或私有目录读取失败。

**复现**：`.cache/repro_corrupt.js` 把合法状态改成非法 JSON 后重开应用：

```
corrupt payload survived: false
overwritten with blank state: true
```

**影响**：词库、账户缓存、全部设置一次性丢失，且无任何提示、无备份可恢复。

**建议**：区分“无文件 / 读失败”；解析失败时不 `persist()`，把坏文件另存为
`enghelper.json.corrupt-<时间>` 并提示用户；每次保存保留上一版 `.bak`。

---

### P0-2. 保存失败被静默忽略（已验证代码）

**位置**：`WebBridge.java:82-94`；`app.js:457-466`

```java
catch (Exception error) { return false; }
return temporary.renameTo(target);      // 失败也只返回 false
```

```js
await Bridge.saveData(JSON.stringify(state));   // 返回值不看
} catch (error) { console.warn("save failed", error); }   // 原生从不抛异常
```

**触发**：磁盘满、`files` 目录不可写、`renameTo` 失败。

**影响**：加词、标记掌握、改设置都显示成功，重启后全部回滚，用户无从察觉。

---

### P0-3. 状态形状不校验，一条脏记录导致启动崩溃且无法自愈（已验证代码）

**位置**：`app.js:439-447`（归一化循环在 `try` 之外）；受影响的下游：
`app.js:1265-1269`（`bookHasWord`）、`app.js:4287-4316`（`renderLibrary`）、`app.js:318`（`showFatal`）

```js
for (const book of state.books) {
  if (!Array.isArray(book.entries)) book.entries = [];   // book 为 null → TypeError
  for (const entry of book.entries) {
    if (!entry.updated_at) entry.updated_at = entry.added_at || now();  // entry 为 null → TypeError
```

`loadState()` 抛错后进入 `boot()` 的 catch → `showFatal()` 全屏错误层，
只有「重新加载」按钮；重载读到同一份坏数据会再次崩溃，**应用内没有任何重置入口**。

**触发**：`books` 出现 `null`/数字，`entries` 出现 `null`/字符串/缺 `word` 的对象
（手工编辑、旧版本写入、第三方工具改文件）。

**可达性**：当前 App 自身的写入路径不会产生这种形状（导入会 `String()` 归一化），
属于“一旦出现就打不开”的脆弱点，优先级低于 P0-1/2。

**建议**：归一化循环加 `if (!book || typeof book !== "object") continue;` 与
`if (!entry || typeof entry !== "object" || !entry.word) continue;`；
`showFatal` 增加「重置本地数据（先导出坏文件）」入口。

---

## P1 功能错误

### P1-1. 拍照回调不按 id 对应，双击拍照会丢结果并永久挂起（已验证代码）

**位置**：`app.js:2289-2305`（`photoPending` 无超时）、`WebBridge.java:36,275-290`
（`pendingPhotoId` 单例）、`MainActivity.java:246-249`（回调用全局字段而非发起时的 id）

**触发**：连点两次「拍照」；或相机页打开期间 Activity 被回收/进程被杀。

**影响**：第一次拍照的 Promise 永不 settle，界面卡在「处理中」，只能杀进程；
第二次可能拿到第一次的结果。进程重建后 `__photoDone("")` 被 JS 忽略，同样挂起。

**建议**：原生把 id 贯穿到 `handleCameraResult`；JS 给 `capturePhoto` 加 60s 超时并清理 pending。

### P1-2. 本地 OCR 无超时、无取消通道，识别页永久转圈（已复现）

**位置**：`app.js:2321-2352`（`localOcr` 只有 `set`，没有 `setTimeout`）、
`app.js:2571-2627`（串行等待）、`WebBridge.java:336-338`（`shutdownNow` 会丢弃排队任务）

**复现**：把 `Bridge.ocrRecognizeAsync` 替换为永不回调的空函数，3 秒后仍为
`"识别中…"`、按钮禁用、loading 层常驻。取消按钮只是 `requestId += 1`，native 任务仍在跑。

**影响**：识别页卡死，重进 tab 无效，只能杀进程；多图时任意一张卡住即整轮失败。

**建议**：`localOcr` 加超时（如 120s）；原生提供取消接口或按请求 id 丢弃结果。

### P1-3. 导出通道「单槽 + 无 id FIFO」，并发导出会串内容（已验证代码）

**位置**：`app.js:2270-2288`（`exportPending` 数组）、
`WebBridge.java:41-44,204-234`（`pendingExport*` 全局单例）

**触发**：在导出面板快速点「Word」再点「Excel」（只禁用当前按钮，其他格式仍可点）。

**影响**：后一次导出覆盖前一次的内容，回调却按 FIFO 配对 → 可能把 xlsx 字节写进
`.docx`；或导出区永久停在「正在生成文件…」。

**建议**：导出期间禁用全部格式入口；待导出内容按 id 存 Map，与 resolver 一一对应；加超时。

### P1-4. 导入重复词导致记词永远结束不了、同步每轮重推（已验证代码）

**位置**：`app.js:5785-5810`（导入只 `filter` 不去重）、`app.js:4044-4059`（队列去重）、
`app.js:4229-4234`（只标记第一条）、`app.js:4608-4621`（快照按小写 key）

**触发**：导入含重复词（同形或大小写变体，如 `Apple`/`apple`）的词库 JSON。

**影响**

1. 记词队列只保留 1 条，掌握标记只打第一条，重复条目永远未掌握 →
   「未掌握」比例降不到 0，「再来一轮」永远可点、每轮同一个词；
2. 同步快照以 `toLowerCase()` 为 key，重复词互相覆盖，稳态每轮重推 1 条，
   多设备反复拉取。

**建议**：导入时按小写 key 去重并保留首次出现的记录；同步快照与词库都保证唯一。

### P1-5. 生词只勾选一部分时，其余「新词」被谎报为「已在词库」（已复现）

**位置**：`app.js:3006-3023`

```js
rows.forEach((row) => {
  if (addedWords.has(...)) { row.status = "added"; }
  else if (row.status === "new") { row.status = "known"; row.checked = false; }  // ← 没加入也标 known
});
```

**复现**：10 个新词只勾 1 个 → 书籍只有 1 词，其余 9 个全部变「已在词库」且禁用。

**影响**：未加入的词被锁死，必须重新翻译/识别才能补加；OCR 与翻译共用此函数。

### P1-6. 切换翻译方向不清空旧译文与旧生词（已复现）

**位置**：`app.js:2725-2741`（`setTranslateDirection` 只改文案/占位符）

**复现**：英→中翻译后点「中 → 英」：标题变成「中 → 英」，但 `#translateOutput`
仍是上一段中文译文，候选词 10 个仍在，复制按钮会把旧译文当新结果复制。

**建议**：切方向时 `translateUi.requestId += 1`，清空输出与候选，或明确保留并标注方向。

### P1-7. 登录失效（401）只在头像刷新里处理（已验证代码）

**位置**：`app.js:5106`（唯一 401 分支）、`app.js:4858-4889`（`syncCycle` 无 401 分支）、
`app.js:4821-4826`（20s→300s 退避重试）

**触发**：服务端吊销 token（改密码、异地登录、管理员清理）。

**影响**：同步持续失败并无限退避，界面仍显示已登录；最长要等一次头像轮询（3 分钟）
才自动登出，若 `/me` 也失败则 token 永久残留。

**建议**：在 `syncHttp()` 统一拦截 401，清 session、停同步、提示一次「请重新登录」。

### P1-8. 换账号登录会把上一账号的头像/注册时间迁到新账号（已验证代码）

**位置**：`app.js:5617-5668`（`applyCloudLogin`）、`app.js:5717-5731`（退出不清 `state.account`）

```js
const existing = state.account;                      // 退出后仍是上一个账号
if (!serverAvatar && !serverAvatarAt && existing && existing.avatar) {
  avatar = existing.avatar;                          // 未校验 previousName === username
  ...
created_at: String(data.created_at || (existing && existing.created_at) || now()),
pushProfileNow();                                    // 把旧头像上传成新账号的头像
```

**触发**：A 登录并设头像 → 退出 → B 登录，B 云端无头像。

**影响**：隐私串号：B 的资料页显示 A 的头像和注册时间，且会把 A 的头像上传为 B 的。

**建议**：退出时清空 `state.account`；迁移逻辑仅在 `previousName === username` 时生效。

### P1-9. 同步重命名不查重，而当前词库按名称定位（已验证代码）

**位置**：`app.js:4716-4719`（同步改名无查重；本地新建/改名/导入都查重）、
`app.js:1261-1263`（`currentBook` 按 name 查找）、`app.js:3561`（同名卡片都标 current）

**触发**：A 已有「考研」；B 把另一词库也改名「考研」；A 拉取。

**影响**：点第二张同名卡片，`currentBook()` 恒返回第一本 → 查看、加词、标记掌握、删除
全部落到另一本，无任何提示。

**建议**：`current` 改用 `book.id`；同步改名冲突时自动加序号（复用 `uniqueBookName`）。

### P1-10. 首次同步超过 20,000 条会被服务端拒绝，且永久失败（已验证代码）

**位置**：`app.js:4795-4818`（一次性 POST 全量，无分批）、
`server/enghelper_sync.py:56,1153-1154`（`MAX_ENTRIES_PER_PUSH = 20_000` → 413）

**触发**：先离线导入多个大词库再登录/开启同步。

**影响**：每次 push 都 413，`syncCycle` 只退避重试，该账号的云同步彻底不可用。

**建议**：客户端按 5,000 条分批推送；或服务端支持分页并返回 `has_more`。

### P1-11. 云端词典增量同步 40 页上限后直接跳版本，静默漏词（已验证代码）

**位置**：`app.js:887-899`

```js
while (pages < 40) { ... since = Number(page.cursor) || since; head = Number(page.version) || head; ... }
state.dict.version = head;      // since 仍 < head 时也跳到 head
```

**触发**：一次同步期间服务端词典变更超过 40×500 = 20,000 条。

**影响**：跳过的区间本机永远缺失且不再自愈，只能清缓存/重置版本恢复。

**建议**：达到页数上限且 `since < head` 时保留 `since`，下次继续；或提高上限并提示。

### P1-12. 删除当前词库后仍停在详情页，显示另一本词库（已验证代码）

**位置**：`app.js:3682-3697`（只 `renderLibrary()`，无 `setLibraryView("shelf")`）

**影响**：删除后标题/内容换成 `books[0]`，`#libFilter` 旧关键字保留，常见表现为
「删完变空列表」，用户误以为单词被一起删掉。

**建议**：删除后回到书架视图并清空筛选。

### P1-13. 「清空」只清输入框，译文与候选仍可复制/入库（已复现）

**位置**：`app.js:5883-5887`

**复现**：翻译成功后点「清空」：输入框空了、计数归零，但 `#translateOutput` 仍是完整译文，
候选 10 个仍在，复制按钮仍可复制旧译文。

**建议**：清空时调用 `setTranslateIdle` 并清空候选。

### P1-14. 启动看门狗误报后错误层不会消失（已验证代码）

**位置**：`app.js:343-347`（10s 未 boot 即 `showFatal`）、`app.js:318`（`showFatal` 只移除 `#bootScreen`）、
`app.js:402`（`__booted` 最后才置位）

**触发**：大状态文件 + 低端机，boot 超过 10s。

**影响**：功能其实已就绪，但屏幕永久盖着「启动超时」，只能点重新加载，形成假崩溃观感。

**建议**：`boot` 成功后移除 `#fatalBox`；看门狗改为提示「仍在加载」而非终态错误。

### P1-15. 同步进行中产生的改动会被丢弃，最长等 3 分钟（已验证代码）

**位置**：`app.js:4828-4835`（`syncBusy` 时 `scheduleSyncUpload` 直接 return，不置 `syncAgain`）

**影响**：同步窗口内加的词要等 180s 周期或下一次改动才上传，弱网下更久。

---

## P2 安全与稳定性

### P2-1. 生产包允许明文流量，且 WebView 远程调试常开（已验证代码）

**位置**：`AndroidManifest.xml:20`（`usesCleartextTraffic="true"`）、
`res/xml/network_security_config.xml:3`（`cleartextTrafficPermitted="true"`）、
`MainActivity.java:80`（`setWebContentsDebuggingEnabled(true)`）

**影响**

- 与「内置 HTTPS + 证书固定」的设计矛盾；用户自定义 http AI 地址时，API Key 可被同网段嗅探；
- 任何能开 USB 调试的电脑可通过 `chrome://inspect` 调试页面并读取私有状态。

**建议**：调试开关仅在 debug 构建开启；明文按域名放行或直接关闭。

### P2-2. 自签 CA 放在 `base-config`，对全部 HTTPS 域名生效（已验证代码）

**位置**：`res/xml/network_security_config.xml:4-7`

```xml
<base-config cleartextTrafficPermitted="true">
  <trust-anchors>
    <certificates src="system" />
    <certificates src="@raw/enghelper_ca" />
  </trust-anchors>
</base-config>
```

**影响**：应用内所有 HTTPS 站点（DeepSeek、百度、任意自定义地址）都信任这张自签 CA；
CA 私钥在构建机 `.cache/cloud-tls/ca.key`。持有者可冒充任意站点，而不只是同步服务器。

**建议**：改为 `<domain-config><domain includeSubdomains="false">101.201.154.91</domain>
<trust-anchors><certificates src="@raw/enghelper_ca"/></trust-anchors></domain-config>`。

### P2-3. 相机结果在主线程解码/旋转/压缩/编码，OOM 未捕获会崩溃（已验证代码）

**位置**：`MainActivity.java:234-267`、`274-308`

`onActivityResult` 在主线程依次 `decodeSampled(3000)` → `applyExifRotation` →
`scaleDown(2200)` → `compress` → `Base64.encodeToString`；`catch (Exception)` 捕获不到
`OutOfMemoryError`。峰值内存可达 60–80 MB，主线程阻塞约 0.5–1s，低端机有 ANR/OOM 风险；
成功后也未 `recycle` 中间 bitmap。

**建议**：移到 `WebBridge.executor` 后台线程，`catch (Throwable)`，逐级采样并回收中间图。

### P2-4. Activity 重建丢中间状态：导出写出 0 字节文件却报成功（已验证代码）

**位置**：`MainActivity.java:30-37`（无 `onSaveInstanceState`）、`WebBridge.java:236-272`

进程被回收后 `pendingExportContent/Base64` 为 null → `bytes` 为空 → 仍写出文件并
`__exportDone(true, "", null)`；相机则被当成「已取消拍照」，文件选择结果被丢弃。

**建议**：把待导出内容落到临时文件，重建后按 id 恢复；空内容不报成功。

### P2-5. MediaStore 插入无异常保护，主线程可能崩溃（已验证代码）

**位置**：`MainActivity.java:189-209`（`insert` 在 try 之外）

存储满或 provider 异常时 `SecurityException` 直接崩溃，且 `pendingPhotoId` 残留。

### P2-6. 导出在主线程写文件，失败无提示（已验证代码）

**位置**：`WebBridge.java:254-268`

`finishExport` 由 `onActivityResult` 在主线程调用，`openOutputStream` + `write` 同步执行；
云盘 provider 下写 10 MB 文件可能 ANR。`output == null` 时 `success=false` 且 `error=null`，
JS 既不提示成功也不提示失败。

### P2-7. WebView/Activity 释放不彻底（已验证代码）

**位置**：`MainActivity.java:336-345`、`WebBridge.java:41,336-338`

`onDestroy` 未 `stopLoading`/`removeJavascriptInterface`/`loadUrl("about:blank")`；
固定 3 线程池中的 `HttpURLConnection` 读阻塞不响应中断，持有 Activity 最长 120s。

**建议**：按标准顺序释放 WebView；请求用可取消的超时。

### P2-8. 缺少 `onRenderProcessGone`，渲染进程被杀后应用白屏不可恢复（已验证代码）

**位置**：`MainActivity.java:56-78`（`WebViewClient` 只实现两个回调）

多图/大导出导致 renderer OOM 后，页面空白且所有 `evaluateJavascript` 失效，用户只能杀进程。

---

## P3 轻微问题

| # | 问题 | 位置 | 影响 |
|---|---|---|---|
| L1 | 删词/切掌握用大小写敏感精确匹配，其他路径都用 `toLowerCase()` | `app.js:6094,6107-6110` | 大小写变体只改/删一条 |
| L2 | 导入不校验 `word` 是非空字符串（`[]` 会变成 `""`） | `app.js:5785-5801` | 空词条永远未掌握、服务端拒收 |
| L3 | 导入时间戳原样入库，LWW 用字符串比较 | `app.js:5809,4732` | ISO/未来时间戳导致本地修改被回滚或永久不可改 |
| L4 | 同步 book 改名无时间戳比较 | `app.js:4716-4718` | 较新的本地改名被旧云端名覆盖 |
| L5 | 退出登录清空 snapshot+cursor，未推送的删除会「复活」 | `app.js:5724` | 重登后已删词库/单词重新出现 |
| L6 | 服务端 push 的 `accepted` 被忽略 | `app.js:4795-4818` | 被服务端丢弃的条目客户端以为已同步，永不重试 |
| L7 | 云端词典墓碑 `deleted` 无上限 | `app.js:296-306` | 状态文件慢性膨胀 |
| L8 | 相机临时图片从不删除 | `MainActivity.java:189-210` | 相册污染，取消时留 0 字节图 |
| L9 | 导出文件名未清洗（词库名可含 `/ : * ?`） | `app.js:5780` | 保存失败或被系统改名 |
| L10 | `copyText` 无条件提示「已复制」 | `app.js:2308-2318` | 失败时误导 |
| L11 | `window.__enghelper` 调试接口在生产包暴露 | `app.js:6136-6180` | 同页面脚本可调用 `setServer`/读 `state` |
| L12 | 词库列表按 `added_at` 字符串排序，缺字段条目顺序不稳 | `app.js:4298-4302` | 列表偶发跳动 |
| L13 | 云端词典淘汰按插入顺序，不是 LRU | `app.js:304` | 常用词可能先被淘汰 |
| L14 | OCR 空结果复用「识别结果会显示在这里」占位 | `app.js:2980-2988` | 用户分不清「没识别到」和「没识别」 |
| L15 | 选图静默截断到 6 张，且每张在内存里存 2 份 base64 | `app.js:2129-2135,1926-1932` | 后几张被丢弃且无提示；多图内存成倍增长 |

其他已确认但暂不影响使用的点：`state.version` 是死字段（`app.js:148`）；
`saveSettings` 整体替换 `ocr` 对象会清掉未来新增字段（`app.js:4477-4482`）；
`Recite.showPos` 不持久化；`PpOcrEngine` 的 ORT session 从不 close；
OCR 失败路径不 recycle bitmap（`WebBridge.java:192`）。

---

## 待真机验证

1. **Android 10 的 `--nav-inset`**：`main_window` 底部 inset 在 API 29 用
   `getSystemWindowInsetBottom()`，该值可能包含输入法高度，键盘弹出时底栏布局可能错乱。
2. **文件选择 MIME 收窄**：`onShowFileChooser` 把 `.json` 映射为 `application/json`，
   部分 ROM/文件管理器会把 `.json` 报成 `text/plain` 或 `application/octet-stream`，
   可能导致无法选择词库文件。
3. **SAF 二进制写入**：`openOutputStream(uri, "wt")` 写 docx/xlsx，个别 DocumentsProvider
   是否正常、`EXTRA_TITLE` 是否被重复追加扩展名。
4. **相机 OOM/ANR 概率**、**32MB 状态可达性**（5000 条云缓存 + 多词库的实际体积）。
5. **`navigator.onLine` 在国产 ROM/强制门户下的可信度**，影响云端兜底与同步触发。
6. **百度云端 OCR**：无可用 Key，110/111/216xxx 错误码路径未实测。

---

## 回归验证

| 检查 | 结果 |
|---|---|
| `node scripts/mobile_ui_test.js` | 全流程 PASS，`no JS errors`，16 张截图正常生成 |
| `.cache/verify_fixes.js` | 11 项定向回归全 PASS（方向切换/清空/部分勾选/导入去重等） |
| `.cache/repro_corrupt.js` | 损坏文件保留 + 恢复面板出现 |
| `javac`（android-35 + ORT） | 编译通过 |
| `scripts/build_apk.sh` | 产出 `dist/EngHelper-1.9.4.apk`（versionCode 43），签名校验通过 |
| `node --check mobile/www/app.js` | 通过 |
| JS↔Java 桥契约 | 实际使用的 10 个方法 + 4 个回调全部存在、参数一致；风险在 id 绑定与错误语义 |
| DOM id 引用 | 192 个唯一 id 全部存在 |
| 桌面端 161 个测试 | 通过（本次未改桌面代码） |

---

## 修复建议顺序

1. **P0-1 / P0-2**：数据安全，改动集中在 `loadState/persist/loadData/saveData`，风险低、收益最大；
2. **P1-1 / P1-2 / P1-3**：加超时与 id 绑定，消除「永久转圈」和「文件串台」；
3. **P1-4 / P1-5 / P1-8**：导入去重、候选状态、退出清账号，避免持续制造脏数据；
4. **P2-1 / P2-2**：发布前收紧明文流量、调试开关和 CA 作用域；
5. 其余按版本节奏处理。
