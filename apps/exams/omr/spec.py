"""Geometry of the answer sheet, in millimetres from the top-left corner of an A4 page.

One source for both sides: the PDF generator (render.py) draws from `layout()`, and the reader
(read.py) measures at the same coordinates. Nothing here imports Django, numpy or OpenCV.

Machine marks, all printed in pure black:
  * four solid 7 mm squares near the page corners: the reader finds them and straightens the photo;
  * a short black tick beside every row of bubbles: the reader checks each one is where it should be
    (otherwise the photo is refused) and uses its small offset to follow curled paper;
  * twelve 3 mm cells at the top right that carry the sheet's version number (`form_code`).
A sheet made for an exam with question sets also has a "set code" box left of the ID bubbles: a
square to write the set in and one bubble per set, on the line of the ID row for digit 8, with one
more tick at the left edge so that line is checked from both sides like an answer row.
Everything a student should ignore while marking (bubbles, letters, rules) is printed in a light
"drop-out" ink that almost disappears in the red channel of a photo.
"""
import math

PAGE_W, PAGE_H = 210.0, 297.0
FIDUCIALS = [(11.0, 11.0), (199.0, 11.0), (11.0, 286.0), (199.0, 286.0)]  # tl, tr, bl, br
FIDUCIAL_SIZE = 7.0
TICK_L, TICK_R = 11.0, 199.0
TICK_W, TICK_H = 3.2, 1.6

FORM_X0, FORM_Y, FORM_CELL = 150.0, 14.5, 3.0  # centre line of the version cells

ID_DIGITS = 6
ID_X0, ID_DX = 154.5, 7.6
ID_Y0, ID_DY = 44.0, 5.5
ID_D = 4.3

# Set code (only on sheets with sets > 1): bubbles in one row, sharing the y of ID row SET_ROW.
MAX_SETS = 4
SET_ROW = 8
SET_X0, SET_DX, SET_D = 128.6, 5.9, 4.6
SET_FRAME = (124.6, 62.6, 150.2, 97.8)   # the printed frame (x0, y0, x1, y1)
SET_WRITE = (126.4, 69.0, 134.4, 77.6)   # the square the student writes the set in

ANS_L, ANS_R = 16.0, 194.0
ROW0 = 110.0
BUB_D = 4.4  # a smaller bubble is filled faster (5.0 until December 2026)
BUB_DS = [4.4, 5.0]  # every size ever printed, same centres: the reader works out which one a sheet has
OPTIONS = 4
MIN_QUESTIONS, MAX_QUESTIONS = 5, 100

# Regions people look at on screen (x0, y0, x1, y1): the handwritten block and the ID block.
NAME_BOX = (12.0, 23.0, 121.0, 75.5)
ID_BOX = (123.0, 22.5, 204.0, 98.5)
SET_BOX = (123.4, 61.6, 151.4, 99.0)


def form_check(code):
    """Three check bits: every single wrong cell changes them (weights are never zero)."""
    check = 5
    for i, w in enumerate((1, 2, 3, 4, 5, 6, 7, 1)):
        if (code >> (7 - i)) & 1:
            check ^= w
    return check


def form_bits(code):
    """Start cell (always black) + 8 data bits + 3 check bits."""
    if not 0 < code < 256:
        raise ValueError("form code must be 1..255")
    check = form_check(code)
    return [1] + [(code >> (7 - i)) & 1 for i in range(8)] + [(check >> (2 - i)) & 1 for i in range(3)]


def decode_form_bits(bits):
    """The version number the cells carry, or None when they do not form a valid code."""
    if len(bits) != 12 or not bits[0]:
        return None
    code = 0
    for b in bits[1:9]:
        code = code * 2 + (1 if b else 0)
    check = 0
    for b in bits[9:]:
        check = check * 2 + (1 if b else 0)
    if code == 0 or check != form_check(code):
        return None
    return code


def grid(questions):
    """(rows per column, columns used, columns the width is divided into)."""
    if not MIN_QUESTIONS <= questions <= MAX_QUESTIONS:
        raise ValueError(f"questions must be {MIN_QUESTIONS}..{MAX_QUESTIONS}")
    rows = 25 if questions > 60 else 20
    cols = math.ceil(questions / rows)
    return rows, cols, max(3, cols)


def set_block(sets):
    """Where the set bubbles are, or None for a sheet without sets."""
    if not 1 <= sets <= MAX_SETS:
        raise ValueError(f"sets must be 1..{MAX_SETS}")
    if sets == 1:
        return None
    return {"count": sets, "xs": [round(SET_X0 + i * SET_DX, 3) for i in range(sets)],
            "y": round(ID_Y0 + SET_ROW * ID_DY, 3), "row": SET_ROW, "d": SET_D,
            "frame": list(SET_FRAME), "write": list(SET_WRITE)}


def layout(questions, form_code, sets=1):
    """Everything the reader needs to know about one sheet version, as plain JSON-ready data.
    `sets`: how many set bubbles the sheet has (1 = no set code on the sheet)."""
    rows, cols, slots = grid(questions)
    col_w = (ANS_R - ANS_L) / slots
    row_dy = 6.7 if rows == 25 else 8.3
    bub_dx = 7.8 if slots >= 4 else 9.0
    group = 9.0 + 3 * bub_dx + BUB_D  # number + four bubbles
    first = (col_w - group) / 2 + 9.0 + BUB_D / 2
    answers, numbers = [], []
    for q in range(questions):
        c, r = divmod(q, rows)
        x0 = ANS_L + c * col_w
        y = round(ROW0 + r * row_dy, 3)
        answers.append([[round(x0 + first + k * bub_dx, 3), y] for k in range(OPTIONS)])
        numbers.append([round(x0 + first - BUB_D / 2 - 1.2, 3), y])
    used_rows = min(rows, questions)
    return {
        "page": [PAGE_W, PAGE_H],
        "form_code": form_code,
        "form": {"x0": FORM_X0, "y": FORM_Y, "cell": FORM_CELL, "bits": form_bits(form_code)},
        "fiducials": [list(p) for p in FIDUCIALS],
        "ticks": {"left": TICK_L, "right": TICK_R, "w": TICK_W, "h": TICK_H},
        "id": {"cols": [round(ID_X0 + i * ID_DX, 3) for i in range(ID_DIGITS)],
               "rows": [round(ID_Y0 + j * ID_DY, 3) for j in range(10)], "d": ID_D},
        "questions": questions,
        "rows": rows, "cols": cols, "slots": slots, "col_w": round(col_w, 3), "row_dy": row_dy,
        "bub_dx": bub_dx, "first": round(first, 3),
        "answer_rows": [round(ROW0 + r * row_dy, 3) for r in range(used_rows)],
        "answers": answers,
        "numbers": numbers,
        "answer_d": BUB_D, "answer_ds": list(BUB_DS),
        "set": set_block(sets),
        "name_box": list(NAME_BOX), "id_box": list(ID_BOX), "set_box": list(SET_BOX),
    }
