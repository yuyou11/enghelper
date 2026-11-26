# EngHelper 同步服务端

单文件、纯 Python 标准库的同步服务：SQLite 存数据，`ThreadingHTTPServer` 处理请求。
当前正式部署在 **`https://101.201.154.91`（443 端口，IP 直连，无域名）**，客户端把这个
地址和自签名 CA 证书写死在程序里，界面不提供修改入口。

## 同步内容

- 云端账户：用户名、密码摘要、注册时间。
- 头像：emoji 或 180px JPEG data URL。
- 词库：名称、单词、音标、释义、标签、掌握状态、备注、删除墓碑。
- 打卡记录：每天一条（日期、词数、词库名、打卡时间），手机端写入，电脑端只读展示。
  接口：`GET/POST /api/v1/checkins`（Bearer 令牌），按天取较大词数合并。
- 不同步：AI API Key、百度 OCR 密钥、本机设置。

账号密码用 **PBKDF2-SHA256（120,000 次迭代 + 随机盐）** 保存；令牌是 32 字节随机串，
服务端只存它的 SHA-256。

## 当前服务器上的文件

```
/opt/enghelper/enghelper_sync.py        服务端主程序
/opt/enghelper/tls/server.crt           服务器证书（SAN IP:101.201.154.91）
/opt/enghelper/tls/server.key           服务器私钥（0600）
/etc/systemd/system/enghelper-sync.service
/etc/enghelper/dict-admin.token         云端词典管理员令牌（0640 root:enghelper）
/var/lib/enghelper/sync.db              账号 / 词库同步数据
/var/lib/enghelper/ecdict.db            完整 ECDICT（771,045 条，约 118 MB，只读）
/var/lib/enghelper/dict-overlay.db      云端词典覆盖层 / 删除墓碑（可写）
```

## 部署 / 重启

服务器是 Debian 13 + Python 3.13，不需要 pip 安装任何依赖。

```bash
sudo systemctl status enghelper-sync
sudo systemctl restart enghelper-sync
sudo journalctl -u enghelper-sync -n 50 --no-pager
```

systemd 单元：

```ini
[Unit]
Description=EngHelper sync server
After=network.target

[Service]
User=enghelper
Group=enghelper
WorkingDirectory=/opt/enghelper
ExecStart=/usr/bin/python3 /opt/enghelper/enghelper_sync.py \
    --host 0.0.0.0 --port 443 \
    --db /var/lib/enghelper/sync.db \
    --dict-db /var/lib/enghelper/ecdict.db \
    --dict-overlay /var/lib/enghelper/dict-overlay.db \
    --dict-admin-token-file /etc/enghelper/dict-admin.token \
    --tls-cert /opt/enghelper/tls/server.crt \
    --tls-key /opt/enghelper/tls/server.key
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/enghelper
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

安全组必须放行 **TCP 443**（当前已放行）；服务只使用 443，不需要 nginx。

## HTTPS / 证书

没有域名，因此使用自签名 CA + IP SAN 证书：

- CA 证书：`enghelper/cloud_ca.crt`（桌面端）与
  `mobile/android/res/raw/enghelper_ca.crt`（Android network security config 信任）。
- 服务器证书 SAN：`IP Address:101.201.154.91`，有效期到 2036 年。
- 桌面端用 `requests(verify=cloud_ca.crt)`；Android 用
  `res/xml/network_security_config.xml` 信任内置 CA。

如果服务器 IP 或证书变化，必须同时更新两端的内置地址/CA 并重新打包，否则客户端会拒绝连接。

自测：

```bash
curl --cacert enghelper/cloud_ca.crt https://101.201.154.91/health
# {"ok":true,"service":"enghelper-sync","dict":{"version":0,"base_available":true,...}}
```

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查（含云端词典版本） |
| POST | `/api/v1/register` | `{username,password,invite}` → `{token,username,avatar,is_admin,...}` |
| POST | `/api/v1/login` | `{username,password}` → `{token,username,avatar,is_admin,...}` |
| POST | `/api/v1/logout` | Bearer 令牌失效 |
| POST | `/api/v1/account/delete` | 删除云端账号及其数据 |
| GET | `/api/v1/me` | 当前账号、头像、管理员标记、版本号 |
| POST | `/api/v1/sync/push` | 上传增量（books + entries + profile，支持 gzip 请求体） |
| GET | `/api/v1/sync/pull?since=<rev>&limit=300` | 按修订号拉取变化 |

账号接口除注册/登录/健康检查外，都带 `Authorization: Bearer <token>`。

## 云端词典（ECDICT 在线兜底）

手机端内置的是 51,512 词的精简词典。联网查询本地没有的词时，客户端先请求这里：

- 命中：返回完整 ECDICT 词条，客户端缓存到本机，并在界面标「云端」；
- 云端也没有：客户端明确显示「本地和云端词典都没有收录」；
- 离线 / 超时 / 429：分别提示，不会误报成「未收录」。

服务端存两份数据：

- `ecdict.db`：完整 ECDICT + 词书标签，只读，771,045 条；
- `dict-overlay.db`：管理员增删改的覆盖层。每条记录带单调递增的 `rev`，客户端用
  `/api/v1/dict/changes` 按 `rev` 增量拉取；删除写入墓碑（tombstone）。所以以后
  词库扩充/改释义/删词都不需要重导 77 万条，也不需要重装 APK。

公开读接口（无需登录，按 IP 限流；搜索 45 次/分，查询 240 次/分）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/dict/meta` | 版本、基础库条数、覆盖层条数 |
| GET | `/api/v1/dict/lookup?word=<w>` | 精确 + 词形还原，返回 `found/entry/deleted`；加 `&exact=1` 只返回词头完全一致的词条 |
| POST | `/api/v1/dict/lookup` | `{words:[...], exact?:true}` 批量（≤100），OCR / 翻译生词用；`exact` 时不接受原形顶替 |
| GET | `/api/v1/dict/search?q=<q>&mode=prefix\|contains\|zh\|exact&limit=80` | 前缀 / 包含 / 中文反查 |
| GET | `/api/v1/dict/changes?since=<rev>&limit=500` | 增量变更（含删除墓碑） |

