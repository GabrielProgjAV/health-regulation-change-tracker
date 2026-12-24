# CLAUDE.md — rules for agents

What the project is, its design principles, scope, stack and commands:
**[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)** (source of truth; read it before working).
Current state, pending decisions and risks: [docs/STATUS.md](docs/STATUS.md).

## How to find code

- **Read [docs/CODEMAP.md](docs/CODEMAP.md) first**, then open only the files you need.
- Every PR that adds, removes or changes a public function or class updates `docs/CODEMAP.md`
  in the same PR.

## Rules for agents

- **No requests to real sites without Gabriel's explicit confirmation.** Tests never use the network.
- **Never invent legal content**: no article numbers, texts or relations. Missing data → TODO + ask.
- Never add design principles on your own: propose them as a TODO in PROJECT_CONTEXT.md and let
  Gabriel decide.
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
  If no issue exists, ask Gabriel before creating one.
- Small commits with Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`).
- PR uses the template, links the issue with `Closes #N` (or `Refs #N` if it only covers part),
  and runs ruff + pytest locally first.
- Squash merge, done by Gabriel after review. Branch deleted on merge.
- When a task (issue / PR) is closed, update [docs/STATUS.md](docs/STATUS.md) (done / in progress /
  pending, decisions, risks).
- Roadmap: milestones M0-M6 and labels `type:*`, `area:*`, `needs-decision`, `blocked`.
