# Project context — Health Regulation Change Tracker (hrct)

Single source of truth for what this project is, its design principles, scope and stack.
Agent rules and the Git workflow live in [CLAUDE.md](CLAUDE.md); the code map in
[docs/CODEMAP.md](docs/CODEMAP.md).

## What it is

A portfolio project in Python by Gabriel (Systems Engineering student, Colombia). It tracks the
**explicit changes** (repeals, amendments, substitutions, additions) that a small corpus (12-15)
of Colombian health resolutions on **RIPS** and **electronic health invoicing** make to each other.
For each act it shows a timeline of explicit changes, with exact evidence: source act, article,
fragment, URL and capture date.

Example (from the project notes, to verify against the captured text): Resolución 948 de 2026,
art. 23, repeals Resoluciones 2275 de 2023, 558 de 2024 and 1884 de 2024.

It is NOT legal advice, does NOT rule on validity ("vigencia"), and does NOT replace the official
normograms.

## Design principles (mandatory)

1. Never rule on "vigencia". The only labels: "derogatoria expresa detectada", "cambios expresos
   detectados", "sin cambios expresos detectados en el corpus", "cobertura insuficiente"
   (`ChangeLabel` in `src/hrct/models.py`).
2. Always separate the normative body from the normogram's editorial notes. Notes never feed
   extraction; they are only a contrast during evaluation (ADR 0002).
3. A failed, truncated or unexpected capture can never become a normative change. It is marked
   INVALID/INCOMPLETE and the last valid capture is kept (`src/hrct/fetch.py`, cache holds only
   VALID bodies).
4. Store EVENTS per affected unit (act → article → numeral → literal). "Unresolved scope" never
   becomes "whole act". A target outside the corpus is flagged `target_in_corpus: false`.
5. Later there will be two extractors (rules, LLM-assisted) compared on a frozen test set. The LLM
   returns block ids, not free quotes; code rebuilds the fragment.
6. The demo must work without an API key. No server in production: the pipeline writes JSONL/JSON
   and a static site.
7. Conservative normalization: Unicode NFC + collapsed whitespace, original text always kept. Never
   NFKC.

> TODO (Gabriel decides; not principles yet): possible candidates noticed while writing this file:
> (a) *reproducibility*: every capture is identified by URL + timestamp + sha256 in
> `data/manifest.jsonl`, so any result can be traced to the exact bytes it came from;
> (b) *polite capture*: robots.txt, rate limit and no attempt to get around blocks.
> Today both are implemented in code but not written as principles.

## Scope

In scope:
- A fixed, hand-picked corpus of 12-15 acts listed in `corpus.yaml`.
- Explicit changes written in the body of acts in the corpus (effects `DEROGA`, `MODIFICA`,
  `SUSTITUYE`, `ADICIONA`; scopes `WHOLE_ACT`, `SPECIFIC_UNIT`, `UNRESOLVED`).
- Targets outside the corpus, flagged as not covered.
- Comparison of a rules-based and an LLM-assisted extractor on a frozen test set.
- A static site with per-act timelines.

Out of scope:
- Deciding whether an act is in force; tacit repeals; court decisions.
- Crawling: only the pages listed in the corpus are downloaded.
- Any server or API in production.

## Stack and commands

Python 3.12 managed with uv; httpx, beautifulsoup4 + lxml, pydantic v2, typer, pyyaml.
Dev: pytest, respx, ruff. Data in JSONL/JSON files, no database.
Later: jinja2 (static site), Anthropic SDK (experiment only). CI: GitHub Actions (ruff + pytest,
no secrets).

```bash
uv sync
uv run pytest                  # never uses the network
uv run ruff check . && uv run ruff format --check .
uv run hrct fetch              # dry run by default; --execute to download
uv run hrct parse --html tests/fixtures/act_basic.html --act-id co-minsalud-res-9001-2099 --show 8
```

Layout: `src/hrct/` (code, see [docs/CODEMAP.md](docs/CODEMAP.md)), `tests/` (+ synthetic
fixtures), `corpus.yaml`, `data/manifest.jsonl`, `docs/adr/`, `docs/annotation-guide.md`.

## Current state and open TODOs

- Day 1 done: models, normalization, polite fetcher, parser + capture validation against
  synthetic fixtures, CLI, tests, CI.
- `TODO(real-html)` block in `src/hrct/parse.py`: the real normogram HTML has not been inspected.
  Biggest risk: editorial notes in plain text (no markup) would leak into BODY.
- robots.txt policy decided ([ADR 0003](docs/adr/0003-robots-txt-policy.md)): 404 and other 4xx
  (except 429) are allowed; 429, 5xx, redirects, network errors or HTML instead of a robots file
  stop fetching. Issue #2 stays open: the real normogram robots.txt has not been read yet.
- Corpus has 2 of 12-15 acts, both `url_to_verify: true`.
- Open questions in `docs/annotation-guide.md`.
- Roadmap: GitHub milestones M0-M6.
