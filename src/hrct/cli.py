"""Command line: ``hrct fetch``, ``hrct parse``, ``hrct extract`` and the annotation sheet."""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import typer

from hrct.corpus import load_corpus
from hrct.extract_rules import NotUnderstood, extract_changes
from hrct.fetch import DiskCache, FetchConfig, Fetcher, FetchOutcome
from hrct.manifest import usable_captures
from hrct.models import (
    CHANGE_LABEL_DISPLAY_ES,
    Capture,
    CaptureStatus,
    ChangeEvent,
    ChangeLabel,
    LegalAct,
)
from hrct.parse import ParseResult, parse_html
from hrct.review import changes_to_review
from hrct.sheet import convert_sheet, create_sheet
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


SheetArg = Annotated[Path, typer.Option("--sheet", help="Annotation spreadsheet (.xlsx).")]
DEFAULT_SHEET = Path("data/annotation/annotation.xlsx")


@app.command("sheet-new")
def sheet_new(
    corpus: CorpusOpt = Path("corpus.yaml"),
    data_dir: DataDirOpt = Path("data"),
    sheet: SheetArg = DEFAULT_SHEET,
    only: OnlyOpt = None,
) -> None:
    """Create an empty annotation sheet from the captured acts. Never overwrites one."""
    acts = [(act, _parse_usable(data_dir, act)) for act in _select(load_corpus(corpus), only)]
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
    sheet: SheetArg = DEFAULT_SHEET,
    out: Annotated[
        Path | None, typer.Option("--out", help="Output folder. Default: <data-dir>/gold.")
    ] = None,
) -> None:
    """Convert the annotation sheet into events.jsonl and annotated_acts.jsonl.

    With any problem nothing is written, so a half-converted sheet is never used.
    """
    if not sheet.is_file():
        raise typer.BadParameter(f"{sheet} does not exist", param_hint="--sheet")
    acts = load_corpus(corpus)
    results = [r for act in acts if (r := _parse_usable(data_dir, act)) is not None]
    converted = convert_sheet(sheet, acts, results)
    for message in converted.pending:
        typer.echo(f"NOT CONVERTED  {message}")
    for message in converted.warnings:
        typer.echo(f"WARNING        {message}")
    for message in converted.problems:
        typer.echo(f"PROBLEM        {message}")
    if converted.problems:
        typer.echo(f"{len(converted.problems)} problem(s) to fix; nothing was written")
        raise typer.Exit(code=1)
    folder = out or data_dir / "gold"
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
    printed, so running it does not show answers to a person who is still annotating.
    """
    acts = load_corpus(corpus)
    events: list[ChangeEvent] = []
    not_understood: list[NotUnderstood] = []
    read = 0
    for act in acts:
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
