"""Answer sheet and question paper as print-ready PDFs, typeset with Typst (correct Bangla shaping).

No Django imports. The `typst` package is imported only when a PDF is asked for, so the rest of the
platform runs without it. Every piece of text that comes from a person is passed to Typst as a
string literal (see `s()`), never as markup, so it cannot run Typst code.
"""
import os
import shutil
import tempfile
from pathlib import Path

from . import spec

FONTS = Path(__file__).parent / "fonts"
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
LABELS = {"bn": ["ক", "খ", "গ", "ঘ"], "en": ["A", "B", "C", "D"]}
# Drop-out inks: (bubbles and labels, light band behind every other block of five rows).
INKS = {
    "rose": ("cmyk(0%, 68%, 36%, 0%)", "cmyk(0%, 9%, 5%, 0%)"),
    "marigold": ("cmyk(0%, 40%, 95%, 0%)", "cmyk(0%, 5%, 14%, 0%)"),
    "grey": ("cmyk(0%, 0%, 0%, 34%)", "cmyk(0%, 0%, 0%, 5%)"),
}
# Everything the sheet tells a student is worded impersonally ("...করতে হবে", "...করা যাবে না"),
# as on board exam papers: never "করো" or "করবে".
DEFAULT_INSTRUCTIONS = [
    "কালো কালির বলপয়েন্ট কলম দিয়ে বৃত্ত সম্পূর্ণ ভরাট করতে হবে।",
    "প্রতি প্রশ্নে একটি বৃত্ত ভরাট করতে হবে; একাধিক ভরাট করলে উত্তর বাতিল হবে।",
    "আইডির শেষ ৬টি অঙ্ক ঘরে লিখে নিচের বৃত্ত ভরাট করতে হবে।",
    "শিট ভাঁজ করা যাবে না; কালো চিহ্নগুলোর ওপর কিছু লেখা যাবে না।",
]
# Added to the standard instructions on a sheet with set bubbles.
SET_INSTRUCTION = "সেট কোড ঘরে লিখে তার বৃত্ত ভরাট করতে হবে; সেট ভুল হলে উত্তর মেলানো যাবে না।"
ID_NOTE = "আইডির শেষ ৬টি অঙ্ক ওপরের ঘরে লিখে প্রতিটি অঙ্কের নিচে একটি করে বৃত্ত ভরাট করতে হবে।"
SET_NOTE = "প্রশ্নপত্রের সেট ঘরে লিখে নিচে তার বৃত্ত ভরাট করতে হবে।"
# The wording of the first sheets (to December 2026). A design that stored these lines gets the
# new ones (migration 0006); a line somebody wrote themselves is never touched.
OLD_INSTRUCTIONS = {
    "কালো কালির বলপয়েন্ট কলম দিয়ে বৃত্ত সম্পূর্ণ ভরাট করো।": DEFAULT_INSTRUCTIONS[0],
    "প্রতিটি প্রশ্নে শুধু একটি বৃত্ত ভরাট করবে; একাধিক ভরাট করলে উত্তরটি বাতিল।": DEFAULT_INSTRUCTIONS[1],
    "আইডির শেষ ৬টি অঙ্ক ঘরে লিখে নিচের বৃত্ত ভরাট করো।": DEFAULT_INSTRUCTIONS[2],
    "শিট ভাঁজ করবে না; কালো চিহ্নগুলোর ওপর কিছু লিখবে না।": DEFAULT_INSTRUCTIONS[3],
    "প্রশ্নপত্রের সেট কোড ঘরে লিখে তার বৃত্ত ভরাট করো; সেট ভুল হলে উত্তর মেলানো যাবে না।": SET_INSTRUCTION,
}
SET_WORD = {"bn": "সেট", "en": "Set"}
# What a student writes by hand: (label, x, y, width, height) in mm. Each is a closed box with its
# label inside the top edge, so there is no doubt where to write. All inside spec.NAME_BOX.
WRITE_FIELDS = [
    ("নাম (ইংরেজিতে, বড় হাতের অক্ষরে)", 14.0, 24.0, 104.0, 12.0),
    ("বিদ্যালয়ের নাম", 14.0, 37.0, 104.0, 12.0),
    ("শ্রেণি", 14.0, 50.0, 24.0, 11.0),
    ("রোল / স্টুডেন্ট আইডি", 39.2, 50.0, 38.0, 11.0),
    ("তারিখ", 78.4, 50.0, 39.6, 11.0),
    ("শিক্ষার্থীর স্বাক্ষর", 14.0, 62.0, 51.4, 11.0),
    ("কক্ষ পরিদর্শকের স্বাক্ষর", 66.6, 62.0, 51.4, 11.0),
]


