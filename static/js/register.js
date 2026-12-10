/* WikiScholar registration form.
   All reference data (districts, regions, thanas, schools) is fetched from
   the API; nothing about the district→region mapping lives in this file.
   Answers are kept as a draft in localStorage for DRAFT_HOURS, and each step is a browser
   history entry, so Back, a reload, or the browser restarting (Facebook's in-app browser is
   often restarted while the student copies the code from their email app) never loses data.
   A code that was sent but not yet entered comes back too, with the time it has left.
   Every message is shown in English with a smaller Bangla line; the Bangla comes from
   apps/registration/bangla.py (the page embeds it as #bnMessages), looked up by the English text. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const form = $("#regForm");
  const csrf = () => (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || $("[name=csrfmiddlewaretoken]").value;
  const en = (s) => String(s).replace(/[০-৯]/g, (d) => "০১২৩৪৫৬৭৮৯".indexOf(d));
  // Must match apps/registration/validators.py (_ENGLISH)
  const ENGLISH = /^[A-Za-z0-9 .,'()&/-]*$/;
  const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
  const BN = (() => { try { return JSON.parse($("#bnMessages").textContent); } catch (_) { return {}; } })();
  const fillVars = (text, vars = {}) => text.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  // English + Bangla: as HTML on its own line (errors, hints), inline (buttons), or "English · বাংলা" (options).
  function bi(en, vars) {
    const bn = BN[en];
    return esc(fillVars(en, vars)) + (bn ? `<span class="bn" lang="bn">${esc(fillVars(bn, vars))}</span>` : "");
  }
  function biInline(en, vars) {
    const bn = BN[en];
    return esc(fillVars(en, vars)) + (bn ? ` <span class="bn-inline" lang="bn">${esc(fillVars(bn, vars))}</span>` : "");
  }
  const biText = (en, vars) => fillVars(en, vars) + (BN[en] ? ` · ${fillVars(BN[en], vars)}` : "");

  const MSG = {
    required: "This field is required.",
    choose: "Please choose one.",
    english: "Please write this in English (A-Z letters and 0-9 digits only).",
    phone: "Enter a valid Bangladeshi mobile number (for example 01712345678).",
    email: "Enter a valid email address.",
    roll: "Write the class roll in numbers only (for example 12).",
    rollOrSid: "Fill in either the class roll or the student ID.",
    relationOther: "Write the student's relation to the guardian.",
    declaration: "Tick the guardian declaration: the form must be filled in by the student's guardian.",
    sameName: "The student's name is the same as your name. Write the student's own name here.",
    verify: "Verify your email address to continue.",
    consent: "Agree to the Youth Safety Policy to complete registration.",
    network: "Couldn't reach the server. Check your internet connection and try again.",
    schoolPicked: "School selected from the list.",
    schoolNew: "This will be added as a new school; our team will verify it later.",
    schoolMinChars: "Type at least 3 letters to see suggestions.",
  };
  const STEP_FIELDS = {
    1: ["guardian_declaration", "guardian_name", "student_name", "gender", "guardian_relation",
        "guardian_relation_other"],
    2: ["district", "thana", "school_name", "current_class", "class_roll", "student_id_sid", "section"],
    3: ["phone", "email", "email_otp"],
    4: ["heard_from", "policy_consent"],
  };
  const DRAFT_FIELDS = ["guardian_declaration", "student_name", "gender", "guardian_name",
    "guardian_relation", "guardian_relation_other", "district", "thana", "current_class", "school_name", "school_id",
    "class_roll", "student_id_sid", "section", "phone", "email", "heard_from", "policy_consent", "photo_consent",
    "updates_opt_in"];
  const DRAFT_KEY = "ws_registration_draft_v2";
  const DRAFT_HOURS = 8;  // as long as the server session (SESSION_COOKIE_AGE)
  const state = { step: 1, verificationId: null, verifiedEmail: null, districts: new Map(), typoConfirmed: false,
                  sentEmail: null, codeExpiresAt: null, done: false, restoring: false };

  async function api(url, body) {
    const opts = body === undefined ? {} : {
      method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
    };
    const res = await fetch(url, { credentials: "same-origin", ...opts });
    let data = {};
    try { data = await res.json(); } catch (_) { /* empty */ }
    return { ok: res.ok, status: res.status, data };
  }

  // ---------- errors ----------
  function setError(name, msg) {
    const el = $(`[data-err="${name}"]`);
    if (el) el.innerHTML = msg ? bi(msg) : "";
    $$(`[name="${name}"]`).forEach((i) => i.type !== "radio" ? i.setAttribute("aria-invalid", msg ? "true" : "false") : null);
  }
  const clearErrors = (names) => names.forEach((n) => setError(n, ""));

  const val = (name) => {
    const els = $$(`[name="${name}"]`);
    if (!els.length) return "";
    if (els[0].type === "radio") return (els.find((e) => e.checked) || {}).value || "";
    if (els[0].type === "checkbox") return els[0].checked;
    return els[0].value.trim();
  };

  // ---------- draft (survives Back, reload, and the browser being closed and reopened) ----------
  // localStorage, not sessionStorage: a restarted in-app browser opens a new tab, which has an empty
  // sessionStorage. No browser asks the user's permission for either.
  function saveDraft() {
    if (state.restoring || state.done) return;
    const data = { step: state.step, verificationId: state.verificationId, verifiedEmail: state.verifiedEmail,
                   sentEmail: state.sentEmail, codeExpiresAt: state.codeExpiresAt, codeSentAt: state.codeSentAt,
                   waitEmail: state.waitEmail, waitUntil: state.waitUntil,
                   typoConfirmed: state.typoConfirmed, savedAt: Date.now(), fields: {} };
    DRAFT_FIELDS.forEach((n) => { data.fields[n] = val(n); });
    try { localStorage.setItem(DRAFT_KEY, JSON.stringify(data)); } catch (_) { /* storage off: no draft */ }
  }
  function loadDraft() {
    let draft = null;
    try {
      // a draft saved in this tab before the switch to localStorage is still picked up once
      draft = JSON.parse(localStorage.getItem(DRAFT_KEY) || sessionStorage.getItem(DRAFT_KEY) || "null");
    } catch (_) { return null; }
    if (draft && draft.savedAt && Date.now() - draft.savedAt > DRAFT_HOURS * 3600000) {
      clearDraft();  // too old: the session it belonged to has ended
      return null;
    }
    return draft;
  }
  function clearDraft() {
    try { localStorage.removeItem(DRAFT_KEY); } catch (_) { /* ignore */ }
    try { sessionStorage.removeItem(DRAFT_KEY); } catch (_) { /* ignore */ }
  }
  function setField(name, v) {
    const els = $$(`[name="${name}"]`);
    if (!els.length || v === undefined || v === null) return;
    if (els[0].type === "radio") els.forEach((e) => { e.checked = e.value === v; });
    else if (els[0].type === "checkbox") els[0].checked = !!v;
    else els[0].value = v;
  }

  // ---------- step navigation (each step is a history entry) ----------
  function showStep(n, { push = true, focus = true } = {}) {
    state.step = n;
    $$(".step").forEach((s) => (s.hidden = Number(s.dataset.step) !== n));
    $$("[data-step-tab]").forEach((li) => {
      const k = Number(li.dataset.stepTab);
      li.toggleAttribute("aria-current", k === n);
      if (k === n) li.setAttribute("aria-current", "step");
      li.classList.toggle("complete", k < n);
      $(".n", li).textContent = k < n ? "✓" : String(k);
      // every step answers a click (see goToStep): back, re-show, or advance as far as the form is valid
      li.setAttribute("role", "button");
      li.tabIndex = 0;
      if (k < n) li.title = biText("Go back to this step");
      else if (k > n) li.title = biText("Go to this step");
      else li.removeAttribute("title");
    });
    syncMeter(n);
    $("#back").hidden = n === 1;
    if (n === 3) renderTurnstile();
    if (n === 4) renderReview();
    syncNext();
    $("#submit").hidden = n !== 4;
    updateSubmit();
    if (push && (history.state || {}).wsStep !== n) history.pushState({ wsStep: n }, "", `#step-${n}`);
    saveDraft();
    if (!focus) return;
    const h = $(`.step[data-step="${n}"] h2`);
    h.setAttribute("tabindex", "-1");
    h.focus({ preventScroll: true });
    form.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  // Phone progress bar (mirrors the rail; the rail itself is hidden on small screens)
  function syncMeter(n) {
    const meter = $("#railMeter");
    if (!meter) return;
    const t = $(`[data-step-tab="${n}"] .t`);
    const part = (k) => $(`[data-meter="${k}"]`, meter);
    part("n").textContent = n;
    part("bn-n").textContent = String(n).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[d]);
    part("t").textContent = t.firstChild.textContent.trim();
    part("bn-t").textContent = $(".bn", t).textContent;
    $(".meter-bar", meter).setAttribute("aria-valuenow", n);
    $(".meter-fill", meter).style.width = `${(n / 4) * 100}%`;
  }

  function validateStep(n) {
    clearErrors(STEP_FIELDS[n]);
    let ok = true;
    const fail = (name, msg) => { setError(name, msg); ok = false; };
    for (const name of STEP_FIELDS[n]) {
      const v = val(name);
      if (["guardian_declaration", "class_roll", "student_id_sid", "section", "email_otp", "policy_consent"].includes(name)) continue;
      if (name === "guardian_relation_other" && val("guardian_relation") !== "other") continue;
      if (!v) fail(name, name === "guardian_relation_other" ? MSG.relationOther
        : ["gender", "guardian_relation", "district", "thana", "current_class", "heard_from"].includes(name) ? MSG.choose : MSG.required);
    }
    STEP_FIELDS[n].forEach((name) => {
      const el = $(`[name="${name}"][data-english]`);
      if (el && el.value && !ENGLISH.test(en(el.value))) fail(name, MSG.english);
    });
    if (n === 1 && !val("guardian_declaration")) fail("guardian_declaration", MSG.declaration);
    // Guardians often typed their own name as the student's (Nov 2026). Must match forms.py (same_person_name).
    if (n === 1 && val("student_name") && normName(val("student_name")) === normName(val("guardian_name"))) {
      fail("student_name", MSG.sameName);
    }
    if (n === 2 && val("class_roll") && !/^\d+$/.test(en(val("class_roll")))) fail("class_roll", MSG.roll);
    if (n === 2 && !val("class_roll") && !val("student_id_sid")) {
      fail("class_roll", MSG.rollOrSid); fail("student_id_sid", MSG.rollOrSid);
    }
    if (n === 3) {
      const phone = normPhone(val("phone"));
      if (val("phone") && !/^01[3-9]\d{8}$/.test(phone)) fail("phone", MSG.phone);
      if (val("email") && !EMAIL.test(val("email"))) fail("email", MSG.email);
      if (ok && !isVerified()) fail("email_otp", MSG.verify);
    }
    if (!ok) {
      const first = $(`.step[data-step="${n}"] [aria-invalid="true"], .step[data-step="${n}"] .err:not(:empty)`);
      if (first) (first.matches("input,select") ? first : first.closest(".field")?.querySelector("input,select"))?.focus();
    }
    return ok;
  }

  $("#next").addEventListener("click", () => { if (validateStep(state.step)) showStep(state.step + 1); });
  $("#back").addEventListener("click", () => {
    // Walk the history back when this step is the current entry; otherwise just show the previous step.
    if ((history.state || {}).wsStep === state.step && state.step > 1) history.back();
    else showStep(state.step - 1);
  });
  window.addEventListener("popstate", (e) => {
    if (state.done) return;
    const target = (e.state && e.state.wsStep) || 1;
    if (target > state.step) {
      // Browser Forward: only move past steps that are still valid.
      for (let k = state.step; k < target; k += 1) {
        if (!validateStep(k)) { history.replaceState({ wsStep: k }, "", `#step-${k}`); showStep(k, { push: false }); return; }
      }
    }
    showStep(target, { push: false });
  });
  // Clicking a step in the rail. Going forward checks each step on the way, like "Next step":
  // an invalid current step shows its errors; an unvisited incomplete step opens clean.
  function goToStep(target) {
    if (target <= state.step) { showStep(target, { push: target < state.step }); return; }
    for (let k = state.step; k < target; k += 1) {
      if (!validateStep(k)) {
        if (k > state.step) { showStep(k); clearErrors(STEP_FIELDS[k]); }
        return;
      }
    }
    showStep(target);
  }
  $$("[data-step-tab]").forEach((li) => {
    const go = () => goToStep(Number(li.dataset.stepTab));
    li.addEventListener("click", go);
    li.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });

  // Names compared case-, space- and punctuation-blind ("Md. Karim" = "md karim").
  const normName = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

  // ---------- step 4: names to check before submitting ----------
  function renderReview() {
    const relation = val("guardian_relation") === "other" ? val("guardian_relation_other")
      : ($(`[name="guardian_relation"]:checked`)?.nextElementSibling?.firstChild?.textContent || "").trim();
    const cls = $("#current_class");
    const rows = [
      ["Student's name", val("student_name")],
      ["Guardian's name", val("guardian_name") + (relation ? ` (${relation})` : "")],
      ["School", val("school_name")],
      ["Class", cls.value ? cls.options[cls.selectedIndex].text.split(" · ")[0] : ""],
    ];
    $("#reviewList").innerHTML = rows.map(([k, v]) => `<dt>${bi(k)}</dt><dd>${esc(v || "—")}</dd>`).join("");
  }
  $("#reviewEdit").addEventListener("click", () => showStep(1));

  // ---------- English only ----------
  // Bangla digits become 0-9 as you type; any other non-English character is flagged at once.
  $$("[data-english], #phone").forEach((el) => el.addEventListener("input", () => {
    const fixed = en(el.value);
    if (fixed !== el.value) {
      const pos = el.selectionStart;
      el.value = fixed;
      try { el.setSelectionRange(pos, pos); } catch (_) { /* some input types */ }
    }
    if (el.matches("[data-english]")) setError(el.name, ENGLISH.test(el.value) ? "" : MSG.english);
  }));
  // Class roll: numbers only. Bangla digits become 0-9; anything else is dropped as you type, with a note.
  $$("[data-digits]").forEach((el) => el.addEventListener("input", () => {
    const fixed = en(el.value).replace(/\D/g, "");
    const typedOther = fixed !== en(el.value);
    if (fixed !== el.value) el.value = fixed;
    setError(el.name, typedOther ? MSG.roll : "");
  }));

  // ---------- guardian declaration (required) ----------
  $("#guardian_declaration").addEventListener("change", () => setError("guardian_declaration", ""));

  // ---------- guardian relation: "Other" needs a typed relation ----------
  const relationOther = $("#relationOtherField");
  function syncRelation({ focus = false } = {}) {
    const other = val("guardian_relation") === "other";
    relationOther.hidden = !other;
    if (other && focus) $("#guardian_relation_other").focus();
    if (!other) { $("#guardian_relation_other").value = ""; setError("guardian_relation_other", ""); }
  }
  $$('[name="guardian_relation"]').forEach((r) => r.addEventListener("change", () => {
    setError("guardian_relation", ""); syncRelation({ focus: true });
  }));

  // ---------- district → region, thana ----------
  const districtSel = $("#district"), thanaSel = $("#thana"), regionOut = $("#region");
  async function loadDistricts() {
    const { ok, data } = await api("/api/reference/districts/");
    if (!ok) { districtSel.innerHTML = `<option value="">${esc(biText(MSG.network))}</option>`; return; }
    districtSel.innerHTML = `<option value="">${esc(biText("Choose"))}</option>` +
      data.districts.sort((a, b) => a.name.localeCompare(b.name, "en"))
        .map((d) => { state.districts.set(String(d.id), d); return `<option value="${d.id}">${esc(place(d))}</option>`; }).join("");
  }
  // "Dhaka · ঢাকা": place names in English with their Bangla name
  const place = (p) => p.name + (p.name_bn ? ` · ${p.name_bn}` : "");
  async function loadThanas() {
    const d = state.districts.get(districtSel.value);
    regionOut.innerHTML = d ? (d.region ? esc(place(d.region)) : bi("No region assigned")) : bi("Shown after you choose a district");
    regionOut.classList.toggle("empty", !d || !d.region);
    thanaSel.disabled = true;
    thanaSel.innerHTML = `<option value="">${esc(biText(d ? "Loading…" : "Choose a district first"))}</option>`;
    if (!d) return;
    const { ok, data } = await api(`/api/reference/districts/${d.id}/thanas/`);
    if (!ok) { thanaSel.innerHTML = `<option value="">${esc(biText(MSG.network))}</option>`; return; }
    // Thanas come grouped and in order (cantonments, thanas, "Other thana"):
    // each group becomes an <optgroup> headed e.g. "Cantonments · সেনানিবাস".
    let html = `<option value="">${esc(biText("Choose"))}</option>`, open = null;
    data.thanas.forEach((u) => {
      if (u.group !== open) {
        if (open !== null) html += "</optgroup>";
        html += `<optgroup label="${esc(u.group + (u.group_bn ? ` · ${u.group_bn}` : ""))}">`;
        open = u.group;
      }
      html += `<option value="${u.id}">${esc(place(u))}</option>`;
    });
    thanaSel.innerHTML = html + (open !== null ? "</optgroup>" : "");
    thanaSel.disabled = false;
  }
  districtSel.addEventListener("change", async () => { resetSchool(true); await loadThanas(); saveDraft(); });
  thanaSel.addEventListener("change", () => { resetSchool(!thanaSel.value); saveDraft(); });

  // ---------- school typeahead ----------
  const schoolIn = $("#school_name"), schoolId = $("#school_id"), list = $("#schoolList"), schoolHint = $("#schoolHint");
  let timer = null, items = [], active = -1, lastQuery = "";
  const MIN_SCHOOL_QUERY = 3;  // as MIN_QUERY in apps/reference/api.py
  function resetSchool(disable) {
    schoolIn.value = ""; schoolId.value = ""; setHint(""); closeList();
    schoolIn.disabled = disable;
    schoolIn.placeholder = biText(disable ? "Choose the thana / upazila first" : "Type in English");
  }
  function setHint(msg) { schoolHint.innerHTML = msg ? bi(msg) : ""; schoolHint.dataset.msg = msg; }
  function closeList() { list.hidden = true; schoolIn.setAttribute("aria-expanded", "false"); active = -1; }
  function render() {
    const q = schoolIn.value.trim();
    list.innerHTML = items.map((s, i) =>
      `<li role="option" id="opt${i}" data-i="${i}" aria-selected="${i === active}">
         <span>${esc(s.name)}</span>${s.area ? `<span class="tag${s.same_area ? " here" : ""}">${esc(place({ name: s.area, name_bn: s.area_bn }))}</span>` : ""}</li>`).join("") +
      (q ? `<li role="option" class="add" id="opt${items.length}" data-i="${items.length}" aria-selected="${active === items.length}">
             <span>${bi("Not in the list? Add it as new: “{name}”", { name: q })}</span></li>` : "");
    list.hidden = !q && !items.length;
    schoolIn.setAttribute("aria-expanded", String(!list.hidden));
    schoolIn.setAttribute("aria-activedescendant", active >= 0 ? `opt${active}` : "");
  }
  function choose(i) {
    if (i < items.length) {
      schoolId.value = items[i].id;
      schoolIn.value = items[i].name;
      setHint(MSG.schoolPicked);
    } else {
      schoolId.value = "";
      setHint(MSG.schoolNew);
    }
    setError("school_name", ENGLISH.test(schoolIn.value) ? "" : MSG.english);
    closeList();
    saveDraft();
  }
  schoolIn.addEventListener("input", () => {
    schoolId.value = ""; setHint("");
    clearTimeout(timer);
    const q = schoolIn.value.trim();
    lastQuery = "";  // a reply still on its way is dropped
    if (!q) { items = []; closeList(); return; }
    // One or two letters match almost every school: suggestions start from the 3rd letter.
    if (q.length < MIN_SCHOOL_QUERY) { items = []; closeList(); setHint(MSG.schoolMinChars); return; }
    timer = setTimeout(async () => {
      lastQuery = q;
      // The whole district is searched (a student may attend a school in another area); their own area first.
      const { ok, data } = await api(`/api/reference/schools/?district=${encodeURIComponent(districtSel.value)}` +
        `&thana=${encodeURIComponent(thanaSel.value)}&q=${encodeURIComponent(q)}`);
      if (q !== lastQuery) return;
      items = ok ? data.schools : [];
      active = -1; render();
    }, 220);
  });
  schoolIn.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    const max = items.length + (schoolIn.value.trim() ? 1 : 0) - 1;
    if (e.key === "ArrowDown") { active = Math.min(max, active + 1); render(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { active = Math.max(0, active - 1); render(); e.preventDefault(); }
    else if (e.key === "Enter" && active >= 0) { choose(active); e.preventDefault(); }
    else if (e.key === "Escape") closeList();
  });
  list.addEventListener("mousedown", (e) => { const li = e.target.closest("li"); if (li) { e.preventDefault(); choose(Number(li.dataset.i)); } });
  schoolIn.addEventListener("blur", () => setTimeout(() => {
    closeList();
    if (schoolIn.value.trim() && !schoolId.value
        && (!schoolHint.dataset.msg || schoolHint.dataset.msg === MSG.schoolMinChars)) setHint(MSG.schoolNew);
    saveDraft();
  }, 120));

  // ---------- phone ----------
  function normPhone(v) {
    let d = en(v).replace(/\D/g, "");
    if (d.startsWith("880")) d = d.slice(2); else if (d.startsWith("88") && d.length === 13) d = d.slice(2);
    return d;
  }

  // ---------- Cloudflare Turnstile (only when the server has keys; see apps/core/turnstile.py) ----------
  // Rendered when step 3 first opens (not inside a hidden step); a token works once, so the widget is
  // reset after each code the server checked it for.
  const tsBox = $("#turnstile");
  let tsWidget = null, tsToken = "";
  function renderTurnstile() {
    if (!tsBox || tsWidget !== null || !window.turnstile || state.step !== 3) return;
    tsWidget = window.turnstile.render(tsBox, {
      sitekey: tsBox.dataset.sitekey, size: "flexible", language: "auto", theme: "light",
      callback: (token) => { tsToken = token; setError("turnstile", ""); },
      "expired-callback": () => { tsToken = ""; },
      "error-callback": () => { tsToken = ""; },
    });
  }
  function resetTurnstile() {
    tsToken = "";
    if (tsWidget !== null) window.turnstile.reset(tsWidget);
  }
  if (tsBox) {
    const script = $("#turnstileScript");
    if (window.turnstile) renderTurnstile(); else if (script) script.addEventListener("load", renderTurnstile);
  }

  // ---------- email: instant typo hint + OTP ----------
  const emailIn = $("#email"), typoBox = $("#typoBox");
  const isVerified = () => state.verificationId && state.verifiedEmail === emailIn.value.trim().toLowerCase();
  let typoTimer = null, typoSeq = 0, sendAfterTypo = false;
  function showTypo(data, { fromSend = false } = {}) {
    $("#typoText").innerHTML = bi("Did you mean {email}?", { email: data.suggested_email });
    $("#typoFix").innerHTML = biInline("Use {email}", { email: data.suggested_email });
    $("#typoFix").dataset.email = data.suggested_email;
    // An address that can't be real ("gamil.com", "gmail.compaulbd") can only be corrected, not kept
    $("#typoKeep").hidden = !!data.must_fix;
    if (data.must_fix) setError("email", data.message);
    typoBox.hidden = false;
    sendAfterTypo = fromSend;
  }
  async function checkTypo() {
    const email = emailIn.value.trim().toLowerCase();
    if (state.typoConfirmed || !email.includes("@")) { typoBox.hidden = true; return; }
    const seq = ++typoSeq;
    try {
      const { ok, data } = await api(`/api/registration/email/check/?email=${encodeURIComponent(email)}`);
      if (seq !== typoSeq || emailIn.value.trim().toLowerCase() !== email) return;
      if (data.typo_suggestion) showTypo(data); else typoBox.hidden = true;
      if (data.error === "invalid_gmail") setError("email", data.message);
    } catch (_) { /* hint only; ignore network errors */ }
  }
  emailIn.addEventListener("input", () => {
    typoBox.hidden = true; state.typoConfirmed = false; setError("email", "");
    if (state.sentEmail && emailIn.value.trim().toLowerCase() !== state.sentEmail) stopWatching();
    if (state.waitEmail && emailIn.value.trim().toLowerCase() !== state.waitEmail) { stopSendWait(); saveDraft(); }
    if (state.verifiedEmail && !isVerified()) {
      $("#verifiedNote").hidden = true; $("#sendOtp").hidden = false; $("#otpEntry").hidden = true;
      state.verificationId = null; state.verifiedEmail = null;
      stopExpiry();
      syncNext();
    }
    clearTimeout(typoTimer);
    typoTimer = setTimeout(checkTypo, 700);
    updateSubmit();
  });
  emailIn.addEventListener("blur", () => { clearTimeout(typoTimer); checkTypo(); });

  let cooldown = null;
  function startCooldown(sec = 60) {
    const btn = $("#resendOtp");
    btn.disabled = true;
    clearInterval(cooldown);
    let left = sec;
    btn.innerHTML = biInline("Send a new code ({s}s)", { s: left });
    cooldown = setInterval(() => {
      left -= 1;
      btn.innerHTML = left > 0 ? biInline("Send a new code ({s}s)", { s: left }) : biInline("Send a new code");
      if (left <= 0) { clearInterval(cooldown); btn.disabled = false; }
    }, 1000);
  }
  // Counts down to the code's expiry from a fixed end time, so a throttled background tab stays right.
  let expiryTimer = null;
  function stopExpiry() { clearInterval(expiryTimer); $("#otpTimer").hidden = true; }
  function startExpiry(minutes) {
    const end = Date.now() + minutes * 60000, el = $("#otpTimer");
    clearInterval(expiryTimer);
    el.hidden = false; $("#verifyOtp").disabled = false;
    const tick = () => {
      const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      if (left === 0) {
        stopExpiry();
        $("#verifyOtp").disabled = true;
        setError("email_otp", "This code has expired. Send a new one.");
        clearInterval(cooldown);
        $("#resendOtp").disabled = false; $("#resendOtp").innerHTML = biInline("Send a new code");
        return;
      }
      el.innerHTML = biInline("Code expires in {time}", { time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` });
      el.classList.toggle("soon", left <= 60);
    };
    tick();
    expiryTimer = setInterval(tick, 1000);
  }
  async function sendOtp() {
    clearErrors(["email", "email_otp"]);
    const email = emailIn.value.trim().toLowerCase();
    if (!email.includes("@")) { setError("email", MSG.email); emailIn.focus(); return; }
    if (tsBox && !tsToken) { setError("turnstile", "Complete the security check first."); renderTurnstile(); return; }
    const btn = $("#sendOtp"); btn.setAttribute("aria-busy", "true"); btn.disabled = true;
    try {
      // The server checks for typos before the address format, so "name@gmailcom" gets a suggestion.
      const { ok, data } = await api("/api/registration/email/send-otp/",
        { email, confirm_typo: state.typoConfirmed, turnstile_token: tsToken });
      if (data.typo_suggestion) { showTypo(data, { fromSend: true }); return; }  // token not used yet
      if (tsBox) resetTurnstile();  // the server has used this token
      if (data.error === "inbox_full_wait" || data.error === "inbox_still_full_wait") {
        inboxFullWait(email, data.retry_after, data.message, data.tip); return;
      }
      if (windowClosed(data)) return;
      if (data.error === "inbox_full_blocked") { setError("email", data.message); showAlert(data.message); return; }
      if (!ok) { setError(data.error === "security_check" ? "turnstile" : "email", data.message || MSG.network); return; }
      state.verificationId = data.verification_id;
      state.sentEmail = email;
      state.codeExpiresAt = Date.now() + data.expires_in_minutes * 60000;
      state.codeSentAt = Date.now();
      showCodeEntry(email, data.debug_code);
      $("#email_otp").value = ""; $("#email_otp").focus();
      startCooldown();
      startExpiry(data.expires_in_minutes);
      saveDraft();
      watchCodeEmail();
    } catch (_) { setError("email", MSG.network); }
    finally { btn.removeAttribute("aria-busy"); if (!state.waitUntil) btn.disabled = false; }
  }
  // ---------- did the code email bounce? ----------
  // The email service reports a bounce seconds to minutes after sending (a few hard bounces came after
  // 3+ minutes). Check every 20 s for 2 minutes, then every minute up to 10 minutes, and at once when the
  // student comes back to this page (e.g. from the Gmail app, where a background page's timers stop).
  const WATCH_FAST_MS = 20000, WATCH_FAST_FOR_MS = 120000, WATCH_SLOW_MS = 60000, WATCH_FOR_MS = 600000;
  let watchSeq = 0, watchTimer = null, lastCheck = 0;
  const watching = () => state.verificationId && state.sentEmail && !state.verifiedEmail && state.codeSentAt
    && Date.now() - state.codeSentAt < WATCH_FOR_MS;
  async function checkCodeEmail() {
    if (!watching()) return;
    const seq = watchSeq, vid = state.verificationId;
    lastCheck = Date.now();
    try {
      const { ok, data } = await api(`/api/registration/email/status/?verification_id=${encodeURIComponent(vid)}`);
      if (seq !== watchSeq || state.verificationId !== vid || state.verifiedEmail) return;
      if (ok && data.message && (data.state === "hard_bounce" || data.state === "soft_bounce")) {
        codeBounced(data);
        return;
      }
    } catch (_) { /* try again at the next check */ }
    scheduleCheck(seq);
  }
  function scheduleCheck(seq) {
    clearTimeout(watchTimer);
    if (seq !== watchSeq || !watching()) return;
    const age = Date.now() - state.codeSentAt;
    watchTimer = setTimeout(checkCodeEmail, age < WATCH_FAST_FOR_MS ? WATCH_FAST_MS : WATCH_SLOW_MS);
  }
  function watchCodeEmail() {
    watchSeq += 1;
    if (!state.codeSentAt) state.codeSentAt = Date.now();
    scheduleCheck(watchSeq);
  }
  function stopWatching() { watchSeq += 1; clearTimeout(watchTimer); }
  const checkNowIfBack = () => {
    if (document.visibilityState === "visible" && watching() && Date.now() - lastCheck > 5000) checkCodeEmail();
  };
  document.addEventListener("visibilitychange", checkNowIfBack);
  window.addEventListener("focus", checkNowIfBack);
  window.addEventListener("pageshow", checkNowIfBack);

  function codeBounced(data) {
    stopWatching();
    stopExpiry();
    $("#otpEntry").hidden = true; $("#email_otp").value = "";
    const email = state.sentEmail;
    state.verificationId = null; state.sentEmail = null; state.codeExpiresAt = null; state.codeSentAt = null;
    $("#sendOtp").hidden = false;
    setError("email", data.message);
    if (data.state === "soft_bounce" && data.retry_after > 0) startSendWait(email, data.retry_after);
    saveDraft();
    showAlert(data.message, data.tip);
  }

  // ---------- registration window (closed / grace time) ----------
  // The server refuses every step once registration has closed (after the grace time) or before it opens.
  function windowClosed(data) {
    if (!data || (data.error !== "registration_closed" && data.error !== "not_open_yet")) return false;
    setError("email", data.message);
    showAlert(data.message);
    return true;
  }
  const graceBar = document.getElementById("graceBar");
  if (graceBar) {
    const end = Date.now() + Number(graceBar.dataset.seconds || 0) * 1000;
    const tick = () => {
      const left = Math.max(0, Math.round((end - Date.now()) / 1000));
      graceBar.innerHTML = bi("Registration has closed. You can still finish this form: {time} left.", { time: fmtTime(left) });
      if (left > 0) setTimeout(tick, 1000);
    };
    setTimeout(tick, 0);  // after the rest of this script has run (fmtTime is defined below)
  }

  // "Registration closes on …" banner: the time left, counting down (same words as the server writes,
  // registration.services.time_left), from the seconds the server gave, so a wrong phone clock doesn't matter.
  const countdownBar = document.getElementById("countdownBar");
  if (countdownBar) {
    const end = Date.now() + Number(countdownBar.dataset.seconds || 0) * 1000;
    const words = (sec) => {
      const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
      const en = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
      let parts;
      if (d) parts = [[d, "day", "দিন"], [h, "hour", "ঘণ্টা"]];
      else if (h) parts = [[h, "hour", "ঘণ্টা"], [m, "minute", "মিনিট"]];
      else if (m) parts = [[m, "minute", "মিনিট"]];
      else return ["less than a minute", "এক মিনিটেরও কম"];
      const shown = parts.filter((p) => p[0]);
      const use = shown.length ? shown : parts.slice(0, 1);
      const bnDigits = (n) => String(n).replace(/[0-9]/g, (c) => "০১২৩৪৫৬৭৮৯"[c]);
      return [use.map(([n, w]) => en(n, w)).join(" "), use.map(([n, , b]) => `${bnDigits(n)} ${b}`).join(" ")];
    };
    const tickLeft = () => {
      const left = Math.max(0, Math.floor((end - Date.now()) / 1000));
      const [en, bn] = words(left);
      countdownBar.querySelector('[data-left="en"]').textContent = en;
      countdownBar.querySelector('[data-left="bn"]').textContent = bn;
      if (left > 0) setTimeout(tickLeft, left > 3600 ? 30000 : 1000 * Math.min(30, Math.max(1, left % 60 || 60)));
    };
    tickLeft();
  }

  // ---------- big error popup ----------
  let alertReturnFocus = null;
  function showAlert(message, tip, vars) {
    $("#alertText").innerHTML = bi(message, vars);
    $("#alertTip").hidden = !tip; $("#alertTip").open = false;
    $("#alertTipText").innerHTML = tip ? bi(tip) : "";
    alertReturnFocus = emailIn;
    $("#alertBox").hidden = false;
    $("#alertOk").focus();
  }
  function closeAlert() {
    if ($("#alertBox").hidden) return;
    $("#alertBox").hidden = true;
    if (alertReturnFocus) alertReturnFocus.focus();
  }
  $("#alertOk").addEventListener("click", closeAlert);
  $("#alertBox").addEventListener("keydown", (e) => { if (e.key === "Escape") closeAlert(); });

  // ---------- inbox full: wait a few minutes before sending to the same address ----------
  let sendWaitTimer = null;
  const fmtTime = (sec) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  function stopSendWait() {
    clearInterval(sendWaitTimer);
    state.waitEmail = null; state.waitUntil = null;
    const btn = $("#sendOtp"); btn.disabled = false;
    btn.innerHTML = biInline("Send verification code");
  }
  function startSendWait(email, seconds) {
    state.waitEmail = email; state.waitUntil = Date.now() + seconds * 1000;
    const btn = $("#sendOtp");
    clearInterval(sendWaitTimer);
    const tick = () => {
      const left = Math.max(0, Math.ceil((state.waitUntil - Date.now()) / 1000));
      if (left === 0 || emailIn.value.trim().toLowerCase() !== state.waitEmail) { stopSendWait(); saveDraft(); return; }
      btn.disabled = true;
      btn.innerHTML = biInline("Try again in {time}", { time: fmtTime(left) });
    };
    tick();
    sendWaitTimer = setInterval(tick, 1000);
  }
  function inboxFullWait(email, seconds, message, tip) {
    const time = fmtTime(Math.max(1, seconds || 0));
    setError("email", "");
    const el = $('[data-err="email"]'); if (el) el.innerHTML = bi(message, { time });
    startSendWait(email, seconds || 0);
    saveDraft();
    showAlert(message, tip, { time });
  }
  function showCodeEntry(email, debugCode) {
    $("#otpEntry").hidden = false;
    $("#otpHint").innerHTML = bi("We sent a 6-digit code by email to {email}. Can't find it? Check your Spam or Junk folder.", { email }) +
      (debugCode ? ` <span>[dev mode: ${esc(debugCode)}]</span>` : "");
    $("#sendOtp").hidden = true;
  }
  $("#sendOtp").addEventListener("click", sendOtp);
  $("#resendOtp").addEventListener("click", sendOtp);
  $("#typoFix").addEventListener("click", (e) => {
    emailIn.value = e.target.dataset.email; typoBox.hidden = true; state.typoConfirmed = true; setError("email", "");
    saveDraft();
    if (sendAfterTypo) sendOtp(); else emailIn.focus();
  });
  $("#typoKeep").addEventListener("click", () => {
    typoBox.hidden = true; state.typoConfirmed = true;
    saveDraft();
    if (sendAfterTypo) sendOtp();
  });
  $("#verifyOtp").addEventListener("click", async () => {
    setError("email_otp", "");
    const code = en($("#email_otp").value).replace(/\D/g, "");
    if (code.length !== 6) { setError("email_otp", "Enter the 6-digit code."); return; }
    const btn = $("#verifyOtp"); btn.setAttribute("aria-busy", "true");
    try {
      const { ok, data } = await api("/api/registration/email/verify-otp/", { verification_id: state.verificationId, code });
      if (windowClosed(data)) return;
      if (!ok) { setError("email_otp", data.message || MSG.network); return; }
      state.verifiedEmail = emailIn.value.trim().toLowerCase();
      showVerified();
      saveDraft();
    } catch (_) { setError("email_otp", MSG.network); }
    finally { btn.removeAttribute("aria-busy"); }
  });
  function showVerified() {
    stopExpiry();
    $("#otpEntry").hidden = true; $("#sendOtp").hidden = true; $("#verifiedNote").hidden = false;
    updateSubmit();
    syncNext();
    if (state.step === 3 && !state.restoring) $("#next").focus();
  }
  // Step 3 has one next action at a time: send the code, verify it, then "Next step".
  function syncNext() {
    const waiting = state.step === 3 && !isVerified();
    $("#next").hidden = state.step === 4 || waiting;
    $("#verifyFirst").hidden = !waiting;
  }
  $("#email_otp").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#verifyOtp").click(); } });

  // ---------- submit ----------
  function updateSubmit() { $("#submit").disabled = !(isVerified() && $("#policy_consent").checked); }
  $("#policy_consent").addEventListener("change", () => { setError("policy_consent", ""); updateSubmit(); });

  form.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("input:not([type=checkbox])") && state.step < 4 && e.target.id !== "school_name"
        && e.target.id !== "email_otp") {
      e.preventDefault();
      // Step 3 before verifying: Enter sends the code (or goes to the code box once it's sent).
      if (state.step === 3 && !isVerified()) {
        if ($("#otpEntry").hidden) sendOtp(); else $("#email_otp").focus();
      } else $("#next").click();
    }
  });
  // keep the draft current for every plain field
  form.addEventListener("input", saveDraft);
  form.addEventListener("change", saveDraft);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!$("#policy_consent").checked) { setError("policy_consent", MSG.consent); return; }
    for (const n of [1, 2, 3]) if (!validateStep(n)) { showStep(n); validateStep(n); return; }
    const btn = $("#submit"); btn.disabled = true; btn.setAttribute("aria-busy", "true");
    const payload = {
      guardian_declaration: val("guardian_declaration"),
      student_name: val("student_name"), gender: val("gender"),
      guardian_name: val("guardian_name"), guardian_relation: val("guardian_relation"),
      guardian_relation_other: val("guardian_relation") === "other" ? val("guardian_relation_other") : "",
      district: val("district"), thana: val("thana"), school_name: val("school_name"),
      school_id: val("school_id") || null, current_class: val("current_class"),
      class_roll: en(val("class_roll")), student_id_sid: val("student_id_sid"), section: val("section"),
      heard_from: val("heard_from"),
      phone: normPhone(val("phone")), email: val("email").toLowerCase(),
      verification_id: state.verificationId, policy_consent: val("policy_consent"),
      photo_consent: val("photo_consent"), updates_opt_in: val("updates_opt_in"), website: val("website"),
    };
    try {
      const { ok, data } = await api("/api/registration/submit/", payload);
      if (ok) return showDone(data.summary);
      if (windowClosed(data)) { $("#formErr").innerHTML = bi(data.message); return; }
      if (data.errors) {
        let firstStep = null;
        for (const [field, msgs] of Object.entries(data.errors)) {
          const name = field === "verification_id" ? "email_otp" : field;
          setError(name, msgs[0]);
          const step = Number(Object.keys(STEP_FIELDS).find((k) => STEP_FIELDS[k].includes(name)));
          if (step && (firstStep === null || step < firstStep)) firstStep = step;
        }
        if (firstStep && firstStep !== 4) showStep(firstStep);
      } else {
        $("#formErr").innerHTML = bi(data.message || MSG.network);
        if (data.error === "email_not_verified") {
          state.verifiedEmail = null; $("#verifiedNote").hidden = true; $("#sendOtp").hidden = false; showStep(3);
        }
      }
    } catch (_) { $("#formErr").innerHTML = bi(MSG.network); }
    finally { btn.removeAttribute("aria-busy"); updateSubmit(); }
  });

  function showDone(s) {
    state.done = true;
    clearDraft();
    history.replaceState({ wsDone: true }, "", location.pathname);
    $("#reg").classList.add("is-done");
    $("#wsid").textContent = s.wikischolar_id;
    $("#doneEmail").textContent = s.email;
    $("#donePhone").textContent = s.phone;
    const rows = [
      ["Filled in by", s.filled_by],
      ["Name", s.student_name], ["Gender", s.gender], ["Guardian", s.guardian],
      ["District", s.district], ["Region", s.region || "—"], ["Thana / Upazila", s.thana],
      ["School", s.school + (s.school_pending ? " (being verified)" : "")], ["Class", s.current_class],
      ["Section", s.section || "—"], ["Class roll", s.class_roll || "—"], ["Student ID", s.student_id_sid || "—"],
      ["Mobile", s.phone], ["Heard about WikiScholar from", s.heard_from || "—"],
      ["Registered on", s.registered_on || "—"],
    ];
    $("#summary").innerHTML = rows.map(([k, v]) => `<dt>${bi(k)}</dt><dd>${esc(v)}</dd>`).join("");
    // The title becomes the PDF's file name when saved from the print dialog.
    document.title = `WikiScholar registration ${s.wikischolar_id}`;
    $("#printNote").textContent = `WikiScholar registration ${s.wikischolar_id} · ${location.host} · ${s.registered_on || ""}`;
    const done = $("#done"); done.hidden = false; done.focus();
    // Meta Pixel (only when WS_META_PIXEL_ID is set). No form data is sent with it.
    if (window.fbq) window.fbq("track", "CompleteRegistration");
  }

  $("#printDone").addEventListener("click", () => window.print());

  function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

  // ---------- start: load districts, then bring back any draft ----------
  async function restore(draft) {
    state.restoring = true;
    const f = draft.fields || {};
    ["guardian_declaration", "student_name", "gender", "guardian_name", "guardian_relation",
     "guardian_relation_other", "current_class", "class_roll", "student_id_sid", "section", "phone", "email",
     "heard_from", "policy_consent", "photo_consent", "updates_opt_in"].forEach((n) => setField(n, f[n]));
    syncRelation();
    if (f.guardian_relation === "other") setField("guardian_relation_other", f.guardian_relation_other);
    if (f.district && state.districts.has(String(f.district))) {
      districtSel.value = f.district;
      window.WSPicker?.sync(districtSel);
      await loadThanas();
      if (f.thana) {
        thanaSel.value = f.thana;
        window.WSPicker?.sync(thanaSel);
        if (thanaSel.value) {
          resetSchool(false);
          schoolIn.value = f.school_name || "";
          schoolId.value = f.school_id || "";
          if (schoolIn.value) setHint(schoolId.value ? MSG.schoolPicked : MSG.schoolNew);
        }
      }
    }
    state.typoConfirmed = !!draft.typoConfirmed;
    const draftEmail = (f.email || "").trim().toLowerCase();
    if (draft.verificationId && draft.verifiedEmail && draft.verifiedEmail === draftEmail) {
      state.verificationId = draft.verificationId; state.verifiedEmail = draft.verifiedEmail;
      showVerified();
    } else if (draft.verificationId && draft.sentEmail && draft.sentEmail === draftEmail
               && draft.codeExpiresAt > Date.now()) {
      // a code was sent but not entered yet (e.g. the student went to their email app to copy it)
      state.verificationId = draft.verificationId;
      state.sentEmail = draft.sentEmail; state.codeExpiresAt = draft.codeExpiresAt;
      state.codeSentAt = draft.codeSentAt || Date.now();
      showCodeEntry(draftEmail);
      startExpiry((draft.codeExpiresAt - Date.now()) / 60000);
      watchCodeEmail();
      $("#resendOtp").disabled = false;  // the resend wait may be over; the server rate-limits anyway
    }
    if (draft.waitEmail && draft.waitEmail === draftEmail && draft.waitUntil > Date.now()) {
      startSendWait(draft.waitEmail, (draft.waitUntil - Date.now()) / 1000);
    }
    state.restoring = false;
    // Reopen the furthest step that's still valid, never beyond the saved one.
    let step = 1;
    const target = Math.min(Math.max(Number(draft.step) || 1, 1), 4);
    while (step < target && validateStep(step)) step += 1;
    for (let k = 1; k <= step; k += 1) clearErrors(STEP_FIELDS[k]);
    return step;
  }

  (async () => {
    regionOut.innerHTML = bi("Shown after you choose a district");
    thanaSel.innerHTML = `<option value="">${esc(biText("Choose a district first"))}</option>`;
    districtSel.innerHTML = `<option value="">${esc(biText("Loading…"))}</option>`;
    schoolIn.placeholder = biText("Choose the thana / upazila first");
    $("#resendOtp").innerHTML = biInline("Send a new code");
    await loadDistricts();
    const draft = loadDraft();
    const step = draft ? await restore(draft) : 1;
    // Seed history so the browser's Back button walks steps 1..n before leaving the page.
    history.replaceState({ wsStep: 1 }, "", location.pathname);
    for (let k = 2; k <= step; k += 1) history.pushState({ wsStep: k }, "", `#step-${k}`);
    showStep(step, { push: false, focus: step > 1 });
  })();
})();
