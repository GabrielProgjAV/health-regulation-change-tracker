# ADR 0002: Keep normogram editorial notes apart from the normative body

- Status: accepted
- Date: 2026-12-16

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

1. The parser emits two kinds of blocks: `BODY` and `EDITORIAL_NOTE`. Notes are cut out of the
   paragraph they are stuck to (including notes glued to the article heading), so the body text
   never contains note text.
2. **Extractors only read `BODY` blocks.** Evidence block ids of a `ChangeEvent` must point to body
   blocks of the source act.
3. `EDITORIAL_NOTE` blocks are kept with their unit path, and are used **only as a contrast during
   evaluation** (e.g. "the normogram says article 3 was repealed by X: did we find that event in
   X's body?").
4. Until real pages have been inspected, the note selectors are configuration
   (`ParseConfig.note_selectors`) and the parser is tested against synthetic fixtures.

## Consequences

- Positive: every event is backed by the act's own words; evaluation stays honest.
- Positive: disagreements between our events and the editors' notes become a useful signal
  (missed event, note about an act outside the corpus, or an editorial error).
- Negative: correct note detection depends on how the real HTML marks notes. If notes are plain
  text without markup, they would leak into `BODY`. This is the first thing to check on real
  pages (see the `TODO(real-html)` block in `src/hrct/parse.py`).
