"""Command line: ``hrct fetch``, ``hrct parse``, ``hrct extract`` and the annotation sheet."""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from hrct.corpus import load_corpus
from hrct.evaluate import Report, changed_since, evaluate, write_final
from hrct.extract_rules import NotUnderstood, extract_changes
from hrct.fetch import DiskCache, FetchConfig, Fetcher, FetchOutcome
from hrct.manifest import usable_captures
from hrct.models import (
    CHANGE_LABEL_DISPLAY_ES,
    AnnotatedAct,
    Capture,
    CaptureStatus,
    ChangeEvent,
    ChangeLabel,
    EvalGroup,
    LegalAct,
)
from hrct.parse import ParseResult, parse_html
from hrct.review import changes_to_review
from hrct.sheet import convert_sheet, create_sheet
from hrct.site import (
    SiteData,
    SiteScore,
    build_site,
    collect,
    load_summaries,
    load_transcription,
)
from hrct.validate_capture import CaptureCheck, validate_capture

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Health Regulation Change Tracker: capture and parse a small corpus of "
    "Colombian health regulations. Tracks explicit changes; never rules on validity.",
)

CorpusOpt = Annotated[Path, typer.Option("--corpus", help="Corpus YAML file.")]
DataDirOpt = Annotated[Path, typer.Option("--data-dir", help="Data directory.")]
OnlyOpt = Annotated[
    list[str] | None, typer.Option("--only", help="Only these act ids (repeatable).")
]
VerboseOpt = Annotated[bool, typer.Option("--verbose", "-v", help="Show debug logs.")]

_PROBLEM_OUTCOMES = {FetchOutcome.FAILED, FetchOutcome.SKIPPED_ROBOTS_UNREADABLE}


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _select(acts: list[LegalAct], only: list[str] | None) -> list[LegalAct]:
    if not only:
        return acts
    known = {act.id for act in acts}
    unknown = sorted(set(only) - known)
    if unknown:
        raise typer.BadParameter(f"not in corpus: {', '.join(unknown)}", param_hint="--only")
    return [act for act in acts if act.id in only]


@app.command()
def fetch(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    execute: Annotated[
        bool,
        typer.Option(
            "--execute/--dry-run",
            help="--dry-run (default) only shows what would be downloaded. "
            "--execute really downloads.",
        ),
    ] = False,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Download again even if the URL is cached.")
    ] = False,
    allow_unverified: Annotated[
        bool,
        typer.Option("--allow-unverified", help="Also fetch acts marked url_to_verify: true."),
    ] = False,
    only: OnlyOpt = None,
    min_interval: Annotated[
        float, typer.Option("--min-interval", min=1.0, help="Minimum seconds between requests.")
    ] = 5.0,
    verbose: VerboseOpt = False,
) -> None:
    """Capture the corpus pages (polite, cache-first, dry run by default)."""
    _setup_logging(verbose)
    acts = _select(load_corpus(corpus), only)
    config = FetchConfig(data_dir=data_dir, min_interval_s=min_interval)

    if execute:
        typer.echo(f"EXECUTE: downloading up to {len(acts)} act(s), 1 request / {min_interval:g}s")
    else:
        typer.echo("DRY RUN: nothing will be downloaded (pass --execute to download)")

    with Fetcher(config) as fetcher:
        results = fetcher.run(
            acts, execute=execute, refresh=refresh, allow_unverified=allow_unverified
        )

    for result in results:
        typer.echo(f"{result.outcome:<26} {result.act_id:<28} {result.url}")
        if result.message:
            typer.echo(f"{'':<26} -> {result.message}")

    if any(r.outcome in _PROBLEM_OUTCOMES for r in results):
        raise typer.Exit(code=1)


