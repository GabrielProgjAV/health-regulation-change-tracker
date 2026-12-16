"""Conservative text normalization.

Exactly two transformations happen, nothing else:

1. Unicode NFC composition (``"O" + U+0301`` becomes ``"Ó"``).
2. Every run of whitespace (including non-breaking spaces and newlines) becomes a
   single space, and the ends are trimmed.

NFKC is deliberately NOT used: it rewrites characters that can carry meaning in
legal text (``º`` becomes ``o``, ``²`` becomes ``2``, ligatures and full-width
digits are folded). Callers always keep the original text next to the normalized
one (see ``hrct.models.Block``), so normalization never destroys evidence.
"""

import re
import unicodedata

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Return ``text`` in NFC with whitespace runs collapsed to one space and trimmed."""
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()
