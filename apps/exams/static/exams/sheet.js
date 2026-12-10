// One sheet: the "Marks to decide" buttons. A tap saves the decision in the background and the row
// folds away, so the other rows stay where they are (no page reload, no scrolling back down).
// Without JavaScript every button is still an ordinary form button and the page reloads.
(function () {
  "use strict";
  var panel = document.getElementById("doubts");
  if (!panel || !window.fetch || !window.FormData) return;
  var count = document.getElementById("doubt-count");
  var doneLine = document.getElementById("doubt-done");
  var status = document.getElementById("sheet-status");
  var answers = document.getElementById("answers");
  var history = document.getElementById("history");

  function rows() { return Array.prototype.slice.call(panel.querySelectorAll(".doubt:not(.decided)")); }

  function lock(row, on) {
    Array.prototype.forEach.call(row.querySelectorAll("button"), function (b) { b.disabled = on; });
    row.classList.toggle("saving", on);
  }

  function note(row, text, bad) {
    var el = row.querySelector(".doubt-note");
    el.textContent = text;
    el.className = "doubt-note" + (bad ? " bad" : "");
  }

  function settle(row, res, shown) {
    row.classList.add("decided");
    row.classList.remove("saving");
    note(row, "→ " + shown, false);
    var form = row.querySelector("form");
    if (form) form.remove();
    var crop = row.querySelector(".crop");
    if (crop) crop.remove();
    count.textContent = res.doubts;
    var cell = answers && answers.children[res.question - 1];
    if (cell) {
      cell.classList.remove("doubt-cell");
      cell.querySelector("b").textContent = res.label;
    }
    if (status) {
      status.textContent = res.status_label;
      status.className = "status " + (res.status === "ok" ? "delivered" : "queued");
    }
    if (history && res.history) {
      var li = document.createElement("li"), when = document.createElement("small"), after = document.createElement("strong");
      when.className = "muted";
      when.textContent = res.history.when;
      after.textContent = res.history.after;
      li.appendChild(when);
      li.appendChild(document.createTextNode(" " + res.history.who + ": question " + res.question + ": " + res.history.before + " → "));
      li.appendChild(after);
      history.appendChild(li);
    }
    var left = rows();
    if (left.length) {                       // on to the next row, without the page jumping
      var next = left[0].querySelector("button");
      if (next) next.focus({ preventScroll: true });
      var box = left[0].getBoundingClientRect();
      if (box.top < 70 || box.bottom > window.innerHeight) left[0].scrollIntoView({ block: "center", behavior: "smooth" });
      return;
    }
    doneLine.hidden = false;
    doneLine.textContent = "";
    if (res.status === "ok" && res.open_items > 0) {
      doneLine.appendChild(document.createTextNode("Every mark on this sheet is decided. Opening the next waiting sheet… "));
      window.setTimeout(function () { window.location.assign(res.next); }, 900);
    } else if (res.status === "ok") {
      doneLine.appendChild(document.createTextNode("Every mark on this sheet is decided, and nothing else is waiting for a person."));
    } else {
      doneLine.appendChild(document.createTextNode("Every mark is decided. This sheet still waits for: " + res.status_label + " (see the top of this page)."));
    }
  }

  panel.addEventListener("submit", function (ev) {
    var form = ev.target;
    var row = form.closest ? form.closest(".doubt") : null;
    var button = ev.submitter;
    if (!row || !button || !button.name) return;      // an old browser: the ordinary form post goes ahead
    ev.preventDefault();
    var data = new FormData(form);
    data.append(button.name, button.value);
    var shown = button.textContent.trim();
    lock(row, true);
    note(row, "Saving…", false);
    fetch(form.getAttribute("action") || window.location.href, {
      method: "POST", body: data, credentials: "same-origin", headers: { "X-Requested-With": "fetch" }
    }).then(function (r) {
      return r.json().then(function (res) { return { http: r.status, res: res }; });
    }).then(function (got) {
      if (got.res && got.res.ok) { settle(row, got.res, shown); return; }
      lock(row, false);
      note(row, (got.res && got.res.message) || "Not saved. Try again.", true);
    }).catch(function () {
      lock(row, false);
      note(row, "Not saved: no connection, or you are signed out. Try again, or reload the page.", true);
    });
  });
})();
