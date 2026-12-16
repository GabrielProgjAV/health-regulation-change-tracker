import unicodedata

from hrct.models import Block, BlockKind, UnitRef
from hrct.normalize import normalize_text


def test_composes_to_nfc():
    decomposed = "RESOLUCIÓN"  # O + combining acute accent
    result = normalize_text(decomposed)
    assert result == "RESOLUCIÓN"
    assert unicodedata.is_normalized("NFC", result)


def test_collapses_whitespace_including_nbsp_and_newlines():
    text = "  ARTÍCULO  23.\n\n\tDEROGATORIAS.  "
    assert normalize_text(text) == "ARTÍCULO 23. DEROGATORIAS."


def test_does_not_apply_nfkc():
    # NFKC would turn these into "o", "2", "fi" and "1": meaning-bearing in legal text.
    for text in ("1º", "m²", "ﬁn", "１"):
        assert normalize_text(text) == text


def test_original_text_is_preserved_next_to_normalized():
    original = "ARTÍCULO  1o.\n  OBJETO."
    block = Block(
        block_id="res-9001-2099/art-1/p-1",
        act_id="co-minsalud-res-9001-2099",
        unit=UnitRef(article="1"),
        kind=BlockKind.BODY,
        seq=0,
        text_original=original,
        text_normalized=normalize_text(original),
    )
    assert block.text_original == original  # byte for byte, untouched
    assert block.text_normalized == "ARTÍCULO 1o. OBJETO."
