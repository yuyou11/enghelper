#!/usr/bin/env python3
"""Build the mobile dictionary's phrase layer from curated phrase sources.

The phone dictionary is generated from ECDICT, whose multi-word entries are a
noisy dump (technical terms, legal boilerplate, LLM-era junk).  This script
combines two curated sources into one TSV that ``build_mobile_dict.py`` merges
on top of ECDICT:

* the local English Vocabulary Vault books (``data/vault``), which carry the
  exam tags zk/gk/cet4/cet6/ky/toefl/ielts/gre and a human translation, and
* `Akiyama-sama/english-phrases <https://github.com/Akiyama-sama/english-phrases>`_
  (CC BY-SA 4.0, upstream ``2ndLA/english-phrases``), whose per-exam lists add
  phrases missing from the vault plus one example sentence each.

Only phrases that pass the shape/translation checks below are kept; the
"definition" of a phrase is never taken from an LLM when the vault has one.
Encoded duplicates (``one's`` / ``sb.'s``) are collapsed to one row.

Output: ``data/vault/phrases-extra.tsv`` (comments start with ``#``), columns::

    word  tag  phonetic  translation  example  example_zh  source

The raw upstream download is cached under ``data/repos/english-phrases`` (git
ignored); pass ``--refresh`` to re-download it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "desktop"))
sys.path.insert(0, str(ROOT / "scripts"))

from merge_vocab_vault import TAG_ORDER, collect  # noqa: E402

REPO = "Akiyama-sama/english-phrases"
BRANCH = "LLM_analyze"
RAW = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
MIRRORS = ("", "https://gh-proxy.com/", "https://ghfast.top/")
CACHE = ROOT / "data" / "repos" / "english-phrases"
DEFAULT_VAULT = ROOT / "data" / "vault"
DEFAULT_OUT = DEFAULT_VAULT / "phrases-extra.tsv"

# repo list file -> EngHelper exam tag.  tem4/tem8 have no EngHelper tag.
LISTS = {
    "junior": "zk",
    "senior": "gk",
    "cet4": "cet4",
    "cet6": "cet6",
    "npee": "ky",
    "toefl": "toefl",
    "ielts": "ielts",
    "gre": "gre",
}
FILES = [f"lists/{name}.txt" for name in LISTS] + ["output/englishPhrase.json", "LICENSE"]

CJK = re.compile(r"[\u4e00-\u9fff]")
WORD_OK = re.compile(r"^[A-Za-z][A-Za-z' \-]*$")
PLACE = re.compile(r"\bsb\.?'?s\b|\bsb\.?s\b", re.I)
XREF = ("同“", '同"', "的变体", "的复数", "的过去式", "的过去分词", "现在分词",
        "另见", "参见", "= ", "简称", "俗称")
JUNK = ("范文", "例句", "造句", "网络释义", "百度", "沪江", "可可", "更多例句")
DOMAIN = re.compile(r"^\s*(?:\[[^\]]{1,8}\]|【[^】]{1,8}】)")
POS = re.compile(r"^(?:un|na|n|v|vt|vi|adj|adv|prep|conj|pron|art|num|int|aux)\.\s*", re.I)


def log(message: str) -> None:
    print(message, flush=True)


def sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(relative: str, dest: Path, refresh: bool) -> None:
    if dest.exists() and not refresh:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    curl = shutil.which("curl")
    for mirror in MIRRORS:
        url = mirror + RAW + relative
        if curl:
            # urllib stalls for minutes on raw.githubusercontent.com here;
            # curl uses the same mirrors but finishes in seconds.
            proc = subprocess.run(
                [curl, "-fsSL", "--max-time", "60", "-o", str(dest), url],
                capture_output=True,
            )
            if proc.returncode == 0 and dest.exists() and dest.stat().st_size:
                return
            errors.append(f"{url}: curl {proc.returncode}")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "enghelper-phrases/1"})
            with urllib.request.urlopen(request, timeout=45) as response:
                dest.write_bytes(response.read())
            return
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            errors.append(f"{url}: {error}")
    raise SystemExit("下载失败（已尝试直连与镜像）：\n  " + "\n  ".join(errors))


def branch_commit() -> str:
    """Pin the source commit for the TSV header; fall back to the branch name."""
    url = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "enghelper-phrases/1"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())["sha"]
    except Exception:
        return BRANCH


def clean_word(raw: str) -> str | None:
    """Normalise a phrase for display; ``None`` means "not a usable phrase"."""
    word = str(raw or "").replace("’", "'").replace("‘", "'")
    word = re.sub(r"\s+", " ", word).strip(" .,;:!?")
    word = PLACE.sub("sb's", word)
    word = re.sub(r"\bsb\.(?=\s|$)", "sb", word)
    word = re.sub(r"\bsth\.(?=\s|$)", "sth", word)
    if not word or "…" in word or "..." in word:
        return None
    if len(word) > 40 or not WORD_OK.match(word):
        return None
    tokens = word.split(" ")
    if not 2 <= len(tokens) <= 5:
        return None
    return word


def norm_key(word: str) -> str:
    """Collapse one's / sb.'s / sb's spellings so duplicates share one key."""
    key = word.lower().replace("’", "'")
    key = re.sub(r"\bone's\b|\bsb\.?'?s\b|\bsb\.?s\b", "sb's", key)
    key = re.sub(r"\bsb\.?\b", "sb", key)
    key = re.sub(r"\bsth\.?\b", "sth", key)
    return re.sub(r"\s+", " ", key).strip()


