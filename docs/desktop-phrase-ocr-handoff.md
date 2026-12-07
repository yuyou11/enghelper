# 桌面端词组识别（交接说明）

## 1. 背景与现状

手机端已经做完 OCR 词组识别的 P1/P2（同行匹配、分栏、跨行、词形还原、可分动词），
桌面端目前**还没有**：

- `desktop/enghelper/ui/ocr_tab.py` 的 OCR 流程是“行文本 → `dictdb.extract_words()`
  拆成单个 token → 逐词查 ECDICT → 候选表”，没有词组候选；
- `desktop/enghelper/ocr.py` 的 `OcrLine` 只有 `words/probability/direction`，没有坐标；
  百度客户端 `_parse()` 也丢弃了 `location`；
- 桌面端可以手动在查词框输入词组（ECDICT 有 36.6 万条多词条目），但那不是识别。

这次的目标：把手机端 P1+P2 的识别能力搬到桌面端，不改变同步协议。

## 2. 参考实现（手机端，已在仓库里）

| 内容 | 位置 |
| --- | --- |
| 词组索引加载（phrases + lemmas） | `mobile/www/app.js` `PhraseIndex`，约 3593 行 |
| 词形还原 / 可分动词匹配 | `phraseEntryFor` 3670、`separablePhraseHits` 3686 |
| 分栏 + 跨行判定 | `layoutOcrLines` 3760 |
| 列内流式匹配 | `matchPhrasesInStream` 3835 |
| 入口 | `collectPhraseHits` 3882，`recognizeImages` 里调用 |
| 资源生成 | `scripts/build_phrase_index.py` |
| 回归测试 | `mobile/scripts/mobile_phrase_test.js` |

数据格式：

- `phrases.json`：`[[phrase, translation, tag, core], ...]`，16,951 条，约 1.10 MB；
- `lemmas.json`：`{inflected: base}`，9,342 条，约 0.18 MB；
- 生成命令：

```bash
python3 scripts/build_phrase_index.py
# 写入 mobile/www/phrases.json 和 mobile/www/lemmas.json（均被 .gitignore 忽略）
```

`build_phrase_index.py` 依赖 `data/vault/phrases-extra.tsv`（由
`scripts/import_english_phrases.py` 生成）和 `data/ecdict.db`。

## 3. 任务分解

### T1. 把 OCR 行坐标带出来

文件：`desktop/enghelper/ocr.py`、`desktop/enghelper/ppocr.py`

1. `OcrLine` 增加 `box: tuple[int,int,int,int] | None = None`（left, top, right, bottom）；
2. `PPOCREngine.recognize_image()` 在拿到内部 `Box` 后填入 `OcrLine.box`；确认坐标是原图
   坐标（不是 960 缩放后的坐标），不是的话按缩放比例还原；
3. 百度 `_parse()` 解析 `words_result[].location`（left/top/width/height）→ box；
4. 补 `desktop/tests/test_ocr.py` / `test_ppocr.py` 的坐标断言。

没有坐标时必须退化为“只看单行”，与手机 P1 行为一致。

### T2. 共用词组资源

推荐把生成物放到共享目录，例如：

```
data/phrases/phrases.json
data/phrases/lemmas.json
```

- 改 `scripts/build_phrase_index.py` 的默认输出到共享目录；
- `mobile/scripts/build_apk.sh` 在打包前复制到 `mobile/www/`（或手机端继续读 `data/phrases`，
  但 APK 必须把文件放进 assets）；
- 桌面源码运行时从 `data/phrases/` 读取；DEB/RPM 与 Windows 打包时把这些文件安装/打进
  资源目录（见 T5）；
- 注意这两个文件是生成物，不要提交；文档里写清生成步骤。

### T3. 新增 `desktop/enghelper/phrases.py`

纯 Python、不依赖 Qt，便于单测：

- `PhraseIndex.load(phrases_path, lemmas_path)`：构建 `dict[str, Entry]` 与 lemma 映射；
- `layout_lines(lines)`：输入带 `box` 的 `OcrLine`，输出“列 → 行 + joinable”结构；
- `match(lines)`：返回 `[{word, translation, tag, core}]`；
- 规则与手机对齐：
  - 水平投影找竖直空白槽：`max(24px, 4% 内容宽度)`，按列从上到下；
  - 跨列永不拼接；跨过空白槽的宽行单独成流；
  - 同列相邻行才可能拼接：行距 ≤ `max(1.2 × 行高中位数, 30px)`、上一行无句末标点、
    上一行宽度 ≥ 列宽的 70%、上一行至少 3 个词、下一行小写开头、最多跨 2 行；
  - 匹配时先按原 token 查，失败再按 `lemmas` 还原后的原形查；
  - 可分动词：同一行内动词与副词/介词之间隔 1–2 个词，且 `<verb> <particle>` 在词典里；
  - 最长匹配、2–6 词、跨流去重。

