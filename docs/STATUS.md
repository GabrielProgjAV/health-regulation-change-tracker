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
| Dependency updates (Dependabot) | PRs #23, #24, #25 |
| robots.txt: stop on `https` → `http`; 2 corpus URLs verified (#8 stays open) | PR #31 |

## In progress

| Item | State |
|---|---|
| #8 Verify corpus URLs by hand | 2 verified by Gabriel (2275 de 2023, 948 de 2026; `url_to_verify: false`). Stays open for the acts still to be added (#7) |
| #3 Inspect real pages | 2 of 5-8 pages captured and inspected on 2026-12-24 (3 GET with robots.txt). `data/manifest.jsonl` not committed yet, by decision |
| #4, #5, #6 Parser for the real HTML | PR #32 open: document panel, `<...>` notes, heading anchors, chapters / closing / annexes. Articles quoted in full (#6) not seen yet |
| Validator: incomplete acts | PR open, on top of #32: missing container, numbering gaps, anchors vs headings, own articles cited but absent |

## Pending

| Milestone | Issues |
|---|---|
| M1 Real HTML & corpus | #7 Close the corpus list |
| M2 Gold annotations | #9 Annotation guide open questions · #10 Gold set format · #11 Annotate by hand · #12 Freeze the evaluation set |
| M3 Rules extractor | #13 Rules-based extractor · #14 Evaluation metrics |
| M4 LLM extractor & comparison | #15 LLM-assisted extractor · #16 Compare extractors |
| M5 Static site & demo | #17 Static site · #18 Demo without API key |
| M6 Portfolio polish | #19 Portfolio polish |

## Decisions made

- **Site published on GitHub Pages** (#18, milestone M5). Only decided: no workflow or site yet.
- **robots.txt policy** (ADR 0003), including redirects: up to 5, same server only, never from
  `https` down to `http`.
- **Unrecognised `<...>` text** (ADR 0002): set apart as `NEEDS_REVIEW`, never `BODY` or evidence.
- **"Text as amended by another act"**: marked on its own PR, after the parser and validator ones.
- **Note boxes filled by JavaScript** (`.js` files): not downloaded for now.

## Decisions pending (need Gabriel)

1. **How to cover an act that the normogram publishes incomplete** (Res. 2275 de 2023).
2. **Corpus list of 12-15 acts** (#7).
3. **Annotation guide open questions** (#9): MODIFICA vs SUSTITUYE for "quedará así", generic
   repeal clauses, annexes, deferred dates, self-changes.
4. **Candidate design principles** in PROJECT_CONTEXT.md (reproducibility, polite capture): adopt
   or drop.

## Risks

- **The source omits articles**: the normogram page of Res. 2275 de 2023 ends at article 21. Gabriel
  checked the official PDF: articles 22 ("seguimiento y control") and 23 ("vigencia y derogatorias")
  exist. The capture is now INCOMPLETE. Its express repeals, if any, would be in the missing part.
  How to cover such an act is not decided.
- **Omissions we cannot see**: if a page drops its last articles and no other article cites them, the
  capture still looks VALID.
- **Rejecting good acts by mistake**: an act that quotes articles of another act can show headings
  without anchor or numbering jumps, and becomes INCOMPLETE. Safe, but it needs a human look; review
  the rule when the first real case appears (#6).
- **Old captures keep their old status**: `data/manifest.jsonl` stores the status given at download
  time. The local entry of Res. 2275 still says VALID, so `hrct parse` would accept it.
- **Editorial notes in plain text** (#5): confirmed on real pages. Detected by their `<...>` text;
  a note written without `<` would still leak into BODY (ADR 0002).
- **Consolidated text**: the normogram shows articles as amended by later acts (seen in article 21 of
  Res. 2275 de 2023), so BODY is not always the text as issued.
- **Note boxes are empty in the HTML**: the text before an amendment may be there, but we cannot see it.
- **Quoted text of other acts** (#6): on pages with anchors a heading without anchor stays in the
  current article and is reported; not seen on a real page yet.
- **Parser based on 2 real pages**: long acts split in parts, spelled-out headings and other note
  wordings are unknown (see `TODO(real-html)` in `src/hrct/parse.py`).
- **Corpus not closed** (#7): 2 of 12-15 acts, both with a verified URL.
- **No direct tests** for `corpus.py` and `cli.py` (see docs/CODEMAP.md).
- **Strict branch protection**: after each merge, other open PRs fall behind `main` and need
  "Update branch" before merging.

## Hours this week

TODO (Gabriel will provide).