@app.command("parse")
def parse_cmd(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    only: OnlyOpt = None,
    html: Annotated[
        Path | None,
        typer.Option("--html", help="Parse a local HTML file instead (needs --act-id)."),
    ] = None,
    act_id: Annotated[str | None, typer.Option("--act-id", help="Act id for --html.")] = None,
    show: Annotated[int, typer.Option("--show", help="Print the first N blocks.")] = 0,
    verbose: VerboseOpt = False,
) -> None:
    """Parse the newest VALID capture of each act into blocks (data/blocks/<act_id>.jsonl).

    Every capture is validated again with the current rules; the status stored in the
    manifest is not trusted. An act without a usable capture gets no blocks, so no change
    can be extracted from it (ADR 0004). Changes written in text that was quoted or given by
    another act go to data/review.jsonl for a person to decide.
    """
    _setup_logging(verbose)

    if html is not None:
        if not act_id:
            raise typer.BadParameter("--html needs --act-id", param_hint="--act-id")
        result = parse_html(html.read_bytes(), act_id)
        _print_summary(result, show)
        return

    out_dir = data_dir / "blocks"
    manifest_path = FetchConfig(data_dir=data_dir).manifest_path
    missing = 0
    results: list[ParseResult] = []
    for act in _select(load_corpus(corpus), only):
        out_path = out_dir / f"{act.id}.jsonl"
        body, check = _usable_body(data_dir, usable_captures(manifest_path, act.id), act)
        if body is None:
            if check is None:
                typer.echo(
                    f"{act.id}: no usable capture available; run `hrct fetch --execute` first"
                )
            else:
                label = ChangeLabel.INSUFFICIENT_COVERAGE
                typer.echo(f"{act.id}: {label} ({CHANGE_LABEL_DISPLAY_ES[label]})")
                typer.echo(f"  capture is {check.status} under the current rules; not parsed")
                for reason in check.reasons:
                    typer.echo(f"  - {reason}")
                _print_check_warnings(check)
            out_path.unlink(missing_ok=True)  # blocks of an older run must not be used
            missing += 1
            continue
        result = parse_html(body, act.id)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            "".join(block.model_dump_json() + "\n" for block in result.blocks),
            encoding="utf-8",
            newline="\n",
        )
        results.append(result)
        _print_summary(result, show)
        _print_check_warnings(check, already_shown=result.warnings)
        typer.echo(f"  -> {out_path}")

    _report_changes_to_review(results, data_dir / "review.jsonl", write=not only)

    if missing:
        raise typer.Exit(code=1)


SheetArg = Annotated[
    Path | None,
    typer.Option("--sheet", help="Annotation spreadsheet (.xlsx). Default: the one of the group."),
]
TestOpt = Annotated[
    bool, typer.Option("--test", help="Use the test acts and their own sheet and gold folder.")
]
SHEETS = {
    EvalGroup.DEVELOPMENT: Path("data/annotation/annotation.xlsx"),
    EvalGroup.TEST: Path("data/annotation/annotation-prueba.xlsx"),
}


def _group(test: bool) -> EvalGroup:
    return EvalGroup.TEST if test else EvalGroup.DEVELOPMENT


def _gold_dir(data_dir: Path, group: EvalGroup) -> Path:
    """Apart, so converting one sheet never replaces the answers of the other."""
    return data_dir / "gold" / "prueba" if group is EvalGroup.TEST else data_dir / "gold"


@app.command("sheet-new")
def sheet_new(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    sheet: SheetArg = None,
    only: OnlyOpt = None,
    test: TestOpt = False,
) -> None:
    """Create an empty annotation sheet from the captured acts. Never overwrites one.

    Development and test acts never share a sheet.
    """
    group = _group(test)
    sheet = sheet or SHEETS[group]
    chosen = [a for a in _select(load_corpus(corpus), only) if a.eval_group is group]
    if not chosen:
        typer.echo(f"no acts of the group {group.value!r}; nothing was written")
        raise typer.Exit(code=1)
    acts = [(act, _parse_usable(data_dir, act)) for act in chosen]
    try:
        create_sheet(sheet, acts)
    except FileExistsError:
        typer.echo(f"{sheet} already exists and may hold annotations; nothing was written")
        raise typer.Exit(code=1) from None
    for act, result in acts:
        if result is None:
            typer.echo(f"{act.id}: no usable capture; listed in Control, not annotated")
    typer.echo(f"created {sheet} with {sum(r is not None for _, r in acts)} act(s) to read")


