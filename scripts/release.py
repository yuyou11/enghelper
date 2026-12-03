#!/usr/bin/env python3
"""EngHelper 版本管理与发版助手。

``version.json`` 是仓库里唯一的版本源（移动端 name/code、桌面端 name）。
本脚本负责：升版本、把版本号同步到各处的派生文件、出包、打 tag。
完整流程见 ``docs/versioning.md``。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "version.json"
DIST = ROOT / "dist"
MOBILE_BUILD = ROOT / "mobile" / "scripts" / "build_apk.sh"

README_FILES = ("README.md", "README.en.md", "mobile/README.md")
DEB_CHANGELOG = ROOT / "desktop" / "packaging" / "changelog"
RPM_SPEC = ROOT / "desktop" / "packaging" / "enghelper.spec"
MAN_PAGE = ROOT / "desktop" / "packaging" / "enghelper.1"
INIT_PY = ROOT / "desktop" / "enghelper" / "__init__.py"
WINDOWS_ISS = ROOT / "windows" / "packaging" / "enghelper.iss"

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


# --------------------------------------------------------------- version.json
def load_versions() -> dict:
    try:
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"缺少 {VERSION_FILE}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"{VERSION_FILE} 不是合法 JSON：{error}")


def save_versions(data: dict) -> None:
    VERSION_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def next_version(current: str, level: str) -> str:
    if SEMVER_RE.match(level):
        return level
    major, minor, patch = (int(part) for part in current.split("."))
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    if level == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise SystemExit(f"未知版本级别：{level}（patch / minor / major / x.y.z）")


# ------------------------------------------------------------------- rewrite
def _write(path: Path, text: str, dry: bool) -> bool:
    old = path.read_text(encoding="utf-8")
    if old == text:
        return False
    if not dry:
        path.write_text(text, encoding="utf-8")
    return True


def sync_mobile(new_name: str, code: int, dry: bool) -> list[str]:
    """把 README 里残留的旧 APK 文件名/版本号统一到 version.json 的值。"""
    changed: list[str] = []
    for rel in README_FILES:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        updated = re.sub(
            r"EngHelper-(\d+\.\d+\.\d+)\.apk",
            lambda m: m.group(0) if m.group(1) == new_name else f"EngHelper-{new_name}.apk",
            text,
        )
        updated = re.sub(
            r"EngHelper-Teacher-(\d+\.\d+\.\d+)\.apk",
            lambda m: m.group(0)
            if m.group(1) == new_name
            else f"EngHelper-Teacher-{new_name}.apk",
            updated,
        )
        updated = re.sub(
            r"VERSION_NAME=\S+ VERSION_CODE=\d+",
            f"VERSION_NAME={new_name} VERSION_CODE={code}",
            updated,
        )
        if _write(path, updated, dry):
            changed.append(rel)
    return changed


def sync_desktop(new_name: str, message: str, add_changelog: bool, dry: bool) -> list[str]:
    """同步桌面端各处的版本号；add_changelog 时在 changelog/spec 里加待填条目。"""
    changed: list[str] = []
    today = datetime.now().astimezone()
    rpm_date = today.strftime("%a %b %d %Y")
    deb_date = today.strftime("%a, %d %b %Y %H:%M:%S %z")
    man_date = today.strftime("%Y-%m-%d")

    text = INIT_PY.read_text(encoding="utf-8")
    updated = re.sub(r'__version__ = "[^"]*"', f'__version__ = "{new_name}"', text)
    if _write(INIT_PY, updated, dry):
        changed.append(str(INIT_PY.relative_to(ROOT)))

    text = RPM_SPEC.read_text(encoding="utf-8")
    updated = re.sub(r"(?m)^Version:\s+\S+", f"Version:        {new_name}", text)
    if add_changelog:
        header = f"* {rpm_date} EngHelper <enghelper@example.invalid> - {new_name}-1"
        if header not in updated:
            block = f"%changelog\n{header}\n- {message}\n"
            updated = updated.replace("%changelog\n", block, 1)
    if _write(RPM_SPEC, updated, dry):
        changed.append(str(RPM_SPEC.relative_to(ROOT)))

    text = DEB_CHANGELOG.read_text(encoding="utf-8")
    if add_changelog and f"enghelper ({new_name})" not in text.splitlines()[0]:
        entry = (
            f"enghelper ({new_name}) unstable; urgency=medium\n\n"
            f"  * {message}\n\n"
            f" -- EngHelper <enghelper@example.com>  {deb_date}\n\n"
        )
        text = entry + text
        if _write(DEB_CHANGELOG, text, dry):
            changed.append(str(DEB_CHANGELOG.relative_to(ROOT)))

    text = MAN_PAGE.read_text(encoding="utf-8")
    match = re.search(r'^\.TH ENGHELPER 1 "[^"]*" "EngHelper ([^"]*)"', text, re.M)
    if add_changelog or not match or match.group(1) != new_name:
        updated = re.sub(
            r'^\.TH ENGHELPER 1 "[^"]*" "EngHelper [^"]*"',
            f'.TH ENGHELPER 1 "{man_date}" "EngHelper {new_name}"',
            text,
            count=1,
            flags=re.M,
        )
        if _write(MAN_PAGE, updated, dry):
            changed.append(str(MAN_PAGE.relative_to(ROOT)))

    for rel in README_FILES:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        updated = re.sub(
            r"enghelper_(\d+\.\d+\.\d+)_all\.deb",
            lambda m: m.group(0) if m.group(1) == new_name else f"enghelper_{new_name}_all.deb",
            text,
        )
        if _write(path, updated, dry):
            changed.append(rel)

    if WINDOWS_ISS.exists():
        text = WINDOWS_ISS.read_text(encoding="utf-8")
        updated = re.sub(r'#define MyAppVersion "[^"]*"', f'#define MyAppVersion "{new_name}"', text)
        updated = re.sub(r"\(\d+\.\d+\.\d+ today\)", f"({new_name} today)", updated)
        if _write(WINDOWS_ISS, updated, dry):
            changed.append(str(WINDOWS_ISS.relative_to(ROOT)))

    return changed


def mobile_notes(new_name: str, code: int, message: str, create: bool, dry: bool) -> str | None:
    path = ROOT / "docs" / f"mobile-release-{new_name}.md"
    if path.exists() or not create:
        return None
    body = f"""# EngHelper 手机版 {new_name} 更新说明

