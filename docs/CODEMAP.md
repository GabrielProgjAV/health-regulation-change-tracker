# Code map — `src/hrct/`

Read this first, then open only the files you need. Keep it in sync: every PR that adds, removes
or changes a public function or class updates this file.

Dependency order (lower modules never import higher ones):
`normalize` → `models` → `parse`, `text_check` → `validate_capture`, `review`, `sheet`, `extract_rules`, `evaluate`, `site` → `manifest`, `corpus` → `fetch` → `cli`.

---

## `__init__.py`
Package marker; exposes the version.
- `__version__` — package version string (used in the fetcher's User-Agent).

Depends on: nothing. Tests: none.

## `__main__.py`
Allows `python -m hrct`; runs the Typer app.

Depends on: `cli`. Tests: none.

## `normalize.py`
Conservative text normalization: Unicode NFC + whitespace collapsed to one space. Never NFKC.
- `normalize_text(text)` — return `text` in NFC with whitespace runs collapsed and ends trimmed.

Depends on: nothing (stdlib only). Tests: `tests/test_normalize.py`.

## `models.py`
Pydantic v2 domain models and enums; validation rules for acts, captures, blocks and events.
- `ACT_ID_RE` — regex of canonical act ids (`co-<issuer>-<res|dec|ley|cir>-<number>-<year>`).
- `short_act_id(act_id)` — `"co-minsalud-res-948-2026"` → `"res-948-2026"` (block id prefix).
- `ActType` — enum `RESOLUCION | DECRETO | LEY | CIRCULAR`.
- `ACT_TYPE_SLUG` — map from `ActType` to the id slug (`res`, `dec`, `ley`, `cir`).
- `LegalAct` — an act of the corpus; checks that `id` matches type/number/year; `.short_id`.
- `CaptureStatus` — enum `VALID | INVALID | INCOMPLETE`.
- `Capture` — one download attempt (manifest line); non-VALID requires reasons, VALID requires
  HTTP 200 + hash, timestamp must be timezone-aware; `warnings` are allowed with any status.
- `UnitRef` — unit path article/paragraph/numeral/literal, or `section` for text outside articles
  (`chapter-1`, `closing`, `annex-1`); `.path()` → `"art-3/num-2"`, `.is_empty()`.
- `ArticleRef` — an article of some act (`act` without issuer, e.g. `res-2275-2023`; `article`); a part
  that cannot be determined is `None`.
- `BlockKind` — enum `BODY | EDITORIAL_NOTE | NEEDS_REVIEW` (ADR 0002).
- `BLOCK_ID_PREFIX` — letter of the last block id segment per kind (`p`, `n`, `r`).
- `Block` — a text block with stable `block_id`; checks id prefix, id vs kind and
  `text_normalized == normalize_text(text_original)`. `quoted` names the article that receives the
  text when the block is new text for another act (ADR 0005), and `text_from` the article that gave
  the text, according to a note (ADR 0002); both only for BODY.
- `Effect` — enum `DEROGA | MODIFICA | SUSTITUYE | ADICIONA`.
- `Scope` — enum `WHOLE_ACT | SPECIFIC_UNIT | UNRESOLVED`.
- `ReviewStatus` — enum `CANDIDATE | ACCEPTED | REJECTED`.
- `Extractor` — enum `RULES | LLM | MANUAL`.
- `ChangeEvent` — an explicit change; `SPECIFIC_UNIT` needs a non-empty `target_unit`,
  `WHOLE_ACT` forbids it, a target outside articles must be an annex (`ANNEX_SECTION_RE`), evidence must be BODY blocks of the source act.
- `AnnotatedAct` — an act a person read completely (`reviewed_on`, `minutes`).
- `EvidenceOrigin` — enum `QUOTED | TEXT_FROM_ANOTHER_ACT`.
- `ReviewEvidence`, `ReviewItem` — an article that mentions a change in marked text, with the evidence
  of each act. Not an event: it credits no act (ADR 0005).
- `ChangeLabel` — the four per-act labels (no "in force" label).
- `CHANGE_LABEL_DISPLAY_ES` — Spanish display text of each `ChangeLabel`.

Depends on: `normalize`. Tests: `tests/test_models.py` (also `tests/test_normalize.py` for `Block`).

## `parse.py`
HTML → list of `Block`s, cutting editorial notes out of the body. Based on the structure of 10 real
normogram pages (see its docstring and `TODO(real-html)`).
- `BLOCK_TAGS` — HTML tags treated as block-level.
- `ParseConfig` — selectors for title, content container, note boxes, unit anchors, icons; tags to skip.
- `DEFAULT_CONFIG` — `ParseConfig()` matching the normogram.
- `ARTICLE_RE`, `PARAGRAPH_RE`, `NUMERAL_RE`, `LITERAL_RE`, `CHAPTER_RE`, `ANNEX_RE`, `CLOSING_RE` —
  unit and section heading regexes.
- `KNOWN_NOTE_RE` — openings of inline `<...>` notes; any other `<` text is `NEEDS_REVIEW`.
- `ParseResult` — `act_id`, `title`, `blocks`, `warnings`, `container_found`, `article_anchors`, `article_labels`,
  `heading_mismatches`; properties `body_blocks`, `note_blocks`, `review_blocks`, `quoted_blocks`, `unquoted_blocks`,
  `extraction_blocks` (the only ones an extractor may read), `article_count`, `body_text_length`.
- `parse_html(html, act_id, config=DEFAULT_CONFIG)` — split a page into BODY / EDITORIAL_NOTE /
  NEEDS_REVIEW blocks with structure-based (text-independent) ids. Warns about images and about
  annexes that are not on the page.
- `decode_html(html)` — text and number of replaced characters. Bytes never reach BeautifulSoup, which
  guesses the encoding and on Windows can lose the rest of the page.
- `replaced_bytes_warning(count)` — the warning shown for them.
- `find_title(soup, config=DEFAULT_CONFIG)` — first non-empty title selector match, else `<title>`.

Depends on: `models`, `normalize`. Tests: `tests/test_parse.py` (`find_title` indirectly).

## `text_check.py`
Second reading of a page with the standard library, to notice text that the parser lost.
- `text_difference(html, selectors, blocks)` — characters (without spaces) of the panel that are in no
  block, and characters only the blocks have. Any difference makes a capture INCOMPLETE.
- `panel_text(html, selectors)` — text of the act's panel; only `tag.class` selectors.

Depends on: `models`. Tests: `tests/test_text_check.py`.

## `validate_capture.py`
Decides whether a downloaded page is VALID, INVALID or INCOMPLETE. INCOMPLETE also covers a missing
content container, gaps in the article numbering, anchors that disagree with headings, and an act
that cites one of its own articles beyond the last one on the page. Quoted text (ADR 0005) is ignored
in these checks.
- `DEFAULT_MIN_LENGTH_RATIO` — 0.5: body shorter than this fraction of the previous valid
  capture → INCOMPLETE.
- `PLACEHOLDER_ACT_ID` — act id used when validating without a `LegalAct`.
- `ERROR_HEADING_MARKERS` — error/block wording looked for in `<title>`, `<h1>`, `<h2>`.
- `BLOCK_PAGE_MARKERS` — bot-challenge fragments looked for in the raw HTML.
- `OWN_CITATION_RE` — "artículo N de la presente resolución" (citations of the same act only).
- `CaptureCheck` — result: `status`, `reasons`, `title`, `article_count`, `body_text_length`,
  `warnings` (e.g. no article deals with the act's own entry into force; status unchanged).
- `validate_capture(body, http_status, *, act=None, previous_body_text_length=None,
  min_length_ratio=..., parse_config=...)` — apply all rules and return a `CaptureCheck`.

Depends on: `models`, `normalize`, `parse`, `text_check`. Tests: `tests/test_validate_capture.py`.

## `review.py`
Changes written in quoted text or in text given by another act, so they are not lost (ADR 0005).
- `mentions_change(text)` — broad wording test; ignores "la norma que la modifique o sustituya".
- `changes_to_review(results)` — one `ReviewItem` per article, joining the evidence of all acts.

Depends on: `models`, `parse`. Tests: `tests/test_review.py`.

## `sheet.py`
Annotation spreadsheet (#10): tabs `Lectura`, `Cambios` and `Control`. See `docs/annotation-guide.md`.
- `create_sheet(path, acts)` — empty sheet from `(LegalAct, ParseResult | None)` pairs; never overwrites.
- `convert_sheet(path, corpus, results)` — read a filled-in sheet into a `SheetConversion`.
- `SheetConversion` — `events`, `reviewed`, `problems` (to fix), `pending` (left out, with
  the reason) and `warnings` (converted, worth a second look).
- `read_part(text)` — "art 5 par 2 lit b" → `UnitRef`.
- `act_name(act)` — "Resolución 9001 de 2099".
- Tab, column and drop-down names: `READING`, `CHANGES`, `CONTROL`, `*_COLUMNS`, `EFFECTS`, `SCOPES`...

Depends on: `models`, `parse`, openpyxl. Tests: `tests/test_sheet.py`.

## `manifest.py`
Append-only log of captures in `data/manifest.jsonl` (one `Capture` per line).
- `append_capture(path, capture)` — append one capture as a JSON line.
- `read_captures(path)` — all captures in file order (empty list if the file is missing).
- `usable_captures(path, act_id)` — captures not recorded as INVALID, oldest first (re-validate before
  use).
- `last_valid_capture(path, act_id)` — the most recent VALID capture of an act, or `None`.

Depends on: `models`. Tests: indirectly in `tests/test_fetch.py`.

## `corpus.py`
Loads `corpus.yaml` into `LegalAct`s.
- `Corpus` — Pydantic model `{acts: [LegalAct]}`; rejects duplicate ids.
- `load_corpus(path)` — read the YAML file and return the list of `LegalAct`.

Depends on: `models`. Tests: none yet.

## `fetch.py`
Polite, cache-first downloader: dry run by default, robots.txt, rate limit, backoff, cache of the
last VALID body, manifest and raw archive.
- `PROJECT_URL`, `DEFAULT_USER_AGENT` — identifiable User-Agent with the repository link.
- `MAX_ROBOTS_REDIRECTS` — 5: redirects of robots.txt followed before stopping (ADR 0003).
- `FetchConfig` — data dir, user agent, timeout, rate limit, retries, backoff, size ratio;
  properties `cache_dir`, `raw_dir`, `manifest_path`.
- `FetchOutcome` — enum of results (`WOULD_DOWNLOAD`, `WOULD_USE_CACHE`, `CACHED`, `DOWNLOADED`,
  `FAILED`, `SKIPPED_UNVERIFIED_URL`, `SKIPPED_ROBOTS_DISALLOWED`, `SKIPPED_ROBOTS_UNREADABLE`).
- `FetchResult` — `act_id`, `url`, `outcome`, `message`, optional `capture`.
- `RateLimiter` — `.wait()` ensures a minimum interval between requests.
- `DiskCache` — last VALID body per URL keyed by sha256(url): `key`, `body_path`, `meta_path`,
  `has`, `read`, `write`.
- `RobotsVerdict` — enum `ALLOWED | DISALLOWED | UNREADABLE`. Policy (ADR 0003): 200 → robots
  rules; 4xx except 429 → `ALLOWED`; 429, 5xx, network error or HTML → `UNREADABLE`; redirects
  followed only within the same server and never from https to http.
- `Fetcher` — `run(acts, execute=False, ...)`, `plan(act, ...)` (no network),
  `fetch_act(act, ...)`, `robots_verdict(url)` → `(RobotsVerdict, detail)` (robots.txt read once per
  host), `close()`; usable as a context manager.

Depends on: `hrct.__version__`, `manifest`, `models`, `validate_capture`.
Tests: `tests/test_fetch.py` (`RateLimiter` and `DiskCache` through `Fetcher`).

## `extract_rules.py`
Rules-based extractor (#13). Reads only `extraction_blocks` inside articles, sentence by sentence.
- `extract_changes(result, corpus)` — `Extraction` of one act. The same change in two articles is one
  event with both blocks; an unclear part is UNRESOLVED, never the whole act.
- `Extraction` — `events` (CANDIDATE, `extractor: RULES`) and `not_understood`.
- `NotUnderstood` — `block_id`, `reason`, `text`: an order that gives no event ("y sus modificatorias").
- `UNKNOWN_ISSUER` — "unknown", issuer of acts outside the corpus.

Depends on: `models`, `parse`. Tests: `tests/test_extract_rules.py`.

## `evaluate.py`
Compares extracted events with the manual ones (#14). Development and test acts are never added up.
- `evaluate(group, corpus, gold, reviewed, extracted)` — `Report` of one group of acts.
- `Score` — `hits`, `false_positives`, `missed`, `precision`, `recall`.
- `Report` — acts that count and that do not, strict score, score of acts and effect only, changes as ids.
- `FROZEN_FILES`, `changed_since(commit, repo)` — code that decides the events, and what changed in it.
- `write_final(path, report, commit, now)` — writes the final report; fails if there is one.

Depends on: `models`, git. Tests: `tests/test_evaluate.py`.

## `site.py`
Static site with jinja2 (#17, ADR 0006). Templates and CSS in `src/hrct/templates/`. No JavaScript.
- `SiteData` (`SiteAct`, `SiteChange`, `Evidence`, `SiteScore`) — all that the site shows, in one JSON file.
- `collect(corpus, events, reviewed, captures, featured, summaries=None, transcribed=(), development=None, final=None)` — `SiteData` and the
  acts left out because nobody has reviewed them. Only accepted changes and their evidence paragraphs.
- `load_summaries(path)` — `summaries.yaml` (act id → one line written by a person); empty ones are left out.
- `load_transcription(path)`, `Transcription`, `PdfSource` — `transcription.yaml`: repeals of article 23 of Res. 2275 de 2023,
  taken by hand from the PDF (ADR 0004).
- `build_site(data, out)` — writes the pages.
- `label(act, changes)` — label of the changes an act receives; coverage is a separate fact.
- `steps(changes)`, `Step` — timeline entries, by year and number of the act that makes the change. `since` is an
  effect date, shown only if a person annotated an exact one.
- `act_name`, `part_name`, `pronoun`, `join`, `spanish_date` — wording in Spanish.

Depends on: `models`. Tests: `tests/test_site.py`.

## `cli.py`
Typer CLI, entry point `hrct`.
- `app` — the Typer application.
- `fetch` command (`fetch(...)`) — capture the corpus; dry run unless `--execute`; options
  `--refresh`, `--allow-unverified`, `--only`, `--min-interval`, `--data-dir`, `--corpus`.
- `parse` command (`parse_cmd(...)`) — re-validate (ADR 0004) and parse the newest capture still VALID
  of each act; otherwise "cobertura insuficiente" and no blocks. Output in
  `data/blocks/<act_id>.jsonl`, or a local file with `--html` + `--act-id` (`--show N`).
  Changes to review go to `data/review.jsonl` (not with `--only`).
- `extract` command (`extract(...)`) — rules-based events in `data/events/rules.jsonl`; orders that give no
  event in `rules_not_understood.jsonl`. Prints only totals.
- `evaluate` command (`evaluate_cmd(...)`) — development result in `data/eval/development.json`; with `--final`,
  only the test acts, once, in `data/eval/final_report.json`. Needs `data/eval/frozen_commit.txt`.
- `site-data` command (`site_data(...)`) — reviewed changes and evidence paragraphs → `data/site.json`.
- `site` command (`site(...)`) — `data/site.json` → static pages in `site/`; `--data`, `--out`.
- `sheet-new` command (`sheet_new(...)`) — create the annotation sheet; `--sheet`, `--only`, `--test`.
- `sheet-convert` command (`sheet_convert(...)`) — sheet → `data/gold/*.jsonl` (`gold/prueba/` with `--test`);
  `--sheet`, `--out`.

Depends on: `corpus`, `evaluate`, `extract_rules`, `fetch`, `manifest`, `models`, `parse`, `review`, `sheet`, `site`,
`validate_capture`.
Tests: `tests/test_cli.py` (all but `fetch`).

---

Test coverage gaps (today): `corpus.py` and the `fetch` command have no direct tests;
`manifest.py` is only tested through the fetcher and `hrct parse`.
