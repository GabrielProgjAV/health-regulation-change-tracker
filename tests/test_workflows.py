"""The site is published only when a person asks for it, and without secrets (issue #18)."""

from pathlib import Path

import yaml

PAGES = Path(__file__).parent.parent / ".github" / "workflows" / "pages.yml"


def test_site_is_published_only_by_hand_and_from_main():
    workflow = yaml.safe_load(PAGES.read_text(encoding="utf-8"))
    assert list(workflow[True]) == ["workflow_dispatch"]  # YAML reads the key `on` as True
    assert workflow["jobs"]["build"]["if"] == "github.ref == 'refs/heads/main'"
    assert workflow["jobs"]["deploy"]["needs"] == "build"


def test_publishing_uses_no_secrets():
    text = PAGES.read_text(encoding="utf-8")
    assert "secrets." not in text
    assert "hrct fetch" not in text
