"""Decide whether a capture can be trusted.

A capture that is not VALID must NEVER turn into a normative change: the caller
records it with its reasons and keeps using the last VALID capture.

Rules (all reasons are collected; any INVALID reason wins over INCOMPLETE ones):

INVALID     no HTTP response, status != 200, empty body, bot-challenge/block markers,
            error wording in <title>/<h1>/<h2>, missing act title, title that does not
            start with the expected act (type, number and year).
INCOMPLETE  document does not end with </html>, content container not found, zero articles
            found, no article anchors (an article quoted from another act could be taken for one of
            this act), article numbering that does not start at 1 or has gaps, article anchors
            that disagree with the headings, the act cites one of its own articles ("artículo
            23 de la presente resolución") beyond the last one on the page, body text much
            shorter than the previous VALID capture of the same act, any difference between the
            text of the page and the text of all the blocks (see ``text_check``).

Warnings do not change the status: characters that are not valid UTF-8, or no article that deals
with the act's own entry into force. That is usually the last article, so its absence suggests a
cut page. This only looks for wording; it never says whether an act is in force (ADR 0001).

Known limits: a page that drops its last articles is only INCOMPLETE if the act cites one of
them. Text quoted for another act (``Block.quoted``) says nothing about this one: its citations
and its entry into force are ignored.

TODO(real-html): collect the exact wording of real error / maintenance / blocking pages.
"""

import re
from dataclasses import dataclass
from itertools import pairwise

from bs4 import BeautifulSoup

from hrct.models import ACT_TYPE_SLUG, CaptureStatus, LegalAct
from hrct.normalize import normalize_text
from hrct.parse import (
    DEFAULT_CONFIG,
    ParseConfig,
    ParseResult,
    decode_html,
    parse_html,
    replaced_bytes_warning,
)
from hrct.text_check import text_difference

DEFAULT_MIN_LENGTH_RATIO = 0.5
PLACEHOLDER_ACT_ID = "co-unknown-res-0-0000"

# Wording that, inside <title>, <h1> or <h2>, means "this is an error/block page".
ERROR_HEADING_MARKERS: tuple[str, ...] = (
    "access denied",
    "acceso denegado",
    "acceso restringido",
    "403 forbidden",
    "request rejected",
    "too many requests",
    "demasiadas solicitudes",
    "service unavailable",
    "servicio no disponible",
    "en mantenimiento",
    "under maintenance",
    "page not found",
    "página no encontrada",
    "pagina no encontrada",
    "not found",
    "internal server error",
    "bad gateway",
    "gateway timeout",
    "error 4",
    "error 5",
    "attention required",
    "just a moment",
)

# Fragments that signal a bot challenge or a firewall page anywhere in the raw HTML.
BLOCK_PAGE_MARKERS: tuple[bytes, ...] = (
    b"captcha",
    b"challenge-platform",
    b"cf-chl",
    b"the requested url was rejected",
)

_ARTICLE_NUMBER = r"\d+(?:\s*[ºo°])?(?![\d.]*\d)"
# "artículo 23 de la presente resolución", "artículos 11 y 12 del presente decreto".
# "artículo 5 de la Resolución 9002 de 2099" does not match: it is another act.
OWN_CITATION_RE = re.compile(
    rf"\bart[íi]culos?\s+(?P<numbers>{_ARTICLE_NUMBER}(?:\s*(?:,|\by\b|\be\b|\ba\b|\bal\b)\s*"
    rf"{_ARTICLE_NUMBER})*)\s*,?\s+(?:de\s+la|del)\s+presente\s+"
    r"(?:resoluci[óo]n|decreto|ley|circular|acto\s+administrativo)\b",
    re.IGNORECASE,
)
# Quoted text may belong to another act, whose "presente resolución" is not this one.
_QUOTED_RE = re.compile(r"[\"“][^\"“”]*(?:[\"”]|$)")
_OWN_ACT = r"(?:resoluci[óo]n|decreto|ley|circular|acto\s+administrativo)"
_TAKES_EFFECT = (
    r"\b(?:rige|regir[áa]|entrar?[áa]?\s+en\s+(?:vigencia|vigor)|surt(?:e|ir[áa])\s+efectos)\b"
)
# "La presente resolución rige a partir de..." anywhere in an article
_OWN_START_RE = re.compile(
    rf"\b(?:presente|est[ea])\s+{_OWN_ACT}\b[^.]{{0,200}}?{_TAKES_EFFECT}", re.IGNORECASE
)
# "ARTÍCULO 9o. VIGENCIA Y DEROGATORIAS. Rige a partir de...": the title plus the wording
_START_TITLE_RE = re.compile(r"^art[íi]culo\s+\S+\s+[^.]*\bvigencia\b[^.]*\.", re.IGNORECASE)
_TAKES_EFFECT_RE = re.compile(_TAKES_EFFECT, re.IGNORECASE)


