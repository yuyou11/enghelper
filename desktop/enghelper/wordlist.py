"""Word-list generation and OOXML export (Word / Excel / plain text).

The Android build turns OCR results or a whole wordbook into standard
(base) forms, optionally with part of speech and a short Chinese gloss.
The same rows can be previewed as text or exported as a real ``.docx`` /
``.xlsx`` package (minimal store-only ZIP, like the mobile implementation).
"""

from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import datetime
from typing import Any, Callable, Iterable

POS_MARKERS = re.compile(
    r"^(n|v|vt|vi|a|adj|ad|adv|prep|conj|pron|num|art|int|aux|abbr|pl|suff|pref)\.\s*",
    re.IGNORECASE,
)
BRACKETS = re.compile(r"[\[【][^\]】]*[\]】]")

EXPORT_FILTERS = "Word 文档 (*.docx);;Excel 表格 (*.xlsx);;纯文本 (*.txt)"


def file_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M")


def standard_form(entry: Any) -> str:
    """Prefer the lemma (base form) over the inflected headword."""
    if entry is None:
        return ""
    lemma = str(getattr(entry, "lemma", "") or "").strip()
    word = str(getattr(entry, "word", "") or "").strip()
    return lemma or word


def part_of_speech(translation: str) -> str:
    tags: list[str] = []
    for line in str(translation or "").splitlines():
        match = POS_MARKERS.match(line.strip())
        if not match:
            continue
        tag = match.group(1).lower() + "."
        if tag not in tags:
            tags.append(tag)
    return "/".join(tags)


def short_gloss(translation: str, limit: int = 30) -> str:
    size = limit or 30
    for line in str(translation or "").splitlines():
        text = POS_MARKERS.sub("", line.strip())
        text = BRACKETS.sub("", text).strip()
        if not text:
            continue
        senses = [item.strip() for item in re.split(r"[,，;；]", text) if item.strip()]
        gloss = "，".join(senses[:3])
        if len(gloss) > size:
            gloss = gloss[:size] + "…"
        return gloss
    return ""


def _source_word(source: Any) -> str:
    if isinstance(source, dict):
        return str(source.get("word") or "").strip()
    return str(getattr(source, "word", "") or "").strip()


def _source_translation(source: Any) -> str:
    if isinstance(source, dict):
        return str(source.get("translation") or "")
    return str(getattr(source, "translation", "") or "")


def collect_standard_rows(
    source_rows: Iterable[Any],
    lookup: Callable[[str], Any],
) -> list[dict[str, str]]:
    """Convert entries to one row per base form, deduplicated by spelling."""
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for source in source_rows:
        raw = _source_word(source)
        if not raw:
            continue
        entry = None
        try:
            entry = lookup(raw)
        except Exception:  # noqa: BLE001 - a bad lookup must not abort the list
            entry = None
        base = entry
        lemma = str(getattr(entry, "lemma", "") or "").strip() if entry else ""
        if lemma and lemma.lower() != str(getattr(entry, "word", "")).lower():
            try:
                lemma_entry = lookup(lemma)
            except Exception:  # noqa: BLE001
                lemma_entry = None
            if lemma_entry is not None:
                base = lemma_entry
        if base is None:
            word = raw
            translation = _source_translation(source)
        else:
            word = standard_form(base).strip()
            translation = str(getattr(base, "translation", "") or "")
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "word": word,
                "pos": part_of_speech(translation),
                "translation": short_gloss(translation),
            }
        )
    return rows


