"""HTML -> blocks: BODY, EDITORIAL_NOTE and NEEDS_REVIEW.

Based on the structure of the 2 real normogram pages inspected on 2026-12-24 (issue #3):

- The act is inside ``div.panel-documento``; menus and footer are outside.
- Every article, chapter and annex heading carries ``<a class="bookmarkaj" name="...">``.
  On pages with these anchors they decide the unit, and are compared with the heading text.
- Editorial notes are plain text between ``<`` and ``>``, inside the same paragraph as the
  body. Bold is not a reliable sign, and some notes are never closed.
- "Notas de Vigencia", "Legislación Anterior" and "Concordancias" boxes are empty in the
  HTML (JavaScript fills them), so their content is not available here.

TODO(real-html), not seen in those 2 pages:

- Quoted articles of other acts ("quedará así: ARTÍCULO 5. ..."). On a page with anchors, a
  heading without its anchor does not open a unit: it is reported as a mismatch.
- Spelled-out headings ("ARTÍCULO PRIMERO"): reported as a mismatch as well.
- Long acts split over several pages.
- Text of an article as amended by another act is not told apart from the original text.
- Unnumbered paragraphs after a list stay in the last numeral/literal: the HTML does not
  say whether they belong to it.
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

from hrct.models import BLOCK_ID_PREFIX, Block, BlockKind, UnitRef, short_act_id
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
    """Selectors that adapt the parser to a page layout. Defaults match the normogram."""

    title_selectors: tuple[str, ...] = ("h1.titulo-documento", "h1")
    container_selectors: tuple[str, ...] = ("div.panel-documento",)
    # Label and box of "Notas de Vigencia", "Legislación Anterior", "Concordancias"...
    note_selectors: tuple[str, ...] = ('a[class*="caja_vja"]', 'table[class*="caja_vja"]')
    unit_anchor_selector: str = "a.bookmarkaj[name]"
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
# "a) ..." / "ñ) ..." / "a. ..." (with a period only one letter, so "no. 5" is not a literal)
LITERAL_RE = re.compile(r"^(?P<lit>[a-zñ]{1,2}(?=\))|[a-zñ](?=\.))[.)]\s")
# "CAPÍTULO 1." / "CAPÍTULO II", alone in its paragraph
CHAPTER_RE = re.compile(r"^(?i:cap[íi]tulo)\s+(?P<label>\w+)\.?$")
# "ANEXO" / "ANEXO 1." / "ANEXO TÉCNICO 2.", alone in its paragraph
ANNEX_RE = re.compile(r"^(?i:anexo)(?:\s+(?i:t[ée]cnico))?(?:\s+(?P<label>\w+))?\.?$")
# "PUBLÍQUESE Y CÚMPLASE." / "Publíquese, comuníquese y cúmplase."
CLOSING_RE = re.compile(
    r"^(?:(?:publ[íi]quese|comun[íi]quese|notif[íi]quese|c[úu]mplase)(?:\s*,\s*|\s+y\s+|\s*\.?$))+$",
    re.IGNORECASE,
)

# Openings of inline "<...>" notes that we recognise. Anything else goes to NEEDS_REVIEW.
KNOWN_NOTE_RE = re.compile(
    r"<\s*(?:notas?\s+de\s+vigencia\b|consultar\b"
    r"|(?:resoluci[óo]n|decreto|ley|circular|anexo|cap[íi]tulo|art[íi]culo|par[áa]grafo"
    r"|inciso|numeral|literal)\s+(?:derogad|modificad|sustituid|adicionad|publicad)[oa]s?\b)",
    re.IGNORECASE,
)
_PDF_LINK_RE = re.compile(r"^https?://\S+\.pdf\s*>?$", re.IGNORECASE)
_ARTICLE_ANCHOR_RE = re.compile(r"^\d+(?:-?[A-Za-z])?$")
_CHAPTER_ANCHOR_RE = re.compile(r"^cap[íi]tulo\s+(?P<label>.+)$", re.IGNORECASE)
_ANNEX_ANCHOR_RE = re.compile(r"^anexo(?:\s+(?P<label>.+))?$", re.IGNORECASE)


@dataclass
class ParseResult:
    act_id: str
    title: str | None
    blocks: list[Block]
    warnings: list[str] = field(default_factory=list)
    container_found: bool = True
    article_labels: list[str] = field(default_factory=list)  # headings, in document order
    heading_mismatches: list[str] = field(default_factory=list)  # anchor vs heading text

    @property
    def body_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.kind is BlockKind.BODY]

    @property
    def note_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.kind is BlockKind.EDITORIAL_NOTE]

    @property
    def review_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.kind is BlockKind.NEEDS_REVIEW]

    @property
    def article_count(self) -> int:
        return len({b.unit.article for b in self.body_blocks if b.unit.article})

    @property
    def body_text_length(self) -> int:
        return sum(len(b.text_normalized) for b in self.body_blocks)


def parse_html(html: str | bytes, act_id: str, config: ParseConfig = DEFAULT_CONFIG) -> ParseResult:
    """Split a page into BODY, EDITORIAL_NOTE and NEEDS_REVIEW blocks with stable ids.

    Block ids depend only on the document structure (unit path + position inside the
    unit), never on the text, so re-parsing the same page yields the same ids.
    """
    soup = BeautifulSoup(html, "lxml")
    warnings: list[str] = []
    title = find_title(soup, config)

    container = _find_container(soup, config)
    container_found = container is not None
    if container is None:
        warnings.append(
            f"no element matched container selectors {config.container_selectors}; using <body>"
        )
        container = soup.body or soup

    note_tags = [tag for sel in config.note_selectors for tag in container.select(sel)]
    note_ids = {id(tag) for tag in note_tags}
    unit_anchor_ids = {id(tag) for tag in container.select(config.unit_anchor_selector)}
    tracker = _UnitTracker(
        act_short=short_act_id(act_id), warnings=warnings, anchored=bool(unit_anchor_ids)
    )
    blocks: list[Block] = []
    pending_anchor: str | None = None
    pending_unit_anchors: list[str] = []
    unclosed: BlockKind | None = None  # kind of the unclosed note that ended the last paragraph

    for nodes in _iter_runs(container, config, note_ids):
        run = _split_run(nodes, config, note_ids, unit_anchor_ids)
        anchor = pending_anchor or (run.anchors[0] if run.anchors else None)
        pending_unit_anchors += run.unit_anchors
        emitted = False

        if unclosed and _PDF_LINK_RE.match(normalize_text(run.body)):
            body_text, inline = "", [(unclosed, run.body)]  # link that belongs to that note
            still_unclosed = None
        else:
            body_text, inline, still_unclosed = _split_inline_notes(run.body, warnings)
        if normalize_text(run.body):
            unclosed = still_unclosed

        if normalize_text(body_text):
            tracker.observe_body(normalize_text(body_text), pending_unit_anchors)
            pending_unit_anchors = []
            blocks.append(
                tracker.make_block(act_id, BlockKind.BODY, body_text, anchor, len(blocks))
            )
            anchor, emitted = None, True
        for kind, text in [*inline, *((BlockKind.EDITORIAL_NOTE, n) for n in run.notes)]:
            if normalize_text(text):
                blocks.append(tracker.make_block(act_id, kind, text, anchor, len(blocks)))
                anchor, emitted = None, True

        pending_anchor = None if emitted else anchor

    empty_boxes = sum(t.name == "table" and not t.get_text(strip=True) for t in note_tags)
    if empty_boxes:
        warnings.append(
            f"{empty_boxes} editorial note box(es) are empty in the HTML; their content is unknown"
        )

    return ParseResult(
        act_id=act_id,
        title=title,
        blocks=blocks,
        warnings=warnings,
        container_found=container_found,
        article_labels=tracker.article_labels,
        heading_mismatches=tracker.heading_mismatches,
    )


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


@dataclass
class _Run:
    body: str
    notes: list[str]  # text of elements matched by note_selectors
    anchors: list[str]
    unit_anchors: list[str]


def _split_run(
    run: list[PageElement], config: ParseConfig, note_ids: set[int], unit_anchor_ids: set[int]
) -> _Run:
    """Text, note elements and anchors of a run. Note elements are cut out of the body."""
    body: list[str] = []
    notes: list[str] = []
    anchors: list[str] = []
    unit_anchors: list[str] = []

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
            if id(node) in unit_anchor_ids:
                unit_anchors.append(normalize_text(str(name)))
        for child in node.children:
            visit(child)

    for node in run:
        visit(node)
    return _Run("".join(body), notes, anchors, unit_anchors)


def _split_inline_notes(
    text: str, warnings: list[str]
) -> tuple[str, list[tuple[BlockKind, str]], BlockKind | None]:
    """Cut "<...>" notes out of a paragraph.

    Returns (body, notes, kind of the note left open at the end of the paragraph, if any).

    - A recognised opening (KNOWN_NOTE_RE) is an EDITORIAL_NOTE.
    - Any other "<" is NEEDS_REVIEW, except before a digit or a space ("< 5"), which is body.
    - A note that is never closed takes the rest of its paragraph. If there was body text
      before it we cannot tell where the note ends, so it is NEEDS_REVIEW.
    """
    body: list[str] = []
    notes: list[tuple[BlockKind, str]] = []
    pos = 0
    while (start := text.find("<", pos)) != -1:
        known = KNOWN_NOTE_RE.match(text, start) is not None
        if not known and not _opens_note(text, start):
            body.append(text[pos : start + 1])
            pos = start + 1
            continue
        body.append(text[pos:start])
        end = _closing_position(text, start)
        chunk = text[start:end]
        shares_paragraph = bool(normalize_text("".join(body)))
        certain = known and (end is not None or not shares_paragraph)
        kind = BlockKind.EDITORIAL_NOTE if certain else BlockKind.NEEDS_REVIEW
        notes.append((kind, chunk))
        shown = normalize_text(chunk)[:60]
        if end is None:
            warnings.append(f"note without closing '>' ({kind}): {shown!r}")
            return "".join(body), notes, kind
        if not known:
            warnings.append(f"unrecognised '<...>' text set apart for review: {shown!r}")
        pos = end
    body.append(text[pos:])
    return "".join(body), notes, None


def _opens_note(text: str, position: int) -> bool:
    following = text[position + 1 : position + 2]
    return bool(following) and not following.isspace() and not following.isdigit()


def _closing_position(text: str, start: int) -> int | None:
    """Index just after the ">" that closes the note at ``start`` (notes may be nested)."""
    depth = 0
    for i in range(start, len(text)):
        if i == start or (text[i] == "<" and _opens_note(text, i)):
            depth += 1
        elif text[i] == ">":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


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


def _section_label(prefix: str, label: str | None) -> str:
    slug = re.sub(r"[^0-9a-z]+", "-", _label(label or "")).strip("-")
    return f"{prefix}-{slug}" if slug else prefix


@dataclass
class _UnitTracker:
    """Follows the current unit (article/parágrafo/numeral/literal) while reading blocks.

    ``anchored``: the page marks its headings with anchors, so only an anchor opens an
    article, chapter or annex. Otherwise the heading text decides.
    """

    act_short: str
    warnings: list[str]
    anchored: bool = False
    section: str | None = None
    article: str | None = None
    paragraph: str | None = None
    numeral: str | None = None
    literal: str | None = None
    seen_articles: dict[str, int] = field(default_factory=dict)
    counters: dict[tuple[str, BlockKind], int] = field(default_factory=dict)

    article_labels: list[str] = field(default_factory=list)
    heading_mismatches: list[str] = field(default_factory=list)

    def observe_body(self, text: str, unit_anchors: list[str]) -> None:
        heading = ARTICLE_RE.match(text)
        label = heading["num"] + _label(heading["letter"] or "") if heading else None
        if self.anchored:
            if self._open_from_anchors(text, label, unit_anchors):
                return
        elif label is not None:
            return self._open_article(label)
        elif match := CHAPTER_RE.match(text):
            return self._open_section(_section_label("chapter", match["label"]))
        elif match := ANNEX_RE.match(text):
            return self._open_section(_section_label("annex", match["label"]))

        if CLOSING_RE.match(text) and not (self.section or "").startswith("annex"):
            return self._open_section("closing")
        if self.article is None:
            return  # preamble, chapter heading, closing or annex
        if match := PARAGRAPH_RE.match(text):
            self.paragraph = _label(match["label"]) if match["label"] else "unnumbered"
            self.numeral = self.literal = None
        elif match := NUMERAL_RE.match(text):
            self.numeral, self.literal = match["num"], None
        elif match := LITERAL_RE.match(text):
            self.literal = _label(match["lit"])

    def _open_from_anchors(self, text: str, label: str | None, anchors: list[str]) -> bool:
        """Open the unit named by the anchor; report any disagreement with the text."""
        if not anchors:
            if label is not None:
                self._mismatch(f"heading of article {label} has no anchor (quoted text?)")
            return False
        if len(anchors) > 1:
            self._mismatch(f"one paragraph has several anchors: {anchors}")
        anchor = anchors[0]
        if _ARTICLE_ANCHOR_RE.match(anchor):
            anchor_label = _label(anchor).replace("-", "")
            if label != anchor_label:
                self._mismatch(f"anchor {anchor!r} but the text reads {text[:40]!r}")
            self._open_article(anchor_label)
        elif match := _CHAPTER_ANCHOR_RE.match(anchor):
            self._open_section(_section_label("chapter", match["label"]))
        elif match := _ANNEX_ANCHOR_RE.match(anchor):
            self._open_section(_section_label("annex", match["label"]))
        else:
            self.warnings.append(f"anchor {anchor!r} is not an article, chapter or annex")
            return False
        return True

    def _open_article(self, label: str) -> None:
        count = self.seen_articles.get(label, 0) + 1
        self.seen_articles[label] = count
        if count > 1:
            self.warnings.append(
                f"article heading {label!r} seen {count} times (quoted text from another "
                f"act?); using unit 'art-{label}-dup{count}'"
            )
            label = f"{label}-dup{count}"
        self.article_labels.append(label)
        self.section, self.article = None, label
        self.paragraph = self.numeral = self.literal = None

    def _open_section(self, section: str) -> None:
        self.section = section
        self.article = self.paragraph = self.numeral = self.literal = None

    def _mismatch(self, message: str) -> None:
        self.heading_mismatches.append(message)
        self.warnings.append(message)

    def unit(self) -> UnitRef:
        return UnitRef(
            section=self.section,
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
        return Block(
            block_id=f"{self.act_short}/{path}/{BLOCK_ID_PREFIX[kind]}-{self.counters[key]}",
            act_id=act_id,
            unit=unit,
            kind=kind,
            seq=seq,
            anchor=anchor,
            text_original=text,
            text_normalized=normalize_text(text),
        )
