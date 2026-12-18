"""Allowlist HTML sanitizer for article bodies (stdlib only).

Authors write rich HTML in the dashboard editor; readers must only ever
receive safe markup. Everything outside the allowlist — scripts, styles,
event handlers, unsafe URLs — is stripped rather than escaped into view.
"""

import html
import re
from html.parser import HTMLParser

ALLOWED_TAGS = {
    "p", "h2", "h3", "h4", "blockquote", "ul", "ol", "li", "strong", "em",
    "b", "i", "a", "img", "table", "thead", "tbody", "tr", "th", "td",
    "br", "hr", "code", "pre", "span", "div", "figure", "figcaption",
}
VOID_TAGS = {"br", "hr", "img"}
DROP_CONTENT_TAGS = {
    "script", "style", "iframe", "object", "embed", "form", "input",
    "button", "textarea", "select", "title", "head",
}
ALLOWED_ATTRS = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title", "width", "height"},
    "td": {"colspan"},
    "th": {"colspan"},
}
# Reading direction is meaningful inside articles (Arabic passages), so a
# CMS-authored dir attribute survives on block elements.
DIR_TAGS = {"p", "div", "blockquote", "li", "h2", "h3", "h4", "td", "th"}


def _safe_url(value, *, allow_mailto=False):
    value = (value or "").strip()
    if not value:
        return ""
    lowered = value.lower()
    if lowered.startswith(("http://", "https://", "/", "#")):
        return value
    if allow_mailto and lowered.startswith("mailto:"):
        return value
    return ""


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.skip_depth:
            if tag in DROP_CONTENT_TAGS:
                self.skip_depth += 1
            return
        if tag in DROP_CONTENT_TAGS:
            self.skip_depth = 1
            return
        if tag not in ALLOWED_TAGS:
            return
        allowed = set(ALLOWED_ATTRS.get(tag, set()))
        if tag in DIR_TAGS:
            allowed.add("dir")
        clean_attrs = []
        for name, value in attrs:
            name = name.lower()
            if name not in allowed:
                continue
            value = value or ""
            if name == "href" and not _safe_url(value, allow_mailto=True):
                continue
            if name == "src" and not _safe_url(value):
                continue
            if name == "dir" and value.lower() not in ("ltr", "rtl", "auto"):
                continue
            clean_attrs.append(f'{name}="{html.escape(value, quote=True)}"')
        attr_text = (" " + " ".join(clean_attrs)) if clean_attrs else ""
        if tag in VOID_TAGS:
            self.out.append(f"<{tag}{attr_text}>")
        else:
            self.out.append(f"<{tag}{attr_text}>")
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_depth:
            if tag in DROP_CONTENT_TAGS:
                self.skip_depth -= 1
            return
        if tag in VOID_TAGS or tag not in ALLOWED_TAGS:
            return
        if tag in self.stack:
            while self.stack:
                open_tag = self.stack.pop()
                self.out.append(f"</{open_tag}>")
                if open_tag == tag:
                    break

    def handle_data(self, data):
        if not self.skip_depth:
            self.out.append(html.escape(data, quote=False))

    def close_open_tags(self):
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


_BLOCK_START = re.compile(
    r"^\s*<(p|h2|h3|h4|blockquote|ul|ol|table|figure|pre|hr|div|section)[\s>]",
    re.IGNORECASE,
)


def paragraphize(html_text):
    """Wrap bare text blocks in ``<p>`` so articles read as authored.

    Authors often type plain paragraphs separated by blank lines. Browsers
    collapse the newlines, rendering one wall of text. Chunks that already
    start with a block element are left alone; single line breaks inside a
    paragraph become ``<br>``.
    """
    if not html_text:
        return ""
    out = []
    for chunk in re.split(r"\n\s*\n", html_text):
        chunk = chunk.strip()
        if not chunk:
            continue
        if _BLOCK_START.match(chunk):
            out.append(chunk)
        else:
            out.append("<p>" + chunk.replace("\n", "<br>") + "</p>")
    return "\n".join(out)


def sanitize_html(html_text):
    """Return ``html_text`` reduced to the reading-safe allowlist."""
    if not html_text:
        return ""
    parser = _Sanitizer()
    parser.feed(paragraphize(html_text))
    parser.close()
    return parser.close_open_tags()
