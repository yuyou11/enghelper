# 数据集说明（ECDICT + CET 词表）

本机无法直连 GitHub，两个仓库均通过公共 ghproxy 镜像拉取；大纲 PDF 直接取自教育部考试中心。
拉取日期：2026-11-16。

| 项目 | 来源 | 说明 |
| --- | --- | --- |
| ECDICT | https://github.com/skywind3000/ECDICT（经 `gh-proxy.com`） | 归档 SHA-256 `3b2de3a59a8e25e7d7ca6b73aa64d841c7c711038a78f038a18e670fc56d1212` |
| cet-word-list | https://github.com/JavaProgrammerLB/cet-word-list（经 `gh-proxy.com`） | 归档 SHA-256 `284aa7de7dc57e954b1c8774ac0bb09f0a34db31b888aaa81d4ff14ea3c27a06` |
| 官方大纲 PDF | https://cet.neea.edu.cn/res/Home/1704/55b02330ac17274664f06d9d3db8249d.pdf | 《全国大学英语四、六级考试大纲（2016 年修订版）》，四级/六级分级的原始依据 |

备用镜像：`https://ghfast.top`、`https://ghproxy.net`（均实测可用），`scripts/fetch_data.sh` 会自动探测。

## 目录结构

磁盘上只保留**合并后的汇总版本**，原始下载与未合并的中间版本已清理（总计约 191 MB）。

```
data/
├── ecdict.db                     111 MB, 最终数据库（由下方合并后的 ecdict.csv 构建）
├── fuzzy.bin                     7.4 MB, 桌面端模糊查词的 BK-tree（由 ecdict.db 生成，不入库）
├── repos/
│   ├── ECDICT-master/
│   │   ├── ecdict.csv            63 MB, 770,614 条，已合并 CET 词表与官方级别
│   │   ├── lemma.en.txt          2.3 MB, 词形还原表
│   │   ├── wordroot.txt / resemble.txt   词根表 / 形近词表
│   │   ├── stardict.py           官方 CSV/SQLite 读写接口
│   │   └── ecdict.mini.csv       上游附带的示例小样
│   └── cet-word-list-master/
│       └── word-list.txt         5,377 行，四六级大纲词表（无释义、无级别）
├── cet/
│   ├── cet-levels.csv            7,893 行，从 PDF 恢复的 词 → cet4/cet6 映射（官方口径）
│   ├── cet-words.csv             7,852 条，CET 词表 + 释义 + level 列
│   └── merge-report.txt          最近一次合并的统计
└── meta/
    ├── cet-syllabus.pdf          12 MB, 官方大纲 PDF（级别的原始依据）
    ├── ECDICT-README.md          上游 README 快照
    └── cet-coverage.txt          覆盖率报告
scripts/
├── fetch_data.sh                 一键重跑：拉取 → 解压 → 分级 → 合并 → 建库
├── parse_cet_levels.py           从 PDF 的 ★ 标记恢复四级/六级
├── merge_cet_into_ecdict.py      把 CET 词表与级别合并进 ecdict.csv
├── build_ecdict_db.py            ecdict.csv → ecdict.db
├── build_fuzzy_index.py          ecdict.db → data/fuzzy.bin（桌面端模糊查词）
└── check_cet_coverage.py         词表与词典比对，导出 cet-words.csv
```

`.gitignore` 只忽略原始下载、未合并的全量版本、`ecdict.csv.orig` 和生成的 `*.db`
（以及 `data/fuzzy.bin`）；合并后的 `ecdict.csv` 与 `data/cet/*` 是要纳入版本管理的产物。

已清理的内容（都能用 `scripts/fetch_data.sh` 重新获取）：

- `data/downloads/*.zip`（80 MB 原始归档）
- `stardict.csv` / `stardict.7z`（全量 340 万词条版本，未合并 CET，272 MB）
- `ecdict.csv.orig`（合并前的原始 CSV，63 MB）
- `cet-word-list-master/workspace/`（12 MB 大纲 PDF 截图）
- `meta/cet-syllabus.txt`、`meta/cet-layout.txt`（PDF 文本中间产物）

## ecdict.db

