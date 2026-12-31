# ADR 0001: Track explicit changes, not "validity"

- Status: accepted
- Date: 2026-12-16; amended 2026-12-24 (two separate facts per act)

## Context

The obvious question about a regulation is "is it still in force?" ("¿está vigente?"). Answering
it correctly requires much more than the texts in a small corpus:

- **Tacit repeals** ("deroga las disposiciones que le sean contrarias") need legal interpretation of
  conflicts between norms.
- **Court decisions** (nullity, unconstitutionality) live outside the corpus.
- **Temporary effects**: transition periods, deferred effective dates, suspensions.
- **Coverage**: an act can be changed by another act we never captured.

A tool that prints "VIGENTE" next to a resolution makes a legal claim it cannot back up, and a
wrong "in force" label is worse than no label at all, because people would rely on it.

What *can* be checked mechanically and shown with evidence is narrower: **act A, unit X, says in
its own text that it repeals / amends / replaces / adds to act B, unit Y.**

## Decision

1. The system records **explicit change events** (`ChangeEvent`) per affected unit, each with
   evidence block ids pointing at the exact text of the source act.
2. There is **no validity field** anywhere in the data model and no label that says or implies
   "in force". The only per-act labels are:
   - `EXPRESS_REPEAL_DETECTED` — derogatoria expresa detectada
   - `EXPRESS_CHANGES_DETECTED` — cambios expresos detectados
   - `NO_EXPRESS_CHANGES_IN_CORPUS` — sin cambios expresos detectados en el corpus
   - `INSUFFICIENT_COVERAGE` — cobertura insuficiente

   They are shown as **two separate facts**: the changes the act receives (first three labels) and
   whether its own text is covered (the last one). An act can show both, e.g. an express repeal and
   "cobertura insuficiente" (ADR 0004). `ChangeLabel` still mixes them; the model changes in M3, when
   labels start being computed.
3. Scope is explicit: `WHOLE_ACT`, `SPECIFIC_UNIT` or `UNRESOLVED`. **`UNRESOLVED` is never
   promoted to `WHOLE_ACT`.**
4. Targets outside the corpus are kept and flagged `target_in_corpus = false` ("not covered").
5. Generic clauses without an identifiable target (e.g. "las disposiciones que le sean
   contrarias") are not turned into events.

## Consequences

- Positive: every claim is traceable to a text fragment and a capture (URL + date + hash).
- Positive: the extractors (rules vs. LLM) can be evaluated on a precise, checkable task.
- Negative: users who want a yes/no "in force" answer will not get one. The README and the UI must
  say so clearly.
- Negative: an act with label `NO_EXPRESS_CHANGES_IN_CORPUS` may still be repealed by something
  outside the corpus. The label text says "in the corpus" on purpose.
