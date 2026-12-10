// Finds the four black corner squares of an answer sheet in a small greyscale camera frame, so the
// scan page can show the examiner when the whole sheet is in view and take the photo by itself.
// It only guides the camera: the photo is read on the server, by the real reader.
//
// WSCorners.find(gray, w, h) -> null, or
//   { corners: [tl, tr, br, bl] as [x, y] in frame pixels (named for the frame, not for the sheet),
//     side: size of a square in pixels, cover: share of the frame inside the four squares,
//     skew: how unequal opposite edges are (1 = phone held flat over the sheet) }
// WSCorners.seen(gray, w, h) -> [tl, tr, bl, br] booleans: a square-like mark in that quarter of the
//   frame (for lighting up the guide corners while the sheet is still being placed).
(function (root) {
  "use strict";

  // Dark = clearly darker than the neighbourhood (a box of about a sixth of the frame's width).
  function darkMask(gray, w, h) {
    var W = w + 1, sum = new Float64Array(W * (h + 1)), x, y, row;
    for (y = 0; y < h; y++) {
      row = 0;
      for (x = 0; x < w; x++) {
        row += gray[y * w + x];
        sum[(y + 1) * W + x + 1] = sum[y * W + x + 1] + row;
      }
    }
    var r = Math.max(8, Math.round(w / 12)), mask = new Uint8Array(w * h);
    for (y = 0; y < h; y++) {
      var y0 = Math.max(0, y - r), y1 = Math.min(h, y + r + 1);
      for (x = 0; x < w; x++) {
        var x0 = Math.max(0, x - r), x1 = Math.min(w, x + r + 1);
        var mean = (sum[y1 * W + x1] - sum[y0 * W + x1] - sum[y1 * W + x0] + sum[y0 * W + x0]) / ((x1 - x0) * (y1 - y0));
        if (gray[y * w + x] < 0.62 * mean - 4) mask[y * w + x] = 1;
      }
    }
    return mask;
  }

  // Solid, square-like dark marks of the size a corner square can have.
  function squares(gray, w, h) {
    var mask = darkMask(gray, w, h), ref = Math.min(w, h);
    var minSide = 0.011 * ref, maxSide = 0.075 * ref, maxArea = maxSide * maxSide * 1.3;
    var stack = new Int32Array(w * h), out = [];
    for (var start = 0; start < w * h; start++) {
      if (mask[start] !== 1) continue;
      var top = 0, area = 0, sx = 0, sy = 0, x0 = w, x1 = 0, y0 = h, y1 = 0;
      stack[top++] = start;
      mask[start] = 2;
      while (top) {
        var p = stack[--top], px = p % w, py = (p - px) / w;
        area++; sx += px; sy += py;
        if (px < x0) x0 = px;
        if (px > x1) x1 = px;
        if (py < y0) y0 = py;
        if (py > y1) y1 = py;
        if (px > 0 && mask[p - 1] === 1) { mask[p - 1] = 2; stack[top++] = p - 1; }
        if (px < w - 1 && mask[p + 1] === 1) { mask[p + 1] = 2; stack[top++] = p + 1; }
        if (py > 0 && mask[p - w] === 1) { mask[p - w] = 2; stack[top++] = p - w; }
        if (py < h - 1 && mask[p + w] === 1) { mask[p + w] = 2; stack[top++] = p + w; }
      }
      if (area > maxArea) continue;
      var bw = x1 - x0 + 1, bh = y1 - y0 + 1, side = Math.sqrt(area);
      if (side < minSide || side > maxSide) continue;
      if (bw > 1.75 * bh || bh > 1.75 * bw) continue;       // a timing tick is twice as wide as it is high
      if (area < 0.68 * bw * bh) continue;                    // letters and strokes are not solid
      if (x0 === 0 || y0 === 0 || x1 === w - 1 || y1 === h - 1) continue;   // cut by the edge of the frame
      out.push({ x: sx / area, y: sy / area, side: side, area: area });
    }
    out.sort(function (a, b) { return b.area - a.area; });
    return out;
  }

  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  // Cosine of the angle at b between the edges to a and to c (0 = a right angle).
  function bend(a, b, c) {
    var ux = a.x - b.x, uy = a.y - b.y, vx = c.x - b.x, vy = c.y - b.y;
    return (ux * vx + uy * vy) / (Math.hypot(ux, uy) * Math.hypot(vx, vy) || 1);
  }

  // The four squares of one sheet: alike in size, at the corners of an A4-shaped quadrangle, and of
  // the right size for that quadrangle (7 mm squares, 188 mm apart).
  function find(gray, w, h) {
    var all = squares(gray, w, h), c = all.slice(0, 14), best = null, bestArea = 0;
    for (var i = 0; i < c.length - 3; i++) {
      for (var j = i + 1; j < c.length - 2; j++) {
        for (var k = j + 1; k < c.length - 1; k++) {
          for (var l = k + 1; l < c.length; l++) {
            var q = [c[i], c[j], c[k], c[l]];
            if (q[0].side > 1.7 * q[3].side) continue;          // sorted by area: first is largest
            var cx = (q[0].x + q[1].x + q[2].x + q[3].x) / 4, cy = (q[0].y + q[1].y + q[2].y + q[3].y) / 4;
            var tl = null, tr = null, br = null, bl = null, ok = true;
            for (var n = 0; n < 4; n++) {
              var left = q[n].x < cx, up = q[n].y < cy;
              if (left && up && !tl) tl = q[n];
              else if (!left && up && !tr) tr = q[n];
              else if (!left && !up && !br) br = q[n];
              else if (left && !up && !bl) bl = q[n];
              else ok = false;
            }
            if (!ok) continue;
            var topE = dist(tl, tr), bottomE = dist(bl, br), leftE = dist(tl, bl), rightE = dist(tr, br);
            var across = (topE + bottomE) / 2, down = (leftE + rightE) / 2;
            var shape = Math.max(across, down) / Math.min(across, down);    // 275 / 188 = 1.46 on the paper
            if (shape < 1.2 || shape > 1.8) continue;
            var skew = Math.max(topE / bottomE, bottomE / topE, leftE / rightE, rightE / leftE);
            if (skew > 1.5) continue;
            // four corners of a page: every angle near a right angle (four filled bubbles rarely are)
            if (Math.abs(bend(bl, tl, tr)) > 0.34 || Math.abs(bend(tl, tr, br)) > 0.34 ||
                Math.abs(bend(tr, br, bl)) > 0.34 || Math.abs(bend(br, bl, tl)) > 0.34) continue;
            var mean = (q[0].side + q[1].side + q[2].side + q[3].side) / 4;
            var rel = mean / Math.min(across, down);                         // 7 / 188 = 0.037 on the paper
            if (rel < 0.027 || rel > 0.052) continue;
            // The corner squares are the largest solid marks on a sheet. If a clearly larger one is
            // in view and not among these four, these are bubbles and a corner is out of the frame.
            var larger = false;
            for (var m = 0; m < all.length && all[m].side > 1.3 * mean; m++) {
              if (q.indexOf(all[m]) === -1) { larger = true; break; }
            }
            if (larger) continue;
            var area = across * down;
            if (area < 0.12 * w * h || area <= bestArea) continue;
            bestArea = area;
            best = { corners: [[tl.x, tl.y], [tr.x, tr.y], [br.x, br.y], [bl.x, bl.y]], side: mean,
                     cover: area / (w * h), skew: skew };
          }
        }
      }
    }
    return best;
  }

  function seen(gray, w, h) {
    var c = squares(gray, w, h), out = [false, false, false, false];
    if (!c.length) return out;
    var big = c[0].side;
    for (var i = 0; i < c.length && c[i].side >= 0.7 * big; i++) {
      out[(c[i].y < h / 2 ? 0 : 2) + (c[i].x < w / 2 ? 0 : 1)] = true;
    }
    return out;
  }

  var api = { find: find, seen: seen, squares: squares };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WSCorners = api;
})(typeof window !== "undefined" ? window : this);