def clean_gloss(text: str) -> str:
    """Drop the dictionary's leading part-of-speech marker from a gloss."""
    gloss = re.sub(r"\s+", " ", str(text or "")).strip()
    while POS.match(gloss):
        gloss = POS.sub("", gloss, count=1).strip()
    return gloss


def usable_gloss(text: str) -> bool:
    text = (text or "").strip()
    if not text or text in {"无", "-", "—", "没有"}:
        return False
    if not CJK.search(text) or len(text) > 120:
        return False
    if any(mark in text for mark in XREF + JUNK):
        return False
    if DOMAIN.match(text):
        return False
    return True


def read_lists(cache: Path) -> dict[str, set[str]]:
    """phrase -> set of EngHelper exam tags it appears under."""
    tags: dict[str, set[str]] = {}
    for name, tag in LISTS.items():
        path = cache / "lists" / f"{name}.txt"
        for line in path.read_text(encoding="utf-8").splitlines():
            word = clean_word(line)
            if word:
                tags.setdefault(norm_key(word), set()).add(tag)
    return tags


def read_json(cache: Path) -> dict[str, dict]:
    """normalised key -> {word, gloss, sentence, sentence_zh}."""
    data = json.loads((cache / "output" / "englishPhrase.json").read_text(encoding="utf-8"))
    result: dict[str, dict] = {}
    for item in data:
        word = clean_word(item.get("phrase", ""))
        if not word:
            continue
        translations = item.get("translations") or []
        first = translations[0] if translations else {}
        # The upstream README has the two fields the wrong way round: the
        # generated data stores the gloss in ``sCN`` and the example
        # translation in ``tran``.
        gloss = clean_gloss(first.get("sCN") or "")
        if not usable_gloss(gloss):
            gloss = clean_gloss(first.get("tran") or "")
            if not usable_gloss(gloss):
                gloss = ""
        key = norm_key(word)
        candidate = {
            "word": word,
            "gloss": gloss,
            "sentence": str(first.get("sentence") or "").strip(),
            "sentence_zh": str(first.get("tran") or "").strip(),
        }
        previous = result.get(key)
        if previous is None:
            result[key] = candidate
            continue
        # Prefer the friendlier of two spellings of the same phrase.
        score = (1 if "one's" in candidate["word"] else 0) - (1 if "sb's" in candidate["word"] else 0)
        old = (1 if "one's" in previous["word"] else 0) - (1 if "sb's" in previous["word"] else 0)
        if score > old:
            candidate["gloss"] = candidate["gloss"] or previous["gloss"]
            candidate["sentence"] = candidate["sentence"] or previous["sentence"]
            result[key] = candidate
        else:
            previous["gloss"] = previous["gloss"] or candidate["gloss"]
            previous["sentence"] = previous["sentence"] or candidate["sentence"]
    return result


