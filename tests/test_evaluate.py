"""Metrics. Every act and change is fictional; git runs only in temporary folders."""

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from hrct.cli import app
from hrct.evaluate import FROZEN_FILES, Score, changed_since, evaluate, write_final
from hrct.manifest import append_capture
from hrct.models import (
    ActType,
    AnnotatedAct,
    Capture,
    CaptureStatus,
    ChangeEvent,
    Effect,
    EvalGroup,
    Extractor,
    LegalAct,
    Scope,
    UnitRef,
)


def _act(number, group=EvalGroup.DEVELOPMENT):
    return LegalAct(
        id=f"co-minsalud-res-{number}-2099",
        act_type=ActType.RESOLUCION,
        number=str(number),
        year=2099,
        issuer="Entidad ficticia",
        source_url=f"https://example.test/{number}",
        eval_group=group,
    )


DEV, OTHER, TEST = _act(9001), _act(9002), _act(9003, EvalGroup.TEST)


def _event(source=DEV, target="co-minsalud-res-9000-2098", article="5", source_article="1", **more):
    unit = UnitRef(article=article) if article else None
    data = {
        "source_act_id": source.id,
        "source_unit": UnitRef(article=source_article),
        "target_act_id": target,
        "target_unit": unit,
        "effect": Effect.MODIFICA,
        "scope": Scope.SPECIFIC_UNIT if unit else Scope.UNRESOLVED,
        "evidence_block_ids": [f"{source.short_id}/art-{source_article}/p-1"],
        "extractor": Extractor.RULES,
        "target_in_corpus": False,
    }
    return ChangeEvent(**data | more)


def _evaluate(gold, found, reviewed=(DEV,), group=EvalGroup.DEVELOPMENT, usable=(DEV,)):
    extracted = {a.id: ([e for e in found if e.source_act_id == a.id], 1) for a in usable}
    done = [AnnotatedAct(act_id=a.id) for a in reviewed]
    return evaluate(group, [DEV, OTHER, TEST], gold, done, extracted)


@pytest.mark.parametrize(
    ("found", "strict", "acts_and_effect"),
    [
        ([_event()], Score(1, 0, 0), Score(1, 0, 0)),
        ([_event(article="6")], Score(0, 1, 1), Score(1, 0, 0)),
        ([_event(article=None)], Score(0, 1, 1), Score(1, 0, 0)),
        ([_event(effect=Effect.DEROGA)], Score(0, 1, 1), Score(0, 1, 1)),
        ([], Score(0, 0, 1), Score(0, 0, 1)),
    ],
)
def test_hits_false_positives_and_missed(found, strict, acts_and_effect):
    report = _evaluate([_event()], found)
    assert (report.strict, report.acts_and_effect) == (strict, acts_and_effect)


def test_issuer_article_and_repetitions_do_not_count():
    gold = [_event(), _event(source_article="3")]
    report = _evaluate(gold, [_event(target="co-unknown-res-9000-2098", source_article="2")])
    assert report.strict == Score(1, 0, 0)
    assert report.hits == ["res-9001-2099 res-9000-2098 MODIFICA SPECIFIC_UNIT art-5"]


def test_act_reviewed_without_changes_counts():
    report = _evaluate([], [_event()])
    assert report.strict == Score(0, 1, 0)
    assert report.strict.precision == "0 de 1 (0%)"
    assert report.strict.recall == "sin datos"


def test_acts_that_do_not_count_are_listed_and_groups_are_not_mixed():
    changes = [_event(), _event(source=OTHER), _event(source=TEST)]
    report = _evaluate(changes, changes, reviewed=(DEV, TEST), usable=(DEV, OTHER, TEST))
    assert (report.acts, report.not_reviewed) == ([DEV.id], [OTHER.id])
    assert (report.strict, report.not_understood) == (Score(1, 0, 0), 1)
    final = _evaluate(changes, changes, (DEV, TEST), EvalGroup.TEST, (DEV, TEST))
    assert (final.acts, final.strict) == ([TEST.id], Score(1, 0, 0))
    assert _evaluate([], [], (), EvalGroup.TEST).insufficient_coverage == [TEST.id]


def test_final_report_is_written_once_with_date_and_commit(tmp_path):
    path, report = tmp_path / "eval" / "final.json", _evaluate([_event()], [_event()])
    write_final(path, report, "abc123", datetime(2099, 1, 5, tzinfo=UTC))
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert (saved["date"], saved["frozen_commit"]) == ("2099-01-05T00:00:00+00:00", "abc123")
    assert saved["strict"] == {"hits": 1, "false_positives": 0, "missed": 0}
    with pytest.raises(FileExistsError):
        write_final(path, report, "other", datetime(2099, 1, 6, tzinfo=UTC))


