# EngHelper · 英语辅学

[English](README.en.md)

一个离线优先的英语学习小工具：**ECDICT 查词 + AI 双向句子翻译 + 手写图片识别建库 + 多词库管理**，
账号、头像和词库通过内置云服务器在手机和电脑之间同步。
界面用 PyQt6 写成，词库和配置保存在本地；手写识别默认用本地模型离线完成，只有 AI、账号、同步和可选的云端 OCR 才联网。

```
单词查询   本地 77 万词条 ECDICT，支持词形还原、前缀/包含匹配、错拼模糊匹配、中文释义反查
AI 翻译    DeepSeek / OpenCode Go / 任意 OpenAI 兼容服务，英→中 / 中→英，
           译文 + 学习要点 + 句中生词（中译英时从译文提取）
手写建库    本地 PP-OCRv6_tiny 模型离线识别照片 → 拆出英文单词和常见词组 → 勾选入库
           （可选百度云端 OCR，默认关闭）
单词库      多词库切换、搜索、掌握标记、备注、导出单个 JSON / CSV、导入分享文件
词表导出    识别结果或整个词库 → 标准词形（原形）→ Word / Excel / TXT
云端账户    注册 / 登录（口令校验）+ emoji 或相册头像，服务器地址内置
数据同步    可选、默认关闭：同一账号在电脑和手机间增量同步词库和头像，
            每次修改只上传变化条目
管理员     隐藏功能：管理员账号的「设置」里多出「管理员」标签页，
            可扩容 / 修改云端词典全部字段；头像带金色边框（手机端同样）
窗口       使用系统原生标题栏（系统负责圆角 / 阴影 / 焦点状态）；功能收在 4 个标签页，
           设置不占标签位，收进标签栏右上角的齿轮（手机端同样）
```

![查词](docs/screenshots/01_lookup.png)

## 快速开始

源码方式：

```bash
cd /home/shark/Documents/Projects/enghelper
python3 scripts/install_ecdict_db.py     # 首次拉取：恢复 771,045 条的 data/ecdict.db，并生成模糊索引
.venv/bin/python desktop/main.py        # 已建好的运行环境（含 numpy + onnxruntime）
```

词库在仓库里是 33 MB 的压缩副本 `data/ecdict.db.xz`（解压后 118 MB）。从
`data/repos/ECDICT-master/ecdict.csv` 重建只有 770,614 条、且缺词书合并标签，不要用它替代。

如果 `.venv` 不存在，用 uv 建一个能复用系统 PyQt6 的环境：

```bash
uv venv .venv --python /usr/bin/python3.14 --system-site-packages
uv pip install --python .venv/bin/python \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple numpy onnxruntime
```

或者安装 DEB（推荐给普通用户）：

```bash
sudo apt install ./dist/enghelper_1.1.2_all.deb
enghelper
```

运行依赖：`PyQt6`、`requests`、`Pillow` 负责界面与网络，`numpy`、`onnxruntime`
负责本地手写识别。DEB 的 `Depends` 包含前三者，`Recommends` 额外给出
`python3-numpy`、`python3-onnxruntime`；从源码运行请使用上面的 `.venv`，
或自行 `pip install -r requirements.txt`。

首次运行会自动创建：

- `config.json`：配置与密钥（权限 600，已被 `.gitignore` 忽略）
- `data/wordbooks/默认词库.json`：个人单词库
- `data/account.json`：云端账户的本地缓存（用户名/头像，登录后创建，权限 600）
- `data/sync.json`：登录令牌、游标与增量快照（登录后创建，权限 600）

DEB 安装后的位置：

- 只读词典：`/usr/share/enghelper/ecdict.db`
- 配置与密钥：`~/.config/enghelper/config.json`
- 词库 / 账户 / 同步状态：`~/.local/share/enghelper/data/`
- 卸载用 `sudo apt remove enghelper`，上面的个人数据会保留。
- 从源码版迁移：把原来的 `data/wordbooks/*.json` 复制到
  `~/.local/share/enghelper/data/wordbooks/`；`config.json` 含 API Key，按需在界面里重填更安全。

## 配置

