# Annotation guide (DRAFT)

> Status: questions 1-6 decided by Gabriel on 2026-12-31 (#9).

This guide explains how to annotate `ChangeEvent`s **by hand** (`extractor: MANUAL`). The manual
annotations become the gold set used to compare the rules-based extractor and the LLM-assisted
extractor.

## How to annotate

1. `uv run hrct sheet-new` creates `data/annotation/annotation.xlsx`. It never overwrites a sheet, and
   the sheet is never committed because it holds legal text.
2. **Lectura**: read one act at a time. Column `Zona` tells articles from annexes, and `Marca` says if
   the block is quoted (`Citado`) or was given by another act (`Dado por otra norma`). The sheet does
   not name that other act and highlights nothing, so it does not suggest answers.
3. **Cambios**: one row per change.
   - `Bloques de evidencia`: ids copied from Lectura, separated by spaces or commas.
   - `Norma afectada`: like "Resolución 9000 de 2099". `Entidad` (e.g. minsalud) only if that act is not
     in the corpus.
   - `Parte afectada`: like "art 5 par 2 num 1 lit b", "art 5 par único" or "anexo 1".
   - `Duda`: "sí" leaves the row out until the doubt is solved.
4. **Control**: mark `Revisada` with "sí" when its articles are completely read, also if it changes nothing.
   Rows of an act that is not marked are not converted.
5. `uv run hrct sheet-convert` writes `data/gold/events.jsonl` and `data/gold/annotated_acts.jsonl`. With any
   problem it lists the rows to fix and writes nothing.

An act without a complete capture is listed in Control as "no se anota" (ADR 0004). Marking it as
"Revisada" is an error.

`sheet-convert` also stops at a formula whose result is not saved in the file. It warns if `Entidad`
contradicts the act of the corpus with the same type, number and year.

## What is read

- **Only the articles, in blocks that are not marked.** The preamble, the annexes, chapter headings and
  the closing are out of scope, and so is text quoted or given by another act. The rules extractor reads
  exactly the same blocks.
- `Revisada: sí` therefore means "all the articles of this act are read", not its annexes.
- An annex can still be the **affected part** of a change that an article orders.

## Development and test acts (#12)

- The first 10 acts of the corpus are for **development**: their text has been read and discussed while
  building the parser, and one of them is the worked example below.
- 2 or 3 **new acts are kept only for measuring**. Their content is not shown or discussed, and no
  extractor or rule is adjusted with them.
- The test acts have `eval_group: prueba` in `corpus.yaml` and their own sheet, `annotation-prueba.xlsx`
  (`hrct sheet-new --test`, `hrct sheet-convert --test`). They are annotated **before** the extractor runs on
  them; `hrct extract` leaves them out.
- Metrics on the first 10 acts are always shown as **"desarrollo"**, never as the final result. The
  final result comes only from the new acts.
- `data/annotation/` and `data/gold/` are not read by anyone who develops an extractor.

## Golden rules

1. **Annotate only what the source text says explicitly.** No inference, no outside knowledge.
2. **Read only `BODY` blocks of the articles** (see "What is read"). Editorial notes of the normogram (`EDITORIAL_NOTE`, `NEEDS_REVIEW`) are never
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

## Decided questions (#9)

1. "Modifíquese el artículo 5, el cual quedará así: ...": **`MODIFICA`**, the literal verb, even if the
   whole text is replaced.
2. Generic repeal clauses ("deroga las disposiciones que le sean contrarias"): **no event**.
3. Changes to annexes: **the annex is the affected part** (`Una parte`, "anexo 1"). "Anexo 1" and
   "anexo técnico 1" are the same annex (`annex-1`). Outside articles, nothing else can be a target.
4. Deferred effect: `effective_date` **only for an exact date** in the text, not for a term such as "six
   months later".
5. An act that changes itself: **out of scope**.
6. A change written inside marked text (quoted, or given by another act): **stays in the review list and
   is not evaluated** (ADR 0005). If it is annotated, the converter leaves it out and says so.
