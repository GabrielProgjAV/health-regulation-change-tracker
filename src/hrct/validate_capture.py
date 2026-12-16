"""Decide whether a capture can be trusted.

A capture that is not VALID must NEVER turn into a normative change: the caller
records it with its reasons and keeps using the last VALID capture.

Rules (all reasons are collected; any INVALID reason wins over INCOMPLETE ones):

INVALID     no HTTP response, status != 200, empty body, bot-challenge/block markers,
            error wording in <title>/<h1>/<h2>, missing act title, title that does not
            mention the expected act number and year.
INCOMPLETE  document does not end with </html>, zero articles found, body text much
            shorter than the previous VALID capture of the same act.

TODO(real-html): confirm with real pages that every valid page ends with </html> and
collect the exact wording of real error / maintenance / blocking pages.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from hrct.models import CaptureStatus, LegalAct
from hrct.normalize import normalize_text
from hrct.parse import DEFAULT_CONFIG, ParseConfig, parse_html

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


@dataclass(frozen=True)
class CaptureCheck:
    status: CaptureStatus
    reasons: tuple[str, ...]
    title: str | None = None
    article_count: int = 0
    body_text_length: int = 0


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

    soup = BeautifulSoup(raw, "lxml")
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
    elif act is not None and not _title_mentions_act(parsed.title, act):
        invalid.append(
            f"title {parsed.title!r} does not mention number {act.number} and year {act.year}"
        )

    if parsed.article_count == 0:
        incomplete.append("zero articles found")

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
    )


def _invalid(reason: str) -> CaptureCheck:
    return CaptureCheck(status=CaptureStatus.INVALID, reasons=(reason,))


def _title_mentions_act(title: str, act: LegalAct) -> bool:
    number = re.search(rf"(?<!\d)0*{int(act.number)}(?!\d)", title)
    year = re.search(rf"(?<!\d){act.year}(?!\d)", title)
    return bool(number and year)