点标签栏右上角的齿轮（或按 `Ctrl+,`）打开设置页，按左上角返回箭头（或 `Esc`）回到原标签页；
必填的只有词典和 AI，手写 OCR 开箱即用。

1. **词典与数据** — 确认 ECDICT 路径为 `data/ecdict.db`（77 万词条），「检查」能显示条数即可。
2. **手写 OCR（可选）** — 默认就用本地 PP-OCRv6_tiny 模型，**不需要任何配置**。
   想用云端识别时，到「设置 → 手写 OCR」勾选「启用云端 OCR」，再填百度
   AppID / API Key / Secret Key 并点「测试鉴权」；不开启也能一直用本地模型。
3. **AI 服务** — 选择服务商，填 API Key：

   | 服务商 | Chat 地址 | 模型目录 | 说明 |
   | --- | --- | --- | --- |
   | DeepSeek | `https://api.deepseek.com/v1` | `https://api.deepseek.com/v1/models` | 模型如 `deepseek-chat` |
   | OpenCode Go | `https://opencode.ai/inference/go/openai/v1` | `https://opencode.ai/inference/go/v1/models` | 自动带 `x-opencode-session` 头 |
   | 自定义 | 任意 OpenAI 兼容地址 | 可留空 | 本地 vLLM / one-api 等 |

   点「测试连接 / 拉取模型」会请求 `/models`，把可用模型填进「默认模型」下拉框；
   OpenCode Go 的模型目录是公开的，不填 Key 也能拉到列表。选好模型后保存即可。

## 各页怎么用

### 单词查询

输入英文按回车；支持：

- 前缀匹配（默认）、精确匹配、包含匹配、模糊匹配
- 拼错也能查：选「模糊匹配」，或用其他模式查不到时点「猜你想找」里的候选词
- 直接输入中文反查，例如 `放弃`
- 词形自动回退：`running` → `run`、`studies` → `study`、`better` → `good`
- 点「加入当前词库」收藏；已在词库的单词按钮会自动禁用并显示绿色徽标

### AI 翻译

1. 顶部选择服务商与模型（可手动输入模型名，或点「刷新模型」拉取）。
2. 用「翻译方向」切换 **英 → 中** 或 **中 → 英**（选择会记住），粘贴文本，`Ctrl+Enter` 翻译。
   也可以点「图片识别」选一张手写/印刷照片，OCR 出的文字会自动填进输入框（默认本地
   PP-OCRv6，离线；在「手写 OCR」里切到云端时也会走百度）。
3. 译文以 Markdown 渲染；下方生词表会自动提取单词并查好释义：
   英译中取原文，中译英取英文译文和要点；默认勾选所有新词，点「加入选中单词」即可入库。
4. 输入框右上角实时显示词数（英文按词、中文按字）。

翻译提示词可在「设置 → 通用」里覆盖默认值；留空时按方向使用内置提示词。

### 手写建库（核心功能）

1. 「添加图片」或直接把 JPG/PNG/BMP/WEBP 拖进窗口，支持一次多张。
2. 识别引擎默认是「本地 PP-OCRv6（离线）」；在设置里启用云端 OCR 后，
   这里才会多出百度的手写 / 印刷体选项。
3. 点「开始识别」：本地引擎对每张照片做二值化 → 连通域切行 → 倾角校正 →
   ONNX 推理 → CTC 解码 → 拆英文单词 → 去重 → 批量匹配 ECDICT；同时按识别行的
   坐标做分栏/跨行判定，匹配 `give up`、`pay attention to` 这类词组。
4. 上方「词组候选」和下方「单词候选」里「新词」默认勾选，「已在词库」和「未收录」
   不可勾选；分别用「加入选中的词组」「加入当前词库」入库。
5. 识别不准时，用底部「补充单词」直接手输，逗号/空格分隔即可查词并入库。
6. 点「生成词表」把识别结果转成标准词形（`running → run`、`studies → study`，重复合并），
   可选词性、中文释义、打乱顺序，再导出 Word / Excel / TXT。

说明：

- 词组候选来自 `data/phrases/`（`scripts/build_phrase_index.py` 生成，手机端共用）；
  缺少该目录时只是不显示词组候选，不影响单词识别和启动。