单测建议直接照搬 `mobile_phrase_test.js` 的用例：折行拼接、列间不拼、词表行不拼、
句末标点不拼、行距过大不拼、无坐标退化、`gave up`、`give it up`。

### T4. OCR 页 UI

文件：`desktop/enghelper/ui/ocr_tab.py`、`desktop/enghelper/ui/widgets.py`

- `OcrWorker` 除单词 rows 外，返回 `phrase_rows`（word/translation/tag/core/status/checked）；
- 在单词候选表**上方**加「词组候选」区域（手机端是词组在前、单词在后）：
  - 可复用 `CandidateTable` 的 6 列结构（词、音标留空、释义、标签、状态），
    或在 `widgets.py` 增加一个带“核心词”列的短语表；
  - 状态：`new` / `known`（当前词库已有，禁用）/ `added`；
- 新增「加入选中的词组」按钮：把勾选的 `new` 行转成
  `WordEntry(word, translation, tag, source="手写识别", added_at=now, updated_at=now)`，
  调 `book.add_many(...)`；
- 加入后更新行状态并刷新统计；
- 单词候选逻辑保持不变，避免影响现有流程。

### T5. 打包

- DEB/RPM：`desktop/scripts/build_deb.sh` / `build_rpm.sh` 的数据安装列表里加入
  `phrases.json`、`lemmas.json`（安装到 `/usr/share/enghelper/` 或与 ecdict.db 同级）；
- Windows：`windows/packaging/enghelper.spec` 的 `datas` 增加这两个文件；
- 源码运行：`desktop/enghelper/config.py` 或 `cloud.py` 里已有数据目录解析，按同样方式
  增加词组目录；
- 注意：词组资源缺失时应用应正常启动，只是没有词组候选（不要崩）。

### T6. 词库 / 导出兼容性

手机 OCR 加的词组会以普通 `WordEntry` 同步到桌面，需要专门验证：

- 词库表格显示带空格的词；
- 搜索/过滤、掌握标记、拆分、删除；
- `wordlist.py` 导出 Word / Excel / TXT：`standard_form()` 会优先 lemma，
  词组没有 lemma 时应原样保留，确认不会被截断或拆词；
- 若有背词/打卡界面，确认空格词条的展示和判分；
- 加一条测试：创建含 `give up` 的词库，导出后检查文档内容。

### T7. 测试与构建

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s desktop/tests
```

新增 `desktop/tests/test_phrases.py`（layout/matcher），必要时扩展 `test_ocr.py`。

构建（当前是 Debian/Ubuntu）：

```bash
python3 scripts/release.py bump desktop patch -m "桌面端 OCR 词组识别"
bash desktop/scripts/build_deb.sh
```

Windows 复用 `desktop/enghelper`，按 `windows/README.md`
`powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1` 验证。

## 4. 验收标准

1. 两栏段落图：能识别跨行词组（如 `look forward to`），不会跨栏拼接；
2. 两栏/单栏词表：每行独立，不因跨行产生假词组；
3. 词组候选可勾选加入当前词库，重复项显示“已在词库”；
4. 带空格词条在词库、搜索、导出（Word/Excel/TXT）中正常；
5. 没有坐标的旧 OCR 结果退化为单行匹配，不报错；
6. 桌面单元测试全过；DEB 安装后离线可用；Windows exe 同样验证；
7. 同步协议零改动（payload 字段与 `/api/v1/sync/*` 不变）。

## 5. 明确不做

- 不改同步协议/服务端；
- 不改手机端行为（除共享资源路径外）；
- 不做 OCR 模糊纠错、百度 `granularity=small` 词级坐标（后续再说）；
- 不把词组写进 ECDICT 主库或桌面词典词条（词组只作为词库条目）。

## 6. 风险与决策点

- **资源路径**：共享 `data/phrases/` 还是各自复制；建议共享，打包时复制；
- **坐标空间**：PP-OCR 检测缩放后的框要还原到原图，否则行距/列宽阈值会失真；
- **UI 位置**：词组在单词上方（对齐手机），还是同一张表加“类型”列；建议独立区域；
- **候选数量**：词组候选可能比单词多，表格需要排序/限流或保留“仅新词组”过滤；
- **许可**：词组数据来自 vault（CC BY-NC-SA 4.0）与 english-phrases（CC BY-SA 4.0），
  桌面端发布时同样需要保留 `DATA.md` 里的署名。