def set_name(index, labels="bn"):
    """Set 0 -> ক (or A): sets are named with the same letters as the options, as on board exams."""
    return LABELS.get(labels, LABELS["bn"])[index]


class RenderError(Exception):
    pass


def s(value):
    """A Typst string literal holding `value` exactly."""
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace("\t", " ")
    return '"' + text + '"'


def mm(v):
    return f"{v:.3f}mm"


def bn(n):
    return str(n).translate(BN_DIGITS)


def compile_typst(source, files=None, fmt="pdf", ppi=None):
    """Compile Typst source to bytes. `files` = {name: path} copied beside the source (images)."""
    # Typst starts one worker thread per CPU core of the machine. A shared host shows all its cores
    # (40 on the cPanel test server) but allows an account only a few threads, and Typst then dies.
    # Two threads are plenty for a one-page sheet. Must be set before the first compile.
    os.environ.setdefault("RAYON_NUM_THREADS", "2")
    try:
        import typst
    except ImportError as e:  # pragma: no cover - depends on the install
        raise RenderError("PDF generation needs the 'typst' package: pip install -r requirements-exams.txt") from e
    with tempfile.TemporaryDirectory(prefix="ws-exam-") as tmp:
        tmp = Path(tmp)
        for name, path in (files or {}).items():
            shutil.copyfile(path, tmp / name)
        src = tmp / "main.typ"
        src.write_text(source, encoding="utf-8")
        kwargs = {"root": str(tmp), "font_paths": [str(FONTS)], "ignore_system_fonts": True, "format": fmt}
        if ppi:
            kwargs["ppi"] = float(ppi)
        try:
            return typst.compile(str(src), **kwargs)
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as e:  # a crash inside Typst is not an Exception; it must not take the page down
            raise RenderError(f"Could not typeset the document: {e}") from e


# --------------------------------------------------------------------------- #
# Answer sheet
# --------------------------------------------------------------------------- #
SHEET_PREAMBLE = r'''
#set page(width: 210mm, height: 297mm, margin: 0mm)
#set text(font: "Hind Siliguri", size: 8.5pt, lang: "bn", fill: cmyk(0%, 0%, 0%, 100%))
#let rose = __INK__
#let tint = __TINT__
#let ink = cmyk(0%, 0%, 0%, 100%)
#let at(x, y, body) = place(top + left, dx: x, dy: y, body)
#let ctext(x, y, w, h, body) = at(x - w / 2, y - h / 2, box(width: w, height: h, align(center + horizon, body)))
#let bub(x, y, d, label, size: 5.9pt) = {
  at(x - d / 2, y - d / 2, circle(radius: d / 2, stroke: 0.28mm + rose))
  ctext(x, y, d, d, text(size: size, fill: rose, weight: "medium", top-edge: "bounds", bottom-edge: "bounds", label))
}
#let fid(x, y) = at(x - 3.5mm, y - 3.5mm, rect(width: 7mm, height: 7mm, fill: ink))
#let tick(x, y) = at(x - 1.6mm, y - 0.8mm, rect(width: 3.2mm, height: 1.6mm, fill: ink))
#let lbl(x, y, body, size: 8.2pt) = at(x, y, text(size: size, fill: ink, weight: "semibold", body))
#let field(x, y, w, h, label) = {
  at(x, y, rect(width: w, height: h, stroke: 0.3mm + rose, radius: 0.8mm))
  at(x + 1.7mm, y + 1.1mm, text(size: 7.6pt, fill: ink, weight: "semibold", label))
}
#let seg(x1, y1, x2, y2) = at(0mm, 0mm, line(start: (x1, y1), end: (x2, y2), stroke: 0.3mm + ink))
'''