- 本地模型随软件提供（`data/ocr/ppocr/`：det 1.7 MB + rec 4.3 MB，ONNX Runtime CPU 推理），
  不联网、不消耗额度；一张四个单词的笔记照片约 0.3 秒。
- 模型在 IAM 手写测试集上约 92% 字符准确率（无语言模型）；连笔、艺术字或过小的字
  可能识别不准，用「补充单词」兜底即可。
- 云端 OCR 默认关闭。开启后图片才会在本地缩放/转码成 JPEG 上传
  （base64 后小于 4MB、最长边不超过 4096px）；token 在内存缓存 30 天，
  遇到 110/111 失效会自动刷新重试，常见错误已翻译成中文提示。

### 单词库

- 每个词库是 `data/wordbooks/<名称>.json` 一个文件，可同时存在多个；下拉框切换即「当前词库」。
- 支持新建 / 导入 / 重命名 / 删除 / 导出；导出可选 JSON 或 CSV（Excel 友好）。
- 「词表」把整个词库转成标准词形，可选「包含已掌握」，导出 Word / Excel / TXT（只导出，不改词库）。
- 「记词」打开全屏练习：只抽当前词库的未掌握单词，一轮内不重复；可选「记英文 / 记中文」
  和「显示词性」，记对后自动标为已掌握，一轮结束显示本轮记住数与剩余未掌握数。
- 表格可按单词或释义过滤、按掌握状态筛选、按时间/字母排序。
- 大词库表格分批加载：首次只插入 300 行，滚动到底部再追加下一批，
  打开 8000 词的词库不会一次性卡住界面。
- 选中后可标「已掌握 / 取消掌握」；双击行可看完整释义、写备注、删除单词。
- 「拆分未掌握」把当前词库所有未掌握单词移动到一个新词库（名称加「 · 未掌握」），
  原词库只保留已掌握单词。
- 所有通过查词、AI 翻译、OCR 添加的单词都会写入当前词库，状态栏实时显示词库与词条数。

单词库文件格式（可直接编辑/分享）：

```json
{
  "format": "enghelper.wordbook",
  "version": 1,
  "name": "四级核心词",
  "created_at": "2026-11-17 09:58:41",
  "updated_at": "2026-11-17 10:12:03",
  "entries": [
    {
      "word": "abandon",
      "phonetic": "ә'bændәn",
      "translation": "vt. 放弃, 抛弃…",
      "definition": "v. forsake, leave behind",
      "tag": "gk cet4 ky toefl gre",
      "source": "手写识别",
      "note": "",
      "added_at": "2026-11-17 09:58:41",
      "mastered": false
    }
  ]
}
```

### 设置

设置不占标签位：点标签栏右上角的齿轮（或按 `Ctrl+,`）整页打开，左上角返回箭头 / `Esc` 回到
原来的标签页。左侧是分区导航——账户、数据同步、词典与数据、手写 OCR、AI 服务、通用、帮助；
「保存设置」只出现在前四个配置类分区里，账户 / 同步分区改动即时生效。

### 云端账户与头像

设置里的「账户」页直接连接内置云服务器 `https://api.stushark.cn`；官网是 `https://stushark.cn`（80 端口被云厂商备案拦截，请用 HTTPS）：

- **注册**需要 账号 + 密码 + 口令（口令由作者提供，服务端校验；管理员口令另发）。
- **登录 / 退出**都走云端；退出后本地只保留用户名/头像缓存，不影响查词、翻译、识别和词库。
- 密码只以 PBKDF2-SHA256 摘要存在服务器；本机不保存密码，只保存登录令牌（权限 600）。
- 点头像或「更换头像」可选择 8 个 emoji 图案，或从电脑挑一张图片（自动裁成 180×180 JPEG）；
  头像修改后立即上传云端，其他设备登录/启动/每 3 分钟自动拉取。
- 登录后头像显示为居中的 128px 圆形按钮；管理员账号会多一圈金色边框。
- 服务器地址写死在两端程序中，界面不提供修改入口。

### 管理员（隐藏）