@app.command("sheet-convert")
def sheet_convert(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    sheet: SheetArg = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output folder. Default: <data-dir>/gold, or gold/prueba."),
    ] = None,
    test: TestOpt = False,
) -> None:
    """Convert the annotation sheet into events.jsonl and annotated_acts.jsonl.

    With any problem nothing is written, so a half-converted sheet is never used.
    """
    group = _group(test)
    sheet = sheet or SHEETS[group]
    if not sheet.is_file():
        raise typer.BadParameter(f"{sheet} does not exist", param_hint="--sheet")
    acts = load_corpus(corpus)
    results = [r for act in acts if (r := _parse_usable(data_dir, act)) is not None]
    converted = convert_sheet(sheet, acts, results)
    members = {act.id for act in acts if act.eval_group is group}
    converted.problems += [
        f"{act.act_id} is not of the group {group.value!r}; check --test"
        for act in converted.reviewed
        if act.act_id not in members
    ]
    for message in converted.pending:
        typer.echo(f"NOT CONVERTED  {message}")
    for message in converted.warnings:
        typer.echo(f"WARNING        {message}")
    for message in converted.problems:
        typer.echo(f"PROBLEM        {message}")
    if converted.problems:
        typer.echo(f"{len(converted.problems)} problem(s) to fix; nothing was written")
        raise typer.Exit(code=1)
    folder = out or _gold_dir(data_dir, group)
    folder.mkdir(parents=True, exist_ok=True)
    for name, items in (
        ("events.jsonl", converted.events),
        ("annotated_acts.jsonl", converted.reviewed),
    ):
        (folder / name).write_text(
            "".join(item.model_dump_json() + "\n" for item in items),
            encoding="utf-8",
            newline="\n",
        )
    typer.echo(
        f"{len(converted.events)} event(s) from {len(converted.reviewed)} reviewed act(s), "
        f"{len(converted.pending)} row(s) not converted -> {folder}"
    )


@app.command()
def extract(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
) -> None:
    """Extract explicit changes with rules, no AI (data/events/rules.jsonl).

    Orders that give no event go to data/events/rules_not_understood.jsonl. Only totals are
    printed, so running it does not show answers to a person who is still annotating. Test acts
    are left out: only `hrct evaluate --final` reads them, after a person has annotated them.
    """
    acts = load_corpus(corpus)
    events: list[ChangeEvent] = []
    not_understood: list[NotUnderstood] = []
    read = 0
    for act in acts:
        if act.eval_group is EvalGroup.TEST:
            continue
        result = _parse_usable(data_dir, act)
        if result is None:
            typer.echo(f"{act.id}: no usable capture; nothing is extracted from it")
            continue
        read += 1
        extraction = extract_changes(result, acts)
        events += extraction.events
        not_understood += extraction.not_understood
    folder = data_dir / "events"
    folder.mkdir(parents=True, exist_ok=True)
    for name, lines in (
        ("rules.jsonl", [e.model_dump_json() for e in events]),
        (
            "rules_not_understood.jsonl",
            [json.dumps(asdict(n), ensure_ascii=False) for n in not_understood],
        ),
    ):
        text = "".join(line + "\n" for line in lines)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    typer.echo(
        f"{read} act(s) read: {len(events)} candidate event(s), "
        f"{len(not_understood)} not understood -> {folder}"
    )


FROZEN_COMMIT = "eval/frozen_commit.txt"
FINAL_REPORT = "eval/final_report.json"


@app.command("evaluate")
def evaluate_cmd(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    final: Annotated[
        bool,
        typer.Option("--final", help="Final result, only with the test acts. It runs once."),
    ] = False,
) -> None:
    """Compare the rules with the manual annotations: development acts, or --final.

    The two results are never added up. --final needs every test act reviewed and the rules
    as in data/eval/frozen_commit.txt, and it writes a report that cannot be repeated.
    """
    final_path, commit = data_dir / FINAL_REPORT, ""
    if final:
        commit = _frozen_commit(data_dir, final_path)
    group = _group(final)
    acts, gold_dir = load_corpus(corpus), _gold_dir(data_dir, group)
    gold = _read_jsonl(gold_dir / "events.jsonl", ChangeEvent)
    reviewed = _read_jsonl(gold_dir / "annotated_acts.jsonl", AnnotatedAct)
    extracted: dict[str, tuple[list[ChangeEvent], int]] = {}
    for act in acts:
        if act.eval_group is group and (result := _parse_usable(data_dir, act)) is not None:
            extraction = extract_changes(result, acts)
            extracted[act.id] = (extraction.events, len(extraction.not_understood))
    report = evaluate(group, acts, gold, reviewed, extracted)

    if not final:
        path = data_dir / "eval" / "development.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.as_json(), encoding="utf-8", newline="\n")
        _print_report("DESARROLLO: no es el resultado final", report, path)
        return
    manifest = FetchConfig(data_dir=data_dir).manifest_path
    problems = [f"{i} is not reviewed yet" for i in report.not_reviewed]
    problems += [
        f"{i} has no capture" for i in report.insufficient_coverage
        if not usable_captures(manifest, i)
    ]  # fmt: skip
    if problems or not report.acts:
        typer.echo(f"not measured; {', '.join(problems) or 'there are no test acts to measure'}")
        raise typer.Exit(code=1)
    write_final(final_path, report, commit, datetime.now(UTC))
    _print_report(f"RESULTADO FINAL: reglas del commit {commit[:7]}", report, final_path)


