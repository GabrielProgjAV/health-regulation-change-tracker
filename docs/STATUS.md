# Project status

> Updated: 2026-12-24. Update this file every time a task (issue / PR) is closed.
> Source of truth for tasks: [GitHub issues](https://github.com/GabrielProgjAV/health-regulation-change-tracker/issues)
> and [milestones](https://github.com/GabrielProgjAV/health-regulation-change-tracker/milestones).

## Current milestone

**M1 — Real HTML & corpus.** Goal: inspect real normogram pages (with Gabriel's confirmation),
adapt the parser to the real HTML, and close the 12-15 act corpus.

M0 (Day 1 scaffolding) is complete.

## Done

| Item | Closed by |
|---|---|
| #1 Day 1: repository scaffolding | PR #20 |
| #21 PROJECT_CONTEXT.md + docs/CODEMAP.md | PR #26 |
| #22 Normalize line endings (`.gitattributes`) | PR #28 |
| #2 Inspect the normogram robots.txt and decide the policy (ADR 0003). Read once on 2026-12-21: **HTTP 404**, no redirect, which means allow-all | PRs #27, #30 |
| docs/STATUS.md (no issue) | PR #29 |

## In progress

| Item | State |
|---|---|
| #8 Verify corpus URLs by hand | 2 verified by Gabriel (2275 de 2023, 948 de 2026; `url_to_verify: false`). Stays open for the acts still to be added (#7) |
| #3 Inspect real pages | Plan for the 2 verified pages to be approved by Gabriel; nothing downloaded yet |

## Pending

| Milestone | Issues |
|---|---|
| M1 Real HTML & corpus | #4 Adapt ParseConfig and regexes · #5 Plain-text editorial notes · #6 Quoted text and annexes · #7 Close the corpus list |
| M2 Gold annotations | #9 Annotation guide open questions · #10 Gold set format · #11 Annotate by hand · #12 Freeze the evaluation set |
| M3 Rules extractor | #13 Rules-based extractor · #14 Evaluation metrics |
| M4 LLM extractor & comparison | #15 LLM-assisted extractor · #16 Compare extractors |
| M5 Static site & demo | #17 Static site · #18 Demo without API key |
| M6 Portfolio polish | #19 Portfolio polish |

Also open: Dependabot PRs #23 (`actions/checkout` 4 → 7), #24 (`astral-sh/setup-uv` 6 → 7),
#25 (Python dependency group).

## Decisions made

- **Site published on GitHub Pages** (#18, milestone M5). Only decided: no workflow or site yet.
- **robots.txt policy** (ADR 0003), including redirects: up to 5, same server only, never from
  `https` down to `http`.

## Decisions pending (need Gabriel)

1. **Approve the inspection plan** of the 2 verified pages (#3) before any download.
2. **Corpus list of 12-15 acts** (#7).
3. **Annotation guide open questions** (#9): MODIFICA vs SUSTITUYE for "quedará así", generic
   repeal clauses, annexes, deferred dates, self-changes.
4. **Candidate design principles** in PROJECT_CONTEXT.md (reproducibility, polite capture): adopt
   or drop.
5. **Dependabot PRs** #23-#25: review and merge or close.

## Risks

- **Editorial notes in plain text** (#5): if the real HTML does not mark notes, they would leak
  into BODY blocks (ADR 0002). Highest risk; unknown until #3.
- **Quoted text of other acts** (#6): quoted "ARTÍCULO N." headings can be mistaken for the act's
  own articles; today only flagged as `-dupN`.
- **Parser only tested on synthetic HTML**: real structure, encoding and annexes are unknown (see
  the `TODO(real-html)` block in `src/hrct/parse.py`).
- **Corpus not closed** (#7): 2 of 12-15 acts, both with a verified URL.
- **No direct tests** for `corpus.py` and `cli.py` (see docs/CODEMAP.md).
- **Strict branch protection**: after each merge, other open PRs fall behind `main` and need
  "Update branch" before merging.

## Hours this week

TODO (Gabriel will provide).
