// Attendance at the door of the hall: mark present/absent and "with guardian" without reloading,
// find a student while typing (ID or name here; a whole phone number or email address is looked up
// on the server), and keep the counts and marks in step with other people marking at the same time.
// Without JavaScript the same buttons and the Find button post their forms normally.
(function () {
  "use strict";
  var table = document.getElementById("att");
  if (!table) return;
  var search = document.getElementById("att-q");
  var note = document.getElementById("att-note");
  var findForm = document.getElementById("att-find");
  var hint = note ? note.dataset.hint : "";
  var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr"));
  var saves = 0;        // counts saves started, so an older answer from the server never undoes a newer click
  var byContact = null; // ids the server found for the phone number or email address now in the box

  function post(data) {
    return fetch(location.pathname, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
      .then(function (r) { return r.json(); });
  }

  // ---- Counts and one row, as the server reports them
  function showCounts(res) {
    document.querySelectorAll("#att-counts [data-k]").forEach(function (el) {
      if (res[el.dataset.k] !== undefined) el.textContent = res[el.dataset.k];
    });
  }
  function showRow(row) {
    var tr = table.querySelector('tr[data-id="' + row.id + '"]');
    if (!tr) return;
    tr.querySelectorAll("button[name=mark]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.value === row.mark));
    });
    var g = tr.querySelector("button[name=guardian]");
    if (g) {
      g.setAttribute("aria-pressed", String(row.guardian));
      g.value = row.guardian ? "0" : "1";
      g.disabled = row.mark !== "present";
    }
    var when = tr.querySelector(".att-when");
    if (when) {
      when.querySelector("small").textContent = row.when + (row.when && row.who ? " · " + row.who : "");
      if (row.when_full) when.title = row.when_full; else when.removeAttribute("title");
    }
  }

  // ---- Marking
  table.addEventListener("click", function (ev) {
    var btn = ev.target.closest("button[name=mark], button[name=guardian]");
    if (!btn || btn.disabled) return;
    ev.preventDefault();
    var data = new FormData(btn.closest("form"));
    if (btn.name === "mark") {
      // pressing the active button again clears the mark
      data.set("mark", btn.getAttribute("aria-pressed") === "true" ? "clear" : btn.value);
    } else {
      data.set("guardian", btn.value);
    }
    btn.disabled = true;
    saves += 1;
    post(data)
      .then(function (res) {
        if (!res.ok) { alert(res.message || "Could not save. Reload the page."); return; }
        showCounts(res);
        if (res.row) showRow(res.row);
      })
      .catch(function () { alert("No connection. The mark was not saved."); })
      .finally(function () {
        // showRow decides whether "With guardian" can be pressed; the mark buttons are always usable
        if (btn.name === "mark") { btn.disabled = false; return; }
        var tr = btn.closest("tr");
        var present = tr.querySelector('button[name=mark][value=present]');
        btn.disabled = !(present && present.getAttribute("aria-pressed") === "true");
      });
  });

  // ---- Finding
  function digits(text) {  // Bangla digits to 0-9, everything else that is not a digit dropped
    return text.replace(/[০-৯]/g, function (d) { return String(d.charCodeAt(0) - 0x09E6); }).replace(/\D/g, "");
  }
  function contactOf(q) {  // the phone number or email address in the box, when it is a whole one
    if (q.indexOf("@") !== -1) return /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(q) ? q : null;
    if (!/^[\d\s+\-()০-৯]+$/.test(q)) return null;
    var d = digits(q);
    if (d.indexOf("880") === 0) d = d.slice(2);
    return /^01[3-9]\d{8}$/.test(d) ? d : null;
  }
  function filter() {
    var q = search.value.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (tr) {
      var hit = q === "" || tr.dataset.find.indexOf(q) !== -1 || (byContact && byContact.indexOf(Number(tr.dataset.id)) !== -1);
      tr.hidden = !hit;
      if (hit) shown += 1;
    });
    if (!note) return;
    if (q === "") note.textContent = hint;
    else if (byContact && byContact.length) note.textContent = byContact.length + " student(s) on this exam registered with this " + (q.indexOf("@") !== -1 ? "email address." : "phone number.");
    else if (byContact) note.textContent = "No student on this exam is registered with this " + (q.indexOf("@") !== -1 ? "email address." : "phone number.");
    else if (shown === 0) note.textContent = "No student matches. To search by phone or email, type the whole number or address.";
    else note.textContent = shown + " shown.";
  }
  var timer = null;
  var asked = 0;
  function lookUp() {
    var q = search.value.trim();
    if (!contactOf(q)) return;
    var mine = ++asked;
    var data = new FormData(findForm);
    data.set("q", q);
    post(data).then(function (res) {
      if (mine !== asked || search.value.trim() !== q) return;  // the box has changed since
      byContact = res.ok && res.ids ? res.ids : null;
      filter();
    }).catch(function () { if (note) note.textContent = "No connection. Could not search by phone or email."; });
  }
  if (search && findForm) {
    search.addEventListener("input", function () {
      byContact = null;
      asked += 1;
      filter();
      clearTimeout(timer);
      timer = setTimeout(lookUp, 350);
    });
    findForm.addEventListener("submit", function (ev) { ev.preventDefault(); clearTimeout(timer); filter(); lookUp(); });
    if (search.value.trim() !== "") { filter(); lookUp(); }
  }

  // ---- Other people's marks: ask again every 20 seconds while this page is in front
  if (table.dataset.live) {
    setInterval(function () {
      if (document.visibilityState !== "visible") return;
      var before = saves;
      fetch(location.pathname, { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (!res.ok || before !== saves) return;  // a mark was saved meanwhile: its own answer is newer
          showCounts(res);
          (res.rows || []).forEach(showRow);
        })
        .catch(function () { /* the next round will try again */ });
    }, 20000);
  }
})();