def shuffle_copy(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    import random

    copy = list(rows)
    random.shuffle(copy)
    return copy


def compose_text(rows: Iterable[dict[str, str]], options: dict[str, bool]) -> str:
    lines: list[str] = []
    for row in rows:
        line = row.get("word", "")
        if options.get("pos") and row.get("pos"):
            line += "  " + row["pos"]
        if options.get("translation") and row.get("translation"):
            line += "  " + row["translation"]
        lines.append(line)
    return "\n".join(lines)


# -- OOXML helpers ---------------------------------------------------------
def _xml_escape(text: Any) -> str:
    value = str("" if text is None else text)
    value = (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)


def _zip_store(files: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    stamp = time.localtime()[:6]
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=tuple(stamp))  # type: ignore[arg-type]
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o600 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def word_list_columns(options: dict[str, bool]) -> list[dict[str, Any]]:
    columns: list[dict[str, Any]] = [{"key": "word", "label": "单词", "width": 24}]
    if options.get("pos"):
        columns.append({"key": "pos", "label": "词性", "width": 12})
    if options.get("translation"):
        columns.append({"key": "translation", "label": "释义", "width": 46})
    return columns


def _docx_run(
    text: str, *, bold: bool = False, size: int = 0, color: str = ""
) -> str:
    props = (
        '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" '
        'w:eastAsia="宋体" w:cs="Times New Roman"/>'
    )
    if bold:
        props += "<w:b/>"
    if size:
        props += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    if color:
        props += f'<w:color w:val="{color}"/>'
    return (
        f"<w:r><w:rPr>{props}</w:rPr>"
        f'<w:t xml:space="preserve">{_xml_escape(text)}</w:t></w:r>'
    )


def _docx_paragraph(
    text: str,
    *,
    bold: bool = False,
    size: int = 0,
    color: str = "",
    align: str = "",
    line: int = 0,
    after: int = 0,
) -> str:
    spacing = ""
    if line or after:
        spacing = (
            f'<w:spacing w:before="0" w:after="{after}" '
            f'w:line="{line or 240}" w:lineRule="auto"/>'
        )
    alignment = f'<w:jc w:val="{align}"/>' if align else ""
    ppr = f"<w:pPr>{spacing}{alignment}</w:pPr>" if spacing or alignment else ""
    return f"<w:p>{ppr}{_docx_run(text, bold=bold, size=size, color=color)}</w:p>"


def _docx_line(runs: list[str], tabs: list[int]) -> str:
    tab_xml = "".join(
        f'<w:tab w:val="left" w:pos="{position}"/>' for position in tabs
    )
    return (
        f"<w:p><w:pPr><w:tabs>{tab_xml}</w:tabs>"
        '<w:spacing w:before="0" w:after="120" w:line="480" w:lineRule="auto"/>'
        '<w:ind w:left="510" w:hanging="510"/></w:pPr>'
        + "".join(runs)
        + "</w:p>"
    )


def build_docx(rows: list[dict[str, str]], options: dict[str, bool], title: str) -> bytes:
    """A printable dictation sheet: no table, large type, double line spacing."""
    body = _docx_paragraph(
        title,
        bold=True,
        size=44,
        color="111827",
        align="center",
        line=240,
        after=120,
    )
    body += _docx_paragraph(
        f"{len(rows)} 个单词 · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        size=21,
        color="6B7280",
        align="center",
        line=240,
        after=240,
    )
    for index, row in enumerate(rows, start=1):
        pos_column = bool(options.get("pos"))
        has_pos = bool(pos_column and row.get("pos"))
        tabs = [510]
        runs = [
            _docx_run(f"{index}.", size=24, color="9AA4B2"),
            "<w:r><w:tab/></w:r>",
            _docx_run(str(row.get("word", "")), bold=True, size=32),
        ]
        if has_pos:
            tabs.append(4252)
            runs += [
                "<w:r><w:tab/></w:r>",
                _docx_run(str(row.get("pos", "")), size=24, color="6B7280"),
            ]
        if options.get("translation") and row.get("translation"):
            tabs.append(5102 if pos_column else 4252)
            runs += [
                "<w:r><w:tab/></w:r>",
                _docx_run(str(row.get("translation", "")), size=28, color="374151"),
            ]
        body += _docx_line(runs, tabs)

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/>'
        "</w:sectPr></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    return _zip_store(
        [
            ("[Content_Types].xml", content_types.encode("utf-8")),
            ("_rels/.rels", rels.encode("utf-8")),
            ("word/document.xml", document.encode("utf-8")),
        ]
    )


def excel_column(index: int) -> str:
    value = index + 1
    letters = ""
    while value > 0:
        remainder = (value - 1) % 26
        letters = chr(65 + remainder) + letters
        value = (value - 1) // 26
    return letters


def build_xlsx(rows: list[dict[str, str]], options: dict[str, bool], sheet_name: str) -> bytes:
    columns = word_list_columns(options)
    cols_xml = "".join(
        f'<col min="{index + 1}" max="{index + 1}" width="{column["width"]}" customWidth="1"/>'
        for index, column in enumerate(columns)
    )

    def cell(text: str, ref: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_xml_escape(text)}</t></is></c>'

    def row_xml(values: list[str], number: int) -> str:
        return (
            f'<row r="{number}">'
            + "".join(cell(value, excel_column(index) + str(number)) for index, value in enumerate(values))
            + "</row>"
        )

    header = row_xml([str(column["label"]) for column in columns], 1)
    body = "".join(
        row_xml([str(row.get(str(column["key"]), "")) for column in columns], index + 2)
        for index, row in enumerate(rows)
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{cols_xml}</cols><sheetData>{header}{body}</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_xml_escape(sheet_name or "词表")}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    return _zip_store(
        [
            ("[Content_Types].xml", content_types.encode("utf-8")),
            ("_rels/.rels", root_rels.encode("utf-8")),
            ("xl/workbook.xml", workbook.encode("utf-8")),
            ("xl/_rels/workbook.xml.rels", workbook_rels.encode("utf-8")),
            ("xl/worksheets/sheet1.xml", sheet.encode("utf-8")),
        ]
    )


def build_export(
    fmt: str,
    rows: list[dict[str, str]],
    options: dict[str, bool],
    title: str,
) -> bytes:
    """Return file bytes for ``docx`` / ``xlsx`` / ``txt``."""
    fmt = (fmt or "txt").lower()
    if fmt == "docx":
        return build_docx(rows, options, title)
    if fmt == "xlsx":
        return build_xlsx(rows, options, "词表")
    return (compose_text(rows, options) + "\n").encode("utf-8")
