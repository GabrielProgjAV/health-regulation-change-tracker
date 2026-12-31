# Health Regulation Change Tracker

> **En español:** unas resoluciones de salud cambian a otras, y es fácil perderse.
> Esta herramienta muestra cuál cambió a cuál en RIPS y factura electrónica, con el párrafo exacto que lo ordena.
> No es asesoría legal ni dice si una norma sigue aplicando.

**Which Colombian health billing regulation changed which, and the exact paragraph that says so.**

In Colombia, one resolution amends another, a third one amends it again, and a later one repeals them all.
Finding out what happened to a single act means reading several of them. This project does that for
14 resolutions on health service records (RIPS), electronic invoicing and related billing rules, and links every
change to its source.

### [See the demo](https://gabrielprogjav.github.io/health-regulation-change-tracker/) (in Spanish)

[![Timeline of Resolución 2275 de 2023: two amendments in 2024 and a repeal in 2026](docs/img/demo.png)](https://gabrielprogjav.github.io/health-regulation-change-tracker/)

Not legal advice. It reports changes that are written in the text; it never says whether an act still applies.

[![CI](https://github.com/GabrielProgjAV/health-regulation-change-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/GabrielProgjAV/health-regulation-change-tracker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

## How it works

1. **Download** a fixed list of official pages, slowly and respecting robots.txt. The source is the normogram
   of the *Superintendencia Nacional de Salud*.
2. **Check** each page. If text is missing, the act is marked as incomplete and no change is taken from it.
3. **Separate** the text of the act from the notes of the editor. Notes never count as evidence.
4. **Annotate and compare.** A person reads the articles and writes down each change. Apart from that, a
   program with fixed rules looks for the same changes, and both lists are compared.
5. **Publish** a static site. It only shows changes reviewed by a person, each one with its paragraph.

## Results

How many of the changes found by a person did the rules find too? A hit needs the same two acts, the same kind of
change and the same part of the act.

### Final result: 9 changes in 3 acts, a small sample

Acts that were not used to write the rules. Measured once, on 2026-12-31, with the rules frozen at commit
[`c915798`](https://github.com/GabrielProgjAV/health-regulation-change-tracker/commit/c915798622a482c75220ba110054daa6714bb719).

| Found | Missed | Wrong |
|---|---|---|
| 9 of 9 (100%) | 0 | 0 |

Do not read too much into that 100%: 7 of the 9 changes are repeals of whole acts, and 6 of them are in a single
article. One test act, Resolución 2806 de 2022, turned out to be incomplete in the source and was replaced by
Resolución 1036 de 2022 **before** measuring. Report: [`final_report.json`](data/eval/final_report.json).

### Development: 14 changes in 9 acts, not the final result

The acts used to write the rules, so a good score is expected here.

| Found | Missed | Wrong |
|---|---|---|
| 14 of 14 (100%) | 0 | 0 |

## What I found in the source

Two of the 14 pages are incomplete in the normogram:

- **Resolución 2275 de 2023**: the page ends at article 21, but its own article 11 cites article 23.
- **Resolución 2806 de 2022**: its article 1 cites article 2, which is not on the page. The numbering jumps
  from 1 to 3.

A repeal can be in the missing part. So the tracker does not guess: it shows *cobertura insuficiente*
(insufficient coverage), still lists what other acts do to that act, and warns on the acts without changes that something
may be missing.

## Limits

- 14 acts and one source. Changes made by any other act are not seen.
- Only changes written expressly. Nothing that needs interpretation, and no court rulings.
- Only the articles are read for changes, not the annexes.
- The final result is 9 changes in 3 acts, with no case of an act that adds text to another.
- The normogram shows articles as amended later. If it does not say so in a note, we cannot tell.

## How I built it

I designed and led this project: I set the scope, made the design decisions and annotated the legal changes by
hand. I used AI coding assistants to write and review code under my direction, including a second model as an
external reviewer. The extraction rules themselves use no AI.

The agents worked under written [rules](CLAUDE.md): no legal content invented, no requests to real sites without my
approval, and no access to my answers while the rules were being written.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/). No API key and no downloads from the source.

```bash
uv sync
uv run pytest
uv run hrct site --data tests/fixtures/site_fictional.json --out site
```

Then open `site/index.html`: it is the same site with fictional acts. For the real one, use `--data data/site.json`.
All the commands are in [docs/cli.md](docs/cli.md).

## Design decisions

- [0001](docs/adr/0001-explicit-changes-not-validity.md): report explicit changes, never validity.
- [0002](docs/adr/0002-notes-separated-from-body.md): keep editorial notes apart from the text of the act.
- [0003](docs/adr/0003-robots-txt-policy.md): what to do when robots.txt is missing or cannot be read.
- [0004](docs/adr/0004-acts-published-incomplete.md): take no changes from an incomplete act, and say so.
- [0005](docs/adr/0005-text-quoted-for-another-act.md): do not read text quoted for another act as the act's own.
- [0006](docs/adr/0006-evidence-paragraphs-are-published.md): publish only the paragraph that proves a change.

## Data policy

Downloaded pages are never committed. The only legal text in this repository is the evidence paragraphs in
`data/site.json`, each one linked to its source. The tests use fictional acts written by hand.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md), the [code map](docs/CODEMAP.md) and the
[current status](docs/STATUS.md). The code is under the [MIT license](LICENSE).
