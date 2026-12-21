# CLAUDE.md — Health Regulation Change Tracker (hrct)

Context for AI agents (and humans) working on this repository.

## What this project is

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

## Stack and commands

Python 3.12 managed with uv; httpx, beautifulsoup4 + lxml, pydantic v2, typer, pyyaml.
Dev: pytest, respx, ruff. Later: jinja2 (static site), Anthropic SDK (experiment only).

```bash
uv sync
uv run pytest                  # never uses the network
uv run ruff check . && uv run ruff format --check .
uv run hrct fetch              # dry run by default; --execute to download
uv run hrct parse --html tests/fixtures/act_basic.html --act-id co-minsalud-res-9001-2099 --show 8
```

Layout: `src/hrct/` (models, normalize, fetch, parse, validate_capture, corpus, manifest, cli),
`tests/` (+ synthetic fixtures), `corpus.yaml`, `data/manifest.jsonl`, `docs/adr/`,
`docs/annotation-guide.md`.

## Rules for agents

- **No requests to real sites without Gabriel's explicit confirmation.** Tests never use the network.
- **Never invent legal content**: no article numbers, texts or relations. Missing data → TODO + ask.
- Test fixtures are **synthetic hand-written HTML** about fictional acts. Never copy real pages
  into the repo. `data/raw/`, `data/cache/`, `data/blocks/` are git-ignored.
- Code, names, README and docs in **English**; explanations to Gabriel in **Spanish**.
- If something in the plan looks wrong, say so before changing it.
- Do not add AI co-author trailers or "generated with" footers to commits or PRs.

## Git / GitHub workflow

- Repo: https://github.com/GabrielProgjAV/health-regulation-change-tracker (public, MIT).
- **Never push to `main`** unless Gabriel says so. `main` is protected: changes arrive by PR with
  green CI (`lint-and-test`).
- One issue → one branch: `feat/…`, `fix/…`, `docs/…`, `chore/…`, `test/…`, `research/…`.
- Small commits with Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`).
- PR uses the template, links the issue with `Closes #N`, runs ruff + pytest locally first.
- Squash merge, done by Gabriel after review. Branch deleted on merge.
- Roadmap: milestones M0-M6 and labels `type:*`, `area:*`, `needs-decision`, `blocked`.

## Current state and open TODOs

- Day 1 done: models, normalization, polite fetcher, parser + capture validation against
  synthetic fixtures, CLI, tests, CI.
- `TODO(real-html)` block in `src/hrct/parse.py`: the real normogram HTML has not been inspected.
  Biggest risk: editorial notes in plain text (no markup) would leak into BODY.
- robots.txt returning 404 is treated as "unreadable" (stops fetching); policy pending decision.
- Corpus has 2 of 12-15 acts, both `url_to_verify: true`.
- Open questions in `docs/annotation-guide.md`.