`ecdict.db` 是（合并后的）`ecdict.csv` 的 SQLite 版本，770,614 条，索引在 `word` / `sw` 上；
再叠加 English Vocabulary Vault 词书、并按官方大纲重跑四六级后为
**771,045 条、34,529 条带考试标签**（其中 cet4/cet6 共 8,006 条）：

```
$ sqlite3 data/ecdict.db "select word, phonetic, translation from stardict where word='abandon'"
abandon|ә'bændәn|vt. 放弃, 抛弃, 遗弃, 使屈从, 沉溺, 放纵\nn. 放任, 无拘束, 狂热
```

仓库里提交的是压缩快照 `data/ecdict.db.xz`（33 MB，解压 118 MB），首次拉取后运行：

```bash
python3 scripts/install_ecdict_db.py        # 解压并校验 771,045 条，同时生成 data/fuzzy.bin
python3 scripts/install_ecdict_db.py --check
```

`--no-fuzzy` 只恢复词典、跳过模糊索引；索引已存在且比数据库新时会直接复用。

不要用 `build_ecdict_db.py` 从 `ecdict.csv` 重建来替代它：只有 770,614 条基础词条，
缺 431 个词书新增词和词书合并标签。

字段：

| 字段 | 含义 | 非空率 |
| --- | --- | --- |
| `word` | 单词（`COLLATE NOCASE`，另有自增 `id`） | 100% |
| `sw` | 去掉非字母数字并转小写后的模糊匹配键 | 100%（构建时生成） |
| `phonetic` | 音标 | 28% |
| `definition` | 英文释义 | 21% |
| `translation` | 中文释义（`\r\n` 转义成字面量） | 100% |
| `pos` | 词性占比，如 `n:46/v:54` | 基础版为空，全量版 52,527 条 |
| `collins` | 柯林斯星级 1–5 | 1.8% |
| `oxford` | 是否牛津 3000 核心词 | 0.4% |
| `tag` | 空格分隔的考试标签 | 2%+（合并后增加） |
| `bnc` / `frq` | BNC / COCA 词频排名，0 表示无 | 各约 5.9 万条 |
| `exchange` | 词形变化 `p:/d:/i:/3:/r:/t:/s:/0:` | 12.5% |
| `detail` / `audio` | 扩展 JSON / 发音地址（上游未填充） | ≈0 |

标签取值只有 8 个：`zk` 中考、`gk` 高考、`cet4`、`cet6`、`ky` 考研、`toefl`、`gre`、`ielts`。

`cet4`/`cet6` 已按官方大纲统一：带 `cet4` 的 6,287 条、带 `cet6` 的 1,723 条（其中 5 条同形异义词两级都有），
两者合计 8,005 条，与大纲词表的词典词形数一致。

## CET 分级与合并（口径：以官方大纲为唯一标准）

**问题**：cet-word-list 的 `word-list.txt` 只保留词形，不含四级/六级信息——PDF 里六级词用
`★` 标出，转写时星号被一并去掉了；而且词表带 OCR 痕迹（`hono(u)r`、`analytic(al)`、
`bank¹`、`-ice`）。ECDICT 自带的 CET 标签则是另一套口径，与大纲冲突较多。

**解法**：从官方 PDF 的文本层按坐标还原表格（PDF 为字距排版，单词被拆成重叠的字形框，
`pdftotext -bbox-layout` 给出每个字形的 x/y，按行聚类后再按 x 方向拼接）：

- 解析出 5,375 行、5,296 个唯一词头（PDF 声明 5,418 词目，差 43 行：文本层里个别行被拆散）
- 其中带 ★ 的 1,262 个词头 = 六级，其余 4,113 = 四级；派生词（`able ability`）随词头继承级别
- 生成 `data/cet/cet-levels.csv`：7,893 行（5,375 词头 + 2,518 派生），6,200 条四级 / 1,693 条六级
- 星号识别做过像素级校验：把 129 个表格页渲染成位图，逐个词行检查词头左侧栏（x≈52–80pt）
  是否有墨迹，与文本层 ★ 的判定结果完全一致（1,263 命中 / 4,114 未命中，零分歧）

**合并规则**（`scripts/merge_cet_into_ecdict.py`，默认即"官方为准"）：

