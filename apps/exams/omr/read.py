"""Read one photo of an answer sheet.

Self-contained (numpy + OpenCV only, no Django, no other module of this project) so it can run in a
separate, short-lived process:

    python read.py        # JSON request on stdin, JSON answer on stdout
    request: {"photo": path, "out": path or null, "template": spec.layout(...)}

How it works:
  1. find the four solid corner squares and straighten the photo to a fixed scale (8 px per mm);
  2. refuse the photo unless every timing tick is where the template says (a wrong, bent, cropped
     or badly angled sheet cannot pass), and unless the version cells match;
  2b. follow the paper: between the ticks a real sheet is never flat (measured on real photos: the
     bubbles sit 0.2 to 1.7 mm from where the ticks put them), so the printed rings themselves are
     looked for and every bubble is measured where its ring really is;
  3. measure how dark each bubble is in the red channel (the printed bubbles are much lighter
     there than pen ink), relative to the paper around it;
  4. calibrate on this sheet's own empty and filled bubbles, then decide each question:
     one clear mark -> that option; none -> blank; two or more clear marks -> "multi";
     anything in between, or a pen stroke in an "empty" bubble -> "flag" for a person to decide.
The reader never guesses: a doubtful mark is always flagged.

What counts as a pen stroke (learned from real prints, where the printed ring and letter do not
vanish: they come out at about a quarter of the darkness of pen ink, unevenly from row to row):
only pixels clearly darker than this sheet's own print, counted inside the ring, and only when
they cover more of the bubble than the point of a resting pen does. So a blank bubble is blank
however the printer and the camera render it, a tick or a cross is flagged, a speck is ignored.
"""
import json
import os
import sys
from itertools import combinations

# One photo needs one thread. Left alone, numpy and OpenCV start a thread per CPU core, which a
# shared host refuses (it shows every core of the machine but allows an account only a few threads).
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

cv2.setNumThreads(1)

S = 8.0  # canonical pixels per millimetre
MAX_SIDE = 2600  # larger photos are scaled down first (still above the canonical scale)
MAX_TICK_OFFSET_MM = 1.6
LO_MIN, LO_K, HI_FRAC = 0.07, 7.0, 0.55
FOLLOW_MM = 1.75  # how far from the ticks' answer a printed ring is looked for
FOLLOW_KEEP = 0.45  # a ring counts when it stands out this clearly against the best rings of the sheet
INK_DISC = 0.42  # pen strokes are looked for inside this share of the bubble's diameter (the printed ring stays out)
INK_PIX, INK_GAP = 0.25, 0.15  # a pixel is pen ink when clearly darker than the print (0.15 of the way to a filled bubble)
INK_MIN, INK_K = 0.05, 8.0  # share of the bubble a stroke must cover: more than a pen's resting point (about 0.03)

BLANK, MULTI, FLAG = "B", "M", "F"


