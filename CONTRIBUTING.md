# Contributing

This is a personal portfolio project, but it follows a normal GitHub workflow.

1. Every change starts from an **issue** (use the templates).
2. Create a branch from `main`: `feat/<short-name>`, `fix/…`, `docs/…`, `chore/…`, `test/…`,
   `research/…`.
3. Commit in small steps using [Conventional Commits](https://www.conventionalcommits.org/).
4. Before opening a PR:
   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run pytest
   ```
5. Open a PR with the template and `Closes #<issue>`. `main` is protected: CI must pass.
   PRs are squash-merged.

Ground rules (see [CLAUDE.md](CLAUDE.md) and [docs/adr/](docs/adr/)):

- Never claim a regulation is "in force"; track explicit changes only.
- Editorial notes never feed extraction.
- Tests never touch the network; fixtures are synthetic HTML about fictional acts.
- Never commit downloaded legal texts (`data/raw/`, `data/cache/`, `data/blocks/`).