def _frozen_commit(data_dir: Path, final_path: Path) -> str:
    """The commit of the frozen rules, if a final result can be measured now."""
    frozen = data_dir / FROZEN_COMMIT
    if final_path.exists():
        problem = f"the final result was already measured: {final_path}"
    elif not frozen.is_file():
        problem = f"the rules are not frozen: {frozen} does not exist"
    else:
        commit = frozen.read_text(encoding="utf-8").strip()
        try:
            changed = changed_since(commit, Path.cwd())
        except ValueError as error:
            problem = str(error)
        else:
            if not changed:
                return commit
            problem = f"changed since the frozen commit: {', '.join(changed)}"
    typer.echo(f"not measured; {problem}")
    raise typer.Exit(code=1)


def _read_jsonl[T: (ChangeEvent, AnnotatedAct)](path: Path, model: type[T]) -> list[T]:
    if not path.is_file():
        typer.echo(f"{path} does not exist; run `hrct sheet-convert` first")
        raise typer.Exit(code=1)
    lines = path.read_text(encoding="utf-8").splitlines()
    return [model.model_validate_json(line) for line in lines if line]


def _print_report(title: str, report: Report, path: Path) -> None:
    typer.echo(title)
    typer.echo(f"  normas medidas: {len(report.acts)}")
    for name, acts in (
        ("sin revisar", report.not_reviewed),
        ("cobertura insuficiente", report.insufficient_coverage),
    ):
        if acts:
            typer.echo(f"  no cuentan, {name}: {', '.join(acts)}")
    score = report.strict
    typer.echo(
        f"  aciertos {score.hits}, falsos positivos {score.false_positives}, "
        f"omitidos {score.missed}"
    )
    for name, each in (
        ("cambio completo", report.strict),
        ("solo normas y efecto", report.acts_and_effect),
    ):
        typer.echo(f"  {name}: precisión {each.precision}, cobertura {each.recall}")
    typer.echo(f"  no entendidos: {report.not_understood}")
    typer.echo(f"  -> {path}")


@app.command("site-data")
def site_data(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    featured: Annotated[
        str, typer.Option("--featured", help="Act that opens the home page.")
    ] = "co-minsalud-res-2275-2023",
    summaries: Annotated[
        Path, typer.Option("--summaries", help="One-line summaries written by a person.")
    ] = Path("summaries.yaml"),
) -> None:
    """Gather what the site shows in data/site.json: reviewed changes and their evidence.

    The evidence paragraphs are the only legal text in it (ADR 0006).
    """
    acts = load_corpus(corpus)
    events: list[ChangeEvent] = []
    reviewed: list[AnnotatedAct] = []
    for group in EvalGroup:
        folder = _gold_dir(data_dir, group)
        if group is EvalGroup.TEST and not folder.is_dir():
            continue  # no test acts annotated yet
        events += _read_jsonl(folder / "events.jsonl", ChangeEvent)
        reviewed += _read_jsonl(folder / "annotated_acts.jsonl", AnnotatedAct)
    captures = {}
    manifest = FetchConfig(data_dir=data_dir).manifest_path
    for act in acts:
        history = usable_captures(manifest, act.id)
        body, _ = _usable_body(data_dir, history, act)
        captures[act.id] = None
        if body is not None:
            sha256 = hashlib.sha256(body).hexdigest()
            day = max(c.captured_at for c in history if c.content_sha256 == sha256).date()
            captures[act.id] = (parse_html(body, act.id).blocks, day)
    data, left_out = collect(
        acts,
        events,
        reviewed,
        captures,
        featured,
        summaries=load_summaries(summaries),
        transcribed=load_transcription(summaries.with_name("transcription.yaml")),
        development=_site_score(data_dir / "eval" / "development.json"),
        final=_site_score(data_dir / FINAL_REPORT),
    )
    for act_id in left_out:
        typer.echo(f"{act_id}: not reviewed yet; left out of the site")
    path = data_dir / "site.json"
    path.write_text(data.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n")
    typer.echo(f"{len(data.acts)} act(s), {len(data.changes)} change(s) -> {path}")


@app.command("site")
def site(
    data: Annotated[Path, typer.Option("--data", help="File written by `hrct site-data`.")] = Path(
        "data/site.json"
    ),
    out: Annotated[Path, typer.Option("--out", help="Output folder.")] = Path("site"),
) -> None:
    """Build the static site from one JSON file. Needs no captures and no network."""
    if not data.is_file():
        raise typer.BadParameter(f"{data} does not exist", param_hint="--data")
    pages = build_site(SiteData.model_validate_json(data.read_text(encoding="utf-8")), out)
    typer.echo(f"{len(pages)} page(s) -> {out}")


def _site_score(path: Path) -> SiteScore | None:
    if not path.is_file():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    return SiteScore(acts=len(report["acts"]), **report["strict"])


def _parse_usable(data_dir: Path, act: LegalAct) -> ParseResult | None:
    captures = usable_captures(FetchConfig(data_dir=data_dir).manifest_path, act.id)
    body, _ = _usable_body(data_dir, captures, act)
    return parse_html(body, act.id) if body is not None else None


def _report_changes_to_review(results: list[ParseResult], path: Path, *, write: bool) -> None:
    items = changes_to_review(results)
    if items:
        typer.echo(f"TO REVIEW: {len(items)} article(s) with changes not credited to any act")
    for item in items:
        typer.echo(f"  {item.article.act or 'unknown act'}, article {item.article.article or '?'}")
        for evidence in item.evidence:
            source = evidence.text_from
            given_by = f" (text given by {source.act or 'unknown act'})" if source else ""
            typer.echo(f"  - {evidence.origin}: {evidence.block_id}{given_by}")
    if not write:
        typer.echo("review list not written: --only does not see every act")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(item.model_dump_json() + "\n" for item in items), encoding="utf-8", newline="\n"
    )


