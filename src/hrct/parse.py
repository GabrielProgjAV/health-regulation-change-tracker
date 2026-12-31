"""HTML -> blocks: BODY, EDITORIAL_NOTE and NEEDS_REVIEW.

Based on the structure of the 10 real normogram pages inspected on 2026-12-24 (issue #3):

- The act is inside ``div.panel-documento``; menus and footer are outside.
- Every article, chapter and annex heading carries ``<a class="bookmarkaj" name="...">``.
  On pages with these anchors they decide the unit, and are compared with the heading text.
- Editorial notes are plain text between ``<`` and ``>``, inside the same paragraph as the
  body. Bold is not a reliable sign, and some notes are never closed.
- "Notas de Vigencia", "Legislación Anterior" and "Concordancias" boxes are empty in the
  HTML (JavaScript fills them), so their content is not available here.
- New text for another act follows "el cual quedará así:". Its heading has no anchor of its
  own, but its number links to the article that receives it. The closing quotation mark can be
  missing. These blocks stay in BODY and carry ``Block.quoted``.
- Articles show their latest text, with a note that names the act that gave it
  ("<Artículo modificado por el artículo 1 de la Resolución...>"): ``Block.text_from``.

TODO(real-html), not seen in those pages:

- Spelled-out headings ("ARTÍCULO PRIMERO"): reported as a mismatch as well.
- Long acts split over several pages.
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

from hrct.models import (
    BLOCK_ID_PREFIX,
    ArticleRef,
    Block,
    BlockKind,
    UnitRef,
    short_act_id,
)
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
    # Icons of the "back to top" links: the only images that are not content.
    icon_selector: str = "div.ir-arriba img"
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
# "<Artículo modificado por el artículo 1 de la Resolución 9002 de 2099. El nuevo texto...>"
_TEXT_FROM_RE = re.compile(
    r"^<\s*(?P<unit>art[íi]culo|par[áa]grafo|inciso|numeral|literal|anexo|cap[íi]tulo)\s+"
    r"(?:modificad|sustituid|adicionad)[oa]\b",
    re.IGNORECASE,
)
# "<Anexo publicado en...>", "<Anexo sustituido por...>", "<Consultar PDF...": text elsewhere
_ELSEWHERE_RE = re.compile(
    r"^<\s*(?:consultar\b|anexo\s+(?:publicad|modificad|sustituid)o\b)", re.IGNORECASE
)
_NOTE_ACT_RE = re.compile(
    r"\b(?:art[íi]culo\s+(?P<article>\d+)[ºo°]?\s+(?:de\s+la|del)\s+)?"
    r"(?P<type>resoluci[óo]n|decreto|ley|circular)\s+(?:n[úu]mero\s+|no\.?\s+)?"
    r"0*(?P<number>[1-9]\d*)\s+de\s+(?P<year>\d{4})\b",
    re.IGNORECASE,
)
_PDF_LINK_RE = re.compile(r"^https?://\S+\.pdf\s*>?$", re.IGNORECASE)
_ARTICLE_ANCHOR_RE = re.compile(r"^\d+(?:-?[A-Za-z])?$")
_CHAPTER_ANCHOR_RE = re.compile(r"^cap[íi]tulo\s+(?P<label>.+)$", re.IGNORECASE)
# "Modifíquese el artículo 21 de la Resolución..., el cual quedará así:" at the end of a paragraph
_QUOTE_INTRO_RE = re.compile(
    r"\b(?:modif|sustit|adici|reempl).*\bquedar[áa]n?\s+"
    r"(?:as[íi]|de\s+la\s+siguiente\s+(?:manera|forma))\s*(?P<colon>:)?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_QUOTED_HEADING_RE = re.compile(
    r"^[\"“«]?\s*art[íi]culo\s+(?P<num>\d+)(?:-?(?P<letter>[A-NP-Z])\b)?\s*(?:[ºo°]\.?|[.:])",
    re.IGNORECASE,
)
# "resolucion_minsaludps_2275_2023.htm#21": the act and article that a link points to
_ACT_LINK_RE = re.compile(
    r"(?:^|/)(?P<type>resolucion|decreto|ley|circular)_(?:[a-z_]+_)?0*(?P<number>[1-9]\d*)"
    r"_(?P<year>\d{4})\.html?#(?P<article>\d+(?:-?[A-Za-z])?)$",
    re.IGNORECASE,
)
_LINK_TYPE_SLUG = {"resolucion": "res", "decreto": "dec", "ley": "ley", "circular": "cir"}
_ANNEX_ANCHOR_RE = re.compile(r"^anexo(?:\s+(?P<label>.+))?$", re.IGNORECASE)


@dataclass
class ParseResult:
    act_id: str
    title: str | None
    blocks: list[Block]
    warnings: list[str] = field(default_factory=list)
    container_found: bool = True
    article_anchors: int = 0  # without them a cited article can be taken for one of this act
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
    def quoted_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.quoted is not None]

    @property
    def unquoted_blocks(self) -> list[Block]:
        """BODY blocks that speak for this act, also those whose text another act gave."""
        return [b for b in self.body_blocks if b.quoted is None]

    @property
    def extraction_blocks(self) -> list[Block]:
        """The only blocks an extractor may read: BODY in the act's own words."""
        return [b for b in self.unquoted_blocks if b.text_from is None]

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
    text, replaced = decode_html(html)
    soup = BeautifulSoup(text, "lxml")
    warnings: list[str] = []
    if replaced:
        warnings.append(replaced_bytes_warning(replaced))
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
    icon_ids = {id(tag) for tag in container.select(config.icon_selector)}
    images: dict[str, int] = {}  # unit path -> images of that unit
    quote = _QuoteTracker(warnings)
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
            text = normalize_text(body_text)
            units_before, position = tracker.units_opened, tracker.position()
            tracker.observe_body(
                text, pending_unit_anchors, may_be_quoted=quote.covers_heading(text)
            )
            pending_unit_anchors = []
            if tracker.units_opened != units_before:
                quote.stop()  # an own article or section ends any quotation
            in_article = tracker.article is not None
            quoted = quote.feed(text, run.links, position) if in_article else None
            blocks.append(
                tracker.make_block(act_id, BlockKind.BODY, body_text, anchor, len(blocks), quoted)
            )
            if quote.just_closed:
                tracker.restore(quote.position)
            anchor, emitted = None, True
        for kind, text in [*inline, *((BlockKind.EDITORIAL_NOTE, n) for n in run.notes)]:
            if normalize_text(text):
                blocks.append(tracker.make_block(act_id, kind, text, anchor, len(blocks)))
                anchor, emitted = None, True

        pending_anchor = None if emitted else anchor
        if found := sum(id(image) not in icon_ids for image in run.images):
            path = tracker.unit().path() or "preamble"
            images[path] = images.get(path, 0) + found

    warnings += [
        f"{count} image(s) in {path} are not read; their content is unknown"
        for path, count in images.items()
    ]
    warnings += _annexes_not_on_the_page(blocks)

    blocks = _mark_text_from_other_acts(blocks, warnings)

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
        article_anchors=sum(
            _ARTICLE_ANCHOR_RE.match(normalize_text(str(tag["name"]))) is not None
            for tag in container.select(config.unit_anchor_selector)
        ),
        article_labels=tracker.article_labels,
        heading_mismatches=tracker.heading_mismatches,
    )