1. **先清空**所有词条原有的 `cet4`/`cet6` 标签，不再继承 ECDICT 旧口径；
2. 词表里的 `hono(u)r`、`bank¹`、`a/an`、`analyze/-yse` 展开成真实词形后再查官方级别，
   变体同时命中时全部打标；
3. 官方给了什么级别就打什么：绝大多数词一个级别，5 个同形异义词（`appropriate`
   `converse` `despatch` `invalid` `staple`）在大纲里分列四级/六级，因此保留双标签；
4. 大纲没有的词，即便 ECDICT 原来标了 CET，也**去掉**该标签；
5. 标签统一按 `zk gk cet4 cet6 ky toefl ielts gre` 的顺序输出，全库一致。

**结果**（相对上一版 ECDICT 标签）：

| 项 | 数量 |
| --- | --- |
| 大纲内的词典词形 | 8,005 |
| 级别与大纲不符、已改正 | 3,943 |
| 原来漏标、已补上 | 67 |
| 大纲未收、已去掉 CET 标签 | 806 |
| 本来就一致 | 3,994 |
| 最终：cet4 / cet6 / 双标签 | 6,282 / 1,718 / 5 |
| 新增词条 | 3 条（`babyboomer`、`microwavable`、`coup d'état`） |
| 词表覆盖 | 7,858 / 7,858 = 100% |

**口径说明（重要）**：大纲明确"派生词原则上不单列"，所以 `absolutely`、`annually` 这类
派生词虽然在大纲词汇范围内，但**不是词表条目**，现在不带 CET 标签（共 806 个）。这符合
"标签 = 该词是大纲词表条目"的定义；若你的应用希望派生词继承词头级别，需要额外按
`exchange`/lemma 做一次传播，属于另一种口径。

**已知偏差**：PDF 表格末尾印着 `5418  2551`。5,418 与逐页统计吻合，但 2,551 与 1,262 个 ★
对不上，而文本层与渲染像素双重校验都确认表格里只有 1,262 个星号，推测 2,551 是按含派生词
的口径统计的六级词数（`cet-levels.csv` 里带 ★ 的派生词共 1,693 条，仍不等于 2,551）。
分级本身以星号为准，未受该数字影响。

**切换口径**：`--keep-existing-tags` 回到旧的"只补空缺"行为；`--dry-run` 只出报告不写文件；
其余参数见 `--help`。合并幂等，重复执行第二次起 `already correct = 8005`、零改动。

## 中考 / 高考标签（2026-11-24，官方课标口径）

**问题**：前一天合并 English Vocabulary Vault 时，zk/gk 是 385 本商业词书的**并集**，
同一本"中考词汇"里既有黑体必背词，也有白体拓展词、短语和超纲词，于是 zk 涨到 3,667、
gk 涨到 12,384。这个数字不代表官方要求。

**来源**：

- **中考**：《义务教育英语课程标准（2022年版）》三级词汇表，官方 PDF（教育部发布，
  地方教育局镜像 <http://www.hbbd.gov.cn/ztfw/jyly/xxrx/wyk/202305/t20230516_1439107.shtml>）。
  PDF 为扫描件，用 `pdftoppm` + `tesseract` 按左右两栏 OCR 附录 3（第 105–135 页）；
  课标声明 1,600 词，其中 `a/an`、`actor/actress` 按词条拆开后是 1,608 条。
  另把课标单独列出的**数词、月份、星期、国家/国籍、常见机构缩写**（132 条）作为附录加入。
- **高考**：《普通高中英语课程标准（2017年版2025年修订）》附录 2 的 3,100 词表，
  来源 GitHub `laoshuikaixue/gaokao-3100-wordlist`（通过 raw.githubusercontent 下载；
  仓库同时附官方课标 PDF 和 2026 校正版词表）。词表 3,160 行（含 `a`/`an`、`a.m.` 等写法）。

**规则**（`scripts/align_zk_gk_tags.py`）：

1. 先清空全库 zk/gk 标签；
2. 只给官方词表命中的词打标，高考词表是累计表，另把中考词表补进 gk，保证 gk ⊇ zk；
3. 课标用英式拼写时，ECDICT 里对应的美式拼写也一起打标
   （centre/center、colour/color、yogurt/yoghurt、maths/math 等）；