def _usable_body(
    data_dir: Path, captures: list[Capture], act: LegalAct
) -> tuple[bytes | None, CaptureCheck | None]:
    """Body of the newest capture that is still VALID under the current rules, and its check.

    Without one: (None, check of the newest capture), or (None, None) if there is no file.
    """
    newest: CaptureCheck | None = None
    for i, capture in reversed(list(enumerate(captures))):
        body = _load_capture_body(data_dir, capture)
        if body is None:
            continue
        previous_length = None
        if capture.status is CaptureStatus.INCOMPLETE:  # maybe for being too short: compare again
            older = [c for c in captures[:i] if c.status is CaptureStatus.VALID]
            previous_length = older[-1].body_text_length if older else None
        check = validate_capture(
            body, capture.http_status, act=act, previous_body_text_length=previous_length
        )
        if check.status is CaptureStatus.VALID:
            if newest is not None:
                typer.echo(
                    f"{act.id}: newer capture is {newest.status}; using {capture.captured_at}"
                )
            return body, check
        newest = newest or check
    return None, newest


def _print_check_warnings(check: CaptureCheck, already_shown: Sequence[str] = ()) -> None:
    for warning in check.warnings:
        if warning not in already_shown:
            typer.echo(f"  WARNING: {warning}")


def _load_capture_body(data_dir: Path, capture: Capture) -> bytes | None:
    """Archived body of a capture, or its cached copy. Only if it has the recorded sha256."""
    if capture.raw_path:
        raw = data_dir / capture.raw_path
        if raw.is_file():
            body = raw.read_bytes()
            if hashlib.sha256(body).hexdigest() == capture.content_sha256:
                return body
            typer.echo(f"  WARNING: {capture.raw_path} is not the captured file (sha256); not used")
    cache = DiskCache(FetchConfig(data_dir=data_dir).cache_dir)
    if cache.has(capture.url):
        body = cache.read(capture.url)
        if hashlib.sha256(body).hexdigest() == capture.content_sha256:
            return body
    return None


def _print_summary(result: ParseResult, show: int) -> None:
    typer.echo(
        f"{result.act_id}: title={result.title!r} articles={result.article_count} "
        f"body_blocks={len(result.body_blocks)} note_blocks={len(result.note_blocks)} "
        f"review_blocks={len(result.review_blocks)} quoted_blocks={len(result.quoted_blocks)} "
        f"text_from_another_act={sum(b.text_from is not None for b in result.blocks)}"
    )
    for warning in result.warnings:
        typer.echo(f"  WARNING: {warning}")
    for block in result.blocks[:show]:
        text = block.text_normalized
        typer.echo(
            f"  [{block.kind}] {block.block_id}: {text[:100]}{'...' if len(text) > 100 else ''}"
        )


if __name__ == "__main__":
    app()