def decode_html(html: str | bytes) -> tuple[str, int]:
    """Text of a page and how many characters could not be read (they become U+FFFD).

    Bytes must never reach BeautifulSoup: with invalid UTF-8 it guesses another encoding, and
    on Windows lxml then stops at the first bad byte, without an error. The rest of the page
    was silently lost there, but not on Linux.
    """
    if isinstance(html, str):
        return html, 0
    text = html.decode("utf-8-sig", errors="replace")
    already_there = html.count("\ufffd".encode())
    return text, text.count("\ufffd") - already_there


def replaced_bytes_warning(count: int) -> str:
    return f"{count} character(s) are not valid UTF-8 and were replaced with U+FFFD"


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
    links: list[str]  # href of every link
    images: list[Tag]


def _split_run(
    run: list[PageElement], config: ParseConfig, note_ids: set[int], unit_anchor_ids: set[int]
) -> _Run:
    """Text, note elements and anchors of a run. Note elements are cut out of the body."""
    body: list[str] = []
    notes: list[str] = []
    anchors: list[str] = []
    unit_anchors: list[str] = []
    links: list[str] = []
    images: list[Tag] = []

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
        if node.name == "img":
            images.append(node)
        if node.name == "a" and (href := node.get("href")):
            links.append(str(href))
        for child in node.children:
            visit(child)

    for node in run:
        visit(node)
    return _Run("".join(body), notes, anchors, unit_anchors, links, images)


