"""Excel files for the exams module, with the standard library only (an .xlsx is zipped XML).

`read_questions` reads the question file an admin uploads; `write_table` makes a simple workbook
(the question template and the results download). No Django imports.
"""
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
MAX_FILE = 3 * 1024 * 1024
MAX_UNZIPPED = 30 * 1024 * 1024
MAX_ROWS = 400

HEADINGS = {
    "question": {"question", "questions", "প্রশ্ন"},
    "a": {"a", "option a", "ক", "option 1"},
    "b": {"b", "option b", "খ", "option 2"},
    "c": {"c", "option c", "গ", "option 3"},
    "d": {"d", "option d", "ঘ", "option 4"},
    "answer": {"answer", "correct", "correct answer", "ans", "উত্তর", "সঠিক উত্তর"},
}
ANSWERS = {"a": 0, "b": 1, "c": 2, "d": 3, "ক": 0, "খ": 1, "গ": 2, "ঘ": 3, "1": 0, "2": 1, "3": 2, "4": 3,
           "১": 0, "২": 1, "৩": 2, "৪": 3}
# Letters that show up when Bangla typed in Bijoy (SutonnyMJ) is pasted without converting to Unicode.
BIJOY_MARKS = set("†‡ˆ‰Š‹ŒÖ×ØÙÚÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõö÷øùúûüýþÿ©®¯°±²³´µ¶·¸¹º»¼½¾¿¡¢£¤¥¦§¨ª«¬")


# Words that show a question leans on another question. Sets print the questions in a different
# order on each paper, so such a question no longer makes sense there.
POINTS_AT_ANOTHER = ("আগের প্রশ্ন", "পূর্বের প্রশ্ন", "পূর্ববর্তী প্রশ্ন", "উপরের প্রশ্ন", "ওপরের প্রশ্ন", "পরের প্রশ্ন",
                     "পরবর্তী প্রশ্ন", "নিচের প্রশ্ন", "নং প্রশ্ন", "উদ্দীপক", "previous question", "next question",
                     "question above", "above question", "following question", "question no", "question number")


class QuestionFileError(Exception):
    """The file cannot be used at all (not a spreadsheet, too big, no heading row)."""


def _cell_text(c, strings):
    kind, v = c.get("t"), c.find(NS + "v")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iter(NS + "t"))
    if v is None or v.text is None:
        return ""
    if kind == "s":
        return strings[int(v.text)]
    text = v.text
    if re.fullmatch(r"-?\d+\.0+", text):  # 3.0 typed as a number means 3
        text = text.split(".")[0]
    return text


