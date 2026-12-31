# ADR 0006: Evidence paragraphs are published

- Status: accepted
- Date: 2026-12-31
- Related: ADR 0001 (labels), ADR 0002 (evidence), ADR 0004 (coverage), issue #17

## Context

Downloaded legal text is never committed: `data/raw`, `data/cache` and `data/blocks` are git-ignored.
But the site exists to show **where** a change is written. Without the paragraph, a reader has to trust
us. The site must also be built without the downloaded pages.

## Decision

1. **Exception:** the evidence paragraphs of the published changes can be committed and published, each one
   with a link to its source. Nothing else: no complete articles, no new text given to an article, no
   annexes, no editorial notes.
2. They are kept in one file, `data/site.json`, written by `hrct site-data`. `hrct site` builds the
   pages from it.
3. **Only changes reviewed by a person are published.** The output of an extractor is never shown as a
   fact; its mistakes are shown as numbers, with "desarrollo" apart from the final result.
4. **"Derogatoria expresa detectada"** is used only if the whole act is repealed. A repealed article is
   "cambios expresos detectados".
5. The interface does not use the word "vigente". An evidence paragraph can contain "vigencia",
   because it is quoted as it is.
6. "Sin cambios expresos detectados en el corpus" always comes with a warning while another act of the
   corpus is incomplete, because the missing text could change this one (ADR 0004). For the same reason,
   an incomplete act shows "Cambia a otras: no se puede saber", never 0.
7. The one-line summary of an act is written by a person in `summaries.yaml`. Without it, nothing is shown.

## Alternatives considered

- **Only a link to the source**: rejected. The reader would have to search for the paragraph.
- **The complete article**: rejected. It is more legal text than the evidence needs.

## Consequences

- Positive: the site can be built and checked without any capture.
- Negative: a paragraph can become outdated if the source changes. The capture date is shown.
- Tests: `tests/test_site.py`.