普通账号看不到任何管理员入口。使用管理员口令注册或由服务器提升 `is_admin=1` 后：

- 桌面端「设置」左侧和手机端「设置」列表里都会多出 **管理员**，里面有 **词库扩容**、**词库修改**
  和 **注册口令**：
  - **扩容**：在表单里填写单词、音标、词性、标签、中英文释义、词形变化、
    柯林斯/牛津/BNC/词频排名，可先把多条加入列表，再一次性写入云端词典。
  - **修改**：先按前缀 / 精确 / 包含或中文释义搜索（与「单词查询」同一套匹配规则），
    选中后从云端读取完整词条，编辑全部字段并保存。
  - **注册口令**：分别给「普通用户」和「管理员」生成 12 位随机口令或自定义口令，
    保存后旧口令立即失效；新口令只在生成时显示一次，服务端只存哈希。
- 账户页头像出现金色圆环；Android 端登录同一管理员账号时头像也会出现金边。
- 云端改动通过 `/api/v1/dict/changes` 增量同步到手机，不需要重装 APK；
  桌面端查词仍使用本地完整 ECDICT，新增/修改的词在手机端生效。
- 管理员口令在服务器端用 `ENGHELPER_ADMIN_INVITE_HASH` 配置，可重复使用，请勿外传；
  撤销口令或把账号改回普通用户即可收回入口。

### 互联网数据同步（可选）

账号已经是云端账户；词库同步开关**默认关闭**。开启步骤：

1. 打开「设置 → 账户」，首次点「没有账号？点击注册」创建云端账号（需要口令），
   已有账号直接登录；手机端同理。
2. 打开「设置 → 数据同步」，勾选「启用互联网数据同步」。
3. 第一次会做一次全量合并，之后每次改动词库只上传变化的条目。

服务器固定为 `https://api.stushark.cn`（内置自签名 CA 证书，客户端已固定信任），
不需要填写服务器地址。

行为与边界：

- **同步范围**：词库（名称、单词、音标、释义、标签、掌握状态、备注）和账户头像；
  AI API Key、百度 OCR 密钥、本机设置不会上传。头像按修改时间做 LWW，约 20 KB/次。
- **上传**：改动后防抖 0.7 秒合并上传；请求体 gzip；只发变化的行或删除墓碑。
- **拉取**：启动时、手动「立即同步」和每 3 分钟拉一次；每页 300 条，断点续拉。
- **冲突**：按每条记录的 `updated_at` 做 last-write-wins；删除也是普通记录，能在另一端生效。
- 状态栏右侧会显示「同步：已关闭 / 已开启 · 时间」；关闭窗口前会尝试把待上传改动发出去。

## 实现要点

- **查词**：`sqlite3` 只读连接 + `word`（NOCASE）/`sw` 索引；精确 → 去标点模糊键 → 后缀规则
  （`-ies/-ed/-ing/-ly/...`，含双写辅音与补 `e`）逐级回退；中文反查走 `translation LIKE`，
  再按「义项位置 + 词频」打分（输入「历史」时 `history` 排第一）；英文前缀/包含匹配也按常用度排序，
  精确词形始终置顶。拼写建议走 `data/fuzzy.bin` 里的 BK-tree（编辑距离 1 + 相邻换位，
  「模糊匹配」模式在无结果时再放宽到 2），结果按距离、词频分档和公共前缀排序。
- **OCR**：`/oauth/2.0/token` 取 token → `/rest/2.0/ocr/v1/{handwriting|accurate_basic|general_basic}`；
  token 失效（110/111）自动换新重试一次；错误码映射为中文。
- **AI**：统一 OpenAI Chat Completions 协议；OpenCode Go 使用
  `https://opencode.ai/inference/go/openai/v1/chat/completions` 并注入 `x-opencode-session`
  （留空则自动生成），模型目录里的 `base_url` 会覆盖 Chat 地址；支持 HTTP 代理与超时。
- **词表**：先用 ECDICT 查原词并沿 `lemma`（如 `running → run`）取原形与释义，
  再按词性标记和释义首行生成「单词 / 词性 / 释义」三列；Word 用无表格的大字
  （16pt、双倍行距）排版，Excel 保持三列；两者都用最小 OOXML（store-only ZIP）
  直接写出，不是改扩展名的文本。