def read_grid(data):
    """First sheet as a list of {"_row": n, "A": text, ...}. Raises QuestionFileError."""
    if len(data) > MAX_FILE:
        raise QuestionFileError("The file is larger than 3 MB. A question file is only text.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise QuestionFileError("This is not an Excel .xlsx file. Save it as “Excel Workbook (.xlsx)”.") from None
    with z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
            raise QuestionFileError("The file is too large once opened.")
        names = set(z.namelist())
        sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        if not sheets:
            raise QuestionFileError("The file has no worksheet.")
        try:
            strings = []
            if "xl/sharedStrings.xml" in names:
                strings = ["".join(t.text or "" for t in si.iter(NS + "t") if _not_phonetic(si, t))
                           for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(NS + "si")]
            name = "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in names else sheets[0]
            sheet = ET.fromstring(z.read(name))
        except ET.ParseError:
            raise QuestionFileError("The file is damaged and cannot be read.") from None
    grid = []
    data_el = sheet.find(NS + "sheetData")
    for r in (data_el.findall(NS + "row") if data_el is not None else []):
        row = {"_row": int(r.get("r") or len(grid) + 1), "_formula": False}
        for c in r.findall(NS + "c"):
            m = re.match(r"[A-Z]+", c.get("r") or "")
            if not m:
                continue
            if c.find(NS + "f") is not None:
                row["_formula"] = True
            row[m.group()] = _cell_text(c, strings).strip()
        grid.append(row)
        if len(grid) > MAX_ROWS:
            raise QuestionFileError(f"The sheet has more than {MAX_ROWS} rows.")
    return grid


def _not_phonetic(si, t):
    return not any(t in list(rph.iter(NS + "t")) for rph in si.findall(NS + "rPh"))


def looks_like_bijoy(text):
    if any("ঀ" <= ch <= "৿" for ch in text):
        return False
    marks = sum(ch in BIJOY_MARKS for ch in text)
    return marks >= 2 and marks >= 0.08 * len(text)


def read_questions(data, expected=None, sets=False):
    """Parse the uploaded question file. `sets`: the exam prints the questions in a different order
    on each set, so a question that points at another question gets a warning.

    Returns (questions, errors, warnings): questions = [{"text", "options": [4], "answer": 0..3}];
    errors and warnings are lists of plain sentences that name the spreadsheet row. With any
    error the file must be refused. Raises QuestionFileError when it is not usable at all."""
    grid = read_grid(data)
    cols, header_at = None, None
    for i, row in enumerate(grid[:15]):
        found = {}
        for col, value in row.items():
            if col.startswith("_"):
                continue
            key = value.strip().lower()
            for field, names in HEADINGS.items():
                if key in names and field not in found:
                    found[field] = col
        if {"question", "a", "b", "c", "d", "answer"} <= set(found):
            cols, header_at = found, i
            break
    if cols is None:
        raise QuestionFileError("No heading row found. The first row must have the headings: "
                                "Question, A, B, C, D, Answer.")
    questions, errors, warnings, seen = [], [], [], {}
    for row in grid[header_at + 1:]:
        n = row["_row"]
        text = row.get(cols["question"], "")
        options = [row.get(cols[k], "") for k in "abcd"]
        answer = row.get(cols["answer"], "")
        if not text and not any(options) and not answer:
            continue
        if row["_formula"]:
            errors.append(f"Row {n}: a cell holds a formula. Type the text itself, not a formula.")
            continue
        if not text:
            errors.append(f"Row {n}: the question is empty.")
        for label, opt in zip("ABCD", options):
            if not opt:
                errors.append(f"Row {n}: option {label} is empty.")
        if len({o.strip().lower() for o in options if o}) < len([o for o in options if o]):
            errors.append(f"Row {n}: two options are the same.")
        key = ANSWERS.get(answer.strip().lower())
        if key is None:
            errors.append(f"Row {n}: the answer must be A, B, C or D (or ক, খ, গ, ঘ); found “{answer}”." if answer
                          else f"Row {n}: the answer is empty.")
        if len(text) > 600 or any(len(o) > 200 for o in options):
            errors.append(f"Row {n}: the question (600) or an option (200) is longer than the limit.")
        if text and text in seen:
            warnings.append(f"Row {n}: the same question as row {seen[text]}.")
        seen.setdefault(text, n)
        if looks_like_bijoy(text) or any(looks_like_bijoy(o) for o in options):
            warnings.append(f"Row {n}: this looks like Bijoy (SutonnyMJ) text. Convert it to Unicode Bangla, "
                            "or it will print as wrong letters.")
        if sets and any(words in text.lower() for words in POINTS_AT_ANOTHER):
            warnings.append(f"Row {n}: this question seems to point at another question or a shared passage. "
                            "Each set prints the questions in a different order, so every question must stand alone.")
        questions.append({"text": text, "options": options, "answer": key})
    if not questions and not errors:
        errors.append("The file has no questions under the heading row.")
    if expected and len(questions) != expected and not errors:
        errors.append(f"The file has {len(questions)} questions, but this exam is set for {expected}.")
    return questions, errors, warnings


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #
def _col(i):
    name = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        name = chr(65 + rem) + name
    return name


def _clean(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))


def write_table(headings, rows, sheet_name="Sheet1", widths=None):
    """A one-sheet workbook as bytes. Text is always written as text (never a formula); int, float
    and Decimal values are written as numbers."""
    def cell(ref, value, style):
        if value is None or value == "":
            return ""
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        if isinstance(value, (int, float)) or type(value).__name__ == "Decimal":
            return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
        return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(_clean(value))}</t></is></c>'

    lines = []
    for r, row in enumerate([headings] + [list(x) for x in rows]):
        cells = "".join(cell(f"{_col(c)}{r + 1}", v, 1 if r == 0 else 0) for c, v in enumerate(row))
        lines.append(f'<row r="{r + 1}">{cells}</row>')
    widths = widths or [max(8, min(60, len(str(h)) + 6)) for h in headings]
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    parts = {
        "[Content_Types].xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{pkg}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>',
        "_rels/.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{pkg}/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{main}" xmlns:r="{rel}">'
            f'<sheets><sheet name="{escape(_clean(sheet_name))[:31]}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{pkg}/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{main}">'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{main}">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(lines)}</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in parts.items():
            z.writestr(name, body)
    return buf.getvalue()


def question_template():
    rows = [
        ["বাংলা উইকিপিডিয়া কত সালে শুরু হয়?", "২০০১", "২০০৪", "২০০৬", "২০১০", "B"],
        ["(Delete these two example rows.) Which option is correct?", "First", "Second", "Third", "Fourth", "A"],
    ]
    return write_table(["Question", "A", "B", "C", "D", "Answer"], rows, "Questions", widths=[70, 24, 24, 24, 24, 10])
