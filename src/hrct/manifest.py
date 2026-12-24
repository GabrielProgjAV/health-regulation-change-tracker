"""Append-only log of captures (data/manifest.jsonl). One Capture per line."""

from pathlib import Path

from hrct.models import Capture, CaptureStatus


def append_capture(path: Path, capture: Capture) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(capture.model_dump_json() + "\n")


def read_captures(path: Path) -> list[Capture]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Capture.model_validate_json(line) for line in lines if line.strip()]


def valid_captures(path: Path, act_id: str) -> list[Capture]:
    """Captures of an act recorded as VALID, oldest first.

    The status is the one given at download time: re-validate before parsing (ADR 0004).
    """
    return [
        c for c in read_captures(path) if c.act_id == act_id and c.status is CaptureStatus.VALID
    ]


def last_valid_capture(path: Path, act_id: str) -> Capture | None:
    valid = valid_captures(path, act_id)
    return valid[-1] if valid else None
