"""HTML -> list of Blocks, keeping the normative body apart from editorial notes.

===============================================================================
TODO(real-html): THIS PARSER IS WRITTEN AGAINST SYNTHETIC FIXTURES ONLY
(tests/fixtures/*.html). The real structure of the Supersalud normograma pages is
NOT known yet. Before trusting any output, inspect 5-8 real pages and confirm:

  1. Title: where the act title lives (an <h1>? a table cell? only <title>?).
     -> ParseConfig.title_selectors
  2. Container: which element wraps the normative text, so menus, headers and
     footers stay out. -> ParseConfig.container_selectors
  3. Article headings: plain text "ARTÍCULO 23.", <a name="23"> anchors, ids, bold
     tags...; whether spelled-out ordinals ("ARTÍCULO PRIMERO") or
     "ARTÍCULO TRANSITORIO" occur. -> ARTICLE_RE
  4. Editorial notes: CSS class? wrapper <div>? angle brackets "<...>" in plain
     text? a "Notas de Vigencia" heading? -> ParseConfig.note_selectors.
     Notes that are NOT marked up (plain text) are currently NOT detected and
     would leak into BODY: this is the most important thing to check.
  5. Quoted text of other acts ("..., el cual quedará así: ARTÍCULO 5. ..."):
     quoted headings must not be taken as this act's articles. Today a repeated
     heading only produces a warning and a "-dupN" unit.
  6. Annexes (anexos técnicos): same page, linked PDFs, tables?
  7. Closing formulas ("PUBLÍQUESE Y CÚMPLASE", signatures) currently stick to
     the last article.
  8. Page encoding (meta charset) and whether every page ends with </html>.
===============================================================================
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field

from bs4 import (
    BeautifulSoup,
    Comment,
    Declaration,
    Doctype,
    NavigableString,
    PageElement,
    ProcessingInstruction,
    Tag,
)

from hrct.models import Block, BlockKind, UnitRef, short_act_id
from hrct.normalize import normalize_text

BLOCK_TAGS = frozenset(
    {
        "address", "article", "blockquote", "center", "dd", "div", "dl", "dt",
        "h1", "h2", "h3", "h4", "h5", "h6", "li", "main", "ol", "p", "pre",
        "section", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)  # fmt: skip
_NON_TEXT = (Comment, Declaration, Doctype, ProcessingInstruction)


@dataclass(frozen=True)
class ParseConfig:
    """Selectors that adapt the parser to a page layout. Defaults match the fixtures."""

    title_selectors: tuple[str, ...] = ("h1.titulo-acto", "h1")
    container_selectors: tuple[str, ...] = ("#contenido",)
    note_selectors: tuple[str, ...] = (".nota-editorial", ".nota-vigencia")
    skip_tags: frozenset[str] = frozenset(
        {"script", "style", "noscript", "nav", "header", "footer", "form", "button", "iframe"}
    )


DEFAULT_CONFIG = ParseConfig()

# "ARTÍCULO 23." / "ARTÍCULO 1o." / "Artículo 5A." / "ARTÍCULO 2º". Requires an ordinal
# mark or punctuation after the number, so "Artículo 5 de la Resolución..." is not a heading.
# The letter suffix excludes "O" so "ARTÍCULO 1O." reads as article 1.
ARTICLE_RE = re.compile(
    r"^(?i:art[íi]culo)\s+(?P<num>\d+)(?:-?(?P<letter>[A-NP-Z])\b)?\s*(?:[ºo°]\.?|[.:])"
)
# "PARÁGRAFO." / "PARÁGRAFO 1o." / "PARÁGRAFO TRANSITORIO."
PARAGRAPH_RE = re.compile(r"^(?i:par[áa]grafo)(?:\s+(?P<label>\d+|[^\W\d_]+))?\s*(?:[ºo°]\.?|[.:])")
# "1. ..." / "2.1. ..." / "3) ..."
NUMERAL_RE = re.compile(r"^(?P<num>\d+(?:\.\d+)*)\s*[.)]\s")
# "a) ..." / "ñ) ..."
LITERAL_RE = re.compile(r"^(?P<lit>[a-zñ]{1,2})\)\s")


@dataclass
class ParseResult:
    act_id: str
    title: str | None
    blocks: list[Block]
    warnings: list[str] = field(default_factory=list)

    @property
    def body_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.kind is BlockKind.BODY]

    @property
    def note_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.kind is BlockKind.EDITORIAL_NOTE]

    @property
    def article_count(self) -> int:
        return len({b.unit.article for b in self.body_blocks if b.unit.article})

    @property
    def body_text_length(self) -> int:
        return sum(len(b.text_normalized) for b in self.body_blocks)


def parse_html(html: str | bytes, act_id: str, config: ParseConfig = DEFAULT_CONFIG) -> ParseResult:
    """Split a page into BODY and EDITORIAL_NOTE blocks with stable ids.

    Block ids depend only on the document structure (unit path + position inside the
    unit), never on the text, so re-parsing the same page yields the same ids.
    """
    soup = BeautifulSoup(html, "lxml")
    warnings: list[str] = []
    title = find_title(soup, config)

    container = _find_container(soup, config)
    if container is None:
        warnings.append(
            f"no element matched container selectors {config.container_selectors}; using <body>"
        )
        container = soup.body or soup

    note_ids = {id(tag) for sel in config.note_selectors for tag in container.select(sel)}
    tracker = _UnitTracker(act_short=short_act_id(act_id), warnings=warnings)
    blocks: list[Block] = []
    pending_anchor: str | None = None

    for run in _iter_runs(container, config, note_ids):
        body_text, note_texts, anchors = _split_run(run, config, note_ids)
        anchor = pending_anchor or (anchors[0] if anchors else None)
        emitted = False

        if normalize_text(body_text):
            tracker.observe_body(normalize_text(body_text))
            blocks.append(
                tracker.make_block(act_id, BlockKind.BODY, body_text, anchor, len(blocks))
            )
            anchor, emitted = None, True
        for note_text in note_texts:
            if normalize_text(note_text):
                blocks.append(
                    tracker.make_block(
                        act_id, BlockKind.EDITORIAL_NOTE, note_text, anchor, len(blocks)
                    )
                )
                anchor, emitted = None, True

        pending_anchor = None if emitted else anchor

    return ParseResult(act_id=act_id, title=title, blocks=blocks, warnings=warnings)


def find_title(soup: BeautifulSoup, config: ParseConfig = DEFAULT_CONFIG) -> str | None:
    """First non-empty match of the title selectors, falling back to <title>."""
    for selector in config.title_selectors:
        element = soup.select_one(selector)
        if element is not None and (text := normalize_text(element.get_text(" "))):
            return text
    if soup.title is not None and (text := normalize_text(soup.title.get_text(" "))):
        return text
    return None


# ----------------------------------------------------------------------- internals


def _find_container(soup: BeautifulSoup, config: ParseConfig) -> Tag | None:
    for selector in config.container_selectors:
        element = soup.select_one(selector)
        if element is not None:
            return element
    return None


def _contains_block(tag: Tag) -> bool:
    return any(isinstance(d, Tag) and d.name in BLOCK_TAGS for d in tag.descendants)


def _iter_runs(node: Tag, config: ParseConfig, note_ids: set[int]) -> Iterator[list[PageElement]]:
    """Yield "runs": groups of sibling nodes that form one paragraph of text.

    A leaf block element (no block descendants) is one run. Loose inline content
    between blocks is grouped into one run. Block-level notes are runs of their own.
    """
    run: list[PageElement] = []
    for child in node.children:
        if isinstance(child, _NON_TEXT):
            continue
        if isinstance(child, NavigableString):
            run.append(child)
            continue
        if not isinstance(child, Tag) or child.name in config.skip_tags:
            continue
        if child.name in BLOCK_TAGS or _contains_block(child):
            if run:
                yield run
                run = []
            if id(child) in note_ids or not _contains_block(child):
                yield [child]
            else:
                yield from _iter_runs(child, config, note_ids)
        else:
            run.append(child)
    if run:
        yield run


def _split_run(
    run: list[PageElement], config: ParseConfig, note_ids: set[int]
) -> tuple[str, list[str], list[str]]:
    """Return (body text, note texts, anchors) of a run. Notes are cut out of the body."""
    body: list[str] = []
    notes: list[str] = []
    anchors: list[str] = []

    def visit(node: PageElement) -> None:
        if isinstance(node, _NON_TEXT):
            return
        if isinstance(node, NavigableString):
            body.append(str(node))
            return
        if not isinstance(node, Tag) or node.name in config.skip_tags:
            return
        if id(node) in note_ids:
            notes.append(_plain_text(node, config))
            return
        if node.name == "br":
            body.append("\n")
            return
        if node.name == "a" and (name := node.get("name") or node.get("id")):
            anchors.append(str(name))
        for child in node.children:
            visit(child)

    for node in run:
        visit(node)
    return "".join(body), notes, anchors


def _plain_text(node: Tag, config: ParseConfig) -> str:
    parts: list[str] = []

    def visit(n: PageElement) -> None:
        if isinstance(n, _NON_TEXT):
            return
        if isinstance(n, NavigableString):
            parts.append(str(n))
            return
        if not isinstance(n, Tag) or n.name in config.skip_tags:
            return
        if n.name == "br":
            parts.append("\n")
            return
        for child in n.children:
            visit(child)
        if n.name in BLOCK_TAGS:
            parts.append("\n")

    visit(node)
    return "".join(parts)


def _label(text: str) -> str:
    """ASCII, lowercase unit label. 'ñ' becomes 'nn' so it cannot collide with 'n'."""
    text = text.lower().replace("ñ", "nn")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@dataclass
class _UnitTracker:
    """Follows the current unit (article/parágrafo/numeral/literal) while reading blocks."""

    act_short: str
    warnings: list[str]
    article: str | None = None
    paragraph: str | None = None
    numeral: str | None = None
    literal: str | None = None
    seen_articles: dict[str, int] = field(default_factory=dict)
    counters: dict[tuple[str, BlockKind], int] = field(default_factory=dict)

    def observe_body(self, text: str) -> None:
        if match := ARTICLE_RE.match(text):
            label = match["num"] + _label(match["letter"] or "")
            count = self.seen_articles.get(label, 0) + 1
            self.seen_articles[label] = count
            if count > 1:
                self.warnings.append(
                    f"article heading {label!r} seen {count} times (quoted text from another "
                    f"act?); using unit 'art-{label}-dup{count}'"
                )
                label = f"{label}-dup{count}"
            self.article, self.paragraph, self.numeral, self.literal = label, None, None, None
            return
        if self.article is None:
            return  # preamble: no units before the first article
        if match := PARAGRAPH_RE.match(text):
            self.paragraph = _label(match["label"]) if match["label"] else "unnumbered"
            self.numeral = self.literal = None
        elif match := NUMERAL_RE.match(text):
            self.numeral, self.literal = match["num"], None
        elif match := LITERAL_RE.match(text):
            self.literal = _label(match["lit"])

    def unit(self) -> UnitRef:
        return UnitRef(
            article=self.article,
            paragraph=self.paragraph,
            numeral=self.numeral,
            literal=self.literal,
        )

    def make_block(
        self, act_id: str, kind: BlockKind, text: str, anchor: str | None, seq: int
    ) -> Block:
        unit = self.unit()
        path = unit.path() or "preamble"
        key = (path, kind)
        self.counters[key] = self.counters.get(key, 0) + 1
        prefix = "p" if kind is BlockKind.BODY else "n"
        return Block(
            block_id=f"{self.act_short}/{path}/{prefix}-{self.counters[key]}",
            act_id=act_id,
            unit=unit,
            kind=kind,
            seq=seq,
            anchor=anchor,
            text_original=text,
            text_normalized=normalize_text(text),
        )