# The act a title starts with: "Resolución 9001 de 2099", "RESOLUCIÓN NÚMERO 9001 DEL 5 DE MAYO
# DE 2099". Other acts may be named later in the title.
_TITLE_ACT_RE = re.compile(
    r"^(?P<type>resoluci[óo]n|decreto|ley|circular)\s+(?:n[úu]mero\s+|no?\.?\s*)?"
    r"0*(?P<number>\d+)\s+del?\s+(?:\d{1,2}\s+de\s+[a-z]+\s+del?\s+)?(?P<year>\d{4})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CaptureCheck:
    status: CaptureStatus
    reasons: tuple[str, ...]
    title: str | None = None
    article_count: int = 0
    body_text_length: int = 0
    warnings: tuple[str, ...] = ()


def validate_capture(
    body: bytes | str | None,
    http_status: int | None,
    *,
    act: LegalAct | None = None,
    previous_body_text_length: int | None = None,
    min_length_ratio: float = DEFAULT_MIN_LENGTH_RATIO,
    parse_config: ParseConfig = DEFAULT_CONFIG,
) -> CaptureCheck:
    raw = body.encode("utf-8") if isinstance(body, str) else (body or b"")

    if http_status is None:
        return _invalid("no HTTP response (network error)")
    if http_status != 200:
        return _invalid(f"HTTP status {http_status} (expected 200)")
    if not raw.strip():
        return _invalid("empty body")

    invalid: list[str] = []
    incomplete: list[str] = []
    lowered = raw.lower()

    for marker in BLOCK_PAGE_MARKERS:
        if marker in lowered:
            invalid.append(f"bot-challenge/block marker in HTML: {marker.decode()!r}")
            break

    if not lowered.rstrip().endswith(b"</html>"):
        incomplete.append("document does not end with </html> (possibly truncated)")

    text, replaced = decode_html(raw)
    soup = BeautifulSoup(text, "lxml")
    headings = [soup.title, *soup.find_all(["h1", "h2"])]
    heading_text = " | ".join(
        normalize_text(h.get_text(" ")).casefold() for h in headings if h is not None
    )
    for marker in ERROR_HEADING_MARKERS:
        if marker in heading_text:
            invalid.append(f"error/block wording in title or headings: {marker!r}")
            break

    parsed = parse_html(raw, act.id if act else PLACEHOLDER_ACT_ID, parse_config)
    if parsed.title is None:
        invalid.append("act title not found")
    elif act is not None and not _title_starts_with_act(parsed.title, act):
        invalid.append(
            f"title {parsed.title!r} does not start with {act.act_type} {act.number} de {act.year}"
        )

    if not parsed.container_found:
        incomplete.append("content container not found (page layout changed?)")
    else:
        incomplete += _text_problems(text, parsed, parse_config)
    if parsed.article_count == 0:
        incomplete.append("zero articles found")
    elif parsed.article_anchors == 0:
        incomplete.append("no article anchors: cannot tell its own articles from quoted ones")
    incomplete += _numbering_problems(parsed)
    incomplete += _missing_cited_articles(parsed)

    if previous_body_text_length and (
        parsed.body_text_length < min_length_ratio * previous_body_text_length
    ):
        incomplete.append(
            f"body text has {parsed.body_text_length} chars, less than "
            f"{min_length_ratio:.0%} of the previous valid capture ({previous_body_text_length})"
        )

    if invalid:
        status = CaptureStatus.INVALID
    elif incomplete:
        status = CaptureStatus.INCOMPLETE
    else:
        status = CaptureStatus.VALID
    return CaptureCheck(
        status=status,
        reasons=tuple(invalid + incomplete),
        title=parsed.title,
        article_count=parsed.article_count,
        body_text_length=parsed.body_text_length,
        warnings=(
            *((replaced_bytes_warning(replaced),) if replaced else ()),
            *_missing_entry_into_force(parsed),
        ),
    )


def _invalid(reason: str) -> CaptureCheck:
    return CaptureCheck(status=CaptureStatus.INVALID, reasons=(reason,))


def _title_starts_with_act(title: str, act: LegalAct) -> bool:
    match = _TITLE_ACT_RE.match(title)
    return match is not None and (
        match["type"][:3].lower() == ACT_TYPE_SLUG[act.act_type]
        and int(match["number"]) == int(act.number)
        and int(match["year"]) == act.year
    )


def _numbers(labels: list[str]) -> list[int]:
    """Article numbers in document order. "5a" counts as 5; repeated headings are left out."""
    return [int(re.match(r"\d+", label)[0]) for label in labels if "-dup" not in label]


def _numbering_problems(parsed: ParseResult) -> list[str]:
    problems: list[str] = []
    numbers = _numbers(parsed.article_labels)
    if numbers and numbers[0] != 1:
        problems.append(f"article numbering starts at {numbers[0]}, not 1")
    problems += [
        f"article numbering jumps from {before} to {after}"
        for before, after in pairwise(numbers)
        if after not in (before, before + 1)
    ]
    problems += [f"anchors and headings disagree: {m}" for m in parsed.heading_mismatches]
    return problems


def _text_problems(text: str, parsed: ParseResult, config: ParseConfig) -> list[str]:
    """No tolerance: a repeal of three acts can be a paragraph of 150 characters."""
    missing, extra = text_difference(text, config.container_selectors, parsed.blocks)
    problems = []
    if missing:
        problems.append(f"{missing} character(s) of the page are not in any block")
    if extra:
        problems.append(f"the blocks have {extra} character(s) that are not on the page")
    return problems


def _missing_cited_articles(parsed: ParseResult) -> list[str]:
    last = max(_numbers(parsed.article_labels), default=0)
    if not last:
        return []
    missing: dict[int, str] = {}
    for block in parsed.unquoted_blocks:
        for citation in OWN_CITATION_RE.finditer(_QUOTED_RE.sub(" ", block.text_normalized)):
            for number in map(int, re.findall(r"\d+", citation["numbers"])):
                if number > last:
                    missing.setdefault(number, block.block_id)
    return [
        f"{block_id} cites article {number} of this same act, but the last article found is {last}"
        for number, block_id in sorted(missing.items())
    ]


def _missing_entry_into_force(parsed: ParseResult) -> tuple[str, ...]:
    articles: dict[str, list[str]] = {}
    for block in parsed.unquoted_blocks:
        if block.unit.article:
            text = _QUOTED_RE.sub(" ", block.text_normalized)
            articles.setdefault(block.unit.article, []).append(text)
    if not articles:
        return ()  # already INCOMPLETE: zero articles found
    for texts in articles.values():
        if any(_OWN_START_RE.search(text) for text in texts):
            return ()
        if _START_TITLE_RE.match(texts[0]) and any(_TAKES_EFFECT_RE.search(t) for t in texts):
            return ()
    return ("no article deals with the act's own entry into force; is the last part missing?",)
