# ADR 0005: Text quoted for another act

- Status: accepted
- Date: 2026-12-24
- Related: ADR 0001 (events), ADR 0002 (evidence), issue #6

## Context

An act that amends another one quotes the new text: "Modifíquese el artículo 21 de la Resolución
2275 de 2023, el cual quedará así: "Artículo 21. ..."". Six of the 10 pages inspected do this, with
8 quoted articles. Read as the act's own text, it misleads us: "la presente resolución" means the
amended act. Res. 558 and 1884 de 2024 were rejected as INCOMPLETE because of such citations.

On these pages quoted headings have no anchor, but their number links to the amended article. Two of
the six acts (1885 and 1886 de 2024) lack a closing quotation mark.

## Decision

1. Quoted text stays in `BODY`, with its block id, and is marked in `Block.quoted`. It is **never
   deleted**.
2. It starts in the paragraph after "... quedará así:" when that sentence also says it amends, replaces
   or adds something. It ends at its **closing quotation mark** or, if that is missing, at the **next own
   article or section** (anchor, closing formula, annex).
3. `Block.quoted` names the article that receives the text. The article comes from the quoted heading;
   the act comes from its link, only if both agree on the article. Otherwise the act is left empty,
   with a warning. It is never guessed.
4. The validator ignores citations and entry-into-force wording inside quoted text.
5. Extractors read `ParseResult.extraction_blocks`, which leaves quoted text out. The introduction
   ("Modifíquese el artículo 21...") is the act's own words and stays in.

## Consequences

- Positive: Res. 558 and 1884 de 2024 become VALID. The rule that caught the gap in Res. 2275 stays.
- Negative: without a closing mark, own text after the quotation is marked as quoted too. We prefer
  that to reading another act's text as our own.
- Negative: quoted text in the same paragraph as its introduction is not marked; there is a warning.
- Tests: `tests/test_parse.py`, `tests/test_validate_capture.py`.
