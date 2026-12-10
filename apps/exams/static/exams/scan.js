// Scanner page. Hold the phone over a sheet: when all four black corner squares are in view and the
// phone is still, the photo is taken by itself and sent in the background, so the next sheet can go
// under the camera at once. Each answer from the server lands in the list below, with a sound.
//
// Three ways to take the photo:
//   1. automatically (the default), as above;
//   2. the big button, for a sheet the camera does not take by itself;
//   3. the phone's own camera app through a file input: works everywhere, also without https.
// The corner finder (corners.js) only guides the camera. Every photo is read on the server.
//
// Slow or lost connections: every photo is kept on the phone (IndexedDB) until the server has
// answered, and is sent again and again, with a growing wait, until it arrives. A reload, a crash
// or a locked screen loses nothing: the page sends what is waiting when it is opened again.
// Sending the same photo twice is safe: the server recognises the same sheet.
(function () {
  "use strict";
  var root = document.getElementById("scanner");
  if (!root) return;

  var video = document.getElementById("video");
  var stage = document.getElementById("stage");
  var overlay = document.getElementById("overlay");
  var guide = document.getElementById("guide");
  var hint = document.getElementById("hint");
  var shoot = document.getElementById("shoot");
  var start = document.getElementById("start");
  var auto = document.getElementById("auto");
  var torch = document.getElementById("torch");
  var pick = document.getElementById("pick");
  var flash = document.getElementById("flash");
  var feed = document.getElementById("feed");
  var feedEmpty = document.getElementById("feed-empty");
  var note = document.getElementById("cam-note");
  var pendingBar = document.getElementById("pending");
  var MAX_SIDE = parseInt(root.dataset.maxSide, 10) || 1600;      // long side of the photo sent (settings: EXAMS)
  var QUALITY = parseFloat(root.dataset.quality) || 0.8;          // its JPEG quality
  var PARALLEL = 2;         // photos being sent at the same time; 1 on a slow line
  var SLOW_MS = 10000;      // a photo that takes longer than this: send one at a time
  var TIMEOUT_MS = 90000;   // a request that hangs this long is given up and tried again
  var WAITS = [5, 10, 30, 60];   // seconds before the next try, growing
  var waiting = 0;          // photos sleeping before their next try
  var LOOK_MS = 150;        // how often the live view is looked at
  var LOOK_W = 360;         // width of the small frame the corner finder works on
  var STEADY_LOOKS = 3;     // looks in a row without movement before the photo is taken
  var stream = null, track = null, capture = null, queue = [], active = 0, audio = null, wake = null;
  var finder = window.WSCorners || null;
  var look = document.createElement("canvas"), lookCtx = null, lookTimer = null;
  var autoOn = true, last = null, steady = 0, lostFor = 0, shooting = false;
  var taken = null;         // corners of the sheet that was just photographed: wait until it is taken away
  var retries = 0;          // automatic second tries on the sheet now under the camera
  var stuck = false;        // the sheet under the camera was photographed but the photo was refused

  try { autoOn = window.localStorage.getItem("ws-scan-auto") !== "off"; } catch (e) { /* private mode */ }

  // ---- sound and vibration: the examiner hears the result without looking at the screen
  function beep(kind) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      var o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = kind === "good" ? 1040 : kind === "ask" ? 620 : kind === "shot" ? 1500 : 240;
      g.gain.value = kind === "shot" ? 0.05 : 0.12;
      o.connect(g); g.connect(audio.destination);
      o.start(); o.stop(audio.currentTime + (kind === "shot" ? 0.04 : kind === "good" ? 0.09 : 0.28));
    } catch (e) { /* no sound is fine */ }
    if (navigator.vibrate) navigator.vibrate(kind === "shot" ? 15 : kind === "good" ? 40 : [90, 60, 90]);
  }

  function say(text, kind) {
    flash.textContent = text;
    flash.className = "scan-flash " + (kind || "");
  }

  function tell(text, kind) {
    if (hint.textContent !== text) hint.textContent = text;
    hint.className = "scan-hint " + (kind || "");
  }

  // ---- the list of this session's photos
  function addRow() {
    var li = document.createElement("li");
    li.className = "wait";
    li.innerHTML = '<span class="st"></span><span class="who"></span><small></small>';
    li.querySelector(".st").textContent = "Sending…";
    feed.insertBefore(li, feed.firstChild);
    feedEmpty.hidden = true;
    return li;
  }

  function fillRow(li, res) {
    var kind = "bad", label = "Retake", who = "", detail = res.message || "";
    if (res.ok) {
      who = res.wikischolar_id ? res.wikischolar_id + " · " + res.name : "ID read as " + res.id_read;
      if (res.state === "ok") { kind = "good"; label = "Read"; detail = res.answered + " answered" + (res.set ? " · set " + res.set : ""); }
      else if (res.state === "repeat") { kind = "good"; label = "Again"; }
      else if (res.state === "needs_id") { kind = "ask"; label = "Whose?"; }
      else if (res.state === "needs_set") { kind = "ask"; label = "Set?"; detail = detail || "A person must choose the set"; }
      else { kind = "ask"; label = "Check"; detail = detail || res.doubts + " mark(s) for a person to decide"; }
    }
    li.className = kind;
    li.querySelector(".st").textContent = label;
    var whoEl = li.querySelector(".who");
    whoEl.textContent = "";
    if (res.ok && res.sheet) {
      var a = document.createElement("a");
      a.href = root.dataset.sheet + res.sheet + "/";
      a.textContent = who;
      whoEl.appendChild(a);
    } else {
      whoEl.textContent = who || "Photo not accepted";
    }
    li.querySelector("small").textContent = detail;
    if (res.counts) {
      document.getElementById("t-sheets").textContent = res.counts.sheets;
      document.getElementById("t-open").textContent = res.counts.open_items;
    }
    say(res.ok ? (who + (detail ? " — " + detail : "")) : detail, kind);
    beep(kind);
  }

  // ---- photos kept on the phone until the server has them
  var store = (function () {
    var KEY = root.dataset.upload, dbp = null;
    function open() {
      if (dbp) return dbp;
      dbp = new Promise(function (resolve, reject) {
        if (!window.indexedDB) { reject(new Error("no idb")); return; }
        var req = window.indexedDB.open("ws-exam-scans", 1);
        req.onupgradeneeded = function () { req.result.createObjectStore("photos", { keyPath: "id", autoIncrement: true }); };
        req.onsuccess = function () { resolve(req.result); };
        req.onerror = function () { reject(req.error); };
      });
      return dbp;
    }
    function tx(mode, work) {
      return open().then(function (db) {
        return new Promise(function (resolve, reject) {
          var t = db.transaction("photos", mode), out = work(t.objectStore("photos"));
          t.oncomplete = function () { resolve(out && out.result !== undefined ? out.result : out); };
          t.onerror = t.onabort = function () { reject(t.error); };
        });
      });
    }
    return {
      put: function (blob, at) {   // the new id, or null when the phone cannot keep it (private mode)
        return tx("readwrite", function (s) { return s.add({ exam: KEY, blob: blob, at: at }); }).catch(function () { return null; });
      },
      drop: function (id) { if (id != null) tx("readwrite", function (s) { s.delete(id); }).catch(function () {}); },
      all: function () {
        return tx("readonly", function (s) { return s.getAll(); })
          .then(function (rows) { return (rows || []).filter(function (r) { return r.exam === KEY; }); })
          .catch(function () { return []; });
      }
    };
  })();

  function hhmm(t) { var d = new Date(t); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }

  function pendingCount() { return queue.length + active + waiting; }

  function showPending() {
    var n = pendingCount();
    pendingBar.hidden = n === 0;
    if (!n) return;
    var off = navigator.onLine === false;
    pendingBar.className = "scan-pending" + (off ? " off" : "");
    pendingBar.textContent = (n === 1 ? "1 photo" : n + " photos") + " waiting to send" +
      (off ? " — no connection. They are kept on this phone and go as soon as it is back." : ". Keep this page open; you can go on scanning.");
  }

  // ---- sending
  function pump() {
    if (navigator.onLine === false) { showPending(); return; }
    while (active < PARALLEL && queue.length) send(queue.shift());
    showPending();
  }

  function later(job) {           // wait, then put the photo back in line
    var secs = WAITS[Math.min(job.tries, WAITS.length - 1)];
    job.tries++;
    job.row.querySelector(".st").textContent = "Waiting";
    job.row.querySelector("small").textContent = (navigator.onLine === false ? "No connection. " : "Not sent yet. ") +
      "Trying again in " + secs + " s; the photo is kept.";
    waiting++;
    window.setTimeout(function () { waiting--; queue.push(job); pump(); }, secs * 1000);
  }

  function send(job) {
    active++;
    job.row.querySelector(".st").textContent = "Sending…";
    var data = new FormData();
    data.append("photo", job.blob, "sheet.jpg");
    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = ctrl ? window.setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS) : null;
    var began = Date.now();
    fetch(root.dataset.upload, { method: "POST", body: data, credentials: "same-origin", signal: ctrl ? ctrl.signal : undefined,
                                 headers: { "X-CSRFToken": root.dataset.csrf } })
      .then(function (r) {
        if (r.status === 403 || r.status === 401) throw new Error("signin");
        if (r.status >= 500 || r.status === 408 || r.status === 429) throw new Error("server");   // try again later
        return r.json();
      })
      .then(function (res) {
        var took = Date.now() - began;
        PARALLEL = took > SLOW_MS ? 1 : took < SLOW_MS / 3 ? 2 : PARALLEL;
        store.drop(job.id);        // the server has it: no longer kept on the phone
        fillRow(job.row, res);
        // A photo the reader could not use, of the sheet still lying under the camera: take one
        // more by itself. Not for a sheet of another version: a second photo would say the same.
        if (job.auto && !res.ok && res.state === "rejected" && taken === job.mark) {
          if (res.reason !== "wrong_form" && retries < 1) { retries++; taken = null; steady = 0; }
          else stuck = true;      // say so on the picture: "Done" would be untrue
        }
      })
      .catch(function (err) {
        if (err && err.message === "signin") {
          // kept on the phone: after signing in again, this page sends it
          fillRow(job.row, { ok: false, message: "You are signed out. Sign in again and open this page: the photo is kept and will be sent." });
        } else {
          if (Date.now() - began > SLOW_MS) PARALLEL = 1;
          later(job);
        }
      })
      .finally(function () { if (timer) window.clearTimeout(timer); active--; pump(); });
  }

  function enqueue(blob, byItself, mark) {
    if (!blob) return;
    var job = { blob: blob, row: addRow(), tries: 0, auto: !!byItself, mark: mark || null, id: null };
    store.put(blob, Date.now()).then(function (id) { job.id = id; queue.push(job); pump(); });
  }

  // photos left from before a reload or crash
  store.all().then(function (rows) {
    rows.forEach(function (r) {
      var job = { blob: r.blob, row: addRow(), tries: 0, auto: false, mark: null, id: r.id };
      job.row.querySelector("small").textContent = "Taken at " + hhmm(r.at) + ", not sent before; sending now.";
      queue.push(job);
    });
    if (rows.length) pump();
  });
  window.addEventListener("online", pump);
  window.addEventListener("offline", showPending);

  // ---- scale a picture down to what the reader uses, as a JPEG
  function toJpeg(source, w, h) {
    var f = Math.min(1, MAX_SIDE / Math.max(w, h));
    var canvas = document.createElement("canvas");
    canvas.width = Math.round(w * f);
    canvas.height = Math.round(h * f);
    canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
    return new Promise(function (resolve) { canvas.toBlob(resolve, "image/jpeg", QUALITY); });
  }

  // ---- the live view: where the corner squares are, and what to tell the examiner
  function setAuto(on) {
    autoOn = on;
    auto.setAttribute("aria-pressed", String(on));
    auto.textContent = on ? "Automatic: on" : "Automatic: off";
    try { window.localStorage.setItem("ws-scan-auto", on ? "on" : "off"); } catch (e) { /* private mode */ }
    steady = 0;
    if (!on) { draw(null, false); lightGuide([false, false, false, false]); tell("Fit the whole sheet inside the corners, then tap Take photo.", ""); }
  }

  function lightGuide(on) {      // on: [top left, top right, bottom left, bottom right]
    var marks = guide.children;  // in the page: top left, top right, bottom left, bottom right
    for (var i = 0; i < 4; i++) marks[i].className = on[i] ? "on" : "";
  }

  function draw(found, ready) {
    var w = stage.clientWidth, h = stage.clientHeight, ratio = window.devicePixelRatio || 1;
    if (overlay.width !== Math.round(w * ratio) || overlay.height !== Math.round(h * ratio)) {
      overlay.width = Math.round(w * ratio);
      overlay.height = Math.round(h * ratio);
    }
    var ctx = overlay.getContext("2d");
    ctx.clearRect(0, 0, overlay.width, overlay.height);
    if (!found) return;
    var k = overlay.width / look.width, half = Math.max(6 * ratio, found.side * k * 0.9);
    ctx.lineWidth = 3 * ratio;
    ctx.strokeStyle = ready ? "#35D08A" : "#FFFFFF";
    found.corners.forEach(function (p) {
      ctx.strokeRect(p[0] * k - half, p[1] * k - half, 2 * half, 2 * half);
    });
    if (ready) {
      ctx.lineWidth = 2 * ratio;
      ctx.beginPath();
      found.corners.forEach(function (p, i) { if (i) ctx.lineTo(p[0] * k, p[1] * k); else ctx.moveTo(p[0] * k, p[1] * k); });
      ctx.closePath();
      ctx.stroke();
    }
  }

  function moved(a, b) {       // largest distance a corner moved between two looks, in look pixels
    var most = 0;
    for (var i = 0; i < 4; i++) most = Math.max(most, Math.hypot(a[i][0] - b[i][0], a[i][1] - b[i][1]));
    return most;
  }

  function lookOnce() {
    if (!autoOn || !finder || !track || shooting || document.visibilityState !== "visible") return;
    var vw = video.videoWidth, vh = video.videoHeight;
    if (!vw || !vh) return;
    var w = LOOK_W, h = Math.round(vh * LOOK_W / vw);
    if (look.width !== w || look.height !== h) {
      look.width = w; look.height = h;
      lookCtx = look.getContext("2d", { willReadFrequently: true });
    }
    lookCtx.drawImage(video, 0, 0, w, h);
    var px;
    try { px = lookCtx.getImageData(0, 0, w, h).data; } catch (e) { return; }
    var gray = new Uint8Array(w * h), light = 0;
    for (var i = 0, j = 0; i < gray.length; i++, j += 4) {
      gray[i] = (px[j] * 77 + px[j + 1] * 150 + px[j + 2] * 29) >> 8;
      light += gray[i];
    }
    light /= gray.length;
    var found = finder.find(gray, w, h);

    if (!found) {
      lostFor++;
      steady = 0;
      last = null;
      if (lostFor >= 2 && taken) { taken = null; retries = 0; stuck = false; }     // the sheet was taken away: ready for the next
      draw(null, false);
      lightGuide(finder.seen(gray, w, h));
      if (lostFor > 6) tell(light < 55 ? "Too dark. Turn on the light or move to a brighter place." : "Show the whole sheet: all four black corner squares.", "");
      return;
    }
    lostFor = 0;
    lightGuide([true, true, true, true]);
    if (taken) {
      if (moved(found.corners, taken) > 0.06 * w) { taken = null; retries = 0; stuck = false; }   // another sheet slid into place
      else {
        draw(found, false);
        if (stuck) tell("This sheet was not read. Lift it and lay it flat again, or tap Take photo.", "bad");
        else tell("Done. Put the next sheet under the camera.", "done");
        last = found.corners;
        return;
      }
    }
    var still = last && moved(found.corners, last) < 0.012 * w;
    last = found.corners;
    if (found.cover < 0.3) { steady = 0; draw(found, false); tell("Move closer to the sheet.", ""); return; }
    if (found.skew > 1.25) { steady = 0; draw(found, false); tell("Hold the phone flat above the sheet, not at an angle.", ""); return; }
    steady = still ? steady + 1 : 0;
    draw(found, steady >= 1);
    if (steady < STEADY_LOOKS) { tell("Hold still…", "hold"); return; }
    steady = 0;
    takePhoto(true, found.corners);
  }

  // ---- in-page camera
  function startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      note.textContent = "This browser cannot open the camera inside the page (it needs a secure https address). Use the phone's camera app button instead.";
      return;
    }
    navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 3840 }, height: { ideal: 2160 } }
    }).then(function (s) {
      stream = s;
      track = s.getVideoTracks()[0];
      video.srcObject = s;
      video.play();
      var fit = function () {    // the whole frame is shown, so the marks sit where the squares are
        if (video.videoWidth && video.videoHeight) stage.style.setProperty("--frame", video.videoWidth / video.videoHeight);
      };
      video.addEventListener("loadedmetadata", fit);
      video.addEventListener("resize", fit);                    // the phone was turned
      fit();
      stage.hidden = false; shoot.hidden = false; start.hidden = true;
      if (finder) auto.hidden = false;
      if (stage.scrollIntoView) stage.scrollIntoView({ block: "start", behavior: "smooth" });   // on a phone the picture fills the screen
      try { capture = "ImageCapture" in window ? new ImageCapture(track) : null; } catch (e) { capture = null; }
      var caps = track.getCapabilities ? track.getCapabilities() : {};
      if (caps.torch) torch.hidden = false;
      if (caps.focusMode && caps.focusMode.indexOf("continuous") !== -1) {
        track.applyConstraints({ advanced: [{ focusMode: "continuous" }] }).catch(function () {});
      }
      if (navigator.wakeLock) navigator.wakeLock.request("screen").then(function (w) { wake = w; }).catch(function () {});
      setAuto(autoOn && !!finder);
      if (autoOn) tell("Hold the phone over a sheet. The photo is taken by itself.", "");
      if (finder && !lookTimer) lookTimer = window.setInterval(lookOnce, LOOK_MS);
    }).catch(function () {
      note.textContent = "The camera did not open. Allow camera access for this site, or use the phone's camera app button.";
    });
  }

  function takePhoto(byItself, corners) {
    if (!track || shooting) return;
    shooting = true;
    shoot.disabled = true;
    stage.classList.add("snap");
    if (byItself) tell("Hold still… taking the photo.", "hold");
    var done = function () { shooting = false; shoot.disabled = false; stage.classList.remove("snap"); };
    var fromVideo = function () {
      return toJpeg(video, video.videoWidth, video.videoHeight);
    };
    var job = capture
      ? capture.takePhoto().then(function (blob) {
          return createImageBitmap(blob).then(function (bmp) { return toJpeg(bmp, bmp.width, bmp.height); });
        }).catch(fromVideo)
      : fromVideo();
    job.then(function (blob) {
      beep("shot");
      taken = corners || last || null;      // do not photograph this same sheet again by itself
      stuck = false;
      enqueue(blob, byItself, taken);
      if (autoOn) tell("Done. Put the next sheet under the camera.", "done");
    }).catch(function () {
      say("The photo could not be taken. Try again.", "bad");
    }).finally(done);
  }

  start.addEventListener("click", startCamera);
  shoot.addEventListener("click", function () { retries = 0; takePhoto(false, null); });
  auto.addEventListener("click", function () { setAuto(auto.getAttribute("aria-pressed") !== "true"); });
  torch.addEventListener("click", function () {
    var on = torch.getAttribute("aria-pressed") !== "true";
    track.applyConstraints({ advanced: [{ torch: on }] }).then(function () {
      torch.setAttribute("aria-pressed", String(on));
    }).catch(function () {});
  });
  document.addEventListener("keydown", function (ev) {       // a Bluetooth shutter button sends Enter or a volume key
    if (!shoot.hidden && !shoot.disabled && (ev.key === "Enter" || ev.key === " ") && ev.target === document.body) {
      ev.preventDefault(); retries = 0; takePhoto(false, null);
    }
  });

  // ---- phone camera app / gallery
  pick.addEventListener("change", function () {
    Array.prototype.slice.call(pick.files).forEach(function (file) {
      var shrink = window.createImageBitmap
        ? createImageBitmap(file).then(function (bmp) { return toJpeg(bmp, bmp.width, bmp.height); })
        : Promise.reject();
      shrink.catch(function () { return file; }).then(function (blob) { enqueue(blob, false, null); });   // an odd format goes up as it is
    });
    pick.value = "";
  });

  // ---- coming back to the page: the screen lock and the counters
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible") return;
    if (stream && navigator.wakeLock) navigator.wakeLock.request("screen").then(function (w) { wake = w; }).catch(function () {});
    fetch(root.dataset.stats, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (c) {
      document.getElementById("t-sheets").textContent = c.sheets;
      document.getElementById("t-open").textContent = c.open_items;
    }).catch(function () {});
  });
  window.addEventListener("beforeunload", function (ev) {
    if (pendingCount()) { ev.preventDefault(); ev.returnValue = ""; }
  });
})();