def vault_phrases(vault: Path) -> dict[str, dict]:
    if not vault.is_dir():
        log(f"警告：找不到 {vault}，本次只用 english-phrases 数据")
        return {}
    words, _, _ = collect(vault)
    result: dict[str, dict] = {}
    for word, item in words.items():
        if " " not in word:
            continue
        display = clean_word(word)
        if not display:
            continue
        result[norm_key(display)] = {
            "word": display,
            "tags": set(item["tags"]),
            "phonetic": item.get("phonetic", ""),
            "definition": item.get("definition", "").strip(),
            "definition_clean": clean_gloss(item.get("definition", "")),
            "definition_had_pos": bool(POS.match(item.get("definition", "").strip())),
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--refresh", action="store_true", help="重新下载上游数据")
    args = parser.parse_args()

    log(f"准备英文短语缓存 -> {CACHE}")
    for relative in FILES:
        download(relative, CACHE / relative, args.refresh)
    commit = branch_commit()
    manifest = {
        "repo": REPO,
        "branch": BRANCH,
        "commit": commit,
        "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "files": {rel: sha1(CACHE / rel) for rel in FILES},
    }
    (CACHE / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    list_tags = read_lists(CACHE)
    repo = read_json(CACHE)
    log(f"english-phrases：{len(repo):,} 条可用短语（上游清单位置 {len(list_tags):,} 个）")

    for key, entry in repo.items():
        entry["tags"] = list_tags.get(key, set())
    repo = {key: entry for key, entry in repo.items() if entry["tags"]}
    log(f"  其中有考试分级标签：{len(repo):,}")

    vault = vault_phrases(args.vault)
    log(f"vault：{len(vault):,} 条词组")

    rows: dict[str, dict] = {}
    # Vault first: its translation is human-checked, and it may rescue a
    # phrase whose repo gloss is empty.
    for key, item in vault.items():
        gloss = item["definition_clean"] if usable_gloss(item["definition_clean"]) else ""
        extra = repo.get(key)
        # The vault's source dictionary tags many phrases with "un./na."; when
        # it did, the generated gloss is usually the cleaner one to show.
        if extra and extra.get("gloss") and (not gloss or item["definition_had_pos"]):
            gloss = extra["gloss"]
        if not gloss:
            continue
        rows[key] = {
            "word": item["word"],
            "tags": set(item["tags"]) | set(extra["tags"] if extra else ()),
            "phonetic": item["phonetic"],
            "translation": gloss,
            "example": extra["sentence"] if extra else "",
            "example_zh": extra["sentence_zh"] if extra else "",
            "source": "vault+english-phrases" if extra else "vault",
        }

    added = 0
    for key, item in repo.items():
        row = rows.get(key)
        if row:
            row["tags"] |= item["tags"]
            if not row["translation"]:
                row["translation"] = item["gloss"]
            if not row["example"]:
                row["example"] = item["sentence"]
                row["example_zh"] = item["sentence_zh"]
            continue
        if not item["gloss"]:
            continue
        rows[key] = {
            "word": item["word"],
            "tags": set(item["tags"]),
            "phonetic": "",
            "translation": item["gloss"],
            "example": item["sentence"],
            "example_zh": item["sentence_zh"],
            "source": "english-phrases",
        }
        added += 1

    tagged = [row for row in rows.values() if row["tags"]]
    if not tagged:
        raise SystemExit("没有生成任何带标签的词组，检查数据源")

    def tag_key(tag: str) -> int:
        return TAG_ORDER.index(tag) if tag in TAG_ORDER else len(TAG_ORDER)

    lines = [
        "# EngHelper mobile phrase layer (generated, do not edit by hand).",
        "# Sources:",
        "#   - English Vocabulary Vault word books (CC BY-NC-SA 4.0)",
        f"#   - {REPO}@{commit} (CC BY-SA 4.0; upstream 2ndLA/english-phrases)",
        f"# Generated by scripts/import_english_phrases.py on {date.today().isoformat()}.",
        "word\ttag\tphonetic\ttranslation\texample\texample_zh\tsource",
    ]
    for row in sorted(tagged, key=lambda item: (item["word"].lower(), item["word"])):
        tags = " ".join(sorted(row["tags"], key=tag_key))
        example = row["example"].replace("\t", " ").replace("\n", " ")
        example_zh = row["example_zh"].replace("\t", " ").replace("\n", " ")
        translation = row["translation"].replace("\t", " ").replace("\n", " ")
        lines.append("\t".join([
            row["word"], tags, row["phonetic"], translation, example, example_zh, row["source"],
        ]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    log("")
    log(f"输出：{args.out}（{len(tagged):,} 条，{args.out.stat().st_size / 1e6:.2f} MB）")
    log(f"  新增（不在 vault）：{added:,}")
    counter = Counter()
    for row in tagged:
        for tag in row["tags"]:
            counter[tag] += 1
    log("  按标签：" + "  ".join(f"{tag} {counter.get(tag, 0):,}" for tag in TAG_ORDER if counter.get(tag)))
    log("  按来源：" + "  ".join(f"{name} {count:,}" for name, count in Counter(r["source"] for r in tagged).most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
