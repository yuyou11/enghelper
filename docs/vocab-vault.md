# 词书补标、扩词与四六级口径（1.10.1 / 1.10.2）

把 [English Vocabulary Vault](https://github.com/lilinji/English) 的考试词书合并进
ECDICT，为云端 base 库和手机离线词典补上缺失的单词与考试标签。

- 日期：2026-11-23
- 来源许可：**CC BY-NC-SA 4.0**（署名、非商业、相同协议分享）——本项目只在个人学习
  工具中使用；若将来商用，需要替换该数据源。
- 代理：GitHub 经 `https://gh-proxy.com` 访问（`scripts/fetch_vocab_vault.py` 的
  `--proxy` 参数，可换成自己的代理或直连）。

## 数据量

| 项 | 数值 |
| --- | --- |
| 下载词书 | 385 本（8 类考试，102 MB，全部 xlsx） |
| 解析出的唯一词条 | 49,243 |
| ECDICT 已有、补 tag | 34,134（27,860 个单字词 + 6,274 个短语） |
| ECDICT 没有、新增单字词 | 431（过滤掉 12,133 条短语/无效释义） |
| 新增标签组合 | 69,174 |

## 结果

| 项 | 变更前 | 变更后 |
| --- | --- | --- |
| ECDICT 词条 | 770,614 | 771,045 |
| 带考试 tag 的词 | 15,470 | 36,144（四六级重跑后） |
| 手机离线词典 | 38,282 | 51,512（四六级重跑后） |
| 手机 APK | 1.10.0 | 1.10.2（versionCode 46） |
| 云端 base 库 | 770,614 | 771,045 |
| 云端 overlay | v0 / 0 条 | v0 / 0 条（未写，避免 3 万多行增量同步） |

云端只替换了 base 库里的变更行：`scripts/dict_delta.py` 生成 6.7 MB 的 TSV 增量，
在服务器上应用 34,134 条 `UPDATE` + 431 条 `INSERT`，耗时约 3 秒；overlay 保持空，
所以手机端的 `changes` 游标不会因为这次数据更新暴涨。

## 命令

```bash
# 1. 下载词书（走代理）
python3 scripts/fetch_vocab_vault.py --workers 8

# 2. 合并进 data/ecdict.db（自动备份；--dry-run 先看统计）
python3 scripts/merge_vocab_vault.py --apply

# 3. 重建手机离线词典
python3 scripts/build_mobile_dict.py

# 4. 生成云端增量，并在服务器上应用（root 权限）
python3 scripts/dict_delta.py diff \
    --old data/ecdict.backup-20261123-104929.db --new data/ecdict.db \
    --out data/vault/ecdict-delta.tsv
scp data/vault/ecdict-delta.tsv scripts/dict_delta.py root@101.201.154.91:/root/
ssh root@101.201.154.91 '
  cp -a /var/lib/enghelper/ecdict.db /root/ecdict.backup-$(date +%Y%m%d-%H%M).db &&
  systemctl stop enghelper-sync &&
  python3 /root/dict_delta.py apply --db /var/lib/enghelper/ecdict.db --delta /root/ecdict-delta.tsv &&
  systemctl start enghelper-sync'

# 5. 重建 APK
bash scripts/build_apk.sh          # dist/EngHelper-1.10.2.apk
```

## 四六级口径重跑（1.10.2）

词书自带的 cet4/cet6 标签会偏离官方大纲（同一词在不同词书里级别不一致，也有大纲外
的词被打标）。1.10.2 在词书合并之后，用 `scripts/align_cet_levels_db.py` 把官方 2016
大纲重新套到数据库上（等价于 `merge_cet_into_ecdict.py` 的权威模式，只是直接改 SQLite）：

```bash
python3 scripts/align_cet_levels_db.py --dry-run
python3 scripts/align_cet_levels_db.py --apply
python3 scripts/build_mobile_dict.py
```

| 项 | 词书合并后 | 四六级口径重跑后 |
| --- | --- | --- |
| 带 cet4/cet6 的词 | 15,163 | 8,006（cet4 6,283 / cet6 1,718 / 双标 5） |
| 带考试 tag 的词 | 37,355（补标后） | 36,144（重跑后） |
| 手机离线词典 | 52,321（补标后） | 51,512（重跑后） |
| 移动端标签被纠正 | — | 14,408 行（7,157 去标签 + 7,251 改级别） |

重跑后 `impression` 只剩 `zk gk cet4 ky toefl ielts gre`（大纲中没有 cet6），
`abandon` 为 `gk cet4 ky toefl ielts gre`。云端 base 也用同一份 delta 更新
（`data/vault/ecdict-cet-delta.tsv`，14,408 行 / 3.3 MB）。

## 备份与回滚

- 本地合并前：`data/ecdict.backup-20261123-104929.db`（md5 与服务器旧库一致）。
- 服务器：`/root/ecdict.backup-20261123-1149.db`（应用增量前的原库）。
- 回滚云端：

  ```bash
  systemctl stop enghelper-sync
  cp -a /root/ecdict.backup-20261123-1149.db /var/lib/enghelper/ecdict.db
  systemctl start enghelper-sync
  ```

## 口径与已知偏差

1. 只把**单字词**作为新词写入；词书里的短语/搭配（12,133 条，其中 6,022 条有中文释义）
   默认跳过，需要时用 `merge_vocab_vault.py --phrases`。
2. 已有词只做 tag **并集**，不删原标签；tag 顺序统一为
   `zk gk cet4 cet6 ky toefl ielts gre`。
3. 词书的中文释义质量参差：过滤掉了「无」「找不到解释」「＝…」「《…词典》」等无效值，
   仍有个别意译偏差（例如 `profit-monger → 利润巨人`、`re-shelve → 重新开始`）。
   这些词只占新增 431 条的一小部分，后续可以在手机端管理员页或 `dict_admin.py` 里修正。
4. CET 口径：`merge_cet_into_ecdict.py` 的「以官方大纲为唯一标准」仍是建库规则，本次是在
   其后做并集，因此部分大纲外词重新带上了 cet4/cet6。要恢复严格大纲口径，重新跑
   `merge_cet_into_ecdict.py`（会先清空 CET 标签再按大纲重打）。
5. 手机端 `state.dict.version` 仍是 0：本次没有写 overlay，所以云端 `changes` 为空；
   新词靠 base 查询和 1.10.2 内置词典生效，不会触发一次 3 万条的增量下载。

## 2026-11-24 中考 / 高考标签纠偏（官方课标口径）

上面的词书合并把 zk/gk 做成了所有商业词书的并集，导致 zk 3,667、gk 12,384——
商业词书里白体拓展词、短语和超纲词都算进去了。现在改为官方课标词表：

- **中考**：《义务教育英语课程标准（2022年版）》三级词汇表（声明 1,600 词；
  按 `a/an`、`actor/actress` 拆分后 1,608 条）＋课标附录的数词 / 月份 / 星期 /
  国家 / 机构缩写（132 条）。官方 PDF 为扫描件，按左右两栏 OCR 得到词表，
  OCR 结果再与 ECDICT 逐词核对、修正（`corn`、`AI`、`a.m.`、`p.m.`、`Mr/Mrs/Ms` 等）。
- **高考**：《普通高中英语课程标准》附录词汇表 3,100 词（2025 修订版，含义务教育词汇），
  3,160 行。来源：`github.com/laoshuikaixue/gaokao-3100-wordlist`，通过
  raw.githubusercontent.com 下载（GitHub 代理可用 `gh-proxy.com`）。
- 高考是累计词表，所以再把中考词表补进 gk，保证 gk ⊇ zk；英式拼写对应的美式拼写
  （centre/center、colour/color、yogurt/yoghurt 等）在 ECDICT 同时打标。

结果与命令见 `DATA.md` 的「中考 / 高考标签」一节：

| 项 | 旧口径 | 新口径 |
| --- | --- | --- |
| zk | 3,667 | 1,749 |
| gk | 12,384 | 3,278 |
| 带考试标签 | 36,144 | 34,529 |
| 手机离线词典 | 51,512 | 50,471 |

云端 base 已应用 9,948 行增量（2.1 MB），应用前备份在服务器
`/root/ecdict.backup-zk-gk-20261124-1246.db`。本地词表与报告在
`data/meta/official-vocab/`，重跑脚本为 `scripts/align_zk_gk_tags.py`。

**第三方词书的黑体/白体**：如果以后还需要用商业中高考词书补词，只把**黑体（必背）**
条目打进 zk/gk；白体、拓展、阅读词汇不能打标。这次官方词表已足够，所以没有再从
xlsx 词书取 zk/gk。