- **同步**：客户端把每个词库的内容哈希成快照，和上次成功同步的快照对比，
  只发送新增/修改的词条和删除墓碑；服务端按 `updated_at` 逐行 LWW，并给每行分配
  单调递增的 `rev`；客户端用 `rev` 游标分页拉取。账号用 PBKDF2 摘要和 Bearer 令牌，
  通过内置 CA 固定的 HTTPS 连接。
- **线程**：OCR、AI 与同步请求都在 `QThread` 里跑，界面不阻塞；进度条逐张刷新。

## 自绘标题栏与 KWin 阴影

主窗口不再使用系统标题栏：`Qt::FramelessWindowHint` + 半透明背景，标签行本身就是标题栏，
右侧依次是齿轮、最小化、最大化/还原、关闭。窗口四角 10 px 圆角、1 px 描边，圆角外的投影由
**KWin** 通过 `org_kde_kwin_shadow` 合成——应用只提交 8 张九宫格切片，不画阴影。

- 阴影：`enghelper/ui/kwinshadow.py` → `enghelper/native/libenghelperkwin.so`
  （KF6 `KWindowShadow` 的薄封装，约 150 行 C++，链接 `KF6::WindowSystem`）。
  `create()` 失败或非 KWin 合成器时自动回退自绘九宫格，两条路径互斥。
- 状态：普通 = 10 px 圆角 + 阴影；最大化/全屏 = 圆角 0、无描边、销毁阴影、清空 input region；
  平铺 = 圆角 0 但**保留**阴影（Plasma 的 tile gap 就是给阴影留的）。
- 输入：Wayland 用 `QWindow::setMask()` 把圆角外的缺口从 input region 挖掉（缺口点击穿透）；
  X11 的 `setMask()` 改的是 bounding shape，会把圆角切出锯齿，所以 X11 不调用。
- 焦点：KWin 没有"阴影开关"API，active / inactive 两套切片通过 `destroy()` → 换切片 →
  `create()` 实现，窗口失焦时按钮同时降到 60% 不透明度。
- 构建：`bash desktop/scripts/build_native.sh` 生成 `desktop/enghelper/native/libenghelperkwin.so`；
  没构建也能启动（自动回退），也可以用 `desktop/scripts/build_rpm.sh` 直接出 RPM。
- **必须使用系统 PyQt6**（Fedora 的 `python3-pyqt6`）。pip 版 PyQt6 自带一套 Qt，
  与 shim 链接的系统 Qt 是两个实例，混用必然崩溃。
- 自测：`ENGHELPER_LOG=INFO python3 desktop/main.py`，正常会打印
  `compositor window shadow created (active=...)`；最大化后不再打印新阴影。

## 项目结构

