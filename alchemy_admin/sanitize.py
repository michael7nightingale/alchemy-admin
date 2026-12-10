"""Allow-list sanitizer for rich text produced by the editor."""

import re
from html import escape
from html.parser import HTMLParser

TAGS = {"a", "blockquote", "br", "del", "div", "em", "h1", "h2", "h3", "li", "ol", "p", "pre", "strong", "ul"}
DROP_CONTENT = {"script", "style", "iframe", "object", "template", "noscript"}
SAFE_URL = re.compile(r"^(https?:|mailto:|tel:|/|#)", re.I)


class _Cleaner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in DROP_CONTENT:
            self.skip += 1
        if self.skip or tag not in TAGS:
            return
        extra = ""
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            if SAFE_URL.match(href):
                extra = f' href="{escape(href)}" rel="noopener noreferrer"'
        self.out.append(f"<{tag}{extra}>")
        if tag != "br":
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in self.stack:
            return
        while self.stack:
            top = self.stack.pop()
            self.out.append(f"</{top}>")
            if top == tag:
                break

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(escape(data, quote=False))


def sanitize_html(value: str) -> str:
    cleaner = _Cleaner()
    cleaner.feed(value)
    cleaner.close()
    return "".join(cleaner.out) + "".join(f"</{t}>" for t in reversed(cleaner.stack))


def strip_tags(value: str) -> str:
    return " ".join(re.sub(r"<[^>]*>", " ", value).split())
