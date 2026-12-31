"""Compare extracted events with the manual ones (issue #14).

One change is: act that changes + affected act (type, number, year) + effect + scope + part.
The issuer, the dates and the article where it is written do not count, and a repeated change
counts once. It is strict: a wrong part is one false positive and one missed change. A second
score compares only the two acts and the effect, to tell "saw nothing" from "wrong part".

Development and test acts are never added up. The final report is written once, and only if the
code that reads and extracts is the one of the frozen commit.
"""

import json
import subprocess
from collections.abc import Hashable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from hrct.models import AnnotatedAct, ChangeEvent, EvalGroup, LegalAct, short_act_id

# Code that decides which events come out of a page. Frozen before the test acts are seen.
FROZEN_FILES = tuple(
    f"src/hrct/{name}.py"
    for name in ("models", "normalize", "parse", "text_check", "validate_capture", "extract_rules")
)


@dataclass(frozen=True)
class Score:
    hits: int
    false_positives: int
    missed: int

    @property
    def precision(self) -> str:
        return _share(self.hits, self.hits + self.false_positives)

    @property
    def recall(self) -> str:
        return _share(self.hits, self.hits + self.missed)


@dataclass(frozen=True)
class Report:
    group: EvalGroup
    acts: list[str]  # reviewed by a person and with a usable capture
    not_reviewed: list[str]
    insufficient_coverage: list[str]
    strict: Score
    acts_and_effect: Score  # the part and the scope may be wrong
    not_understood: int
    hits: list[str]
    false_positives: list[str]
    missed: list[str]

    def as_json(self, **extra: Any) -> str:
        return json.dumps({**extra, **asdict(self)}, ensure_ascii=False, indent=2) + "\n"


def evaluate(
    group: EvalGroup,
    corpus: Iterable[LegalAct],
    gold: Iterable[ChangeEvent],
    reviewed: Iterable[AnnotatedAct],
    extracted: dict[str, tuple[list[ChangeEvent], int]],
) -> Report:
    """``extracted``: act id -> its events and how many orders were not understood.

    An act without a usable capture is not in ``extracted``. It does not count.
    """
    members = [act.id for act in corpus if act.eval_group is group]
    done = {act.act_id for act in reviewed}
    usable = [i for i in members if i in extracted]
    counted = [i for i in usable if i in done]
    manual = [e for e in gold if e.source_act_id in counted]
    found = [e for i in counted for e in extracted[i][0]]
    a, b = {_change(e) for e in manual}, {_change(e) for e in found}
    return Report(
        group=group,
        acts=counted,
        not_reviewed=[i for i in usable if i not in done],
        insufficient_coverage=[i for i in members if i not in extracted],
        strict=_score(a, b),
        acts_and_effect=_score({c[:3] for c in a}, {c[:3] for c in b}),
        not_understood=sum(extracted[i][1] for i in counted),
        hits=_names(a & b),
        false_positives=_names(b - a),
        missed=_names(a - b),
    )


def changed_since(commit: str, repo: Path) -> list[str]:
    """Frozen files that are not as in ``commit``, also if the change is not committed."""
    result = subprocess.run(
        ["git", "diff", "--name-only", commit, "--", *FROZEN_FILES],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if result.returncode:
        raise ValueError(f"cannot compare with commit {commit!r}: {result.stderr.strip()}")
    return result.stdout.split()


def write_final(path: Path, report: Report, commit: str, now: datetime) -> None:
    """Write the final report. It fails if there is one: the final result is never repeated."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = report.as_json(date=now.isoformat(timespec="seconds"), frozen_commit=commit)
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(text)


def _change(event: ChangeEvent) -> tuple[str, str, str, str, str]:
    return (
        short_act_id(event.source_act_id),
        short_act_id(event.target_act_id),
        event.effect.value,
        event.scope.value,
        event.target_unit.path() if event.target_unit else "",
    )


def _score(manual: set[Hashable], found: set[Hashable]) -> Score:
    return Score(len(manual & found), len(found - manual), len(manual - found))


def _names(changes: set[tuple[str, ...]]) -> list[str]:
    return [" ".join(part for part in change if part) for change in sorted(changes)]


def _share(part: int, whole: int) -> str:
    return f"{part} de {whole} ({part / whole:.0%})" if whole else "sin datos"