4. cet4/cet6/ky/toefl/ielts/gre 等其他标签不动，tag 顺序不变；
5. 官方词表里 ECDICT 没有的只有 `café` 一条，报告里列出但不插入。

**结果**（2026-11-24）：

| 项 | 重算前 | 重算后 |
| --- | --- | --- |
| zk 中考 | 3,667 | **1,749** |
| gk 高考 | 12,384 | **3,278** |
| 带考试标签的词 | 36,144 | 34,529 |
| 手机离线词典 | 51,512 | 50,471 |
| 实际更新行 | — | 9,948（9,851 行移除旧标签、97 行补标） |

命令：

```bash
python3 scripts/align_zk_gk_tags.py --dry-run   # 预览
python3 scripts/align_zk_gk_tags.py --apply     # 写库（自动备份 data/ecdict.backup-*.db）
python3 mobile/scripts/build_mobile_dict.py     # 重建手机离线词典
```

云端 base 已用 `scripts/dict_delta.py diff` 生成 9,948 行 / 2.1 MB 增量并应用；
应用前备份在服务器 `/root/ecdict.backup-zk-gk-20261124-1246.db`。

**以后再用第三方词书**：中高考词书普遍分黑体（必背）和白体（拓展/阅读词汇），
只取**黑体**条目补词；白体词不能打 zk/gk 标签。

## 英语词书合并（English Vocabulary Vault）

ECDICT 自带的标签只覆盖 15,470 个词，而市面上的考试词书（中考 / 高考 / 四六级 / 考研 /
托福 / 雅思 / GRE）收录的词远不止这些。为此增加了一条可重复执行的词书合并流程：

