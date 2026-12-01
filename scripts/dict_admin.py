#!/usr/bin/env python3
"""Remote admin CLI for the EngHelper cloud dictionary.

The phone and the desktop app only read the dictionary; adding, editing or
deleting entries is done here, over HTTPS, against the overlay database on the
sync server.  Every write bumps a revision so installed apps pull just the
delta (see ``changes``) instead of re-importing the whole ECDICT.

Examples
--------
    # status
    python3 scripts/dict_admin.py meta

    # add a word (other fields are optional)
    python3 scripts/dict_admin.py add --word zymurgy \
        --translation "n. 酿造学" --tag gre --phonetic "'zaimә:dʒi"

    # edit only the translation; phonetic/tag/exchange are preserved
    python3 scripts/dict_admin.py add --word zymurgy --translation "n. 酿造学；酿造术"

    # soft-delete one or more words (tombstones reach every phone)
    python3 scripts/dict_admin.py delete zymurgy obsoleteword

    # bulk import a JSON list of entries, or {"entries": [...]}
    python3 scripts/dict_admin.py add --json additions.json

    # release-backup: dump all overlay changes
    python3 scripts/dict_admin.py dump --out dict-changes.json

The admin token is read from ``--token``, ``ENGHELPER_DICT_TOKEN`` or
``--token-file`` (default: ``ENGHELPER_DICT_TOKEN_FILE``).  It lives on the
server at ``/etc/enghelper/dict-admin.token``.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://api.stushark.cn"
DEFAULT_CA = ROOT / "desktop" / "enghelper" / "cloud_ca.crt"
CHUNK = 500


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EngHelper 云端词典远程管理",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--server", default=os.environ.get("ENGHELPER_SYNC_URL", DEFAULT_URL))
    parser.add_argument("--ca", default=str(DEFAULT_CA), help="自签名 CA 证书（https 时使用）")
    parser.add_argument("--insecure", action="store_true", help="跳过 TLS 校验（仅调试）")
    parser.add_argument("--token", default="", help="管理员令牌（不推荐写在命令行）")
    parser.add_argument(
        "--token-file",
        default=os.environ.get("ENGHELPER_DICT_TOKEN_FILE", ""),
        help="管理员令牌文件",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("meta", help="查看云端词典版本与条数")

    lookup = sub.add_parser("lookup", help="查询一个词（含词形还原）")
    lookup.add_argument("word")

    search = sub.add_parser("search", help="搜索前缀/包含/中文")
    search.add_argument("query")
    search.add_argument("--mode", default="auto", choices=["auto", "exact", "prefix", "contains", "zh"])
    search.add_argument("--limit", type=int, default=20)

    changes = sub.add_parser("changes", help="导出从某个版本起的增量变更")
    changes.add_argument("--since", type=int, default=0)
    changes.add_argument("--limit", type=int, default=500)

    add = sub.add_parser("add", help="新增、覆盖或改释义（空字段保留原值）")
    add.add_argument("--json", metavar="FILE", help="JSON 文件：词条数组或 {entries:[...]}")
    add.add_argument("--word")
    add.add_argument("--translation")
    add.add_argument("--phonetic")
    add.add_argument("--tag")
    add.add_argument("--exchange")
    add.add_argument("--definition")
    add.add_argument("--pos")
    add.add_argument("--frq", type=int)
    add.add_argument("--bnc", type=int)
    add.add_argument("--collins", type=int)
    add.add_argument("--oxford", type=int)

    delete = sub.add_parser("delete", help="删除（写墓碑，手机端同步后生效）")
    delete.add_argument("words", nargs="+")

    dump = sub.add_parser("dump", help="导出全部覆盖/删除记录为 JSON")
    dump.add_argument("--out", required=True, help="输出文件路径")
    return parser.parse_args(argv)


def resolve_token(args: argparse.Namespace) -> str:
    if args.token:
        return args.token.strip()
    env = os.environ.get("ENGHELPER_DICT_TOKEN", "").strip()
    if env:
        return env
    if args.token_file:
        path = Path(args.token_file).expanduser()
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        raise SystemExit(f"管理员令牌文件不存在：{path}")
    return ""


def make_context(args: argparse.Namespace, url: str) -> ssl.SSLContext | None:
    if not url.startswith("https://"):
        return None
    if args.insecure:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context
    ca = Path(args.ca).expanduser()
    if not ca.is_file():
        raise SystemExit(f"CA 证书不存在：{ca}")
    return ssl.create_default_context(cafile=str(ca))


def call(args: argparse.Namespace, path: str, *, method: str = "GET", body=None, admin: bool = False):
    url = args.server.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json", "User-Agent": "EngHelper-dict-admin/1.0"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if admin:
        token = resolve_token(args)
        if not token:
            raise SystemExit("需要管理员令牌：--token、ENGHELPER_DICT_TOKEN 或 --token-file")
        headers["X-Enghelper-Admin"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(
            request, timeout=30, context=make_context(args, url)
        ) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(payload)
        except json.JSONDecodeError:
            detail = {"error": payload}
        raise SystemExit(f"HTTP {exc.code}: {json.dumps(detail, ensure_ascii=False)}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"无法连接 {url}：{exc.reason}") from exc


def load_entries(args: argparse.Namespace) -> list[dict]:
    if args.json and args.word:
        raise SystemExit("--json 与 --word 不能同时使用")
    if args.json:
        path = Path(args.json).expanduser()
        if not path.is_file():
            raise SystemExit(f"文件不存在：{path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("entries")
        if not isinstance(data, list):
            raise SystemExit("JSON 必须是词条数组，或 {\"entries\": [...]}")
        return data
    if not args.word:
        raise SystemExit("需要 --word 或 --json")
    entry = {"word": args.word}
    for field in (
        "translation", "phonetic", "tag", "exchange", "definition", "pos",
        "frq", "bnc", "collins", "oxford",
    ):
        value = getattr(args, field)
        if value is not None:
            entry[field] = value
    return [entry]


def command_meta(args):
    print(json.dumps(call(args, "/api/v1/dict/meta"), ensure_ascii=False, indent=2))


def command_lookup(args):
    print(json.dumps(
        call(args, "/api/v1/dict/lookup?word=" + urllib.parse.quote(args.word)),
        ensure_ascii=False, indent=2,
    ))


def command_search(args):
    query = urllib.parse.urlencode({"q": args.query, "mode": args.mode, "limit": args.limit})
    print(json.dumps(call(args, "/api/v1/dict/search?" + query), ensure_ascii=False, indent=2))


def command_changes(args):
    print(json.dumps(
        call(args, f"/api/v1/dict/changes?since={args.since}&limit={args.limit}"),
        ensure_ascii=False, indent=2,
    ))


def command_add(args):
    entries = load_entries(args)
    if not entries:
        raise SystemExit("没有要写入的词条")
    versions = []
    for start in range(0, len(entries), CHUNK):
        chunk = entries[start:start + CHUNK]
        result = call(
            args, "/api/v1/dict/entries",
            method="POST", body={"entries": chunk}, admin=True,
        )
        versions.append(result)
        print(f"写入 {start + len(chunk)}/{len(entries)} 条 · v{result.get('version')}", file=sys.stderr)
    print(json.dumps(versions[-1], ensure_ascii=False, indent=2))


def command_delete(args):
    versions = []
    words = list(dict.fromkeys(args.words))
    for start in range(0, len(words), CHUNK):
        chunk = words[start:start + CHUNK]
        result = call(
            args, "/api/v1/dict/delete",
            method="POST", body={"words": chunk}, admin=True,
        )
        versions.append(result)
        print(f"删除 {start + len(chunk)}/{len(words)} 条 · v{result.get('version')}", file=sys.stderr)
    print(json.dumps(versions[-1], ensure_ascii=False, indent=2))


def command_dump(args):
    since = 0
    collected = []
    version = 0
    while True:
        page = call(args, f"/api/v1/dict/changes?since={since}&limit=500")
        collected.extend(page.get("changes", []))
        version = int(page.get("version") or version)
        since = int(page.get("cursor") or since)
        if not page.get("has_more"):
            break
    target = Path(args.out).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"version": version, "changes": collected}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已导出 {len(collected)} 条变更（v{version}）到 {target}", file=sys.stderr)
    print(json.dumps({"version": version, "changes": len(collected), "file": str(target)}, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    handlers = {
        "meta": command_meta,
        "lookup": command_lookup,
        "search": command_search,
        "changes": command_changes,
        "add": command_add,
        "delete": command_delete,
        "dump": command_dump,
    }
    handlers[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
