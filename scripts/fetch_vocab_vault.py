#!/usr/bin/env python3
"""Download exam word books from the English Vocabulary Vault repository.

Project: https://github.com/lilinji/English (English Vocabulary Vault, 960+ books).
Only the Excel word lists that map onto EngHelper's exam tags are fetched, so the
download is ~100 MB instead of the full ~525 MB repository (the rest is PDF/PPT).

GitHub is reached through a proxy prefix (default ``https://gh-proxy.com``);
pass ``--proxy ""`` to talk to raw.githubusercontent.com directly.

Usage:
    python3 scripts/fetch_vocab_vault.py                # all mapped tags
    python3 scripts/fetch_vocab_vault.py --tags cet4 cet6 ky
    python3 scripts/fetch_vocab_vault.py --workers 8

Output: ``data/vault/<tag>/<book>.xlsx`` plus ``data/vault/manifest.json``.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "vault"
TREE_URL = "https://api.github.com/repos/lilinji/English/git/trees/main?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/lilinji/English/main/"

# Directory (or filename fragment) -> EngHelper tag.  The phone/desktop UI knows
# zk / gk / cet4 / cet6 / ky / toefl / ielts / gre; everything else is skipped.
DIR_TAGS = {
    "2.中考": "zk",
    "2.高考": "gk",
    "3.四级": "cet4",
    "4.六级": "cet6",
    "5.考研": "ky",
    "7.托福": "toefl",
    "7.雅思": "ielts",
}
# GRE books live in the catch-all "其他（更多）" directory.
GRE_DIR = "9.其他（更多）"


def log(message: str) -> None:
    print(message, flush=True)


def fetch_tree(proxy: str) -> list[dict]:
    # api.github.com is not supported by every GitHub proxy; ask it directly and
    # only fall back to the proxy when the direct call fails.
    urls = [TREE_URL]
    if proxy:
        urls.append(proxy.rstrip("/") + "/" + TREE_URL)
    data = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "enghelper-vault-fetch"})
            with urllib.request.urlopen(req, timeout=40) as response:
                data = json.load(response)
            break
        except Exception:  # noqa: BLE001 - try the next route
            continue
    if not isinstance(data, dict):
        raise SystemExit("无法读取 GitHub 目录（直连与代理都失败）")
    if not isinstance(data, dict) or not data.get("tree"):
        raise SystemExit("GitHub 返回的目录结构为空")
    return [item for item in data["tree"] if item.get("type") == "blob"]


def tag_for(path: str) -> str | None:
    top = path.split("/")[0]
    if top in DIR_TAGS:
        return DIR_TAGS[top]
    if top == GRE_DIR and "GRE" in path.upper() and path.lower().endswith(".xlsx"):
        return "gre"
    return None


def safe_name(path: str) -> str:
    """Keep the book name readable but free of characters that upset shells."""
    name = path.split("/")[-1]
    stem = name[:-5] if name.lower().endswith(".xlsx") else name
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", stem).strip() or "book"
    return stem[:90] + ".xlsx"


def download(job: tuple[str, str, Path], proxy: str, timeout: int) -> tuple[str, str]:
    path, tag, target = job
    if target.exists() and target.stat().st_size > 0:
        return path, "cached"
    url = RAW_BASE + urllib.parse.quote(path, safe="/")
    if proxy:
        url = proxy.rstrip("/") + "/" + url
    request = urllib.request.Request(url, headers={"User-Agent": "enghelper-vault-fetch"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
        if not payload.startswith(b"PK"):
            return path, "not-xlsx"
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".part")
        tmp.write_bytes(payload)
        tmp.replace(target)
        return path, "ok"
    except Exception as exc:  # noqa: BLE001 - report and continue with the rest
        return path, f"error: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--proxy", default="https://gh-proxy.com",
                        help="GitHub 代理前缀；传空字符串则直连")
    parser.add_argument("--tags", nargs="*", default=sorted(set(DIR_TAGS.values()) | {"gre"}))
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--refresh", action="store_true", help="忽略已有文件重新下载")
    args = parser.parse_args()

    wanted = set(args.tags)
    unknown = wanted - set(DIR_TAGS.values()) - {"gre"}
    if unknown:
        raise SystemExit(f"未知标签：{', '.join(sorted(unknown))}")

    log(f"读取 GitHub 目录（代理：{args.proxy or '无'}）")
    tree = fetch_tree(args.proxy)
    selected: list[tuple[str, str, Path]] = []
    for item in tree:
        path = item["path"]
        if not path.lower().endswith(".xlsx"):
            continue
        tag = tag_for(path)
        if tag is None or tag not in wanted:
            continue
        selected.append((path, tag, args.out / tag / safe_name(path)))
    if not selected:
        raise SystemExit("没有选中任何词书，检查标签或网络")

    total_mb = sum(
        item.get("size", 0) for item in tree
        if item["path"] in {path for path, _, _ in selected}
    ) / 1024 / 1024
    log(f"选中 {len(selected)} 本词书，约 {total_mb:.1f} MB")

    if args.refresh:
        for _, _, target in selected:
            target.unlink(missing_ok=True)

    results: dict[str, int] = {}
    failures: list[tuple[str, str]] = []
    jobs = [(path, tag, target) for path, tag, target in selected]
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(download, job, args.proxy, args.timeout): job for job in jobs}
        for index, future in enumerate(as_completed(futures), start=1):
            path, status = future.result()
            key = "ok" if status in ("ok", "cached") else status.split(":")[0]
            results[key] = results.get(key, 0) + 1
            if key not in ("ok",):
                failures.append((path, status))
            if index % 25 == 0 or index == len(jobs):
                log(f"  {index}/{len(jobs)} 完成 · {results}")

    manifest = {
        "source": "https://github.com/lilinji/English",
        "license": "CC BY-NC-SA 4.0",
        "proxy": args.proxy,
        "tags": sorted(wanted),
        "books": [
            {
                "path": path,
                "tag": tag,
                "file": str(target.relative_to(args.out)),
                "bytes": target.stat().st_size if target.exists() else 0,
                "sha1": hashlib.sha1(target.read_bytes()).hexdigest() if target.exists() else "",
            }
            for path, tag, target in selected
        ],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    log(f"完成：{len(selected) - len(failures)} 本可用，{len(failures)} 本失败")
    for path, status in failures[:10]:
        log(f"  ! {path}: {status}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
