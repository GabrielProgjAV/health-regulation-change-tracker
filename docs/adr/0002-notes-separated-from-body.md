# ADR 0002: Keep normogram editorial notes apart from the normative body

- Status: accepted
- Date: 2026-12-16; amended 2026-12-24 (real markup of the notes, `NEEDS_REVIEW` kind,
  marks of text given by another act)

## Context

Normogram pages mix two kinds of text:

1. **The normative body**: the text of the act as issued.
2. **Editorial notes** added by the normogram's editors, often right next to an article heading,
   e.g. "Derogada por el art. 23, Resolución 948 de 2026", or a "Notas de Vigencia" box.

The notes are very useful, but they are **not the act**. They are a third party's reading of the
legal situation, may be incomplete or late, and they already contain the answer we want to
extract. If notes leaked into extraction:

- the extractor would "find" changes that are not in any source text (no real evidence);
- the evaluation would be contaminated: we would measure how well we copy the editors, not how
  well we read the acts;
- a change made by an act *outside* the corpus would look like it was found *inside* the corpus.

## Decision

1. The parser emits three kinds of blocks: `BODY`, `EDITORIAL_NOTE` and `NEEDS_REVIEW`. Notes are
   cut out of the paragraph they are stuck to (including notes glued to the article heading), so
   the body text never contains note text.
2. **Extractors only read `BODY` blocks.** Evidence block ids of a `ChangeEvent` must point to body
   blocks of the source act.
3. `EDITORIAL_NOTE` blocks are kept with their unit path, and are used **only** for the mark in point 7
   and **as a contrast during evaluation** (e.g. "the normogram says article 3 was repealed by X: did we find that event in
   X's body?").
4. On the 2 real pages inspected (issue #3), notes are plain text between `<` and `>`, bold only
   sometimes, and a few are never closed. So they are detected by their text, not by markup:
   - `<` followed by a known opening ("Resolución derogada", "Artículo modificado", "Anexo
     sustituido", "Nota de vigencia", "Consultar"...) → `EDITORIAL_NOTE`.
   - `<` followed by anything else → `NEEDS_REVIEW`, with a warning. We neither delete it nor treat
     it as law: a human decides, and the list of known openings grows.
   - `<` followed by a digit or a space ("< 5") → stays in `BODY`, unless it is a known opening.
   - A note that is never closed takes the rest of its paragraph and, if the next paragraph is only
     a link to a PDF, that link. Nothing else. If the paragraph had body text before the note, we
     cannot tell where it ends: `NEEDS_REVIEW`.
5. `NEEDS_REVIEW` blocks never feed extraction. `ChangeEvent` rejects evidence that is not a `BODY`
   block (block ids end in `p-N` for body, `n-N` for notes, `r-N` for review).
6. The "Notas de Vigencia", "Legislación Anterior" and "Concordancias" boxes are notes. They are
   empty in the HTML, so only their label is kept, with a warning that the content is unknown.
7. Pages show each article with its latest text. When a note says that another act gave it
   ("<Artículo modificado por el artículo 1 de la Resolución...>"), the `BODY` blocks of that unit are
   marked in `Block.text_from` and extractors do not read them. **Notes only mark that the text comes
   from another act. They never create a change**, and they are never evidence: the change has to be
   found in the body of the act that makes it. If the note is not clear, the act is left empty.
8. A change written inside marked text is not lost: see ADR 0005, "Changes to review".

## Consequences

- Positive: every event is backed by the act's own words; evaluation stays honest.
- Positive: disagreements between our events and the editors' notes become a useful signal
  (missed event, note about an act outside the corpus, or an editorial error).
- Negative: detection relies on the wording seen on 2 pages. A new wording goes to `NEEDS_REVIEW`
  (safe, but someone has to look at it). A note without `<` would still leak into `BODY`.
- Negative: a legitimate `<` right before a letter is taken out of `BODY` until reviewed.
- Tests: `tests/test_parse.py` checks that "<Resolución derogada por...>" never ends up in `BODY`.