def _git(repo, *args):
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.test"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    for name in FROZEN_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "src")
    _git(tmp_path, "commit", "-qm", "rules")
    return tmp_path


def test_changes_after_the_frozen_commit_are_seen(repo):
    commit = _git(repo, "rev-parse", "HEAD")
    assert changed_since(commit, repo) == []
    (repo / FROZEN_FILES[-1]).write_text("x = 2\n", encoding="utf-8")
    assert changed_since(commit, repo) == [FROZEN_FILES[-1]]
    _git(repo, "commit", "-qam", "change")
    assert changed_since(commit, repo) == [FROZEN_FILES[-1]]
    with pytest.raises(ValueError, match="cannot compare"):
        changed_since("0" * 40, repo)


def test_frozen_files_exist():
    root = Path(__file__).parent.parent
    assert [name for name in FROZEN_FILES if not (root / name).is_file()] == []


# ---------------------------------------------------------------------------- CLI


@pytest.fixture
def run(repo, monkeypatch):
    monkeypatch.chdir(repo)
    acts = [act.model_dump(mode="json") for act in (DEV, TEST)]
    (repo / "corpus.yaml").write_text(yaml.safe_dump({"acts": acts}), encoding="utf-8")
    for gold in (repo / "data" / "gold", repo / "data" / "gold" / "prueba"):
        gold.mkdir(parents=True)
        (gold / "events.jsonl").write_text("", encoding="utf-8")
        (gold / "annotated_acts.jsonl").write_text("", encoding="utf-8")
    return lambda *options: CliRunner().invoke(app, ["evaluate", *options])


def test_development_is_never_shown_as_final(run, repo):
    result = run()
    assert result.exit_code == 0, result.output
    assert "DESARROLLO: no es el resultado final" in result.output
    assert "RESULTADO FINAL" not in result.output
    assert (repo / "data" / "eval" / "development.json").is_file()


def test_final_needs_frozen_rules_test_acts_and_runs_once(run, repo):
    folder = repo / "data" / "eval"
    assert "the rules are not frozen" in run("--final").output
    folder.mkdir(parents=True)
    commit = _git(repo, "rev-parse", "HEAD")
    (folder / "frozen_commit.txt").write_text(commit + "\n", encoding="utf-8")
    assert f"{TEST.id} has no capture" in run("--final").output
    (repo / FROZEN_FILES[0]).write_text("x = 2\n", encoding="utf-8")
    assert "changed since the frozen commit: src/hrct/models.py" in run("--final").output
    _git(repo, "checkout", "-q", "src")
    assert not (folder / "final_report.json").exists()

    page = (
        '<html><body><h1>Resolución 9003 de 2099</h1><div class="panel-documento"><p>'
        '<a class="bookmarkaj" name="1">ARTÍCULO 1o.</a> Modifíquese el artículo 5 de la '
        "Resolución 9000 de 2098.</p></div></body></html>"
    ).encode()
    (repo / "data" / "raw").mkdir()
    (repo / "data" / "raw" / "1.html").write_bytes(page)
    capture = Capture(
        act_id=TEST.id,
        url=TEST.source_url,
        captured_at=datetime(2099, 1, 5, tzinfo=UTC),
        http_status=200,
        content_sha256=hashlib.sha256(page).hexdigest(),
        status=CaptureStatus.VALID,
        raw_path="raw/1.html",
    )
    append_capture(repo / "data" / "manifest.jsonl", capture)
    assert f"{TEST.id} is not reviewed yet" in run("--final").output

    gold = repo / "data" / "gold" / "prueba"
    done = AnnotatedAct(act_id=TEST.id).model_dump_json()
    (gold / "annotated_acts.jsonl").write_text(done + "\n", encoding="utf-8")
    event = _event(source=TEST, extractor=Extractor.MANUAL).model_dump_json()
    (gold / "events.jsonl").write_text(event + "\n", encoding="utf-8")
    result = run("--final")
    assert result.exit_code == 0, result.output
    assert f"RESULTADO FINAL: reglas del commit {commit[:7]}" in result.output
    assert "cambio completo: precisión 1 de 1 (100%)" in result.output
    report = (folder / "final_report.json").read_text(encoding="utf-8")
    assert commit in report
    assert "Modifíquese" not in report

    again = run("--final")
    assert again.exit_code == 1
    assert "already measured" in again.output
    assert (folder / "final_report.json").read_text(encoding="utf-8") == report