def find_corners(gray):
    """The four corner squares as float32 [tl, tr, bl, br] in photo pixels, or None."""
    h, w = gray.shape
    ref = min(h, w)
    blk = max(15, (ref // 24) | 1)
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, blk, 12)
    cnts, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cands = []
    for c in cnts:
        a0 = cv2.contourArea(c)
        if a0 < (0.015 * ref) ** 2 or a0 > (0.055 * ref) ** 2:
            continue
        (cx, cy), (rw, rh), _ang = cv2.minAreaRect(c)
        if min(rw, rh) < 1 or not 0.72 < rw / rh < 1.39:
            continue
        if a0 / (rw * rh) < 0.86:  # a filled bubble is round: about 0.785
            # ...and so is a corner square seen at an angle (a leaning four-sided shape fills its
            # upright box no better than a circle does). It still has four straight sides: a circle
            # cut down to four corners loses a third of its area, a square loses nothing.
            quad = cv2.approxPolyDP(c, 0.06 * cv2.arcLength(c, True), True)
            if len(quad) != 4 or not cv2.isContourConvex(quad) or cv2.contourArea(quad) < 0.9 * a0:
                continue
        bx, by, bwd, bht = cv2.boundingRect(c)
        core = bw[by + bht // 4:by + bht - bht // 4, bx + bwd // 4:bx + bwd - bwd // 4]
        if core.size == 0 or core.mean() < 215:  # an outlined box (the ID digit boxes) is hollow, not solid
            continue
        cands.append((cx, cy, a0))
    if len(cands) < 4:
        return None
    areas = sorted((c[2] for c in cands), reverse=True)
    group = None
    for start in range(0, max(1, len(areas) - 3)):  # the corner squares are the biggest solid squares
        ref_area = float(np.median(areas[start:start + 4]))
        grp = [c for c in cands if 0.70 * ref_area <= c[2] <= 1.45 * ref_area]
        if len(grp) >= 4:
            group = grp
            break
    if group is None:
        return None
    pts = np.array([[c[0], c[1]] for c in group], dtype=np.float32)
    hull = cv2.convexHull(pts).reshape(-1, 2)
    if len(hull) < 4:
        return None
    if len(hull) > 12:
        hull = hull[:12]
    best, best_area = None, 0.0
    for combo in combinations(range(len(hull)), 4):
        quad = hull[list(combo)]
        area = cv2.contourArea(quad)
        if area > best_area:
            best, best_area = quad, area
    if best is None or best_area < 0.08 * h * w:
        return None
    ssum = best.sum(1)
    diff = best[:, 0] - best[:, 1]
    tl, br = best[np.argmin(ssum)], best[np.argmax(ssum)]
    tr, bl = best[np.argmax(diff)], best[np.argmin(diff)]
    return np.float32([tl, tr, bl, br])


def disc_mask(r):
    n = int(r) + 1
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    return (xx * xx + yy * yy) <= r * r, n


def tick_offset(gray, x_mm, y_mm, tick_w, tick_h):
    """Offset (dx, dy) in canonical px of the timing tick printed at (x_mm, y_mm); None if absent."""
    win = int(2.6 * S)
    cx, cy = int(round(x_mm * S)), int(round(y_mm * S))
    if cy - win < 0 or cx - win < 0:
        return None
    roi = gray[cy - win:cy + win, cx - win:cx + win]
    if roi.shape != (2 * win, 2 * win):
        return None
    lo, hi = float(roi.min()), float(np.percentile(roi, 90))
    if lo > 0.62 * hi:  # no real contrast: blank paper, not a black tick
        return None
    ys, xs = np.nonzero(roi < (lo + hi) / 2)
    expect = (tick_w * S) * (tick_h * S)
    if not 0.35 * expect <= len(xs) <= 2.2 * expect:
        return None
    return float(xs.mean() - win), float(ys.mean() - win)


def start_cell_offset(gray, x_mm, y_mm, cell):
    """Offset (dx, dy) in canonical px of the black start cell of the version code, found by its
    left and top edges (the cell to its right may be black too); None if it is not there."""
    win, c = int(2.6 * S), cell * S
    cx, cy = int(round(x_mm * S)), int(round(y_mm * S))
    if cy - win < 0 or cx - win < 0:
        return None
    roi = gray[cy - win:cy + win, cx - win:cx + win]
    if roi.shape != (2 * win, 2 * win):
        return None
    lo, hi = float(roi.min()), float(np.percentile(roi, 85))
    if lo > 0.62 * hi:
        return None
    dark = roi < (lo + hi) / 2
    cols = np.nonzero(dark.sum(0) >= 0.5 * c)[0]
    if len(cols) == 0:
        return None
    left = int(cols[0])
    rows = np.nonzero(dark[:, left:left + int(round(c))].sum(1) >= 0.5 * c)[0]
    if not 0.6 * c <= len(rows) <= 1.5 * c:
        return None
    return left + c / 2 - win, float(rows.mean()) - win


class _Rings:
    """Finds printed bubble rings near where they are expected (half scale: 4 px per mm)."""

    def __init__(self, gray):
        small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32)
        k = int(3.2 * S / 2) | 1
        paper = cv2.GaussianBlur(cv2.dilate(small, np.ones((k, k), np.uint8)), (0, 0), 1.5 * S / 2)
        self.dark = np.clip(1.0 - small / np.maximum(paper, 1.0), 0.0, 1.0)
        self.kernels = {}
        self.reach = int(round(FOLLOW_MM * S / 2))

    def kernel(self, d_mm):
        if d_mm not in self.kernels:
            r = d_mm * S / 4  # radius at half scale
            n = int(r + 2)
            yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
            dist = np.hypot(xx, yy)
            on, inside = np.abs(dist - r) <= 0.8, dist <= 0.62 * r
            k = np.zeros(dist.shape, np.float32)
            k[on] = 1.0 / on.sum()
            k[inside] = -1.0 / inside.sum()  # a filled bubble is dark inside too: it scores nothing
            self.kernels[d_mm] = (k, n)
        return self.kernels[d_mm]

    def find(self, x_px, y_px, d_mm):
        """(dx, dy, how clearly) of the ring expected at canonical pixel (x_px, y_px)."""
        k, n = self.kernel(d_mm)
        cx, cy, m = int(round(x_px / 2)), int(round(y_px / 2)), n + self.reach
        roi = self.dark[cy - m:cy + m + 1, cx - m:cx + m + 1]
        if roi.shape != (2 * m + 1, 2 * m + 1):
            return 0.0, 0.0, 0.0
        score = cv2.matchTemplate(roi, k, cv2.TM_CCORR)
        _, best, _, (bx, by) = cv2.minMaxLoc(score)
        return 2.0 * (bx - self.reach), 2.0 * (by - self.reach), float(best)


def _surface(points, order):
    """Least-squares surface through (x, y, value) points, without the points that do not fit.
    `order` 2: 1, x, y, x2, xy, y2; 1: a plane. Returns a function of (x, y), or None."""
    pts = np.asarray(points, dtype=np.float64)
    need = 6 if order == 2 else 3
    if len(pts) < 4 * need:
        return None
    x0, y0 = pts[:, 0].mean(), pts[:, 1].mean()
    sx, sy = max(pts[:, 0].std(), 1.0), max(pts[:, 1].std(), 1.0)

    def basis(x, y):
        u, v = (np.asarray(x, dtype=np.float64) - x0) / sx, (np.asarray(y, dtype=np.float64) - y0) / sy
        cols = [np.ones_like(u), u, v]
        if order == 2:
            cols += [u * u, u * v, v * v]
        return np.stack(cols, -1)

    keep = np.ones(len(pts), bool)
    coef = None
    for _ in range(3):
        if keep.sum() < 4 * need:
            return None
        coef = np.linalg.lstsq(basis(pts[keep, 0], pts[keep, 1]), pts[keep, 2], rcond=None)[0]
        err = np.abs(basis(pts[:, 0], pts[:, 1]) @ coef - pts[:, 2])
        keep = err <= max(0.25 * S, 2.5 * float(np.median(err[keep])) * 1.4826)
    return lambda x, y: float(basis(x, y) @ coef)


def _follow(rings, spots, sizes, order):
    """The smooth shift (two functions of canonical px) that takes `spots` [(x_px, y_px)] onto their
    printed rings, and the bubble diameter found on the paper; (None, sizes[0]) when too few rings
    are clear (then the ticks alone are used).
    `sizes`: the bubble diameters this sheet may be printed with (the centres are the same for all;
    the size whose rings show most clearly is the one on the paper)."""
    if not spots:
        return None, sizes[0]
    found, top, size = None, -1.0, sizes[0]
    for d_mm in sizes:
        tried = [rings.find(x, y, d_mm) for x, y in spots]
        clear = sorted(f[2] for f in tried)
        best = float(np.mean(clear[-max(3, len(clear) // 5):]))  # the clearest rings: certainly empty bubbles
        if best > top:
            found, top, size = tried, best, d_mm
    edge = 2.0 * rings.reach - 1.0
    good = [(x, y, f[0], f[1]) for (x, y), f in zip(spots, found)
            if f[2] >= FOLLOW_KEEP * top and abs(f[0]) < edge and abs(f[1]) < edge]
    fx, fy = _surface([(x, y, dx) for x, y, dx, _ in good], order), _surface([(x, y, dy) for x, y, _, dy in good], order)
    if fx is None or fy is None:
        return None, sizes[0]
    lim = FOLLOW_MM * S
    return (lambda x, y: (min(lim, max(-lim, fx(x, y))), min(lim, max(-lim, fy(x, y))))), size


def _measure(photo, corners, T):
    """Straighten with `corners` and measure. Returns (None, reason) when the gate refuses it."""
    W, H = T["page"]
    dst = np.float32(T["fiducials"]) * S
    M = cv2.getPerspectiveTransform(corners, dst)
    canon = cv2.warpPerspective(photo, M, (int(W * S), int(H * S)), flags=cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_REPLICATE)
    return _measure_canon(canon, T)


def _measure_canon(canon, T):
    red = canon[:, :, 2]
    gray = cv2.cvtColor(canon, cv2.COLOR_BGR2GRAY)
    tk = T["ticks"]

    # ---- registration gate
    off, max_off = {}, 0.0
    for y in T["answer_rows"]:
        left = tick_offset(gray, tk["left"], y, tk["w"], tk["h"])
        right = tick_offset(gray, tk["right"], y, tk["w"], tk["h"])
        if left is None or right is None:
            return None, "registration"
        off[y] = (left, right)
        max_off = max(max_off, float(np.hypot(*left)) / S, float(np.hypot(*right)) / S)
    id_off = [tick_offset(gray, tk["right"], y, tk["w"], tk["h"]) for y in T["id"]["rows"]]
    if any(o is None for o in id_off):
        return None, "registration"
    max_off = max([max_off] + [float(np.hypot(*o)) / S for o in id_off])
    st = T.get("set")
    set_left = None
    if st:  # the set row has a tick at each edge, like an answer row
        set_left = tick_offset(gray, tk["left"], st["y"], tk["w"], tk["h"])
        if set_left is None:
            return None, "registration"
        max_off = max(max_off, float(np.hypot(*set_left)) / S)
    if max_off > MAX_TICK_OFFSET_MM:
        return None, "registration"

    k = int(3.2 * S)
    white = cv2.dilate(red, np.ones((k, k), np.uint8))
    white = cv2.GaussianBlur(white, (0, 0), 1.5 * S).astype(np.float32)

    # ---- version cells
    # The cells sit along the top edge, far from any tick; the top edge of a real sheet bows (the
    # start cell was found 1.2 mm off on a real photo). So the start cell, always black, is looked
    # for, and its shift is applied to the row, shrinking to nothing at the corner square beside it.
    form = T["form"]
    bits = []
    half = int(0.27 * form["cell"] * S)
    x_start, x_pin = form["x0"] + 0.5 * form["cell"], T["fiducials"][1][0]
    start = start_cell_offset(gray, x_start, form["y"], form["cell"])
    if start is None:
        return None, "registration"
    for i in range(len(form["bits"])):
        x_mm = form["x0"] + (i + 0.5) * form["cell"]
        t = (x_pin - x_mm) / (x_pin - x_start)
        x = int(round(x_mm * S + start[0] * t))
        y = int(round(form["y"] * S + start[1] * t))
        cell = red[y - half:y + half + 1, x - half:x + half + 1].astype(np.float32)
        bits.append(bool(cell.mean() < 0.55 * max(float(white[y, x]), 1.0)))
    code = _decode_bits(bits)
    if code is None:
        return None, "registration"

    span = tk["right"] - tk["left"]

    def row_off(x_mm, y_mm):
        left, right = off[y_mm]
        t = (x_mm - tk["left"]) / span
        return left[0] * (1 - t) + right[0] * t, left[1] * (1 - t) + right[1] * t

    masks = {}

    def features(x_mm, y_mm, d_mm, o):
        """[mean darkness of the bubble's centre, darkness of every pixel inside the ring]."""
        x, y = x_mm * S + o[0], y_mm * S + o[1]
        xi, yi = int(round(x)), int(round(y))
        wv = max(float(white[yi, xi]), 1.0)
        out = []
        for frac in (0.36, INK_DISC):
            key = (d_mm, frac)
            if key not in masks:
                masks[key] = disc_mask(frac * d_mm * S)
            m, n = masks[key]
            roi = red[yi - n:yi + n + 1, xi - n:xi + n + 1].astype(np.float32)
            vals = 1.0 - roi[m] / wv
            out.append(max(0.0, float(vals.mean())) if frac == 0.36 else vals)
        return out

    ad, idd = T["answer_d"], T["id"]["d"]
    rings = _Rings(gray)
    moved = 0.0

    def placed(cells, sizes, order):
        """[(x_mm, y_mm, tick offset)] -> the offset to measure each bubble at: the ticks' answer plus
        the shift of the printed rings around it."""
        nonlocal moved
        spots = [(x * S + o[0], y * S + o[1]) for x, y, o in cells]
        shift, size = _follow(rings, spots, sizes, order)
        if shift is None:
            return [o for _, _, o in cells], size
        out = []
        for (px, py), (_, _, o) in zip(spots, cells):
            dx, dy = shift(px, py)
            moved = max(moved, float(np.hypot(dx, dy)) / S)
            out.append((o[0] + dx, o[1] + dy))
        return out, size

    # A sheet printed before the bubbles were made smaller is measured with the size it has.
    q_cells = [(x, y, row_off(x, y)) for opts in T["answers"] for x, y in opts]
    q_at, ad = placed(q_cells, [ad] + [d for d in T.get("answer_ds") or [] if d != ad], 2)
    qf = [[features(x, y, ad, q_at[q * len(opts) + k]) for k, (x, y) in enumerate(opts)] for q, opts in enumerate(T["answers"])]
    id_cells = [(x, y, id_off[j]) for x in T["id"]["cols"] for j, y in enumerate(T["id"]["rows"])]
    id_at, _ = placed(id_cells, [idd], 1)
    n_rows = len(T["id"]["rows"])
    idf = [[features(x, y, idd, id_at[c * n_rows + j]) for j, y in enumerate(T["id"]["rows"])] for c, x in enumerate(T["id"]["cols"])]
    sf = None
    if st:  # the set bubbles lie on an ID row: that row's tick at the right, the set's own tick at the left
        set_right = id_off[st["row"]]

        def set_off(x_mm):
            t = (x_mm - tk["left"]) / span
            return set_left[0] * (1 - t) + set_right[0] * t, set_left[1] * (1 - t) + set_right[1] * t

        s_offs = [set_off(x) for x in st["xs"]]
        found = [rings.find(x * S + o[0], st["y"] * S + o[1], st["d"]) for x, o in zip(st["xs"], s_offs)]
        best = max(f[2] for f in found)
        edge = 2.0 * rings.reach - 1.0
        clear = [f for f in found if f[2] >= FOLLOW_KEEP * best and abs(f[0]) < edge and abs(f[1]) < edge]
        if len(clear) >= 2:  # few bubbles: their rings move together
            mx, my = float(np.median([f[0] for f in clear])), float(np.median([f[1] for f in clear]))
            s_offs = [(o[0] + mx, o[1] + my) for o in s_offs]
        sf = [features(x, st["y"], st["d"], o) for x, o in zip(st["xs"], s_offs)]
    qvals = [[f[0] for f in row] for row in qf]
    idvals = [[f[0] for f in col] for col in idf]

    # ---- per-sheet calibration: this sheet's own empty bubbles define "empty"
    allv = np.array([v for row in qvals for v in row] + [v for col in idvals for v in col])
    low = np.sort(allv)[: max(4, int(0.6 * len(allv)))]
    e_med = float(np.median(low))
    e_mad = float(np.median(np.abs(low - e_med))) * 1.4826
    lo = e_med + max(LO_MIN, LO_K * e_mad)
    filled = allv[allv > e_med + 0.30]
    f_med = float(np.median(filled)) if len(filled) >= 5 else 0.75
    hi = max(lo + 0.08, e_med + HI_FRAC * (f_med - e_med))

    # ---- pen strokes in bubbles that look empty. How dark this sheet's own print gets inside a
    # bubble (the letter) is measured on its empty bubbles; a pixel is pen ink only above that.
    cells = [f for row in qf for f in row] + [f for col in idf for f in col]
    peaks = np.array([np.percentile(f[1], 97) for f in cells if f[0] <= lo] or [0.0])
    p_med = float(np.median(peaks))
    print_hi = p_med + 3.0 * float(np.median(np.abs(peaks - p_med))) * 1.4826
    pix = max(INK_PIX, print_hi + INK_GAP * (f_med - print_hi))

    def share(f):
        return float((f[1] > pix).mean())

    qink = [[share(f) for f in row] for row in qf]
    idink = [[share(f) for f in col] for col in idf]
    alli = np.sort(np.array([v for row in qink for v in row] + [v for col in idink for v in col]))
    lowi = alli[: max(4, int(0.6 * len(alli)))]
    i_med = float(np.median(lowi))
    i_mad = float(np.median(np.abs(lowi - i_med))) * 1.4826
    ink_thr = i_med + max(INK_MIN, INK_K * i_mad)

    def local(values, groups):
        """How much darker than the sheet's own empty level the empty bubbles around each bubble are.
        Light is never even across a photo (and a shaded band prints differently from a white one):
        a bubble is compared with its neighbours, not with the far end of the sheet."""
        out = []
        for group in groups:
            near = [values[i] for i in group if values[i] <= lo]
            out.append(float(np.median(near)) - e_med if len(near) >= 6 else 0.0)
        return out

    def decide(vals, inks, base):
        n_hi = sum(v >= hi for v in vals)
        if any(v - b > lo and v < hi for v, b in zip(vals, base)):
            return FLAG
        if any(v - b <= lo and i > ink_thr for v, b, i in zip(vals, base, inks)):
            return FLAG  # looks empty on average, but a pen stroke crosses it: a person decides
        if n_hi == 0:
            return BLANK
        if n_hi == 1:
            return int(np.argmax(vals))
        return MULTI

    # the neighbours of a question: its own row and two rows above and below, in its column of the sheet
    n_q, per_col, n_opt = len(qvals), T["rows"], len(T["answers"][0])
    flat_q = [v for row in qvals for v in row]
    q_base = local(flat_q, [[r * n_opt + k for r in range(max(q - q % per_col, q - 2), min(q - q % per_col + per_col, q + 3, n_q))
                             for k in range(n_opt)] for q in range(n_q)])
    flat_id = [v for col in idvals for v in col]
    id_base = local(flat_id, [list(range(len(flat_id)))])[0]  # the ID block is small: one level for all of it
    answers = [decide(v, i, [q_base[q]] * n_opt) for q, (v, i) in enumerate(zip(qvals, qink))]
    set_read, set_vals = None, None
    if st:  # one bubble = that set; none, several or a doubtful mark are reported as they are, never guessed
        set_vals = [round(f[0], 3) for f in sf]
        set_read = decide([f[0] for f in sf], [share(f) for f in sf], [id_base] * len(sf))  # beside the ID block
    digits = ""
    for v, i in zip(idvals, idink):
        d = decide(v, i, [id_base] * len(v))
        digits += str(d) if isinstance(d, int) else "?"

    y0, y1 = int((T["answer_rows"][0] - 4) * S), int((T["answer_rows"][-1] + 4) * S)
    sharp = float(cv2.Laplacian(gray[y0:y1, int(14 * S):int(196 * S)], cv2.CV_64F).var())
    return {
        "ok": True, "form_code": code, "id": digits, "answers": answers,
        "set": set_read, "set_values": set_vals,
        "values": [[round(v, 3) for v in row] for row in qvals],
        "strokes": [[round(v, 3) for v in row] for row in qink],
        "quality": {"max_offset_mm": round(max_off, 2), "lo": round(lo, 3), "hi": round(hi, 3),
                    "empty": round(e_med, 3), "filled": round(f_med, 3), "sharp": round(sharp, 1),
                    "print": round(print_hi, 3), "pen": round(pix, 3), "stroke": round(ink_thr, 3),
                    "followed_mm": round(moved, 2), "bubble_mm": ad},
        "_canon": canon,
    }, ""


def _decode_bits(bits):
    if len(bits) != 12 or not bits[0]:
        return None
    code = 0
    for b in bits[1:9]:
        code = code * 2 + (1 if b else 0)
    check = 0
    for b in bits[9:]:
        check = check * 2 + (1 if b else 0)
    expect = 5
    for i, w in enumerate((1, 2, 3, 4, 5, 6, 7, 1)):  # same rule as spec.form_check
        if (code >> (7 - i)) & 1:
            expect ^= w
    if code == 0 or check != expect:
        return None
    return code


def read_image(photo, T, canonical=False):
    """Read a decoded BGR image. Returns a dict: {"ok": True, ...} or {"ok": False, "reason": ...}.
    reasons: "decode", "no_corners", "registration", "wrong_form"."""
    if photo is None or photo.ndim != 3 or min(photo.shape[:2]) < 400:
        return {"ok": False, "reason": "decode"}
    W, H = T["page"]
    if canonical and photo.shape[:2] == (int(H * S), int(W * S)):
        res, reason = _measure_canon(photo, T)
    else:
        h, w = photo.shape[:2]
        if max(h, w) > MAX_SIDE:
            f = MAX_SIDE / max(h, w)
            photo = cv2.resize(photo, (int(w * f), int(h * f)), interpolation=cv2.INTER_AREA)
        corners = find_corners(cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY))
        if corners is None:
            return {"ok": False, "reason": "no_corners"}
        tl, tr, bl, br = corners
        ring = [tl, tr, br, bl]
        res, reason = None, "registration"
        for turn in (0, 2, 1, 3):  # upright first, then upside down, then sideways
            r = ring[turn:] + ring[:turn]
            res, reason = _measure(photo, np.float32([r[0], r[1], r[3], r[2]]), T)
            if res is not None:
                res["turn"] = turn
                break
    if res is None:
        return {"ok": False, "reason": reason}
    if res["form_code"] != T["form_code"]:
        return {"ok": False, "reason": "wrong_form", "form_code": res["form_code"]}
    return res


def read_file(path, T, out=None, canonical=False):
    data = np.fromfile(path, dtype=np.uint8)
    photo = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    res = read_image(photo, T, canonical=canonical)
    canon = res.pop("_canon", None)
    if res.get("ok") and out and canon is not None:
        ok, enc = cv2.imencode(".jpg", canon, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            enc.tofile(out)
            res["saved"] = True
    return res


def main():
    try:
        req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        res = read_file(req["photo"], req["template"], req.get("out"), bool(req.get("canonical")))
    except Exception as e:  # the caller gets a clean refusal, never a traceback
        res = {"ok": False, "reason": "error", "detail": type(e).__name__}
    sys.stdout.write(json.dumps(res))


if __name__ == "__main__":
    main()
