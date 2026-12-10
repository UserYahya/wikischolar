"""Simulated answer sheets for the exam tests: pen marks are drawn on the rendered sheet, then the
sheet is "photographed" (perspective, rotation, paper curl, uneven light, blur, noise, JPEG).

Synthetic only. It shows the sheet design and the reader agree with each other; real pens, paper
and phones are tested by people with printed sheets.

`fade` makes the print behave like a real one. On screen the light ink of the bubbles has no
effect on the red channel at all; printed and photographed it does (measured on a real sheet in
December 2026: the ring and the letter came out at up to a third of the darkness of pen ink).
`fade=0.7` is about that sheet; 0 is the ideal print. `heavy` lays the print on darker still, as
the darkest of the real photos showed it (about 1.6). A pair, `heavy=(0.8, 1.7)`, makes the print
patchy: light in one part of the page and heavy in another, which is what a real printer, a real
lens and a real lamp do together, and what an even simulated print hides.

`bulge` (mm) lifts the middle of the paper while its edges stay put: the timing ticks and the corner
squares cannot see that, and on real photos the bubbles in the middle of the sheet sat up to 1.7 mm
from where the ticks put them.
"""
import cv2
import numpy as np

from apps.exams.omr import render, spec

PPI = 300.0
PPM = PPI / 25.4
PENS = [(28, 28, 28), (40, 35, 30), (150, 60, 30), (120, 45, 25)]  # BGR: two blacks, two blues

_BASE = {}


def design(questions=60, form_code=1, ink="rose", labels="bn", sets=1):
    return {"title": "উইকিস্কলার ২০২৭", "subtitle": "উত্তরপত্র", "questions": questions, "form_code": form_code,
            "sets": sets, "labels": labels, "ink": ink, "instructions": [], "id_prefix": "WS-2027-",
            "version_label": f"WS-OMR-2027 · v{form_code}", "footer": "test", "logo": False}


def base_image(d, fade=0.0, heavy=1.0):
    key = (d["questions"], d["form_code"], d["ink"], d["labels"], d.get("sets", 1), fade, heavy, spec.BUB_D)
    if key not in _BASE:
        png = render.sheet_png(d, ppi=PPI)
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        if fade:  # a real printer and camera: the colours lose part of their colour, so the print shows in red too
            grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[..., None].astype(np.float32)
            img = np.clip((1 - fade) * img.astype(np.float32) + fade * grey, 0, 255).astype(np.uint8)
        if heavy != 1.0:  # more ink on the paper: everything printed gets darker, black stays black
            gain = heavy
            if isinstance(heavy, tuple):  # patchy: the same smooth pattern every time, so tests repeat
                field = np.random.default_rng(7).uniform(heavy[0], heavy[1], (6, 4)).astype(np.float32)
                gain = cv2.resize(field, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_CUBIC)[..., None]
            img = np.clip(255.0 - (255.0 - img.astype(np.float32)) * gain, 0, 255).astype(np.uint8)
        _BASE[key] = img
    return _BASE[key]


def _ellipse(img, cx, cy, rx, ry, color, alpha, angle=0.0):
    pad = int(max(rx, ry)) + 4
    x0, y0 = int(cx) - pad, int(cy) - pad
    roi = img[y0:y0 + 2 * pad, x0:x0 + 2 * pad]
    ov = roi.copy()
    cv2.ellipse(ov, (int(round(cx - x0)), int(round(cy - y0))), (max(1, int(round(rx))), max(1, int(round(ry)))),
                angle, 0, 360, color, -1, cv2.LINE_AA)
    cv2.addWeighted(ov, alpha, roi, 1 - alpha, 0, dst=roi)


