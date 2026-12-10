// Exam → Messages: recount recipients when the group, channel or opt-in box changes, and keep what
// was typed across that reload.
(() => {
  const f = document.getElementById("examMessage");
  if (!f) return;
  const body = document.getElementById("id_body");
  const sync = () => {
    const sms = f.channel.value === "sms";
    document.getElementById("subjectRow").hidden = sms;
    document.getElementById("optRow").hidden = sms;
    document.getElementById("optHint").hidden = sms;
    document.getElementById("topRow").hidden = f.group.value !== "top";
    const unicode = /[^\x00-\x7F]/.test(body.value);
    const per = unicode ? 70 : 160;
    const c = document.getElementById("smsCount");
    c.hidden = !sms;
    c.textContent = `${body.value.length} characters, about ${Math.max(1, Math.ceil(body.value.length / per))} SMS part(s) each` +
      `${unicode ? " (Bangla uses 70 characters per part)" : ""}. Names and exam words change the length a little.`;
  };
  const DRAFT = "ws_exam_message_draft:" + f.dataset.url;
  const fields = ["name", "subject", "body"].map((n) => f.elements[n]).filter(Boolean);
  try {
    const saved = JSON.parse(sessionStorage.getItem(DRAFT) || "{}");
    fields.forEach((el) => { if (!el.value && saved[el.name]) el.value = saved[el.name]; });
  } catch (_) { /* storage unavailable */ }
  const keep = () => {
    try { sessionStorage.setItem(DRAFT, JSON.stringify(Object.fromEntries(fields.map((el) => [el.name, el.value])))); }
    catch (_) { /* storage unavailable */ }
  };
  f.addEventListener("input", () => { sync(); keep(); });
  f.addEventListener("submit", () => { try { sessionStorage.removeItem(DRAFT); } catch (_) { /* ignore */ } });
  f.querySelectorAll("[data-reload]").forEach((el) => el.addEventListener("change", () => {
    keep();
    const u = new URL(f.dataset.url, location.origin);
    u.searchParams.set("group", f.group.value);
    if (f.group.value === "top") u.searchParams.set("top", f.elements.top.value || "10");
    u.searchParams.set("channel", f.channel.value);
    u.searchParams.set("opted_in_only", f.opted_in_only.checked ? "1" : "0");
    location.href = u.toString();
  }));
  sync();
})();