def sheet_source(design):
    """Typst source of the answer sheet for `design` (a plain dict; see services.design_dict)."""
    lay = spec.layout(design["questions"], design["form_code"], design.get("sets", 1))
    ink, tint = INKS.get(design.get("ink"), INKS["rose"])
    labels = LABELS.get(design.get("labels"), LABELS["bn"])
    bangla = design.get("labels", "bn") == "bn"
    num = bn if bangla else str
    out = [SHEET_PREAMBLE.replace("__INK__", ink).replace("__TINT__", tint)]
    add = out.append

    for x, y in lay["fiducials"]:
        add(f"#fid({mm(x)}, {mm(y)})")
    form = lay["form"]
    for i, bit in enumerate(form["bits"]):
        if bit:
            add(f'#at({mm(form["x0"] + i * form["cell"])}, {mm(form["y"] - form["cell"] / 2)}, '
                f'rect(width: {mm(form["cell"])}, height: {mm(form["cell"])}, fill: ink))')
    add(f'#at(150mm, 9.4mm, text(size: 5.6pt, fill: rose, {s(design.get("version_label", ""))}))')

    # header
    if design.get("logo"):
        add('#at(19mm, 6.2mm, image("logo.png", height: 11.4mm))')
    add(f'#ctext(105mm, 10.2mm, 84mm, 7mm, text(size: 15pt, weight: "bold", {s(design["title"])}))')
    add(f'#ctext(105mm, 16.6mm, 84mm, 5mm, text(size: 10pt, weight: "medium", {s(design.get("subtitle", ""))}))')
    add('#at(14mm, 21.6mm, line(length: 182mm, stroke: 0.35mm + rose))')

    # handwritten fields: one box each
    for label, x, y, w, h in WRITE_FIELDS:
        add(f'#field({mm(x)}, {mm(y)}, {mm(w)}, {mm(h)}, {s(label)})')

    # instructions with right / wrong examples
    standard = DEFAULT_INSTRUCTIONS + ([SET_INSTRUCTION] if lay["set"] else [])
    lines = [ln.strip() for ln in design.get("instructions") or standard if ln.strip()][:5]
    body = " + linebreak() + ".join(f"text({s(num(i + 1) + '. ' + ln)})" for i, ln in enumerate(lines)) or 'text("")'
    add('#at(14mm, 74.6mm, box(width: 86mm, height: 24.2mm, stroke: 0.25mm + rose, radius: 0.8mm, '
        'inset: (x: 2.2mm, y: 1.5mm), text(size: 7.4pt, fill: ink, '
        f'text(weight: "bold", size: 7.8pt, "নির্দেশনা") + linebreak() + {body})))')
    add('#at(102mm, 74.6mm, box(width: 16mm, height: 24.2mm, stroke: 0.25mm + rose, radius: 0.8mm))')
    add('#ctext(110mm, 78.2mm, 14mm, 4mm, text(size: 7.4pt, fill: ink, weight: "semibold", "সঠিক"))')
    add('#at(108.3mm, 80.8mm, circle(radius: 1.7mm, fill: ink))')
    add('#ctext(110mm, 88.6mm, 14mm, 4mm, text(size: 7.4pt, fill: ink, weight: "semibold", "ভুল"))')
    for i in range(3):
        cx, cy = 105.2 + i * 4.8, 93.6
        add(f'#at({mm(cx - 1.7)}, {mm(cy - 1.7)}, circle(radius: 1.7mm, stroke: 0.25mm + rose))')
        if i == 0:  # a tick
            add(f'#seg({mm(cx - 1.0)}, {mm(cy)}, {mm(cx - 0.3)}, {mm(cy + 0.9)})')
            add(f'#seg({mm(cx - 0.3)}, {mm(cy + 0.9)}, {mm(cx + 1.2)}, {mm(cy - 1.1)})')
        elif i == 1:  # a cross
            add(f'#seg({mm(cx - 1.0)}, {mm(cy - 1.0)}, {mm(cx + 1.0)}, {mm(cy + 1.0)})')
            add(f'#seg({mm(cx - 1.0)}, {mm(cy + 1.0)}, {mm(cx + 1.0)}, {mm(cy - 1.0)})')
        else:  # a dot
            add(f'#at({mm(cx - 0.45)}, {mm(cy - 0.45)}, circle(radius: 0.45mm, fill: ink))')

    # ID block
    idg = lay["id"]
    add('#lbl(126mm, 24.6mm, [উইকিস্কলার আইডি (WikiScholar ID)])')
    add(f'#at(126mm, 31.4mm, text(size: 12.5pt, weight: "bold", fill: ink, {s(design.get("id_prefix", ""))}))')
    for x in idg["cols"]:
        add(f'#at({mm(x - 3.5)}, 30.2mm, rect(width: 7mm, height: 8mm, stroke: 0.3mm + rose))')
        for j, y in enumerate(idg["rows"]):
            add(f'#bub({mm(x)}, {mm(y)}, {mm(idg["d"])}, [{j}], size: 6pt)')
    for y in idg["rows"]:
        add(f'#tick({mm(lay["ticks"]["right"])}, {mm(y)})')
    add(f'#at(126mm, 42.6mm, box(width: 24mm, text(size: 7pt, fill: ink, {s(ID_NOTE)})))')

    # set code: a square to write the set in, and one bubble per set
    st = lay["set"]
    if st:
        fx0, fy0, fx1, fy1 = st["frame"]
        wx0, wy0, wx1, wy1 = st["write"]
        add(f'#at({mm(fx0)}, {mm(fy0)}, rect(width: {mm(fx1 - fx0)}, height: {mm(fy1 - fy0)}, '
            'stroke: 0.25mm + rose, radius: 0.8mm))')
        add(f'#lbl({mm(fx0 + 1.6)}, {mm(fy0 + 1.5)}, [সেট কোড])')
        add(f'#at({mm(wx0)}, {mm(wy0)}, rect(width: {mm(wx1 - wx0)}, height: {mm(wy1 - wy0)}, stroke: 0.3mm + rose))')
        add(f'#at({mm(wx1 + 1.3)}, {mm(wy0 - 0.6)}, box(width: {mm(fx1 - wx1 - 2.2)}, '
            f'text(size: 6.3pt, fill: ink, {s(SET_NOTE)})))')
        for k, x in enumerate(st["xs"]):
            add(f'#bub({mm(x)}, {mm(st["y"])}, {mm(st["d"])}, {s(labels[k])}, size: 5.8pt)')
        add(f'#tick({mm(lay["ticks"]["left"])}, {mm(st["y"])})')

    # answers
    add('#at(14mm, 100.4mm, line(length: 182mm, stroke: 0.35mm + rose))')
    rows, row_dy, col_w = lay["rows"], lay["row_dy"], lay["col_w"]
    for c in range(lay["cols"]):
        x0 = spec.ANS_L + c * col_w
        in_col = min(rows, lay["questions"] - c * rows)
        for g in range(0, in_col, 5):
            if (g // 5) % 2 == 0:
                n = min(5, in_col - g)
                add(f'#at({mm(x0 + 1.0)}, {mm(spec.ROW0 + g * row_dy - row_dy / 2)}, '
                    f'rect(width: {mm(col_w - 2.0)}, height: {mm(n * row_dy)}, fill: tint, radius: 0.8mm))')
        for k in range(spec.OPTIONS):
            add(f'#ctext({mm(x0 + lay["first"] + k * lay["bub_dx"])}, 104.6mm, 6mm, 4mm, '
                f'text(size: 7.4pt, fill: rose, weight: "bold", {s(labels[k])}))')
    for q in range(lay["questions"]):
        nx, ny = lay["numbers"][q]
        add(f'#at({mm(nx - 8)}, {mm(ny - 2)}, box(width: 8mm, height: 4mm, align(right + horizon, '
            f'text(size: 7.6pt, weight: "semibold", fill: ink, top-edge: "bounds", bottom-edge: "bounds", {s(num(q + 1))}))))')
        for k, (x, y) in enumerate(lay["answers"][q]):
            add(f'#bub({mm(x)}, {mm(y)}, {mm(lay["answer_d"])}, {s(labels[k])})')
    for y in lay["answer_rows"]:
        add(f'#tick({mm(lay["ticks"]["left"])}, {mm(y)})')
        add(f'#tick({mm(lay["ticks"]["right"])}, {mm(y)})')

    add(f'#ctext(105mm, 286mm, 150mm, 4mm, text(size: 7pt, fill: ink, {s(design.get("footer", ""))}))')
    return "\n".join(out)


def sheet_pdf(design, logo_path=None):
    files = {"logo.png": logo_path} if design.get("logo") and logo_path else {}
    if not files:
        design = {**design, "logo": False}
    return compile_typst(sheet_source(design), files)


def sheet_png(design, ppi=110, logo_path=None):
    """One PNG of the sheet (a preview on screen, and the base image for the reader's tests)."""
    files = {"logo.png": logo_path} if design.get("logo") and logo_path else {}
    if not files:
        design = {**design, "logo": False}
    return compile_typst(sheet_source(design), files, fmt="png", ppi=ppi)


# --------------------------------------------------------------------------- #
# Question paper: black and white, no decoration
# --------------------------------------------------------------------------- #
PAPER_PREAMBLE = r'''
#set page(paper: "a4", margin: (x: 15mm, top: 14mm, bottom: 16mm),
  footer: context align(center, text(size: 8pt, text(weight: "bold", __FOOT__) + counter(page).display("1 / 1", both: true))))
#set text(font: "Hind Siliguri", size: __SIZE__, lang: "bn", fill: black)
#set par(leading: 0.55em, justify: false)
'''


def paper_source(paper):
    """Typst source of the question paper. `paper`: title, subtitle, facts (list of short lines shown
    under the title), instructions (list), labels ("bn"/"en"), questions [{"text", "options": [4]}],
    and for an exam with sets: set_label ("সেট ক", boxed in the heading and repeated at the foot of
    every page) and code (a short version mark at the foot of every page)."""
    labels = LABELS.get(paper.get("labels"), LABELS["bn"])
    bangla = paper.get("labels", "bn") == "bn"
    num = bn if bangla else str
    questions = paper["questions"]
    size = "10.5pt" if len(questions) <= 40 else "9.6pt"
    foot = " · ".join(x for x in [paper.get("set_label", ""), paper.get("code", "")] if x)
    out = [PAPER_PREAMBLE.replace("__SIZE__", size).replace("__FOOT__", s(foot + "  ·  ") if foot else '""')]
    add = out.append
    head = f'align(center, text(size: 15pt, weight: "bold", {s(paper["title"])}))'
    if paper.get("subtitle"):
        head += f' + v(-2mm) + align(center, text(size: 11pt, weight: "medium", {s(paper["subtitle"])}))'
    if paper.get("set_label"):  # the set is the first thing anyone must see on the paper
        badge = ('align(right + top, box(stroke: 1.1pt + black, inset: (x: 3mm, y: 2mm), '
                 f'text(size: 16pt, weight: "bold", {s(paper["set_label"])})))')
        add(f'#grid(columns: (30mm, 1fr, 30mm), [], {head}, {badge})')
    else:
        add(f'#({head})')
    facts = [f for f in paper.get("facts", []) if f]
    if facts:
        cells = ", ".join(f"align(center, text(size: 9.5pt, {s(f)}))" for f in facts)
        add(f'#v(-1mm)\n#grid(columns: ({", ".join(["1fr"] * len(facts))}), {cells})')
    add('#v(-1.5mm)\n#line(length: 100%, stroke: 0.4pt + black)')
    lines = [ln.strip() for ln in paper.get("instructions", []) if ln.strip()]
    if lines:
        body = " + linebreak() + ".join(f"text({s(num(i + 1) + '. ' + ln)})" for i, ln in enumerate(lines))
        add(f'#v(-1.5mm)\n#text(size: 9pt, text(weight: "bold", "নির্দেশনা: ") + linebreak() + {body})')
        add('#v(-1.5mm)\n#line(length: 100%, stroke: 0.4pt + black)')
    add('#v(-1mm)\n#columns(2, gutter: 8mm)[')
    for i, q in enumerate(questions):
        opts = q["options"]
        longest = max(len(str(o)) for o in opts)
        if longest <= 18:
            cells = ", ".join(f'[#text(weight: "semibold", {s(labels[k] + ".")}) #text({s(opts[k])})]' for k in range(4))
            options = f"grid(columns: (1fr, 1fr), column-gutter: 3mm, row-gutter: 1.6mm, {cells})"
        else:
            cells = ", ".join(f'[#text(weight: "semibold", {s(labels[k] + ".")}) #text({s(opts[k])})]' for k in range(4))
            options = f"grid(columns: (1fr,), row-gutter: 1.6mm, {cells})"
        add('#block(breakable: false, width: 100%, below: 3.6mm, grid(columns: (7.5mm, 1fr), column-gutter: 0.5mm, '
            f'text(weight: "bold", {s(num(i + 1) + ".")}), '
            f'[#text(weight: "medium", {s(q["text"])}) #v(-1.2mm) #{options}]))')
    add(']')
    if paper.get("end_note"):
        add(f'#v(2mm)\n#align(center, text(size: 9pt, {s(paper["end_note"])}))')
    return "\n".join(out)


def paper_pdf(paper):
    return compile_typst(paper_source(paper))
