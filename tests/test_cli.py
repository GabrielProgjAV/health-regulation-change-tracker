"""CLI tests for ``hrct parse``. No network: captures are written by hand to a temp dir."""

import hashlib
from datetime import UTC, datetime

import pytest
import yaml
from openpyxl import load_workbook
from typer.testing import CliRunner

from hrct.cli import app
from hrct.fetch import DiskCache, FetchConfig
from hrct.manifest import append_capture
from hrct.models import Capture, CaptureStatus
from tests.conftest import load_fixture

GOOD = load_fixture("act_basic.html")
# Same fictional act, but article 1 cites an own article that is not on the page.
CITES_MISSING = GOOD.replace(
    b"servir de fixture.", "cumplir el artículo 9 de la presente resolución.".encode()
)
NO_START = GOOD.replace(b"rige a partir de su publicaci", b"se publica en la publicaci")


@pytest.fixture
def workspace(tmp_path, fixture_act):
    """Returns (record, run, blocks_path)."""
    corpus = tmp_path / "corpus.yaml"
    corpus.write_text(
        yaml.safe_dump({"acts": [fixture_act.model_dump(mode="json")]}), encoding="utf-8"
    )
    data = tmp_path / "data"

    def record(body: bytes, day: int, status=CaptureStatus.VALID, length=None) -> None:
        raw_path = f"raw/{day}.html"
        (data / "raw").mkdir(parents=True, exist_ok=True)
        (data / raw_path).write_bytes(body)
        append_capture(
            data / "manifest.jsonl",
            Capture(
                act_id=fixture_act.id,
                url=fixture_act.source_url,
                captured_at=datetime(2099, 1, day, tzinfo=UTC),
                http_status=200,
                content_sha256=hashlib.sha256(body).hexdigest(),
                status=status,
                reasons=[] if status is CaptureStatus.VALID else ["reason of that day"],
                body_text_length=length,
                raw_path=raw_path,
            ),
        )

    def run():
        args = ["parse", "--corpus", str(corpus), "--data-dir", str(data)]
        return CliRunner().invoke(app, args)

    return record, run, data / "blocks" / f"{fixture_act.id}.jsonl"


def test_fixture_variants_really_differ():
    assert len({GOOD, CITES_MISSING, NO_START}) == 3


def test_valid_capture_is_parsed(workspace):
    record, run, blocks = workspace
    record(GOOD, 1)
    result = run()
    assert result.exit_code == 0, result.output
    assert blocks.is_file()
    assert "entry into force" not in result.output


def test_old_valid_status_is_not_trusted(workspace):
    record, run, blocks = workspace
    record(CITES_MISSING, 1)
    blocks.parent.mkdir(parents=True)
    blocks.write_text("left over from an older run", encoding="utf-8")

    result = run()

    assert result.exit_code == 1
    assert "INSUFFICIENT_COVERAGE (cobertura insuficiente)" in result.output
    assert "capture is INCOMPLETE" in result.output
    assert "cites article 9" in result.output
    assert not blocks.exists()  # nothing to extract from


def test_falls_back_to_an_older_capture_that_is_still_valid(workspace):
    record, run, blocks = workspace
    record(GOOD, 1)
    record(CITES_MISSING, 2)
    result = run()
    assert result.exit_code == 0, result.output
    assert "newer capture is INCOMPLETE; using 2099-01-01" in result.output
    assert "servir de fixture" in blocks.read_text(encoding="utf-8")


def test_missing_entry_into_force_is_shown_but_still_parsed(workspace):
    record, run, blocks = workspace
    record(NO_START, 1)
    result = run()
    assert result.exit_code == 0, result.output
    assert "WARNING: no article deals with the act's own entry into force" in result.output
    assert blocks.is_file()


def test_act_without_captures(workspace):
    _, run, _ = workspace
    result = run()
    assert result.exit_code == 1
    assert "no usable capture available" in result.output


def test_capture_rejected_by_an_older_rule_is_used_if_it_passes_now(workspace):
    record, run, blocks = workspace
    record(GOOD, 1, CaptureStatus.INCOMPLETE)
    result = run()
    assert result.exit_code == 0, result.output
    assert blocks.is_file()


def test_capture_recorded_as_invalid_is_never_reconsidered(workspace):
    record, run, blocks = workspace
    record(GOOD, 1, CaptureStatus.INVALID)
    result = run()
    assert result.exit_code == 1
    assert not blocks.exists()


def test_too_short_capture_is_still_incomplete_when_validated_again(workspace):
    record, run, _ = workspace
    record(GOOD, 1, length=1_000_000)
    record(GOOD, 2, CaptureStatus.INCOMPLETE)
    result = run()
    assert "newer capture is INCOMPLETE; using 2099-01-01" in result.output


def test_quoted_repeal_is_shown_and_written_for_review(workspace):
    record, run, blocks = workspace
    quoted = "“Artículo 5. Derogatorias. Deroga la Resolución 9000 de 2098”."
    text = f"modificar el texto, que quedará así:</p><p>{quoted}"
    page = GOOD.replace(b"servir de fixture.", text.encode())
    assert page != GOOD
    record(page, 1)
    result = run()
    assert result.exit_code == 0, result.output
    assert "TO REVIEW: 1 article(s)" in result.output
    review = blocks.parent.parent / "review.jsonl"
    assert "QUOTED" in review.read_text(encoding="utf-8")