管理写接口（`X-Enghelper-Admin: <token>` 或管理员账号的 `Authorization: Bearer <token>`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/dict/admin/entry?word=<w>` | 管理员读取完整词条（含 definition/pos/collins/oxford/bnc/frq） |
| POST | `/api/v1/dict/entries` | `{entries:[{word,translation,...}],replace?:true}` 新增或覆盖；默认未填字段保留原值，`replace:true` 全量替换 |
| POST | `/api/v1/dict/delete` | `{words:[...]}` 写墓碑删除 |
| GET | `/api/v1/admin/invites` | 管理员：查看两类注册口令状态（不含口令本身） |
| POST | `/api/v1/admin/invites` | 管理员：生成 / 更换口令，`{kind:"user"|"admin", code?}` |

### 管理员账号与管理员口令

普通注册口令只创建普通账号；另有一个管理员口令，用其注册的账号带 `is_admin=1`，
登录后桌面端会多出「管理员 → 词库 → 扩容 / 修改」，手机端头像出现金色边框。
管理员账号的 Bearer 令牌可直接调用上面的管理写接口，不再需要单独的管理员令牌文件。

管理员可以直接在 App 里生成 / 更换两类口令（桌面「设置 → 管理员」、手机
「设置 → 管理员 → 注册口令」），也可以调用接口：

```
GET  /api/v1/admin/invites            # 只返回类型、来源、更新时间、操作人
POST /api/v1/admin/invites            # {kind:"user"} 生成随机 12 位口令
POST /api/v1/admin/invites            # {kind:"admin", code:"ADM-XXXX"} 自定义
```

新口令**只在响应里返回一次**，服务端只保存 SHA-256（先去掉空格/连字符再转大写）；
保存后该类型的旧口令立即失效。两类口令都只能由管理员账号（或服务器的
`X-Enghelper-Admin` 管理令牌）操作，普通账号返回 403。生成的记录保存在
`sync.db` 的 `invites` 表（`kind` / `code_hash` / `updated_at` / `updated_by`），
服务启动时会自动建表，无需手动迁移。

内置值仍然是最初的兜底：数据库里没有 `invites` 记录时，普通注册口令用内置哈希，
管理员口令用环境变量 `ENGHELPER_ADMIN_INVITE_HASH`（为空则禁用管理员自注册）。
一旦在 App 里换过某一类口令，数据库记录就覆盖内置值，systemd drop-in 只用于
首次部署或恢复出厂口令：

```bash
sudo mkdir -p /etc/systemd/system/enghelper-sync.service.d
sudo sh -c 'umask 077; printf "[Service]\nEnvironment=\"ENGHELPER_ADMIN_INVITE_HASH=%s\"\n" "$HASH" \
  > /etc/systemd/system/enghelper-sync.service.d/admin-invite.conf'
