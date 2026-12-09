"""Cleaning rich text written on the dashboard (e.g. the registration window's messages).

Only a small set of tags and inline styles survive: what the dashboard's editor (static/js/richtext.js)
produces. Scripts, event attributes, images, frames, other styles and url(...) are removed."""
import re

import nh3

TAGS = {"p", "br", "span", "strong", "b", "em", "i", "u", "h2", "h3", "ul", "ol", "li", "blockquote", "a"}
STYLED = ("p", "h2", "h3", "li", "span")
ATTRIBUTES = {"a": {"href", "target"}, **{t: {"style"} for t in STYLED}}
FONT_SIZES = ("14px", "16px", "20px", "26px", "32px")
ALIGNS = ("left", "center", "right", "justify")
_COLOR = re.compile(r"^(#[0-9a-f]{3}|#[0-9a-f]{6}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\))$", re.I)
_STYLE = re.compile(r'style="([^"]*)"')


def _ok(prop, value):
    value = value.strip().lower()
    if prop == "text-align":
        return value in ALIGNS
    if prop == "font-size":
        return value in FONT_SIZES
    if prop in ("color", "background-color"):
        return bool(_COLOR.match(value))
    return False


def _filter_style(match):
    kept = []
    for decl in match.group(1).split(";"):
        if ":" not in decl:
            continue
        prop, value = (x.strip() for x in decl.split(":", 1))
        prop = prop.lower()
        if _ok(prop, value):
            kept.append(f"{prop}: {value.strip()}")
    return f'style="{"; ".join(kept)}"' if kept else ""


def clean(html):
    """Safe HTML for showing to the public."""
    out = nh3.clean(html or "", tags=TAGS, attributes=ATTRIBUTES, url_schemes={"http", "https", "mailto"},
                    link_rel="noopener noreferrer",
                    filter_style_properties={"text-align", "font-size", "color", "background-color"})
    out = _STYLE.sub(_filter_style, out)
    out = re.sub(r"\s+>", ">", out)
    return out.strip()