def mark(img, x_mm, y_mm, d_mm, kind, rng, pen):
    r = d_mm / 2 * PPM
    cx = x_mm * PPM + rng.normal(0, 0.10 * r)
    cy = y_mm * PPM + rng.normal(0, 0.10 * r)
    if kind == "full":
        _ellipse(img, cx, cy, r * rng.uniform(0.82, 1.12), r * rng.uniform(0.82, 1.12), pen, rng.uniform(0.78, 0.97),
                 rng.uniform(0, 180))
    elif kind == "faint":
        _ellipse(img, cx, cy, r * rng.uniform(0.8, 1.05), r * rng.uniform(0.8, 1.05), pen, rng.uniform(0.22, 0.42))
    elif kind == "partial":
        _ellipse(img, cx, cy, r * rng.uniform(0.5, 0.68), r * rng.uniform(0.5, 0.68), pen, rng.uniform(0.8, 0.95))
    elif kind == "dot":
        _ellipse(img, cx, cy, r * 0.22, r * 0.22, pen, 0.9)
    elif kind == "speck":  # where a pen rested: about half a millimetre
        _ellipse(img, cx + 0.3 * r, cy + 0.3 * r, 0.25 * PPM, 0.25 * PPM, pen, 0.9)
    elif kind in ("tick", "cross"):
        th = max(2, int(round(0.4 * PPM)))
        p = lambda dx, dy: (int(round(cx + dx * r)), int(round(cy + dy * r)))  # noqa: E731
        if kind == "tick":
            cv2.line(img, p(-0.6, 0.0), p(-0.15, 0.55), pen, th, cv2.LINE_AA)
            cv2.line(img, p(-0.15, 0.55), p(0.75, -0.7), pen, th, cv2.LINE_AA)
        else:
            cv2.line(img, p(-0.65, -0.65), p(0.65, 0.65), pen, th, cv2.LINE_AA)
            cv2.line(img, p(-0.65, 0.65), p(0.65, -0.65), pen, th, cv2.LINE_AA)


def fill_sheet(d, digits, answers, seed=1, kinds=None, set_mark=None, set_kind="full", fade=0.0, heavy=1.0):
    """A marked sheet image. `digits`: six-character string ("?" leaves that column empty).
    `answers`: one entry per question: 0..3, None (blank) or a tuple of options (several marks).
    `kinds`: {question number: mark kind} for marks that are not a full fill.
    `set_mark`: the set bubble(s) filled on a sheet with sets: 0..3, a tuple, or None (left empty).
    `fade`, `heavy`: how much of a real print shows in the photo (see the top of this file)."""
    rng = np.random.default_rng(seed)
    lay = spec.layout(d["questions"], d["form_code"], d.get("sets", 1))
    img = base_image(d, fade, heavy).copy()
    pen = PENS[int(rng.integers(len(PENS)))]
    for c, ch in enumerate(digits):
        if ch != "?":
            mark(img, lay["id"]["cols"][c], lay["id"]["rows"][int(ch)], lay["id"]["d"], "full", rng, pen)
    if set_mark is not None:
        for k in (set_mark if isinstance(set_mark, tuple) else (set_mark,)):
            mark(img, lay["set"]["xs"][k], lay["set"]["y"], lay["set"]["d"], set_kind, rng, pen)
    for q, a in enumerate(answers):
        if a is None:
            continue
        for k in (a if isinstance(a, tuple) else (a,)):
            x, y = lay["answers"][q][k]
            mark(img, x, y, lay["answer_d"], (kinds or {}).get(q + 1, "full"), rng, pen)
    return img