def test_sheet_round_trip_writes_the_gold_files(workspace, tmp_path):
    record, _, blocks = workspace
    record(GOOD, 1)
    data, sheet = blocks.parent.parent, tmp_path / "sheet.xlsx"
    options = ["--corpus", str(tmp_path / "corpus.yaml"), "--data-dir", str(data)]
    options += ["--sheet", str(sheet)]

    created = CliRunner().invoke(app, ["sheet-new", *options])
    assert created.exit_code == 0, created.output
    assert CliRunner().invoke(app, ["sheet-new", *options]).exit_code == 1  # not overwritten

    book = load_workbook(sheet)
    book["Control"]["D2"] = "sí"
    book.save(sheet)
    converted = CliRunner().invoke(app, ["sheet-convert", *options])
    assert converted.exit_code == 0, converted.output
    assert (data / "gold" / "events.jsonl").read_text(encoding="utf-8") == ""
    assert "9001" in (data / "gold" / "annotated_acts.jsonl").read_text(encoding="utf-8")


def test_sheet_with_a_problem_writes_nothing(workspace, tmp_path):
    record, _, blocks = workspace
    record(GOOD, 1)
    data, sheet = blocks.parent.parent, tmp_path / "sheet.xlsx"
    options = ["--corpus", str(tmp_path / "corpus.yaml"), "--data-dir", str(data)]
    options += ["--sheet", str(sheet)]
    CliRunner().invoke(app, ["sheet-new", *options])
    book = load_workbook(sheet)
    book["Cambios"]["C2"] = "Deroga"
    book.save(sheet)
    result = CliRunner().invoke(app, ["sheet-convert", *options])
    assert result.exit_code == 1
    assert "PROBLEM        Cambios row 2: empty" in result.output
    assert not (data / "gold").exists()


def test_archived_file_that_changed_is_not_used(workspace, fixture_act):
    record, run, blocks = workspace
    record(GOOD, 1)
    data = blocks.parent.parent
    (data / "raw" / "1.html").write_bytes(GOOD + b"<!-- changed -->")
    result = run()
    assert "raw/1.html is not the captured file" in result.output
    assert not blocks.exists()

    cache = DiskCache(FetchConfig(data_dir=data).cache_dir)
    cache.write(fixture_act.source_url, GOOD, {})
    result = run()
    assert "raw/1.html is not the captured file" in result.output
    assert blocks.is_file()


def test_extract_writes_events_and_prints_only_totals(workspace, tmp_path):
    record, _, blocks = workspace
    heading = "PUBLICACIÓN.</a>".encode()
    order = " Deróguese la Resolución 7 de 2098 y sus modificatorias.".encode()
    assert heading in GOOD
    record(GOOD.replace(heading, heading + order), 1)
    data = blocks.parent.parent
    options = ["--corpus", str(tmp_path / "corpus.yaml"), "--data-dir", str(data)]
    result = CliRunner().invoke(app, ["extract", *options])
    assert result.exit_code == 0, result.output
    assert "1 candidate event(s), 1 not understood" in result.output
    assert "2098" not in result.output
    assert "res-7-2098" in (data / "events" / "rules.jsonl").read_text(encoding="utf-8")
    missed = (data / "events" / "rules_not_understood.jsonl").read_text(encoding="utf-8")
    assert "acts that are not named" in missed


def test_test_acts_have_their_own_sheet_and_gold_folder(workspace, tmp_path, fixture_act):
    record, _, blocks = workspace
    record(GOOD, 1)
    data, sheet = blocks.parent.parent, tmp_path / "test-sheet.xlsx"
    corpus = tmp_path / "corpus.yaml"
    options = ["--corpus", str(corpus), "--data-dir", str(data)]
    sheet_options = [*options, "--sheet", str(sheet)]
    assert CliRunner().invoke(app, ["sheet-new", "--test", *sheet_options]).exit_code == 1

    act = fixture_act.model_dump(mode="json") | {"eval_group": "prueba"}
    corpus.write_text(yaml.safe_dump({"acts": [act]}), encoding="utf-8")
    assert CliRunner().invoke(app, ["sheet-new", *sheet_options]).exit_code == 1
    assert CliRunner().invoke(app, ["sheet-new", "--test", *sheet_options]).exit_code == 0
    book = load_workbook(sheet)
    book["Control"]["D2"] = "sí"
    book.save(sheet)

    wrong = CliRunner().invoke(app, ["sheet-convert", *sheet_options])
    assert "check --test" in wrong.output
    assert not (data / "gold").exists()
    assert CliRunner().invoke(app, ["sheet-convert", "--test", *sheet_options]).exit_code == 0
    assert [p.name for p in (data / "gold").iterdir()] == ["prueba"]
    extracted = CliRunner().invoke(app, ["extract", *options])
    assert "0 act(s) read" in extracted.output


def test_site_data_is_written_from_the_captures_and_the_gold_files(workspace, tmp_path):
    record, _, blocks = workspace
    record(GOOD, 1)
    data = blocks.parent.parent
    gold = data / "gold"
    gold.mkdir()
    (gold / "events.jsonl").write_text("", encoding="utf-8")
    act_id = "co-minsalud-res-9001-2099"
    (gold / "annotated_acts.jsonl").write_text(f'{{"act_id": "{act_id}"}}\n', encoding="utf-8")
    options = ["--corpus", str(tmp_path / "corpus.yaml"), "--data-dir", str(data)]
    result = CliRunner().invoke(
        app, ["site-data", *options, "--featured", act_id, "--summaries", str(tmp_path / "none")]
    )
    assert result.exit_code == 0, result.output
    assert "1 act(s), 0 change(s)" in result.output
    assert '"captured_on": "2099-01-01"' in (data / "site.json").read_text(encoding="utf-8")
