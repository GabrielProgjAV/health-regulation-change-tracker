"""Second reading of a page, to notice text that the parser lost.

The parser reads pages with lxml. Once it lost more than half of an act on Windows without an
error (PR #39). Here the standard library's HTML reader, which shares no code with lxml, reads
the panel of the act, and its characters are compared with those of all the blocks: body,
notes and text to review. Spaces do not count.
"""

import re
from collections import Counter
from collections.abc import Iterable
from html.parser import HTMLParser

from hrct.models import Block

_NOT_TEXT = frozenset({"script", "style", "noscript"})
_SELECTOR_RE = re.compile(r"^(?P<tag>[a-z][a-z0-9]*)\.(?P<class>[\w-]+)$")


def text_difference(
    html: str, selectors: Iterable[str], blocks: Iterable[Block]
) -> tuple[int, int]:
    """Characters of the panel that are in no block, and characters only the blocks have.

    Characters are counted, not put in order: notes are cut out of their paragraph, so the
    blocks do not follow the exact order of the page.
    """
    expected = Counter(_without_spaces(panel_text(html, selectors)))
    found = Counter(_without_spaces("".join(block.text_original for block in blocks)))
    return (expected - found).total(), (found - expected).total()


def panel_text(html: str, selectors: Iterable[str]) -> str:
    """Text of the first element that matches a ``tag.class`` selector, tried in order."""
    for selector in selectors:
        reader = _PanelReader(selector)
        reader.feed(html)
        reader.close()
        if reader.found:
            return "".join(reader.text)
    return ""


def _without_spaces(text: str) -> str:
    return "".join(text.split())


class _PanelReader(HTMLParser):
    def __init__(self, selector: str) -> None:
        super().__init__(convert_charrefs=True)
        match = _SELECTOR_RE.match(selector)
        if match is None:
            raise ValueError(f"only 'tag.class' selectors can be checked, not {selector!r}")
        self._tag, self._class = match["tag"], match["class"]
        self._depth = 0  # open elements with the panel's tag, itself included
        self._skipping = 0
        self.found = False
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _NOT_TEXT:
            self._skipping += 1
        if tag != self._tag:
            return
        if self._depth:
            self._depth += 1
        elif not self.found and self._class in (dict(attrs).get("class") or "").split():
            self.found, self._depth = True, 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)  # in HTML "<div/>" opens a div

    def handle_endtag(self, tag: str) -> None:
        if tag in _NOT_TEXT and self._skipping:
            self._skipping -= 1
        if tag == self._tag and self._depth:
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._depth and not self._skipping:
            self.text.append(data)
