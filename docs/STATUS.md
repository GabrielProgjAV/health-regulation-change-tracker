# Project status

> Updated: 2026-12-21. Update this file every time a task (issue / PR) is closed.
> Source of truth for tasks: [GitHub issues](https://github.com/GabrielProgjAV/health-regulation-change-tracker/issues)
> and [milestones](https://github.com/GabrielProgjAV/health-regulation-change-tracker/milestones).

## Current milestone

**M1 — Real HTML & corpus.** Goal: inspect real normogram pages (with Gabriel's confirmation),
adapt the parser to the real HTML, and close the 12-15 act corpus.

M0 (Day 1 scaffolding) is complete except #22 (`.gitattributes`, PR #28 open).

## Done

| Item | Closed by |
|---|---|
| #1 Day 1: repository scaffolding | PR #20 |
| #21 PROJECT_CONTEXT.md + docs/CODEMAP.md | PR #26 |
| robots.txt policy: 4xx except 429 allowed (ADR 0003), part of #2 | PR #27 |

## In progress

| Item | State |
|---|---|
| #22 Normalize line endings | PR #28 open, up to date with `main`, CI green; waiting for merge |
| #2 Inspect the normogram robots.txt | Read once on 2026-12-21 (1 GET, no redirects): **HTTP 404**, standard IIS "file not found" page, no block markers. Under ADR 0003 this means allow-all. Pending: Gabriel's decision on redirect handling in ADR 0003 |

## Pending

| Milestone | Issues |
|---|---|
| M1 Real HTML & corpus | #3 Inspect 5-8 real pages · #4 Adapt ParseConfig and regexes · #5 Plain-text editorial notes · #6 Quoted text and annexes · #7 Close the corpus list · #8 Verify corpus URLs by hand |
| M2 Gold annotations | #9 Annotation guide open questions · #10 Gold set format · #11 Annotate by hand · #12 Freeze the evaluation set |
| M3 Rules extractor | #13 Rules-based extractor · #14 Evaluation metrics |
| M4 LLM extractor & comparison | #15 LLM-assisted extractor · #16 Compare extractors |
| M5 Static site & demo | #17 Static site · #18 Demo without API key |
| M6 Portfolio polish | #19 Portfolio polish |

Also open: Dependabot PRs #23 (`actions/checkout` 4 → 7), #24 (`astral-sh/setup-uv` 6 → 7),
#25 (Python dependency group).

## Decisions pending (need Gabriel)

1. **ADR 0003, redirects of robots.txt** (#2): today a 3xx stops fetching; RFC 9309 recommends
   following at least five redirects. Options proposed to Gabriel on 2026-12-21; no change yet.
2. **Which corpus URLs are verified by hand** (#8): needed before inspecting real pages (#3).
3. **Corpus list of 12-15 acts** (#7).
4. **Annotation guide open questions** (#9): MODIFICA vs SUSTITUYE for "quedará así", generic
   repeal clauses, annexes, deferred dates, self-changes.
5. **Candidate design principles** in PROJECT_CONTEXT.md (reproducibility, polite capture): adopt
   or drop.
6. **Dependabot PRs** #23-#25: review and merge or close.

## Risks

- **Editorial notes in plain text** (#5): if the real HTML does not mark notes, they would leak
  into BODY blocks (ADR 0002). Highest risk; unknown until #3.
- **Quoted text of other acts** (#6): quoted "ARTÍCULO N." headings can be mistaken for the act's
  own articles; today only flagged as `-dupN`.
- **Parser only tested on synthetic HTML**: real structure, encoding and annexes are unknown.
- **Corpus not closed** (#7): 2 of 12-15 acts, both `url_to_verify: true`.
- **No direct tests** for `corpus.py` and `cli.py` (see docs/CODEMAP.md).
- **Strict branch protection**: after each merge, other open PRs fall behind `main` and need
  "Update branch" before merging.

## Hours this week

TODO (Gabriel will provide).
