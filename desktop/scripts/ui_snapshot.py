#!/usr/bin/env python3
"""Generate UI screenshots (offscreen) with realistic demo data.

Usage: python3 scripts/ui_snapshot.py [OUTPUT_DIR]

The OCR screenshot uses the local PP-OCRv6_tiny model (offline); everything stays
on this machine and no credentials are needed.  The translation output is left in its
empty state on purpose (no API key is shipped with the demo).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # desktop/
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from enghelper.config import CONFIG_PATH, Config  # noqa: E402
from enghelper.ui.context import AppContext  # noqa: E402
from enghelper.ui.main_window import MainWindow  # noqa: E402
from enghelper.ui.theme import apply as apply_theme  # noqa: E402

SEED_WORDS = [
    ("abandon", "放弃；抛弃", "gk cet4 ky toefl gre", True),
    ("abundant", "丰富的；充裕的", "cet4 cet6 ky toefl", False),
    ("accumulate", "积累；积聚", "cet4 cet6 ky ielts", False),
    ("accurate", "准确的；精确的", "cet4 ky toefl", True),
    ("achieve", "实现；达到", "gk cet4 ky", False),
    ("adapt", "适应；改编", "cet4 cet6 ky toefl", False),
    ("adequate", "足够的；适当的", "cet4 cet6 ky", False),
    ("advocate", "提倡；拥护者", "cet6 ky gre", False),
    ("aesthetic", "美学的；审美的", "cet6 ky gre", False),
    ("ambiguous", "模棱两可的；含糊的", "cet6 ky gre toefl", False),
]

SENTENCE = "It is never too late to abandon a habit that no longer serves you."


def make_word_image(words: list[str], path: Path, *, width: int = 880) -> None:
    row_height = 108
    height = 56 + row_height * len(words)
    image = Image.new("RGB", (width, height), "#fffdf8")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 50)
    for index, word in enumerate(words):
        top = 22 + index * row_height
        draw.text((66, top), word, fill="#1f2937", font=font)
        draw.line((44, top + 78, width - 44, top + 78), fill="#dbe4f0", width=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def prepare_config(tmp: Path) -> Config:
    config = Config(tmp / "config.json")
    config.set("wordbook_dir", str(tmp / "wordbooks"))
    config.set("ui.filter_stopwords", True)
    if CONFIG_PATH.exists():
        real = Config(CONFIG_PATH)
        ocr = dict(real.data.get("ocr", {}) or {})
        # Screenshots are committed: never copy credentials into demo data.
        for key in ("app_id", "api_key", "secret_key"):
            ocr[key] = ""
        config.set("ocr", ocr)
    # The demo always shows the default: local recognition, cloud OCR off.
    config.set("ocr.engine", "local")
    config.set("ocr.cloud_enabled", False)
    config.save()
    return config


def seed_wordbook(context: AppContext) -> None:
    from enghelper.wordbook import WordEntry

    book = context.ensure_current_book()
    if book.name == "默认词库":
        book = context.store.rename(book.name, "四级核心词")
        context.config.set("current_wordbook", book.name)
        context.config.save()
    for word, translation, tag, mastered in SEED_WORDS:
        entry = context.dictdb().lookup(word)
        book.add(
            WordEntry(
                word=entry.word if entry else word,
                phonetic=entry.phonetic if entry else "",
                translation=entry.translation if entry else translation,
                definition=entry.definition if entry else "",
                tag=tag,
                source="查词",
                mastered=mastered,
            )
        )
    book.save()
    context.book_updated.emit()


def wait_for(predicate, app: QApplication, timeout: float = 120.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO_ROOT / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="enghelper-shots-"))
    config = prepare_config(tmp)

    app = QApplication([])
    apply_theme(app)
    context = AppContext(config)
    seed_wordbook(context)

    window = MainWindow(context)
    window.resize(1180, 800)
    window.show()
    app.processEvents()

    # 1. dictionary lookup
    window.tabs.setCurrentIndex(0)
    window.lookup_tab.set_query("abandon")
    app.processEvents()
    window.grab().save(str(out / "01_lookup.png"))

    # 2. AI translation (sentence + extracted words, result pane empty)
    window.tabs.setCurrentIndex(1)
    window.translate_tab.set_text(SENTENCE)
    window.translate_tab._collect_words(SENTENCE)  # noqa: SLF001 - demo helper
    app.processEvents()
    window.grab().save(str(out / "02_translate.png"))

    # 3. handwriting OCR (local PP-OCRv6 model, no network)
    window.tabs.setCurrentIndex(2)
    images = tmp / "images"
    make_word_image(["abandon", "benefit", "curious", "delicate", "enormous"], images / "p1.png")
    make_word_image(["fragile", "generous", "hesitate", "genuine"], images / "p2.png")
    window.ocr_tab.add_paths([str(images / "p1.png"), str(images / "p2.png")])
    ocr_ready = all(
        (config.ocr_model_dir / name).is_file()
        for name in ("det.onnx", "rec.onnx", "ppocr_keys.txt")
    )
    if ocr_ready:
        window.ocr_tab.start_recognition()
        finished = wait_for(lambda: not window.ocr_tab._busy, app, timeout=120)  # noqa: SLF001
        print("ocr finished:", finished, "| rows:", window.ocr_tab.table.rowCount())
    else:
        print("local OCR model missing; screenshot keeps empty result table")
    app.processEvents()
    window.grab().save(str(out / "03_ocr.png"))

    # 4. wordbook management
    window.tabs.setCurrentIndex(3)
    window.wordbook_tab.refresh_table()
    app.processEvents()
    window.grab().save(str(out / "04_wordbook.png"))

    # 5. settings page (gear in the tab-bar corner): OCR + AI sections
    window.open_settings()
    window.settings_tab.tabs.setCurrentIndex(3)
    # Demo values only; the snapshot config never receives real credentials.
    window.settings_tab.ocr_appid_edit.setText("12345678")
    window.settings_tab.ocr_key_edit.setText("your-api-key")
    window.settings_tab.ocr_secret_edit.setText("your-secret-key")
    app.processEvents()
    window.grab().save(str(out / "05_settings_ocr.png"))
    window.settings_tab.tabs.setCurrentIndex(4)
    app.processEvents()
    window.grab().save(str(out / "06_settings_ai.png"))

    context.close()
    shutil.rmtree(tmp, ignore_errors=True)
    print("saved screenshots to", out)
    for path in sorted(out.glob("*.png")):
        print(" -", path.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
