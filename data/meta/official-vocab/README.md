# 中考 / 高考官方词表

本目录保存 `scripts/align_zk_gk_tags.py` 使用的官方课标词表，以及重跑报告。

| 文件 | 来源 | 条目 |
| --- | --- | --- |
| `zk-2022-core.txt` | 《义务教育英语课程标准（2022年版）》三级词汇表 | 1,608 |
| `zk-2022-appendix.txt` | 同上课标附录：数词、月份/星期、国家/国籍、机构缩写 | 132 |
| `gk-2025-core.txt` | 《普通高中英语课程标准》附录词汇表 3,100 词（2025 修订版，含义务教育词汇） | 3,160 |
| `tag-report.txt` | 最近一次 `--apply` 的统计与结果 | — |

## 来源与处理

### 中考

教育部 2022 年版义务教育英语课程标准，官方 PDF（地方教育局镜像）：
<http://www.hbbd.gov.cn/ztfw/jyly/xxrx/wyk/202305/t20230516_1439107.shtml>

该 PDF 是扫描件，没有文本层。处理方式：

1. `pdftoppm -r 300 -gray` 渲染第 105–135 页（三级词汇表 + 附录）；
2. 每页按左右两栏裁剪，`tesseract -l eng --psm 6` 分别 OCR；
3. 合并两轮 OCR（300 dpi/psm6 与 400 dpi/psm4），去掉页眉、页码、星号和 OCR 噪声；
4. 与 ECDICT 逐词核对，修正 `corn`、`AI`、`a.m.`、`p.m.`、`Mr/Mrs/Ms` 等 OCR 错误；
5. 课标声明 1,600 词；把 `a/an`、`actor/actress` 等词条拆开后为 1,608 条。

附录单独成文件，包含课标另行列出的数词/序数词、月份、星期、国家/国籍和
CPC/PLA/PRC/UN/UNESCO/WHO/WTO 等缩写。`curl` 访问课标 PDF 时如遇网络限制，
可先下载到本机再离线 OCR。

### 高考

《普通高中英语课程标准》附录词汇表 3,100 词（2025 修订版，含义务教育阶段词汇），
来自 GitHub 仓库：

- <https://github.com/laoshuikaixue/gaokao-3100-wordlist>
- 使用的文件：`校正版/正序版/高中英语《新课程标准》3100词总表（2026版）_单词清单.txt`
- 通过 `raw.githubusercontent.com` 直接下载；如直连受限，可写成
  `https://gh-proxy.com/https://raw.githubusercontent.com/...` 走代理。

仓库同时附有教育部课标 PDF 和 2026 校正版词表；本目录只保存纯词头清单，
不重复分发 PDF。

## 重跑

```bash
python3 scripts/align_zk_gk_tags.py --dry-run
python3 scripts/align_zk_gk_tags.py --apply
python3 mobile/scripts/build_mobile_dict.py
```

规则：先清空 zk/gk，再按官方词表重新打标；高考词表是累计表，另把中考词表补进
gk；英式拼写对应的美式拼写（centre/center、colour/color 等）在 ECDICT 同时打标。
只处理 ECDICT 已有词条，缺失词只在报告中列出。

## 第三方词书

中高考商业词书通常分**黑体（必背）**和**白体（拓展/阅读词汇）**。如果以后需要
用这些词书补词，只取黑体条目打 zk/gk 标签；白体词不能打标。本次口径完全来自
官方课标，没有使用商业词书的 zk/gk 标签。
