# ADR 0004: Acts that the source publishes incomplete

- Status: accepted
- Date: 2026-12-24
- Related: ADR 0001 (labels), ADR 0002 (evidence), issue #3

## Context

The normogram page of Resolución 2275 de 2023 ends at article 21. Gabriel checked the official PDF:
articles 22 ("seguimiento y control") and 23 ("vigencia y derogatorias") exist. The page downloads
fine, so the gap is in the source, not in our capture. The missing part can hold express changes to
other acts, and downloading again does not fix it.

An act plays two roles:

- **source** of changes: what it repeals or amends. This needs its own complete text.
- **target** of changes: what other acts do to it. This needs the text of *those* acts.

## Decision

1. **No changes are extracted from an INCOMPLETE capture**, not even from the articles that are
   there. `hrct parse` writes no blocks for it, and removes blocks left by an older run.
2. The act is shown with "cobertura insuficiente".
3. **Changes that other, complete acts make to it are still shown.** Example: the repeal of
   Resolución 2275 de 2023 is in article 23 of Resolución 948 de 2026. Its evidence is there, so the
   gap in 2275 must not hide it.
4. **`hrct parse` validates every capture again** with the current rules. The status in
   `data/manifest.jsonl` is the one given at download time and is not trusted. It uses the newest
   capture that passes today, also if it was recorded as INCOMPLETE under an older rule. Captures
   recorded as INVALID are not reconsidered. The manifest is a log and is not rewritten.
5. If no article deals with the act's own entry into force, the capture keeps its status but carries
   a **warning**, shown by `hrct parse` and `hrct fetch`: the last part may be missing. This looks for
   wording only; it says nothing about the act being in force (ADR 0001).
6. **One paragraph taken by hand** (decided on 2026-12-31): the source does not have article 23 of
   Resolución 2275 de 2023, which repeals acts of the corpus. Without it, the site said that those acts had no
   express changes. The paragraph is committed in `transcription.yaml`, with the PDF, the page and the day it
   was read, and the site shows it as "Tomado del PDF oficial y revisado a mano". The parser, the extractor
   and the metrics never read it, and the act keeps "cobertura insuficiente".

## Alternatives considered

- **Use the articles that are there and mark the act as partial**: rejected. It breaks the rule that
  incomplete captures never produce changes, and the missing article is the one on repeals.
- **A second official source in HTML**: postponed. It needs its own robots.txt check and parser; worth
  it if several acts turn out to be incomplete.

## Labels: two separate facts

Points 2 and 3 need "derogatoria expresa detectada" and "cobertura insuficiente" on the same act.
Decided on 2026-12-24: they are two separate facts, the changes an act receives and the coverage of
its own text, so neither hides the other (ADR 0001). The model changes in M3. Rejected: several
labels per act (allows contradictions, such as "derogatoria" with "sin cambios") and one label with
priority (hides that the act is incomplete).

## Consequences

- Positive: a stricter validator also applies to captures downloaded before it existed.
- Negative: we may miss changes that the incomplete act makes. An act labelled "sin cambios expresos
  detectados en el corpus" could have been changed by the missing part of another one.
- Negative: `hrct parse` ends with exit code 1 while any act has no usable capture.
- Tests: `tests/test_cli.py`, `tests/test_validate_capture.py`.
