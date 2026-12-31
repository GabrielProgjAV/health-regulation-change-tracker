# Project status

> Updated: 2026-12-31. Update this file every time a task (issue / PR) is closed.
> Source of truth for tasks: [GitHub issues](https://github.com/GabrielProgjAV/health-regulation-change-tracker/issues)
> and [milestones](https://github.com/GabrielProgjAV/health-regulation-change-tracker/milestones).

## Deadline and order

**Public demo: 2027-01-10.** The scope does not change: 12-15 acts, and M4 is included. Only the order
changes: **M1 → M2 → M3 → M5 → M6 → M4**.

## Current milestone

**Demo published; M4 is next** (LLM extractor & comparison, #15 and #16).

**M4 needs new acts to measure.** The answers of the current test acts (510, 2805 and 1036 de 2022) are already
known and published on the site, so they cannot give a fair result again. New acts have to be chosen,
kept unseen and annotated by hand before measuring.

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
| Parser for the real HTML: document panel, `<...>` notes, anchors, chapters / closing / annexes (part of #4, #5, #6) | PR #32 |
| Validator: missing container, numbering gaps, anchors vs headings, own articles cited but absent | PR #33 |
| Acts published incomplete (ADR 0004): `hrct parse` validates again, "cobertura insuficiente", entry-into-force warning | PR #34 |
| 8 acts with verified URLs added to the corpus (10 in total) | PR #35 |
| P1: text quoted for another act (part of #6, ADR 0005) | PR #36 |
| P2: text given by another act (part of #5, ADR 0002) and list of changes to review (ADR 0005) | PR #38 |
| Bug: text lost on Windows after bytes that are not UTF-8 (Res. 1884 de 2024: 116 of 282 BODY blocks); CI also on Windows | PR #39 |
| P3: warnings for images and for annexes that are not on the page (part of #6) | PR #40 |
| Annotation sheet and its converter (part of #10), answers of #9, rule for annexes | PR #41 |
| Exact text check: page against blocks | PR #42 |
| Four failures found by an external review: act in the title, sha256 of the archived file, notes with two possible ends, pages without article anchors | PR #44 |
| Annotation sheet: act without capture marked as reviewed, contradicting `Entidad`, formulas without result; what is read (guide) | PR #45 |
| Rules-based extractor and `hrct extract` (#13) | PR #46 |
| Metrics and `hrct evaluate` (#14) | PR #47 |
| Freeze of the rules at `c915798` and test acts (#12): 14 of 14 changes in "desarrollo", no round of corrections; 510, 2805 and 1036 de 2022 to measure, 2806 de 2022 does not count | PRs #48, #50 |
| **Final measurement** (#12), run once on 2026-12-31 with the rules of `c915798`: 9 of 9 changes in 3 acts, no false positives, 0 not understood. Small sample. Report: `data/eval/final_report.json` | PR #53 |
| Workflow that publishes the site by hand (#18) | PR #52 |
| New design of the site (#17) | PR #56 |
| **Demo published** on 2026-12-31 (#18): https://gabrielprogjav.github.io/health-regulation-change-tracker/. 14 acts and 34 changes: 23 annotated by Gabriel and 11 from the PDF of 2275 de 2023 | "Publish site", run by hand from `main` |
| README with the demo, results and limits (part of #19) | PR #57 |
| Issues closed after the demo: #3, #4, #5, #6, #8, #10, #11, #17, #18 | The PRs are in a comment on each issue |

## In progress

| Item | What is missing |
|---|---|
| #7 Close the corpus list | 14 of 12-15 acts. The reason why each act is in scope, and Gabriel's decision to close the list |
| #12 Freeze the evaluation set | The hashes of the captures are not in the repository: `data/manifest.jsonl` is not committed yet, by decision, and it is not decided if `data/gold/` will be. The freeze procedure is not written as a guide |
| #19 Portfolio polish | Architecture diagram, test coverage report and lessons learned. The README is done |

## Pending

| Milestone | Issues |
|---|---|
| M4 LLM extractor & comparison | #15 LLM-assisted extractor · #16 Compare extractors |
| After the demo | #43 Known gaps of the parser, the CLI and the rules extractor |

## Decisions made

- **Site published on GitHub Pages** (#18, milestone M5): workflow `pages.yml`, run only by hand, from `main`
  and from `data/site.json`, without secrets. It stops if that file is missing or fictional. First run: 2026-12-31.
  A change in `main` is not online until it is run again.
- **robots.txt policy** (ADR 0003), including redirects: up to 5, same server only, never from
  `https` down to `http`.
- **Unrecognised `<...>` text** (ADR 0002): set apart as `NEEDS_REVIEW`, never `BODY` or evidence.
- **Text given by another act** (ADR 0002): marked and not extracted. Notes only mark, they never create
  changes. Changes written in marked text go to a review list, credited to no act.
- **Acts published incomplete** (ADR 0004): no changes extracted from them, "cobertura insuficiente";
  changes that complete acts make to them are still shown. Article 23 of 2275 de 2023
  is taken by hand from the PDF (`transcription.yaml`): 11 repeals, only for the site. The extractor and the
  metrics do not read it.
- **Labels** (ADR 0001, 0004): two separate facts per act, changes received and coverage. The model
  changes in M3.
- **Text quoted for another act** (ADR 0005): kept and marked, never read as the act's own.
- **Images and annexes that are not on the page**: a warning, not INCOMPLETE, because the articles are
  complete.
- **Annotation guide** (#9): the six questions are decided. Outside articles only an annex can be
  the target of a change.
- **Lost text**: a second reader compares the text of the page with all the blocks. Any difference is
  INCOMPLETE, without tolerance: a repeal can be a paragraph of 150 characters.
- **What is annotated** (#11): only the articles, in blocks that are not marked. Same scope as the rules
  extractor. Metrics on the first 10 acts are shown as "desarrollo", never as the final result.
- **Rules extractor** (#13): only orders in unmarked blocks of the articles. A change repeated in two
  articles is one event. An order that names no concrete act gives no event and is listed apart. To
  compare with the gold set, acts are matched by type, number and year, and the article where the change
  is written does not count.
- **Metrics** (#14): a hit needs the same act, affected act, effect, scope and part. A wrong part is one
  false positive and one missed change. Order: extractor, metrics, development result, one round of
  corrections explained before making them, frozen commit, new acts. `--final` runs once, and its
  report (ids and counts, no legal text) is published as it comes out. A new act that cannot be read
  completely does not count, and the parser is not changed for it. The comparison with editorial notes
  is for after the demo.
- **Site** (#17, ADR 0006): `hrct site-data` and `hrct site`. Only changes reviewed by a person. Evidence
  paragraphs are the only legal text that can be committed. The one-line summaries in `summaries.yaml` are
  written by Gabriel. It is published only when Gabriel says so.
- **Gold set format** (#10): a spreadsheet converted into JSONL. The sheet is never committed.
- **Test set** (#12): the current 10 acts are for development. 2 or 3 new ones only for measuring: their
  content is not shown and no extractor is adjusted with them.
- **Change of a test act, decided before measuring** (#12, 2026-12-31): 2806 de 2022 was replaced by 1036
  de 2022. Reason: our rule marks 2806 as incomplete, because its numbering jumps from article 1 to 3, so it
  does not count. At that moment we thought that the source omitted article 2; it does not (see Risks).
  Gabriel chose 1036. When this was decided, `--final` had not been run, the extractor had not run on any
  test act, the test sheet was empty and the rules were already frozen at `c915798`.
- **Note boxes filled by JavaScript** (`.js` files): not downloaded for now.
- **Parser frozen** after the external review: it only changes if a real page fails. Known gaps are in one
  issue for after the demo.

## Decisions pending (need Gabriel)

1. **Corpus list of 12-15 acts** (#7). There is room for only one more act, and M4 needs new ones to measure.
2. **Candidate design principles** in PROJECT_CONTEXT.md (reproducibility, polite capture): adopt
   or drop.

## Risks

- **An act marked as incomplete by caution (2806 de 2022)**: its numbering jumps from article 1 to 3. Gabriel
  checked that the PDF of the Ministry and the page of the Alcaldía de Bogotá do the same, so it is an oddity
  of the act, not an omission of the normogram. Our rule marks it INCOMPLETE anyway. The rule is frozen and does
  not change; the act keeps "cobertura insuficiente".
- **The source omits articles (2275 de 2023)**: the normogram page of Res. 2275 de 2023 ends at article 21. Gabriel
  checked the official PDF: articles 22 ("seguimiento y control") and 23 ("vigencia y derogatorias")
  exist. The capture is now INCOMPLETE. Its express repeals are in article 23: the site shows
  them from the PDF, apart from our capture (ADR 0004).
- **Omissions we cannot see**: if a page drops its last articles and no other article cites them, the
  capture stays VALID. There is only a warning, when no article deals with entry into force.
- **Old captures keep their old status** in `data/manifest.jsonl` and in the cache. `hrct parse`
  validates again. `hrct fetch` does not: it reports 2275 as cached, and with `--execute` it would
  download 558 and 1884 again, because the cache only holds pages that were VALID that day.
- **Editorial notes in plain text** (#5): confirmed on real pages. Detected by their `<...>` text;
  a note written without `<` would still leak into BODY (ADR 0002).
- **Damaged characters in the source**: 14 in the annex of Res. 1884 de 2024. They are shown as U+FFFD; we
  do not guess what they were.
- **Consolidated text**: the normogram shows articles as amended by later acts. They are marked only if a
  recognised note says so; an amended article without that note would pass as original.
- **Note boxes are empty in the HTML**: the text before an amendment may be there, but we cannot see it.
- **Quoted text without a closing mark** (Res. 1885 and 1886 de 2024): own text placed after it would be
  marked as quoted too (ADR 0005).
- **Repeals not credited to any act**: those of article 20 of Res. 2335 de 2023 stay in the review list and
  are not evaluated (guide, answer 6). The demo cannot show them as events.
- **Content we do not have**: 10 images in the annex of Res. 1886 de 2024, and 7 annexes of Res. 948 de
  2026, 2284 and 2335 de 2023 that are only a link or a reference. `hrct parse` warns about them.
- **Parser based on 10 real pages**: long acts split in parts, spelled-out headings and other note
  wordings are unknown (see `TODO(real-html)` in `src/hrct/parse.py`).
- **Small test set** (#12): the final result is 9 changes in 3 acts. 7 of the 9 are repeals of whole acts, 6 of
  them ordered by one act, and there is no addition ("adiciona"). A 100% here does not mean that the rules
  read every act well. Always give the counts with the result.
- **Corpus not closed** (#7): 14 of 12-15 acts, all with a verified URL.
- **No direct tests** for `corpus.py` and the `fetch` command (see docs/CODEMAP.md).
- **Strict branch protection**: after each merge, other open PRs fall behind `main` and need
  "Update branch" before merging.

## Hours this week

TODO (Gabriel will provide).