- 来源：[lilinji/English](https://github.com/lilinji/English)（English Vocabulary Vault，
  960+ 本词书，**CC BY-NC-SA 4.0**，仅供非商业使用；二次分发需保持相同协议并署名）。
- 代理：GitHub 通过 `https://gh-proxy.com` 访问（`scripts/fetch_vocab_vault.py --proxy`）。
- 只下载 8 类考试对应的 385 本 `.xlsx`（约 102 MB），不拉全仓 525 MB 的 PDF/PPT。

流程：

```bash
python3 scripts/fetch_vocab_vault.py                 # 下载 385 本考试词书（走代理）
python3 scripts/merge_vocab_vault.py --dry-run       # 预览
python3 scripts/merge_vocab_vault.py --apply         # 合并进 data/ecdict.db（自动备份）
python3 mobile/scripts/build_mobile_dict.py          # 重建手机端 50,471 词离线词典
```

口径：

1. 只把**单字词**作为新词条写入；词书里的短语/搭配（12,133 条）默认跳过，
   需要时加 `--phrases`。中文释义为「无」「找不到解释」等无效值的也跳过。
2. 已有词只**并集**补 tag，不删原有标签；tag 统一按
   `zk gk cet4 cet6 ky toefl ielts gre` 排序。
3. 已有词的空音标 / 空释义才用词书内容填充，不覆盖 ECDICT 原值。
4. **CET 口径变化**：`merge_cet_into_ecdict.py` 的"以官方大纲为唯一标准"仍是建库规则；
   本次词书补标是在其后做并集，因此部分大纲外的词重新带上了 cet4/cet6。
   如需恢复严格大纲口径，重新运行 `scripts/merge_cet_into_ecdict.py` 即可（会清空后重打）。

结果（2026-11-23）：

| 项 | 变更前 | 变更后 |
| --- | --- | --- |
| ECDICT 词条 | 770,614 | 771,045 |
| 带考试 tag 的词 | 15,470 | 36,144（当时口径；zk/gk 已于 2026-11-24 按官方课标重算） |
| 手机离线词典 | 38,282 | 51,512（重算后 50,471） |
| 云端词典版本 | v0（base 770,614） | v0（base 771,045；overlay 仍为空） |

云端不需要重建 overlay：新词直接写进服务器只读 base 库（`scripts/dict_delta.py` 生成
6.7 MB 增量，在服务器上 3 秒应用），手机联网查这些词时按 base 条目返回；
离线部分由新版 APK 内置的 50,471 词词典覆盖。

## 手机端词组：词典层与 OCR 匹配索引

ECDICT 的 36.6 万条多词条目基本没有 zk/gk/cet4/cet6 标签（带这四类标签的只有 7 条），
所以手机端考试词书原来只有单词。词组数据统一由
`scripts/import_english_phrases.py` 从两个来源生成 `data/vault/phrases-extra.tsv`：

- 本地 vault 词书里的词组（人工整理，带考试标签；CC BY-NC-SA 4.0）。
- [Akiyama-sama/english-phrases](https://github.com/Akiyama-sama/english-phrases)
  （CC BY-SA 4.0，上游 [2ndLA/english-phrases](https://github.com/2ndLA/english-phrases)）：
  `lists/` 按考试分好短语（cet4/cet6/考研/高考/中考/托福/雅思/GRE），
  `output/englishPhrase.json` 提供中文释义与例句。上游 README 把 `tran`/`sCN` 写反了，
  实际 `sCN` 才是释义、`tran` 是例句译文，脚本按实际数据读取。

清洗口径：

1. 词组 2–5 词、纯英文（允许 `'` 和 `-`），丢弃 `…`/省略号占位、数字、超长条目。
2. 必须有中文释义；丢弃「无」、交叉引用（`同“x”`、`的变体`、`= x`）、网页残留
   （范文/例句/网络释义）和 `[医][计][法]…` 领域词条。
3. `sb.'s` / `one's` / `sb's` 归一到同一个 key 去重；展示优先保留 `one's` 写法。
4. 同一词组在 vault 与 english-phrases 都出现时，tag 取并集；vault 释义若带
   `un./na.` 前缀，改用 english-phrases 的简洁释义，并去掉词性前缀。
5. 只保留带考试标签的行；`tem4/tem8` 没有对应 EngHelper 标签，不导入。

### 1. 词典词组层（实验，默认关闭）

为避免影响打卡、词书等主流程，`build_mobile_dict.py` **默认不加载词组层**：

```bash
python3 scripts/import_english_phrases.py       # 下载/缓存 + 清洗 + 合并 -> data/vault/phrases-extra.tsv
python3 mobile/scripts/build_mobile_dict.py \
    --extra data/vault/phrases-extra.tsv       # 可选：把词组写进手机词典（默认 50,471 条）
```

启用后实测（2026-12-04，仅供评估）：

| 项 | 变更前 | 变更后 |
| --- | --- | --- |
| 手机离线词典 | 50,471 | 59,982 |
| 其中词组 | 8,112 | 17,623 |
| 四级词条 | 6,288 | 9,989（含 3,701 条词组） |
| 六级词条（累计） | 8,006 | 13,772 |
| 手机词典原始大小 | 4.97 MB | 5.66 MB |

### 2. OCR 词组匹配（P1 同行 + P2 跨行/分栏，手机/桌面共用）

手机词典默认不带词组条目，OCR 建库单独加载一个匹配索引（手机和桌面读同一份生成物）：

```bash
python3 scripts/build_phrase_index.py           # phrases-extra.tsv -> data/phrases/{phrases,lemmas}.json
```

- `data/phrases/phrases.json`：16,951 条 `[phrase, translation, tag, core]`，1.10 MB；
  `data/phrases/lemmas.json` 另存 9,342 个“变形 → 原形”映射（0.18 MB）。
  桌面端直接从 `data/phrases/` 读取（DEB/RPM 安装到 `/usr/share/enghelper/phrases/`，
  Windows 打进 `data/phrases/`），APK 由 `build_apk.sh` 复制到 `mobile/www/`；首次 OCR 时懒加载。
  不增加词典条目数量。`lemmas` 用于 `gave up → give up` 这类匹配；先按原样匹配，失败再按原形重试，
  所以 `be supposed to` 这种本身带变形词的词组不受影响。
- 识别结果页把「词组候选」排在「识别结果」之前；每张卡片显示**核心词**（第一个实词，
  如 `give up → give`、`in advance → advance`），不再显示等级标签。命中词组可勾选加入
  当前词库；已在词库的显示为「已在词库」并禁用。
- 桌面端（`desktop/enghelper/phrases.py`）是同一套规则的纯 Python 移植：OCR 页上方是词组候选
  （可单独「加入选中的词组」），下方是原有单词候选；没有 `data/phrases/` 时只是没有词组候选，
  不影响启动和单词识别。打包缺失时构建脚本只给 warning。
- 分栏（P2）：用每行的 `box` 做水平投影找竖直空白槽，把行分到不同列；阅读顺序改为
  按列从上到下，**列与列之间永远不做拼接**。百度 OCR 从 `words_result[].location` 取
  `box`，PP-OCR 直接使用检测框（已是原图坐标）。
- 跨行（P2）：同一列内，只有同时满足以下条件才允许把上一行末尾和下一行开头拼起来：
  行距不超过约 1.2 倍行高、上一行没有句末标点（`.!?;:。！？；：`）、上一行宽度达到该列
  宽度的 70%、上一行至少 3 个词、下一行以小写字母开头；一个词组最多跨 2 行。
- 没有坐标的旧接口/数据会退回 P1 的“只看单行”行为。
- 词形变化：匹配时先按原 token 查词，再按 `lemmas.json` 还原后的原形查一次。
- 可分动词：同一行内允许动词和副词/介词之间隔 1–2 个词，例如 `give it up` → `give up`、
  `took a day off` → `take off`；只在同一行内生效，避免散文里大量误配。
- 已知边界：被检测框合并成一行的大跨度两列内容无法再拆；跨行判定和可分动词都是
  启发式，仍以候选勾选确认为准；一个词组最多跨 2 行。
- 「设置 → 关于」的版本号改为读取已安装 APK 的 `versionName`（`Bridge.appVersion()`），
  不再在 `app.js` 里写死；浏览器预览显示「开发预览」。
- `build_apk.sh` 在 `phrases-extra.tsv` 存在时会自动重新生成索引并复制到 `mobile/www/`；
  没有该文件则不打包词组候选。
- 回归测试：`node mobile/scripts/mobile_phrase_test.js`；
  桌面端 `QT_QPA_PLATFORM=offscreen python3 -m unittest desktop/tests/test_phrases.py`。

`phrases-extra.tsv`、`data/phrases/`、`mobile/www/phrases.json` 与上游下载缓存
（`data/repos/english-phrases/`）都在 `.gitignore` 里；手机词典 JSON 由构建脚本生成，也不入库。

## OCR 识别词的形近替换与模糊匹配

OCR 拆出的词在词典里查不到时，识别流程分两步补救（都在手机端本地完成）：

1. **形近替换**（优先）：按常见手写/印刷混淆表尝试一次替换，命中即停止、不再进入模糊匹配。
   混淆表以 `cl↔d`、`r↔v`、`a↔d` 开头，另含 `rn↔m`、`vv↔w`、`i↔l`、`0↔o`、`1↔l`、`s↔5`、
   `t↔f`、`b↔h`、`n↔h`、`g↔q` 等；同一对里优先取词频更高的词。结果留在「识别结果」里，
   右侧「新词」标签变成黄色。
2. **模糊匹配**：形近替换也失败时，用 BK-tree 查编辑距离 2 以内的词。命中的词单独列在
   「识别结果」下方的「模糊匹配」区块：显示匹配词，右侧灰色显示原识别词，点中间可弹出
   该词全部 r=2 候选并替换。r=2 也没有结果的词显示为灰色「无匹配」，不能勾选。

两组结果都可以勾选加入当前词库；「生成词表」会合并两组里已匹配的词。

## 电脑端模糊查词索引（BK-tree）

单词查询有前缀 / 精确 / 包含 / **模糊** 四种模式；其他模式查不到词时，也会用同一个索引
给出「猜你想找」（候选词可点击，直接再查一次）。

- 生成：`python3 scripts/build_fuzzy_index.py`；`install_ecdict_db.py`、DEB/RPM 和 Windows
  构建脚本都会在索引缺失或比数据库旧时自动生成。输入是 `data/ecdict.db` 中可索引的词头
  （单个英文 token，含 `o'clock` / `well-being`，2–32 字符），共 401,467 条，输出
  `data/fuzzy.bin`（7.4 MiB），构建约 18 s。
- 格式：与手机端相同的 `EFZ1` 容器（magic + 版本/半径 + 小写词条 blob + 每节点
  `u24 edge_start` / `u16 child_count` + 边表 `u24 child` / `u8 distance`），只存拓扑和
  词条，释义仍来自 `ecdict.db`；`data/fuzzy.bin` 在 `.gitignore` 里。
- 查询：默认编辑距离 1，并额外检查相邻字母换位（`recieve → receive`、`teh → the`）；
  「模糊匹配」模式在 1 编辑仍无结果时再放宽到 2。纯 Python 下 r=2 的 BK-tree 遍历约
  0.3 s，因此只作为显式模式的兜底，自动建议始终走 r=1（10–50 ms）。
- 排序：先按编辑距离，再用 COCA/BNC 词频分档与公共前缀加权，最后取 ECDICT 词条按常用度
  排序，让 `recieve → receive`、`definately → definitely` 排第一。
- 降级：`data/fuzzy.bin` 缺失或损坏时，模糊模式提示生成命令，其余模式和启动不受影响。
- 测试：`desktop/tests/test_fuzzy.py`（临时小索引单测）以及依赖真实索引的 DictDB / UI 用例。

## 手机端模糊查词索引（BK-tree）

查词模式有前缀 / 精确 / 包含 / **模糊** 四种；选「模糊」时直接在 `mobile/www/fuzzy.bin`
里做编辑距离 2 的 BK-tree 查询。其他模式没查到词时，也会用它给出「猜你想找」。

- 生成：`python3 mobile/scripts/build_fuzzy_index.py`（`build_apk.sh` 会按需自动执行）；
  输入是 `mobile/www/dict/*.json`，输出 918 KiB，节点顺序存放小写词条。
- 格式：`EFZ1` 头 + 词条 blob + 每节点 `u24 edge_start` / `u16 child_count` +
  边表 `u24 child` / `u8 distance`；只存拓扑和词条，不含释义，释义仍来自原词典。
- 规模：50,471 个节点、918 KiB；构建约 1.6 s，桌面 Chromium 中一次 r=2 查询约 7 ms。
- 排序：先按编辑距离，再用词频分档和公共前缀加权，让 `recieve → receive`、
  `definately → definitely` 排到候选第一；3–4 个字母的短词只查编辑距离 1。
- 索引缺失或版本不匹配时自动降级为普通查词，不影响应用启动。

## 手机端词库存储（v2）

移动端仍用一个 JSON 保存设置、词库、打卡与同步状态，但 v2 把**词库主体**和
**可重建的大缓存**分开，并修掉了“用词库名当主键、没有索引、没有迁移版本”这三处
历史补丁：

| 文件（Android `filesDir`） | 内容 |
| --- | --- |
| `enghelper.json` | `version: 2`、settings、books、current/currentId、account、session、sync（不含 snapshot）、checkins、checkinSeen |
| `aux-sync-snapshot.json` | 同步指纹快照（只随同步变化） |
| `aux-dict-cache.json` | 云端词典增量缓存（最多 5,000 条） |
| `enghelper.json.bak` | 主文件上一份可用副本 |

每个词条仍是
`{word, phonetic, translation, definition, tag, source, note, added_at, updated_at, mastered}`；
`word` 是展示值，所有比较用小写 key。

v1 → v2 迁移（加载时自动执行）：

1. `current`（词库名）解析成 `currentId`；旧字段保留写出，旧版本仍可读取；
2. 每个词库按小写 `word` 去重，保留 `updated_at` 较新的条目；
3. 主文件里遗留的 `sync.snapshot` / `dict` 迁移到 aux 文件，下次保存后主文件不再包含它们；
4. 重复的 book id 会被重新分配（同步以 id 为主键）。

优化点：

- **词索引**：`WeakMap<book, Map<lower, entry>>`，不参与序列化；`bookHasWord()` /
  `addEntries()` 从 O(n) 变成 O(1)，条目结构变化时失效重建；
- **保存**：120 ms 去抖 + 序列化结果对比，内容没变就不写；主文件与 aux 分开写，
  改一个词不再重写同步快照和词典缓存；
- **导入**：校验 `format`（存在时必须等于 `enghelper.wordbook`），拒绝外部 JSON；
- **库内搜索**：输入去抖 120 ms。

实测（10,000 条，浏览器预览；手机约慢 2–5 倍）：

| 项 | 变化 |
| --- | --- |
| 200 次 `bookHasWord` | 17.9 ms → 0 ms（索引命中） |
| 主文件大小 | 1.97 MB（不含快照/缓存；旧结构含快照约 +0.25 MB） |
| `JSON.stringify(state)` | 5.1 ms |
| 同步指纹快照 | 移出主文件，仅同步时写 |

回归测试：

```bash
node mobile/scripts/mobile_state_test.js   # 迁移、去重、索引、aux 拆分、无变化不写、重载
```

## 重新拉取 / 更新

```bash
./scripts/fetch_data.sh          # 缺什么补什么，然后分级 + 合并 + 建库
FORCE=1 ./scripts/fetch_data.sh  # 强制重新下载（会覆盖 ecdict.csv，需重跑合并）
```

注意：合并是**就地修改** `ecdict.csv`，默认不留备份（需要时加 `--backup` 生成 `ecdict.csv.orig`）。
脚本幂等，重复执行只显示 `already correct = 8005`。`fetch_data.sh` 只在"文件不存在"时才重新下载
和解压，因此不会覆盖已合并的 CSV；只有删掉 `data/repos/` 才会拿回未合并的原始数据。

`parse_cet_levels.py` 依赖 `pdftotext`（poppler-utils）；`stardict.7z` 解压依赖 `7z`。

想改用全量 340 万词条的 `stardict.csv`（约 500 MB、耗时约 90 秒，未做 CET 合并）：

```bash
python3 scripts/build_ecdict_db.py \
    --csv data/repos/ECDICT-master/stardict.csv --out data/stardict.db
```

## 本地 OCR 模型（PP-OCRv6_tiny）

桌面版和 Android 版共用同一套 PP-OCRv6_tiny 检测 + 识别模型；桌面用 Python +
onnxruntime，手机用 Java + onnxruntime-android，模型文件完全相同：

```
data/ocr/ppocr/
├── det.onnx          1.7 MB, DBNet 文本检测（输入 1×3×H×W，ImageNet 归一化）
├── rec.onnx          4.3 MB, CTC 文本识别（输入 1×3×48×W，输出 1×T×6906 概率）
├── ppocr_keys.txt    6,904 字符表（空白符 0，空格符 6905）
└── meta.json         来源与 SHA-256
mobile/assets/ppocr/  Android 构建时打进 APK 的同一组文件（另含说明）
```

- 来源：<https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_det_onnx>、
  <https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_rec_onnx>（Apache-2.0）。
- 检测后处理：阈值 0.2 / 框分数 0.4 / unclip 1.4；识别：CTC 贪心解码。
- 模型支持中文、英文、日文等 49 种语言；桌面版再把识别出的文字拆成英文单词。
- 重新下载 ONNX 文件（字符表随仓库提供）：

```bash
python3 scripts/fetch_ocr_models.py
```

`scripts/fetch_ocr_models.py` 从 hf-mirror 下载两个 `inference.onnx` 并更新
`meta.json` 的 SHA-256。运行时只需要 `onnxruntime` + `numpy`（手机端是
`onnxruntime-android`），不需要 PyTorch / PaddlePaddle。

SHA-256：

```
193bab7a04fca699a6c82e6abb5b81bdb28177f0abd4062552b04908dafb19f8  det.onnx
9ef676d6ed3c88256a2d92c640c44f25b0c40947e111b14b8be8f594091563e6  rec.onnx
c5cbe34ef40c29c4df07ed012bf96569cb69a2d2a01a07027e9f13cb832bd9cd  ppocr_keys.txt
```

## 许可

ECDICT 为 MIT 许可（见 `data/repos/ECDICT-master/LICENSE`），可自由用于个人项目；
CET 词表与大纲 PDF 来自教育部考试中心，仅作学习用途。
PP-OCRv6 模型为 Apache-2.0 许可（PaddlePaddle）。

手机端词组层包含两份第三方数据，发布/分发时需保留署名：

- English Vocabulary Vault（词书与词组）：CC BY-NC-SA 4.0，非商业使用、相同方式共享。
- [Akiyama-sama/english-phrases](https://github.com/Akiyama-sama/english-phrases)：CC BY-SA 4.0，
  上游 2ndLA/english-phrases；其中的释义与例句由 LLM 生成，仅作学习参考。