```
desktop/                    电脑端（PyQt6）
├── main.py                 启动入口
├── requirements.txt        运行依赖
├── config.example.json     配置模板
├── native/                 KWindowShadow C++ shim（CMake，产出 libenghelperkwin.so）
│   ├── CMakeLists.txt
│   └── kwinshadowbridge.{h,cpp}
├── packaging/              RPM spec、DEB 启动器、desktop、man page、changelog
├── scripts/                桌面端构建与截图（build_rpm / build_deb / build_native / ui_snapshot）
├── tests/                  179 个单元/界面/双端同步/本地 OCR 测试
└── enghelper/              Python 包
    ├── config.py           配置读写（JSON、0600 权限、默认值合并）
    ├── dictdb.py           ECDICT 查询、搜索、取词/虚词过滤
    ├── wordbook.py         单词库 JSON 存储、导入导出、统计
    ├── account.py          云端账户的本地缓存（用户名/头像/时间）
    ├── cloud.py            固定服务器地址与内置 CA 证书
    ├── cloud_ca.crt        当前私有 CA（客户端固定信任）
    ├── wordlist.py         词表生成与 Word / Excel / TXT 导出
    ├── sync.py             同步客户端、状态文件、增量 diff
    ├── sync_engine.py      防抖上传、定时拉取、远端合并（Qt）
    ├── ocr.py              百度云端 OCR 客户端、图片预处理（可选）
    ├── ppocr.py            本地 PP-OCRv6_tiny 检测 + 识别（ONNX Runtime）
    ├── ai.py               OpenAI 兼容客户端（DeepSeek / OpenCode Go，双向翻译）
    └── ui/                 查词 / 翻译 / 手写建库 / 词库 / 设置 / 记词 / 标题栏
mobile/                     手机端（Android WebView + 原生桥）
├── android/               Java 壳（MainActivity / WebBridge / PpOcrEngine）
├── assets/ppocr/          OCR 模型（构建时打进 APK）
├── www/                   单页前端（index.html / app.js / style.css / dict/）
├── scripts/               APK 构建、离线词典生成、签名密钥、手机端测试
└── README.md
server/                     服务端
├── enghelper_sync.py      同步服务端（Python 标准库 + SQLite，单文件）
├── enghelper-sync.service systemd 单元（127.0.0.1:8787）
├── nginx/enghelper.conf   443 分流：官网 / API / 旧 IP 证书
├── scripts/               公信证书续期脚本
├── systemd/               证书续期 timer
└── README.md              部署、nginx、证书、备份与带宽说明
windows/                    Windows 端（复用 desktop/enghelper，见 windows/README.md）
├── main.py                 入口：平台初始化后启动同一套主窗口
├── platform_win.py         数据目录 / DPI / 任务栏身份 / 边框策略
├── setup.ps1               一键环境（venv + 依赖 + 恢复词典）
├── packaging/              PyInstaller spec、Inno Setup、图标生成
└── scripts/                exe 构建与离屏冒烟测试
site/                       官网静态页（部署到 /var/www/stushark.cn）
data/                       ECDICT / OCR / 词书数据（见 DATA.md）
docs/                       截图、使用说明书、手机端审计
scripts/                    共享数据管线（ECIDT 构建、CET / 词书合并、云端字典管理）
dist/                       两端安装包产物（RPM / DEB / APK / Windows exe，git 忽略）
README.md / README.en.md    总览
DATA.md                     数据集说明
AGENTS.md                   开发约定（按发行版出 RPM / DEB）
```

## 测试与截图

```bash
.venv/bin/python -m unittest discover -s desktop/tests   # 全部测试（含离屏 Qt 界面与本地 OCR 测试）
.venv/bin/python desktop/scripts/ui_snapshot.py          # 生成界面截图到 docs/screenshots/
```

`desktop/scripts/ui_snapshot.py` 使用临时目录与示例词库，不会污染你的真实单词库；
OCR 截图使用本地 PP-OCRv6 模型（不联网）；跑测试需要 `.venv` 里的 numpy + onnxruntime。

## 手机版（Android APK）

- 安装包：`dist/EngHelper-2.4.2.apk`（约 37 MB，Android 10+），已用自签名密钥签名；
  教师版 `dist/EngHelper-Teacher-2.4.2.apk` 去掉打卡功能，独立包名，可与普通版同时安装。
  体积主要来自内置的 PP-OCRv6_tiny 模型（6 MB）与 ONNX Runtime（arm64-v8a / x86_64）。
- 界面：原生 WebView 承载单页 UI，底部四个标签（查词 / AI 翻译 / 识别 / 词库）＋ 设置。
- 查词页两种状态：还没输入时搜索框和三个匹配按钮浮在屏幕中央、不显示卡片轮廓；查询后模式按钮收起、搜索框滑到顶部，下方淡入结果卡片；再点顶部搜索框可滑回中央。
- 内置离线词典 50,471 词（考试标签 + 高频词），查词、词形还原、中文反查都能离线用；
  标签用 English Vocabulary Vault 的 385 本考试词书补齐（合并后带标签的词从 1.5 万涨到 3.5 万）；
  AI 翻译走 DeepSeek / OpenCode Go / 自定义兼容接口；识别默认用内置 PP-OCRv6_tiny（离线），
  也可以在「设置 → 识别 OCR」关闭「本地 OCR」开关，改用百度云端。
