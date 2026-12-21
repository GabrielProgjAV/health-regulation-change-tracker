## What changes

<!-- One or two sentences. -->

Closes #

## How it was tested

- [ ] `uv run ruff check .` and `uv run ruff format --check .`
- [ ] `uv run pytest`
- [ ] Manual check (describe):

## Checklist

- [ ] No "validity"/"vigente" claims; only explicit changes (ADR 0001)
- [ ] Editorial notes do not feed extraction (ADR 0002)
- [ ] Invalid/incomplete captures cannot become changes
- [ ] Tests do not use the network; fixtures are synthetic
- [ ] No downloaded legal text committed (`data/raw`, `data/cache`, `data/blocks`)
- [ ] No invented legal content (articles, texts, relations)
- [ ] Docs / README / CLAUDE.md updated if behaviour changed