def bulged(sheet, mm):
    """`sheet` with its middle pushed up to `mm` away from where it is printed; the edges do not move."""
    h, w = sheet.shape[:2]
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    u, v = xs / w * np.pi, ys / h * np.pi
    a = mm * PPM
    return cv2.remap(sheet, xs + a * np.sin(u) * np.sin(v), ys + 0.6 * a * np.sin(u) * np.sin(2 * v),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def bowed_top(sheet, dx_mm, dy_mm, scale=8.0):
    """`sheet` at the reader's own scale with its top edge bowed, as a sheet lying on a desk has it:
    the version cells are pushed (dx_mm, dy_mm) at the start cell, less and less toward the corner
    square on their right, where they do not move at all. Nothing below the cells moves."""
    img = cv2.resize(sheet, (int(spec.PAGE_W * scale), int(spec.PAGE_H * scale)), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    x_start, x_pin = spec.FORM_X0 + spec.FORM_CELL / 2, spec.FIDUCIALS[1][0]
    t = np.clip((x_pin - xs / scale) / (x_pin - x_start), 0.0, 1.0)
    strip = ((ys / scale > spec.FORM_Y - 5.5) & (ys / scale < spec.FORM_Y + 5.5) & (xs / scale > x_start - 4)).astype(np.float32)
    return cv2.remap(img, xs - dx_mm * scale * t * strip, ys - dy_mm * scale * t * strip, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)


def shoot(sheet, seed=1, out_w=1500, out_h=2000, turn=0, bulge=0.0):
    """A phone-like photo of `sheet` as BGR. `turn`: quarter turns of the phone. `bulge`: see the top."""
    rng = np.random.default_rng(seed)
    if bulge:
        sheet = bulged(sheet, bulge)
    h, w = sheet.shape[:2]
    scale = rng.uniform(0.80, 0.93) * min(out_w / w, out_h / h)
    sw, sh = w * scale, h * scale
    cx, cy = out_w / 2 + rng.normal(0, 0.01 * out_w), out_h / 2 + rng.normal(0, 0.01 * out_h)
    ang = np.deg2rad(rng.uniform(-6, 6))
    ca, sa = np.cos(ang), np.sin(ang)
    quad = []
    for dx, dy in [(-sw / 2, -sh / 2), (sw / 2, -sh / 2), (sw / 2, sh / 2), (-sw / 2, sh / 2)]:
        quad.append([cx + dx * ca - dy * sa + rng.uniform(-0.03, 0.03) * out_w,
                     cy + dx * sa + dy * ca + rng.uniform(-0.03, 0.03) * out_h])
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(quad))
    desk = np.array(rng.choice([[55, 70, 95], [140, 140, 140], [205, 208, 210], [40, 40, 42]]), dtype=np.float32)
    bg = np.clip(desk + rng.normal(0, 6, (out_h, out_w, 3)), 0, 255).astype(np.uint8)
    img = cv2.warpPerspective(sheet, M, (out_w, out_h), dst=bg, flags=cv2.INTER_AREA, borderMode=cv2.BORDER_TRANSPARENT)
    amp = 0.5 * scale * PPM  # paper curl / lens: smooth displacement of up to about 0.5 mm
    gx = cv2.resize(rng.uniform(-amp, amp, (4, 3)).astype(np.float32), (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    gy = cv2.resize(rng.uniform(-amp, amp, (4, 3)).astype(np.float32), (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    xs, ys = np.meshgrid(np.arange(out_w, dtype=np.float32), np.arange(out_h, dtype=np.float32))
    img = cv2.remap(img, xs + gx, ys + gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    light = cv2.resize(rng.uniform(0.66, 1.0, (3, 3)).astype(np.float32), (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    img = np.clip(img.astype(np.float32) * light[..., None], 0, 255)
    img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.5, 1.2))
    img = np.clip(img + rng.normal(0, rng.uniform(1.5, 4), img.shape), 0, 255).astype(np.uint8)
    for _ in range(turn % 4):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    return img


def jpeg(img, quality=82):
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return enc.tobytes()


def photo_bytes(d, digits, answers, seed=1, turn=0, kinds=None, set_mark=None, set_kind="full", fade=0.0, heavy=1.0,
                bulge=0.0):
    return jpeg(shoot(fill_sheet(d, digits, answers, seed, kinds, set_mark, set_kind, fade, heavy), seed, turn=turn,
                      bulge=bulge))