- **云端词典兜底**：联网时本地查不到的词会先到服务器比对完整 ECDICT（77 万词条，
  含补标后的 3.5 万条考试标签词），
  命中后缓存到手机并标「云端」；云端也没有才提示查不到。离线时只用本地词典和已缓存词条，
  云端超时 / 限流会单独提示，不会误报成「未收录」。
- 云端词库支持**远程增删改**（`scripts/dict_admin.py`）：服务器用只读 ECDICT + 覆盖层，
  每次改动带版本号，手机按增量拉取；远端删除会以墓碑同步，隐藏手机本地词典里的同名词，
  以后扩充词库不需要重新导入或重装 APK。
- AI 翻译支持**英译中 / 中译英**双向；服务商与模型在底部面板中选择（模型列表可刷新 /
  手动输入）；模型卡片左侧的相机按钮可拍照、裁剪并识别，把文字按行填进译文输入框；
  识别页可把识别结果转成标准词形词表，
  可勾选打乱顺序、词性、中文释义，再用「导出」选择 **Word / Excel / TXT**；
  词库页对整个词库做同样的事，另有「包含已掌握」开关。
- 设置页按**账户 / 互联网数据同步 / AI 翻译 / 识别 OCR / 通用 / 关于**分类（管理员账号额外多一项**管理员**），点进子页；
  「账户」支持云端账号 + 密码 + 口令注册 / 登录与图案/相册头像，口令由作者提供，
  不登录也不影响查词、翻译、识别和词库。
- 词库与桌面版共用 JSON 格式，可双向导入导出；多个词库切换、掌握标记、备注都在；
  设置页「词库管理」先列出全部词库并可单独滚动，底部固定「新建词库」，点词库卡片
  弹出详情与导入 / 导出 / 重命名 / 删除；词库页只保留切换和词库操作。
- 大词库详情**分批渲染**：每次只插入 80 行，滑到底部自动追加下一批并显示
  「已显示 160 / 8,006 词」，打开几千词的中高考词库不再卡顿。
- 词库详情工具栏新增**属性**：打开词库属性页，顶部饼图显示已掌握比例，
  下面按 tag 列出词数与占比；每个 tag 右侧红色 × 可在确认后删除该 tag 的全部单词，
  大词库删除时卡片显示转圈进度。
- **导入 / 导出合并**：词库详情只剩「导入」「导出」；导出面板同时提供完整词库
  JSON 备份和 Word / Excel / TXT 词表，生成的词表可直接用「导入」重新导入。
  导入支持 .json / .txt / .csv / .docx / .xlsx。
- 头像支持相册选图后**圆形裁剪**（拖动 / 双指缩放 / 滑块）；登录后顶栏的 `E` 图标和
  `EngHelper` 名称自动换成头像和用户名，退出登录后恢复原样。
- 词库页新增**记词**：全屏只刷当前词库的未掌握单词，支持记英文 / 记中文、显示词性、
  进度条、「我忘了 / 我记得 → 记错了 / 记对了」流程，记对自动标记已掌握，一轮结束给出统计；
  词库页「未掌握」筛选显示未掌握占比。
- 词库页右下角新增**打卡**：蓝色圆形按钮进入，词库用横向卡片条选择（显示各词库未掌握数量）、再选记词个数（默认 30），复用记词界面；同一词库的打卡按“全部单词过一遍”为一个循环，循环结束前不会重复抽到已打卡过的单词，
  记完这一轮后显示「恭喜，打卡成功 🏅」并记录当天打卡；「设置 → 账户」移除「关于账户」卡片，
  改为**本月打卡点状图**（打卡蓝、未打卡红、今天更大且未打卡为黑，2026-11-23 之前与今天之后为灰，
  可左右切换月份，不能切到未来）。打开打卡界面沿用标签页的淡入上移动画，只有切换月份时
  新旧日历横向滑动。**教师版**没有打卡入口，账户页也不显示打卡记录。
