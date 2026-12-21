# Health Regulation Change Tracker (hrct)

[![CI](https://github.com/GabrielProgjAV/health-regulation-change-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/GabrielProgjAV/health-regulation-change-tracker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Tracks the **explicit changes** (repeals, amendments, substitutions, additions) that Colombian
health regulations make to each other, for a small corpus (12-15 resolutions) on **RIPS** and
**electronic health invoicing**, with the exact evidence for every change: source act, article,
text fragment, URL and capture date.

For example, a timeline entry looks like: *Resolution 948 of 2026, article 23, repeals
Resolutions 2275 of 2023, 558 of 2024 and 1884 of 2024*, linked to the captured text of that
article.

## What it is NOT

- **Not legal advice.** Nothing here should be used to make legal or compliance decisions.
- **It does not rule on validity ("vigencia").** It only reports explicit changes found in the
  text of the acts in its corpus. Tacit repeals, court rulings, loss of force and anything outside
  the corpus are out of scope. The only labels it uses are:

  | Label | Meaning |
  |---|---|
  | `EXPRESS_REPEAL_DETECTED` — *derogatoria expresa detectada* | An act in the corpus expressly repeals it. |
  | `EXPRESS_CHANGES_DETECTED` — *cambios expresos detectados* | Acts in the corpus expressly change some of its units. |
  | `NO_EXPRESS_CHANGES_IN_CORPUS` — *sin cambios expresos detectados en el corpus* | Nothing found **in this corpus**. It does not mean "in force". |
  | `INSUFFICIENT_COVERAGE` — *cobertura insuficiente* | We cannot say anything reliable (missing or invalid captures, unresolved scope...). |

- **Not a replacement for the official normograms** (Supersalud, Minsalud, SUIN-Juriscol, Diario
  Oficial). Always check the official source.
- **Not a crawler.** It downloads a fixed, hand-picked list of pages, slowly, honouring robots.txt.

## How it works

```
corpus.yaml ──fetch──> data/raw + data/manifest.jsonl ──validate──> VALID captures only
            ──parse──> blocks (BODY | EDITORIAL_NOTE) ──extract (later)──> change events
            ──build (later)──> static site
```

Key rules (see [`docs/adr/`](docs/adr/)):

1. Explicit changes, never "validity" ([ADR 0001](docs/adr/0001-explicit-changes-not-validity.md)).
2. Editorial notes of the normogram are kept apart from the normative body and never feed
   extraction; they are only used as a contrast during evaluation
   ([ADR 0002](docs/adr/0002-notes-separated-from-body.md)).
3. A failed, truncated or unexpected capture is marked `INVALID`/`INCOMPLETE` and can never become
   a change; the last valid capture is kept.
4. Events are stored per affected unit (act → article → numeral → literal). An unresolved scope
   stays `UNRESOLVED`; a target outside the corpus is flagged as not covered.
5. Conservative normalization: Unicode NFC + collapsed whitespace, original text always kept.
   No NFKC.
6. The demo works without any API key: the pipeline writes JSONL/JSON and a static site.

## Getting started

Requirements: [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 if needed).

```bash
uv sync                      # create .venv and install dependencies
uv run pytest                # tests (no network access)
uv run ruff check .          # lint
uv run ruff format --check . # formatting
```

CLI:

```bash
# Dry run (default): shows what would be downloaded. No network access.
uv run hrct fetch

# Really download. Acts with `url_to_verify: true` are skipped unless --allow-unverified.
uv run hrct fetch --execute [--only co-minsalud-res-2275-2023] [--refresh]

# Parse the last valid capture of each act into data/blocks/<act_id>.jsonl
uv run hrct parse

# Parse a local HTML file (e.g. a synthetic fixture) and print the first blocks
uv run hrct parse --html tests/fixtures/act_basic.html --act-id co-minsalud-res-9001-2099 --show 8
```

## Data policy

- `data/raw/`, `data/cache/` and `data/blocks/` are git-ignored: downloaded legal texts are never
  committed.
- `data/manifest.jsonl` (URL, timestamp, sha256, HTTP status, validation result per capture) is
  committed.
- Test fixtures in `tests/fixtures/` are **synthetic, hand-written HTML** about fictional acts.

## Project status

**Day 1 — scaffolding.**

Done:
- Pydantic models: `LegalAct`, `Capture`, `Block`, `ChangeEvent` (model only).
- Conservative normalization.
- Polite fetcher: robots.txt check, rate limit, backoff, cache-first, dry run by default, manifest.
- Parser (HTML → blocks, notes separated from body) **written against synthetic fixtures only**.
- Capture validation (status, title, articles, truncation, error pages, size drop).
- Tests without network, CI (ruff + pytest).

Not yet:
- Inspect real normogram pages and adapt the parser (see the `TODO(real-html)` block in
  `src/hrct/parse.py`).
- Close the 12-15 act corpus.
- Manual annotation of events ([draft guide](docs/annotation-guide.md)), rules-based extractor,
  LLM-assisted extractor, frozen evaluation set, static site.

## Repository layout

```
src/hrct/          models, normalize, fetch, parse, validate_capture, corpus, manifest, cli
tests/             pytest suite + synthetic HTML fixtures
corpus.yaml        list of acts in the corpus
data/              manifest.jsonl (committed); raw/ and cache/ (ignored)
docs/adr/          architecture decision records
docs/annotation-guide.md
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Project context: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md);
code map: [docs/CODEMAP.md](docs/CODEMAP.md); rules for AI agents: [CLAUDE.md](CLAUDE.md).

## License

[MIT](LICENSE) for the code. The regulations themselves are public Colombian legal texts and are
not redistributed in this repository.
