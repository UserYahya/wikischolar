// A small rich-text editor for dashboard messages (e.g. the registration window's messages).
// Turns every <textarea data-richtext> into an editable area with a toolbar. The textarea stays the
// field that is submitted; the server cleans the HTML (apps/core/richtext.py keeps only what this
// toolbar makes: bold/italic/underline, headings, lists, alignment, the preset font sizes, colours,
// highlights and links).
(function () {
  "use strict";
  const SIZES = [["Small", "14px"], ["Normal", "16px"], ["Large", "20px"], ["Extra large", "26px"], ["Huge", "32px"]];
  const COLOURS = ["#1C2521", "#56635C", "#0A6B4B", "#084D37", "#1A5FB4", "#6B3FA0",
                   "#C01C28", "#E66100", "#B5835A", "#E9A21B", "#26A269", "#FFFFFF"];
  const HIGHLIGHTS = ["#FFF3A3", "#FCF1DA", "#E3F0E9", "#D6F5DF", "#DCEBFF", "#EFE0FF", "#FFE0E6", "#EEEEEE"];
  const BLOCKS = "p,h2,h3,li,blockquote";

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    kids.forEach((c) => e.append(c));
    return e;
  }

  function setup(textarea) {
    const editor = el("div", { class: "rt-editor rich-text", contenteditable: "true", role: "textbox",
                               "aria-multiline": "true", "aria-label": textarea.labels[0] ? textarea.labels[0].textContent : "Message" });
    editor.innerHTML = textarea.value || "<p><br></p>";
    let saved = null;  // the selection, kept while a menu or the link box has focus

    const sync = () => { textarea.value = editor.innerHTML.replace(/<p><br><\/p>$/, "").trim(); };
    const remember = () => {
      const sel = window.getSelection();
      if (sel.rangeCount && editor.contains(sel.anchorNode)) saved = sel.getRangeAt(0).cloneRange();
    };
    const restore = () => {
      editor.focus();
      if (saved) { const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(saved); }
    };
    const exec = (cmd, value = null, css = false) => {
      restore();
      document.execCommand("styleWithCSS", false, css);
      document.execCommand(cmd, false, value);
      remember(); sync();
    };

    // Wrap the selection in <span style="prop: value"> (used for font size: execCommand would make <font>)
    function wrap(prop, value) {
      restore();
      const sel = window.getSelection();
      if (!sel.rangeCount || sel.isCollapsed) return;
      const range = sel.getRangeAt(0);
      const frag = range.extractContents();
      frag.querySelectorAll("span").forEach((s) => { s.style.removeProperty(prop); if (!s.getAttribute("style")) s.replaceWith(...s.childNodes); });
      const span = el("span");
      span.style.setProperty(prop, value);
      span.append(frag);
      range.insertNode(span);
      sel.removeAllRanges();
      const r = document.createRange(); r.selectNodeContents(span); sel.addRange(r);
      remember(); sync();
    }

    // Alignment applies to the whole paragraphs, headings or list items the selection touches.
    function align(value) {
      restore();
      const sel = window.getSelection();
      if (!sel.rangeCount) return;
      const range = sel.getRangeAt(0);
      let blocks = [...editor.querySelectorAll(BLOCKS)].filter((b) => range.intersectsNode(b));
      if (!blocks.length) {  // bare text: put it in a paragraph first
        document.execCommand("formatBlock", false, "p");
        blocks = [...editor.querySelectorAll(BLOCKS)].filter((b) => sel.rangeCount && sel.getRangeAt(0).intersectsNode(b));
      }
      blocks.forEach((b) => { if (value === "left") b.style.removeProperty("text-align"); else b.style.textAlign = value; if (!b.getAttribute("style")) b.removeAttribute("style"); });
      remember(); sync();
    }

    function menu(label, title, build) {
      const box = el("details", { class: "rt-menu" }, el("summary", { title, "aria-label": title }, label));
      const panel = el("div", { class: "rt-panel" });
      build(panel, () => { box.open = false; });
      box.append(panel);
      box.addEventListener("toggle", () => { if (box.open) remember(); });
      return box;
    }
    function swatches(panel, list, onPick, close, extra) {
      const grid = el("div", { class: "rt-swatches" });
      list.forEach((c) => grid.append(el("button", { type: "button", class: "rt-swatch", style: `background:${c}`, title: c,
                                                      "aria-label": c, onclick: () => { onPick(c); close(); } })));
      panel.append(grid);
      if (extra) panel.append(extra);
      const custom = el("input", { type: "color", "aria-label": "Custom colour" });
      custom.addEventListener("change", () => { onPick(custom.value); close(); });
      panel.append(el("label", { class: "rt-custom" }, "Custom: ", custom));
    }

    const button = (label, title, fn, cls = "") => el("button", { type: "button", class: `rt-btn ${cls}`, title, "aria-label": title,
                                                                    onclick: fn }, label);

    // the link box (no browser pop-up)
    const linkInput = el("input", { type: "url", placeholder: "https://… or mailto:…", "aria-label": "Link address" });
    const linkBox = el("div", { class: "rt-linkbox", hidden: "" }, linkInput,
      button("Add link", "Add link", () => {
        const url = linkInput.value.trim();
        if (/^(https?:\/\/|mailto:)/i.test(url)) exec("createLink", url);
        linkBox.hidden = true;
      }),
      button("Remove link", "Remove link", () => { exec("unlink"); linkBox.hidden = true; }),
      button("Cancel", "Cancel", () => { linkBox.hidden = true; restore(); }));

    const toolbar = el("div", { class: "rt-toolbar", role: "toolbar", "aria-label": "Formatting" },
      el("span", { class: "rt-group" },
        button("B", "Bold", () => exec("bold"), "rt-b"),
        button("I", "Italic", () => exec("italic"), "rt-i"),
        button("U", "Underline", () => exec("underline"), "rt-u")),
      el("span", { class: "rt-group" },
        button("H", "Heading", () => exec("formatBlock", "h2")),
        button("h", "Subheading", () => exec("formatBlock", "h3")),
        button("¶", "Normal text", () => exec("formatBlock", "p"))),
      el("span", { class: "rt-group" },
        button("•", "Bullet list", () => exec("insertUnorderedList")),
        button("1.", "Numbered list", () => exec("insertOrderedList"))),
      el("span", { class: "rt-group" },
        button("⯇", "Align left", () => align("left")),
        button("≡", "Align centre", () => align("center")),
        button("⯈", "Align right", () => align("right")),
        button("☰", "Justify", () => align("justify"))),
      el("span", { class: "rt-group" },
        menu("Size ▾", "Font size", (panel, close) => SIZES.forEach(([name, px]) =>
          panel.append(el("button", { type: "button", class: "rt-size", style: `font-size:${px}`,
                                      onclick: () => { wrap("font-size", px); close(); } }, name)))),
        menu(el("span", { class: "rt-colour-icon" }, "A"), "Font colour", (panel, close) =>
          swatches(panel, COLOURS, (c) => exec("foreColor", c, true), close)),
        menu(el("span", { class: "rt-highlight-icon" }, "ab"), "Highlight colour", (panel, close) =>
          swatches(panel, HIGHLIGHTS, (c) => exec("hiliteColor", c, true), close,
                   el("button", { type: "button", class: "rt-btn rt-wide", onclick: () => { exec("hiliteColor", "transparent", true); close(); } }, "No highlight")))),
      el("span", { class: "rt-group" },
        button("🔗", "Link", () => { remember(); linkBox.hidden = false; linkInput.value = ""; linkInput.focus(); }),
        button("⌫", "Clear formatting", () => { exec("removeFormat"); exec("unlink"); }),
        button("↶", "Undo", () => exec("undo")),
        button("↷", "Redo", () => exec("redo"))));

    // keep the selection when the toolbar is clicked
    toolbar.addEventListener("mousedown", (e) => { if (e.target.closest("button,summary") && !e.target.closest(".rt-linkbox")) e.preventDefault(); });
    editor.addEventListener("keyup", remember);
    editor.addEventListener("mouseup", remember);
    editor.addEventListener("input", sync);
    editor.addEventListener("blur", sync);
    // pasted text comes in plain, so other sites' styles don't come along
    editor.addEventListener("paste", (e) => {
      e.preventDefault();
      document.execCommand("insertText", false, (e.clipboardData || window.clipboardData).getData("text/plain"));
    });
    document.execCommand("defaultParagraphSeparator", false, "p");
    textarea.form && textarea.form.addEventListener("submit", sync);
    textarea.form && textarea.form.addEventListener("click", (e) => { if (e.target.closest("[formaction]")) sync(); });

    textarea.hidden = true;
    textarea.after(el("div", { class: "rt" }, toolbar, linkBox, editor));
  }

  document.querySelectorAll("textarea[data-richtext]").forEach(setup);
})();