- 新建词库支持**批量建库**：四级（6,288 词）/ 六级（8,006 词，含四级）/ 中考（1,749 词）/
  高考（3,278 词）可以**多选**（例如同时勾选四级和六级），一次把所选词表合并
  （自动去重）建进新词库。中考/高考按官方课标重算：2022 版义务教育课标 1,600 词
  ＋附录，普通高中课标 3,100 词＋附录，不再使用商业词书的并集。
- 设置里新增**互联网数据同步**（默认关闭）：和桌面端登录同一个云端账号，
  每次修改词库只上传变化的条目，另一端启动 / 每 3 分钟 / 手动拉取。
- **管理员功能与桌面端对齐**：管理员账号登录后，设置列表多出「管理员」，
  可在手机上**词库扩容**（批量暂存后一次写入）、**词库修改**（搜索本地 + 云端词条，
  编辑音标 / 词性 / 标签 / 中英文释义 / 词形变化 / 柯林斯·牛津·BNC·词频后保存），
  以及**生成 / 更换普通用户和管理员注册口令**（旧口令立即失效，新口令只显示一次）。
  写入走同一个云端覆盖层，版本号递增，手机和桌面端按增量拉取。
- 词书补标的来源、数量与回滚方式见 [`docs/vocab-vault.md`](docs/vocab-vault.md)。
- 详细安装、构建、测试与差异说明见 [`mobile/README.md`](mobile/README.md)，
  截图在 `docs/mobile-screenshots/`。

```bash
bash mobile/scripts/build_apk.sh --dev                  # 日常测试包（版本名带 -dev.<时间>）
python3 scripts/release.py bump mobile patch            # 定版：改 version.json 并同步文档
python3 scripts/release.py build mobile --variant both  # 学生版 + 教师版正式包
```

桌面 DEB 的构建与安装：

```bash
bash desktop/scripts/build_deb.sh
sudo apt install ./dist/enghelper_1.1.2_all.deb
```

打包脚本会把词典放到 `/usr/share/enghelper/ecdict.db`，把 `main.py` 与 `enghelper/`
放到 `/usr/lib/enghelper/`，并安装启动器、图标、桌面菜单项和 man page。

## 已知限制

- 没有发音/拼写测验/复习计划；定位是「查、译、收词」三件事。
- 手机版词典是精选子集（50,471 词），不是完整 77 万词条。
- 桌面端和手机端现在用同一套 PP-OCRv6_tiny（det + rec）模型，只是推理代码不同（Python / Java）。
- OCR 只支持图片（JPG/PNG/BMP/WEBP），不支持 PDF 或 HEIC。
- 本地模型是英文手写模型：中文手写或严重连笔的识别率有限，印刷体可改用云端高精度模式。
- 词形回退是规则启发式，极少数不规则变形可能查不到（`sw` 模糊匹配可兜底一部分）。
- AI 翻译需要自行准备 API Key；OpenCode Go 的免费/额度规则以其官方说明为准。
- 同步按记录时间 last-write-wins，不保留历史版本；同一秒内的并发编辑按到达顺序合并。
- 云端账户登录需要联网；服务器和地址内置，不能切换到其他服务器。

## 安全

- `config.json` 含 AI API Key 与（可选的）百度 OCR Secret，权限 600 且被 `.gitignore` 忽略，不要提交或外发。
- `data/account.json` 只含云端账号的用户名、头像缓存；密码不上传本机文件、不保存。
- `data/sync.json` 含同步令牌，权限 600；服务端只存令牌的 SHA-256，不存明文。
- 单词库和截图可自行决定是否分享；导出文件包含你写下的备注。

## 数据与许可

词典数据来自 [ECDICT](https://github.com/skywind3000/ECDICT)（MIT），四六级分级说明见 `DATA.md`。
手机端词组层（实验，默认关闭）来自 English Vocabulary Vault（CC BY-NC-SA 4.0）与
[Akiyama-sama/english-phrases](https://github.com/Akiyama-sama/english-phrases)（CC BY-SA 4.0，上游 2ndLA/english-phrases），
详见 `DATA.md` 的「手机端词组层」。
PP-OCRv6_tiny 模型来自 [PaddlePaddle](https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_det_onnx)（Apache-2.0）；百度 OCR、DeepSeek、OpenCode Go 的使用须遵守各自服务条款。
