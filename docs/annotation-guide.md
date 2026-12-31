# Annotation guide (DRAFT)

> Status: draft for day 1. To be reviewed and completed after reading the real acts of the
> corpus. Every rule here must be checked against real examples before the frozen test set is
> built.

This guide explains how to annotate `ChangeEvent`s **by hand** (`extractor: MANUAL`). The manual
annotations become the gold set used to compare the rules-based extractor and the LLM-assisted
extractor.

## Golden rules

1. **Annotate only what the source text says explicitly.** No inference, no outside knowledge.
2. **Read only `BODY` blocks.** Editorial notes of the normogram (`EDITORIAL_NOTE`, `NEEDS_REVIEW`) are never
   evidence. You may look at them afterwards, to double-check you did not miss something.
3. **If you doubt, use `UNRESOLVED`.** An uncertain scope is never recorded as `WHOLE_ACT`.
4. **One event per affected unit.** "Repeals articles 3 and 5 of act B" is two events.
   "Repeals acts B, C and D" is three events.
5. **Evidence = block ids, not free quotes.** Each event lists the `BODY` block ids of the source
   act that contain the change. The fragment is reconstructed from those blocks.
6. **Targets outside the corpus are still annotated**, with `target_in_corpus: false`.

## Fields

| Field | How to fill it |
|---|---|
| `source_act_id` | Act whose text makes the change. |
| `source_unit` | Unit of the source act where the change is written (usually an article). |
| `target_act_id` | Act being changed. Canonical id, even if it is not in the corpus. |
| `target_unit` | Changed unit (article / parágrafo / numeral / literal). Empty for `WHOLE_ACT`. |
| `effect` | `DEROGA`, `MODIFICA`, `SUSTITUYE`, `ADICIONA` (see below). |
| `scope` | `WHOLE_ACT`, `SPECIFIC_UNIT`, `UNRESOLVED` (see below). |
| `evidence_block_ids` | `BODY` blocks of the source act, e.g. `res-948-2026/art-23/p-1`. |
| `publication_date` | Only if stated in a captured source. Otherwise empty. |
| `effective_date` | Only if the text states it explicitly. Otherwise empty (do not guess). |
| `review_status` | `ACCEPTED` for gold annotations; `CANDIDATE` / `REJECTED` for extractor output. |
| `target_in_corpus` | `true` if the target act is in `corpus.yaml`. |

## Effects

The effect follows the **operative verb used by the source act**. Typical wording is given as
guidance only; it must be confirmed against the real texts of the corpus.

- **`DEROGA`** (repeal): the source removes the target (whole act or unit) from the legal system.
  Typical wording: "deróguese", "deroga", "quedan derogados".
- **`MODIFICA`** (amend): the source changes part of the target's text, keeping the unit.
  Typical wording: "modifíquese", "modifica".
- **`SUSTITUYE`** (replace): the source replaces the whole text of a unit (or an annex) with a new
  text. Typical wording: "sustitúyase", "sustituye".
- **`ADICIONA`** (add): the source adds a new unit or text to the target (a new article, parágrafo,
  numeral, literal). Typical wording: "adiciónese", "adiciona".

## Scope

- **`WHOLE_ACT`**: the text clearly targets the entire act ("deróguese la Resolución X de AAAA").
  `target_unit` stays empty.
- **`SPECIFIC_UNIT`**: the text names the affected unit ("el artículo 5 de la Resolución X").
  `target_unit` is **required**.
- **`UNRESOLVED`**: you cannot tell from the text which unit (or whether the whole act) is
  affected, or the reference is ambiguous. **If you doubt, `UNRESOLVED`.**

## Worked example (to verify against the captured text)

Per the project notes, *Resolución 948 de 2026, artículo 23, deroga las Resoluciones 2275 de 2023,
558 de 2024 y 1884 de 2024*. Once the capture exists, this would be annotated as three events:

| source | target | effect | scope | target_in_corpus |
|---|---|---|---|---|
| res-948-2026, art. 23 | co-minsalud-res-2275-2023 | DEROGA | WHOLE_ACT | true |
| res-948-2026, art. 23 | co-…-res-558-2024 | DEROGA | WHOLE_ACT | depends on corpus |
| res-948-2026, art. 23 | co-…-res-1884-2024 | DEROGA | WHOLE_ACT | depends on corpus |

Evidence: the `BODY` block(s) of article 23 (e.g. `res-948-2026/art-23/p-1`). The issuer prefix
of 558/2024 and 1884/2024 must be checked before writing their ids.

## Open questions (to decide with real examples)

1. "Modifíquese el artículo 5, el cual quedará así: ..." replaces the whole text of the article
   but uses the verb *modificar*. Annotate `MODIFICA` (literal verb) or `SUSTITUYE` (actual
   effect)? Current proposal: literal verb, and note the case.
2. Generic repeal clauses ("deroga las disposiciones que le sean contrarias") have no
   identifiable target: proposal is **no event**. Confirm.
3. Changes to annexes (anexos técnicos): how to name the target unit.
4. Repeals with deferred effect ("a partir del ..."): only fill `effective_date` if the date is
   explicit in the text.
5. An act that changes itself (e.g. transitional articles): in scope or not?
6. A change written inside quoted text. Article 20 of Resolución 2335 de 2023 repeals other acts, and its
   current text was given by Resolución 1886 de 2024 (before, by Resolución 636 de 2024). Which act is the
   source of those repeals: the one whose article it is, the one that wrote the text, or both? Until
   it is decided they stay in the review list (ADR 0005), credited to no act.