- 版本：**{new_name}（versionCode {code}）**
- 学生版：`EngHelper-{new_name}.apk`（`com.enghelper.app`）
- 教师版：`EngHelper-Teacher-{new_name}.apk`（`com.enghelper.app.teacher`）
- 可直接覆盖安装上一个版本，数据保留。

## 变更

- {message}

## 包校验

构建后由 `python3 scripts/release.py build mobile` 输出 sha256。
"""
    if not dry:
        path.write_text(body, encoding="utf-8")
    return str(path.relative_to(ROOT))


# ------------------------------------------------------------------ commands
def cmd_status(_args: argparse.Namespace) -> int:
    data = load_versions()
    print("version.json")
    print(f"  mobile   {data['mobile']['name']}  (versionCode {data['mobile']['code']})")
    print(f"  desktop  {data['desktop']['name']}")
    branch = subprocess.run(
        ["git", "-C", str(ROOT), "status", "--short", "--branch"],
        capture_output=True,
        text=True,
    )
    if branch.returncode == 0:
        lines = [line for line in branch.stdout.splitlines() if line.strip()]
        print("git:", lines[0] if lines else "?")
        print("worktree:", "干净" if len(lines) <= 1 else f"{len(lines) - 1} 个改动")
    if DIST.is_dir():
        apks = sorted(DIST.glob("*.apk"), key=lambda p: p.stat().st_mtime)[-5:]
        if apks:
            print("最近产物：")
            for apk in apks:
                stamp = datetime.fromtimestamp(apk.stat().st_mtime).strftime("%m-%d %H:%M")
                print(f"  {apk.name}  {apk.stat().st_size / 1048576:.1f} MB  {stamp}")
    return 0


def cmd_bump(args: argparse.Namespace) -> int:
    data = load_versions()
    target = args.target
    old = data[target]["name"]
    new = next_version(old, args.level)
    message = args.message

    if target == "mobile":
        old_code = int(data["mobile"]["code"])
        new_code = old_code + 1
        if not args.dry_run:
            data["mobile"]["name"] = new
            data["mobile"]["code"] = new_code
            save_versions(data)
        print(f"mobile: {old} (code {old_code}) -> {new} (code {new_code})")
        changed = sync_mobile(new, new_code, args.dry_run)
        changed += [item for item in [mobile_notes(new, new_code, message, True, args.dry_run)] if item]
    else:
        if not args.dry_run:
            data["desktop"]["name"] = new
            save_versions(data)
        print(f"desktop: {old} -> {new}")
        changed = sync_desktop(new, message, True, args.dry_run)

    if changed:
        print("同步：")
        for item in changed:
            print(f"  {item}")
    if args.dry_run:
        print("（dry-run，未写入任何文件）")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    data = load_versions()
    changed = sync_mobile(data["mobile"]["name"], int(data["mobile"]["code"]), args.dry_run)
    changed += sync_desktop(data["desktop"]["name"], "", False, args.dry_run)
    for item in changed:
        print(item)
    if not changed:
        print("已经是最新，无需同步。")
    if args.dry_run:
        print("（dry-run，未写入任何文件）")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    data = load_versions()
    name = data["mobile"]["name"]
    code = int(data["mobile"]["code"])
    if args.dev:
        name = f"{name}-dev.{datetime.now():%Y%m%d%H%M}"
    variants = ["student", "teacher"] if args.variant == "both" else [args.variant]
    for variant in variants:
        subprocess.run(
            [
                "bash", str(MOBILE_BUILD),
                "--variant", variant,
                "--name", name,
                "--code", str(code),
            ],
            check=True,
            cwd=ROOT,
        )
    print("\n产物：")
    for variant in variants:
        prefix = "EngHelper-Teacher" if variant == "teacher" else "EngHelper"
        apk = DIST / f"{prefix}-{name}.apk"
        if not apk.exists():
            print(f"  缺少 {apk}")
            continue
        digest = hashlib.sha256(apk.read_bytes()).hexdigest()
        print(f"  {apk.name}  {apk.stat().st_size / 1048576:.1f} MB  sha256 {digest}")
    return 0


def cmd_notes(args: argparse.Namespace) -> int:
    data = load_versions()
    name = data["mobile"]["name"]
    code = int(data["mobile"]["code"])
    created = mobile_notes(name, code, args.message, True, args.dry_run)
    print(created or f"docs/mobile-release-{name}.md 已存在")
    return 0


def cmd_tag(args: argparse.Namespace) -> int:
    data = load_versions()
    name = data[args.target]["name"]
    tag = f"v{name}"
    existing = subprocess.run(
        ["git", "-C", str(ROOT), "tag", "-l", tag], capture_output=True, text=True
    ).stdout.strip()
    if existing:
        raise SystemExit(f"tag {tag} 已存在")
    message = f"EngHelper {args.target} {name}"
    print(f'git tag -a {tag} -m "{message}"')
    if args.dry_run:
        print("（dry-run，未创建 tag）")
        return 0
    subprocess.run(
        ["git", "-C", str(ROOT), "tag", "-a", tag, "-m", f"EngHelper {args.target} {name}"],
        check=True,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release.py", description="EngHelper 版本管理与发版助手（见 docs/versioning.md）"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="查看当前版本、git 状态和最近产物")
    status.set_defaults(func=cmd_status)

    bump = sub.add_parser("bump", help="升版本并同步派生文件")
    bump.add_argument("target", choices=("mobile", "desktop"))
    bump.add_argument("level", help="patch / minor / major / x.y.z")
    bump.add_argument("-m", "--message", default="TODO: 填写本版变更", help="写进 changelog 的一句话")
    bump.add_argument("--dry-run", action="store_true")
    bump.set_defaults(func=cmd_bump)

    sync = sub.add_parser("sync", help="按 version.json 重新同步 README/桌面端派生文件")
    sync.add_argument("--dry-run", action="store_true")
    sync.set_defaults(func=cmd_sync)

    build = sub.add_parser("build", help="构建安装包")
    build.add_argument("platform", choices=("mobile",))
    build.add_argument("--dev", action="store_true", help="版本名加 -dev.<时间戳>，不发布")
    build.add_argument("--variant", choices=("student", "teacher", "both"), default="student")
    build.set_defaults(func=cmd_build)

    notes = sub.add_parser("notes", help="生成手机版发布说明骨架")
    notes.add_argument("platform", choices=("mobile",))
    notes.add_argument("-m", "--message", default="TODO: 填写本版变更")
    notes.add_argument("--dry-run", action="store_true")
    notes.set_defaults(func=cmd_notes)

    tag = sub.add_parser("tag", help="为当前版本打 git tag")
    tag.add_argument("target", choices=("mobile", "desktop"))
    tag.add_argument("--dry-run", action="store_true")
    tag.set_defaults(func=cmd_tag)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
