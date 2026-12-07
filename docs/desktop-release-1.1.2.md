# EngHelper 电脑版 1.1.2 更新说明

- 版本：**1.1.2**
- 安装包：`enghelper_1.1.2_all.deb`（Ubuntu / Debian）；RPM spec 与 Windows 安装脚本已同步到 1.1.2
- 可直接覆盖安装 1.1.0 / 1.1.1，词库、设置、账户和同步状态保留。

## 一、OCR 词组候选（1.1.1）

手写/拍照识别不再只拆单词，还会给出常见词组：

- OCR 页上方新增「词组候选」，下方保留原来的「单词候选」；
  「加入选中的词组」和「加入选中的单词」分开操作，「全选新词」同时作用于两张表。
- 与手机端共用同一套 `data/phrases/` 索引（16,951 条词组 + 9,342 条变形映射）：
  支持跨行匹配、分栏按列读取（列与列不误拼）、词形还原（`gave up → give up`）
  和可分动词（`give it up → give up`、`took a day off → take off`）。
- 每张词组卡片显示核心词（如 `give up → give`），加入词库后显示「已在词库」并禁用。
- 词组按页匹配，多张图片之间不会互相拼接；没有词组索引时只隐藏词组区块，
  单词识别、词库和启动都不受影响。
- 词库、搜索、去重、导出（Word / Excel / TXT）都支持多词条目，
  词表导出不会再把它拆成单个单词。

`data/phrases/` 是可选的生成物：DEB/RPM 安装到 `/usr/share/enghelper/phrases/`，
Windows 打进 `data/phrases/`；缺少时构建脚本只给 warning。

## 二、查词：错拼模糊匹配（1.1.2）

- 单词查询新增「**模糊匹配**」模式，按编辑距离找相近词：
  `recieve → receive`、`definately → definitely`、`seperate → separate`、
  `acommodate → accommodate` 都会排在第一。
- 相邻字母换位按一次编辑处理：`teh → the`、`hepl → help`。
- 其他模式查不到词时，结果页显示「猜你想找」，候选词可点击直接重查。
- 排序综合编辑距离、COCA/BNC 词频分档和公共前缀；中文查询仍走原来的
  前缀/包含/释义反查，模糊模式只处理英文单词。
- 索引覆盖 401,467 个词头（7.4 MiB），首次模糊查询懒加载约 0.1 s，
  单次查询约 10–60 ms；没有结果时「模糊匹配」模式再放宽到两处编辑（约 0.3 s）。
- 索引缺失或损坏时，模糊模式会提示生成命令，其他模式和启动不受影响。

索引由 `scripts/build_fuzzy_index.py` 从 `data/ecdict.db` 生成；
`install_ecdict_db.py`、DEB/RPM 和 Windows 构建脚本都会按需生成并打包。

## 三、安装与兼容

- 新增可选配置项 `phrases_dir`，默认 `data/phrases`，打包环境由
  `ENGHELPER_PHRASES_DIR` 指向 `/usr/share/enghelper/phrases`；不配置也能正常启动。
- 词典数据库结构、账号、同步协议均未改动，手机 2.4.0 与桌面 1.1.2 可继续互相同步。
- 词库文件格式未变，旧版词库可直接打开；多词条目对旧版来说也是普通词条。

## 包校验

桌面端 DEB `enghelper_1.1.2_all.deb`：`5326b9fc4f266f532acaaddb5d6e4d5b33c1468e5f07205bd6f4dafc4de679be`

签名不变，可直接覆盖安装。