sudo systemctl daemon-reload
sudo systemctl restart enghelper-sync
```

生成并启用一个新口令（示例）：

```bash
CODE="ADM-$(openssl rand -hex 4 | tr 'a-f' 'A-F')"
HASH="$(printf %s "$CODE" | tr -d ' -' | tr 'a-z' 'A-Z' | sha256sum | cut -d' ' -f1)"
echo "管理员口令：$CODE"
```

把现有账号升为管理员，直接改数据库即可（服务端下次返回 `/me` 时生效）：

```bash
sudo -u enghelper python3 - <<'PY'
import sqlite3
conn = sqlite3.connect('/var/lib/enghelper/sync.db')
conn.execute("UPDATE users SET is_admin = 1 WHERE username = 'shark'")
conn.commit()
PY
```

管理员口令可重复使用，请只发给需要管理权限的人；删除 drop-in 并重启即可停用。
已经创建的管理员账号不会因为停用口令而失去权限，需要手动改回 `is_admin=0`。

### 远程增删改

本地仓库的 `scripts/dict_admin.py` 是管理工具，默认连正式服务器并用内置 CA 校验：

```bash
python3 scripts/dict_admin.py meta
python3 scripts/dict_admin.py lookup aberrational
python3 scripts/dict_admin.py search 酿造学 --mode zh

# 新增（其余字段可选）
python3 scripts/dict_admin.py --token-file .cache/dict-admin.token add \
    --word zymurgy --translation "n. 酿造学" --tag gre --phonetic "'zaimә:dʒi"

# 只改释义：音标 / 标签 / 词形变化会保留
python3 scripts/dict_admin.py --token-file .cache/dict-admin.token add \
    --word zymurgy --translation "n. 酿造学；酿造术"

# 删除（墓碑会同步到手机；手机本地词典里的同名词也会被隐藏）
python3 scripts/dict_admin.py --token-file .cache/dict-admin.token delete zymurgy

# 批量导入 JSON（词条数组或 {"entries": [...]}）
python3 scripts/dict_admin.py --token-file .cache/dict-admin.token add --json additions.json

# 备份覆盖层
python3 scripts/dict_admin.py dump --out dict-changes.json
```

管理员令牌可通过 `--token`、`ENGHELPER_DICT_TOKEN` 或 `--token-file` 传入。服务器上的令牌：

```bash
ssh root@101.201.154.91 'cat /etc/enghelper/dict-admin.token'
```

客户端（手机 / 桌面）只读，不需要这个令牌。

### 更换 / 扩充 ECDICT

重新上传完整库时用原子替换，避免读请求看到半个文件：

```bash
gzip -1 -c data/ecdict.db | ssh root@101.201.154.91 'cat > /tmp/ecdict.db.gz'
ssh root@101.201.154.91 '
  gunzip -c /tmp/ecdict.db.gz > /var/lib/enghelper/ecdict.db.new
  chown enghelper:enghelper /var/lib/enghelper/ecdict.db.new
  chmod 0440 /var/lib/enghelper/ecdict.db.new
  mv /var/lib/enghelper/ecdict.db.new /var/lib/enghelper/ecdict.db
  rm -f /tmp/ecdict.db.gz
  systemctl restart enghelper-sync'
```

覆盖层不随基础库替换而丢失；替换后 `/api/v1/dict/meta` 的 `base_count` 会更新。

## 冲突规则

按每行 `updated_at` 做 last-write-wins；删除也是普通行（tombstone）。头像使用
微秒/毫秒精度的时间戳，避免同一秒内换两次头像被误判。设备应保持系统时间自动同步。

## 带宽

- 一次单词修改：几十字节的 JSON 行，桌面端 gzip 后通常 < 300 B。
- 头像：仅在变化时上传一次（180px JPEG，约 15–25 KB）。
- 拉取：每页最多 300 行，没有变化时只有几十字节。
- 上传防抖 0.7–0.9 秒；启动和每 3 分钟拉取一次云端变化。

## 备份

```bash
sudo -u enghelper python3 - <<'PY'
import sqlite3
src = sqlite3.connect('/var/lib/enghelper/sync.db')
dst = sqlite3.connect('/var/lib/enghelper/backup.db')
src.backup(dst)
PY
```

数据库里只有账号摘要、头像和词库，没有任何 API Key。