def _split_inline_notes(
    text: str, warnings: list[str]
) -> tuple[str, list[tuple[BlockKind, str]], BlockKind | None]:
    """Cut "<...>" notes out of a paragraph.

    Returns (body, notes, kind of the note left open at the end of the paragraph, if any).

    - A recognised opening (KNOWN_NOTE_RE) is an EDITORIAL_NOTE.
    - Any other "<" is NEEDS_REVIEW, except before a digit or a space ("< 5"), which is body.
    - A note that is never closed takes the rest of its paragraph. If there was body text
      before it we cannot tell where the note ends, so it is NEEDS_REVIEW.
    - A note with a "<" inside that may or may not open another one ("< Nota", "< 5"), or
      followed by a ">" that closes nothing, has two possible ends: everything up to the
      farthest one is NEEDS_REVIEW.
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
        farthest = _farthest_closing(text, start)
        doubtful = end != farthest
        end = farthest
        chunk = text[start:end]
        shares_paragraph = bool(normalize_text("".join(body)))
        certain = known and not doubtful and (end is not None or not shares_paragraph)
        kind = BlockKind.EDITORIAL_NOTE if certain else BlockKind.NEEDS_REVIEW
        notes.append((kind, chunk))
        shown = normalize_text(chunk)[:60]
        if doubtful:
            warnings.append(f"cannot tell where this note ends; set apart for review: {shown!r}")
        elif end is None:
            warnings.append(f"note without closing '>' ({kind}): {shown!r}")
        elif not known:
            warnings.append(f"unrecognised '<...>' text set apart for review: {shown!r}")
        if end is None:
            return "".join(body), notes, kind
        pos = end
    body.append(text[pos:])
    return "".join(body), notes, None


def _annexes_not_on_the_page(blocks: list[Block]) -> list[str]:
    """Annexes for which a note sends the reader elsewhere: a PDF or the act that replaced them."""
    found: dict[str, str] = {}
    for block in blocks:
        section, text = block.unit.section or "", block.text_normalized
        if (
            section.startswith("annex")
            and block.kind is BlockKind.EDITORIAL_NOTE
            and _ELSEWHERE_RE.match(text)
            and "nuevo texto" not in text.lower()
        ):
            found.setdefault(section, text)
    return [f"{section} is not on the page: {note[:80]!r}" for section, note in found.items()]


def _mark_text_from_other_acts(blocks: list[Block], warnings: list[str]) -> list[Block]:
    """Set ``text_from`` where a note says that another act gave the text. Nothing else.

    A note about a parágrafo, numeral or literal marks only that unit if the note is inside
    it. Otherwise the whole article is marked, because we cannot tell which part it means.
    """
    marks: dict[str, ArticleRef] = {}
    for note in blocks:
        match = _TEXT_FROM_RE.match(note.text_normalized)
        if note.kind is not BlockKind.EDITORIAL_NOTE or match is None:
            continue
        source = _read_text_source(note.text_normalized, warnings)
        unit, name = note.unit, _label(match["unit"])
        if name == "capitulo" or not (unit.article or unit.section):
            warnings.append(f"note not applied to any text: {note.text_normalized[:80]!r}")
            continue
        level = {"paragrafo": unit.paragraph, "numeral": unit.numeral, "literal": unit.literal}
        path = unit.path() if level.get(name) else unit.section or f"art-{unit.article}"
        if marks.setdefault(path, source) != source:
            warnings.append(f"{path}: several notes name different acts; source left empty")
            marks[path] = ArticleRef()

    def source_of(block: Block) -> ArticleRef | None:
        parts = block.unit.path().split("/")
        paths = ("/".join(parts[:n]) for n in range(len(parts), 0, -1))  # closest unit first
        return next((marks[p] for p in paths if p in marks), None)

    return [
        b.model_copy(update={"text_from": source})
        if b.kind is BlockKind.BODY and (source := source_of(b))
        else b
        for b in blocks
    ]


def _read_text_source(note: str, warnings: list[str]) -> ArticleRef:
    acts = list(_NOTE_ACT_RE.finditer(note))
    if len(acts) != 1:
        warnings.append(f"cannot tell which act gave the text: {note[:80]!r}")
        return ArticleRef()
    [act] = acts
    slug = _LINK_TYPE_SLUG[_label(act["type"])]
    return ArticleRef(act=f"{slug}-{act['number']}-{act['year']}", article=act["article"])


def _opens_note(text: str, position: int) -> bool:
    following = text[position + 1 : position + 2]
    return bool(following) and not following.isspace() and not following.isdigit()


def _closing_position(text: str, start: int, *, every_opening: bool = False) -> int | None:
    """Index just after the ">" that closes the note at ``start`` (notes may be nested).

    With ``every_opening``, any "<" counts as the start of a nested note.
    """
    depth = 0
    for i in range(start, len(text)):
        if i == start or (text[i] == "<" and (every_opening or _opens_note(text, i))):
            depth += 1
        elif text[i] == ">":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _farthest_closing(text: str, start: int) -> int | None:
    """Last place where the note at ``start`` may end: any "<" opens, any unpaired ">" closes."""
    end = _closing_position(text, start, every_opening=True)
    if end is None:
        return None
    opened = 0
    for i in range(end, len(text)):
        if text[i] == "<":
            opened += 1
        elif text[i] == ">" and opened:
            opened -= 1
        elif text[i] == ">":
            end = i + 1
    return end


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


# parágrafo, numeral and literal of the current article
_Position = tuple[str | None, str | None, str | None]


@dataclass
class _QuoteTracker:
    """Finds the new text that an article gives to another act ("... el cual quedará así:").

    It starts in the paragraph after the introduction and ends with its closing quotation
    mark. If that mark is missing it goes on until the next own article or section, because
    marking too much is safer than reading another act's text as our own.
    """

    warnings: list[str]
    active: bool = False
    just_closed: bool = False
    position: _Position = (None, None, None)  # where the quoting article was before
    _first: bool = False
    _opened: bool = False  # the quotation started with a quotation mark
    _depth: int = 0
    _target: ArticleRef = field(default_factory=ArticleRef)

    def stop(self) -> None:
        self.active = self.just_closed = False

    def covers_heading(self, text: str) -> bool:
        """Whether an article heading here can belong to the quoted text."""
        return self.active and (self._first or self._depth > 0)

    def feed(self, text: str, links: list[str], position: _Position) -> ArticleRef | None:
        """Target of the quotation if this paragraph is part of one, else ``None``."""
        if self.just_closed and text[0] in '"“«':  # "Artículo 5..." right after "Artículo 4..."
            self._start(self.position)
        self.just_closed = False
        if not self.active:
            intro = _QUOTE_INTRO_RE.search(text)
            if intro and not intro["rest"]:
                self._start(position)
            elif intro and intro["colon"]:
                self.warnings.append(
                    f"new text for another act shares a paragraph with its introduction and "
                    f"is not marked as quoted: {intro['rest'][:60]!r}"
                )
            return None

        if self._first:
            self._opened = text[0] in '"“«'
        if heading := _QUOTED_HEADING_RE.match(text):
            self._target = self._read_target(heading, links)
        elif self._first:
            self.warnings.append(f"quoted text without an article heading: {text[:60]!r}")
        self._first = False
        self._depth += _quote_balance(text)
        if self._depth < 0 or (self._opened and self._depth == 0):
            self.active, self.just_closed = False, True
        return self._target

    def _start(self, position: _Position) -> None:
        self.active = self._first = True
        self._opened, self._depth = False, 0
        self._target, self.position = ArticleRef(), position

    def _read_target(self, heading: re.Match[str], links: list[str]) -> ArticleRef:
        """The heading says which article; its link must agree before we believe the act."""
        article = heading["num"] + _label(heading["letter"] or "")
        link = _ACT_LINK_RE.search(links[0]) if links else None
        if link and _label(link["article"]).replace("-", "") == article:
            slug = _LINK_TYPE_SLUG[link["type"].lower()]
            return ArticleRef(act=f"{slug}-{link['number']}-{link['year']}", article=article)
        self.warnings.append(f"quoted article {article}: no link confirms which act it belongs to")
        return ArticleRef(article=article)


def _quote_balance(text: str) -> int:
    """Quotation marks opened minus closed. A straight one opens after a space or "("."""
    balance = 0
    for i, char in enumerate(text):
        if char in "“«":
            balance += 1
        elif char in "”»":
            balance -= 1
        elif char == '"':
            balance += 1 if i == 0 or text[i - 1] in " ([¿¡-" else -1
    return balance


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
    units_opened: int = 0  # own articles and sections so far

    def position(self) -> _Position:
        return self.paragraph, self.numeral, self.literal

    def restore(self, position: _Position) -> None:
        self.paragraph, self.numeral, self.literal = position

    def observe_body(
        self, text: str, unit_anchors: list[str], *, may_be_quoted: bool = False
    ) -> None:
        heading = ARTICLE_RE.match(text)
        label = heading["num"] + _label(heading["letter"] or "") if heading else None
        if self.anchored:
            if self._open_from_anchors(text, label, unit_anchors, may_be_quoted):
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

    def _open_from_anchors(
        self, text: str, label: str | None, anchors: list[str], may_be_quoted: bool
    ) -> bool:
        """Open the unit named by the anchor; report any disagreement with the text."""
        if not anchors:
            if label is not None and not may_be_quoted:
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
        self.units_opened += 1
        self.section, self.article = None, label
        self.paragraph = self.numeral = self.literal = None

    def _open_section(self, section: str) -> None:
        self.section = section
        self.units_opened += 1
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
        self,
        act_id: str,
        kind: BlockKind,
        text: str,
        anchor: str | None,
        seq: int,
        quoted: ArticleRef | None = None,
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
            quoted=quoted,
        )
