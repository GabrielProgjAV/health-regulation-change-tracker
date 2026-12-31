"""Any text lost between the page and the blocks makes a capture INCOMPLETE (fictional acts)."""

from dataclasses import replace

import pytest

import hrct.validate_capture as validator
from hrct.models import CaptureStatus
from hrct.parse import parse_html
from hrct.text_check import panel_text, text_difference
from tests.conftest import FIXTURE_ACT_ID, load_fixture

SELECTORS = ("div.panel-documento",)
PAGES = ("act_basic.html", "act_invalid_bytes.html")


@pytest.mark.parametrize("name", PAGES)
def test_complete_page_has_no_difference(name):
    html = load_fixture(name).decode("utf-8", errors="replace")
    blocks = parse_html(html, FIXTURE_ACT_ID).blocks
    assert len(blocks) > 4
    assert text_difference(html, SELECTORS, blocks) == (0, 0)


@pytest.mark.parametrize("name", PAGES)
def test_losing_any_single_block_is_never_valid(name, fixture_act, monkeypatch):
    page = load_fixture(name)
    complete = parse_html(page, FIXTURE_ACT_ID)
    assert validator.validate_capture(page, 200, act=fixture_act).status is CaptureStatus.VALID
    for lost in complete.blocks:
        rest = replace(complete, blocks=[b for b in complete.blocks if b is not lost])
        monkeypatch.setattr(validator, "parse_html", lambda *_, rest=rest: rest)
        check = validator.validate_capture(page, 200, act=fixture_act)
        length = len("".join(lost.text_original.split()))
        assert check.status is CaptureStatus.INCOMPLETE, lost.block_id
        assert f"{length} character(s) of the page are not in any block" in check.reasons


def test_short_paragraph_that_the_parser_skips_is_not_valid(fixture_act):
    page = load_fixture("act_basic.html")
    skipped = (
        b'<div class="panel-documento"><form><p>Deroga dos.</p></form>'  # the parser skips forms
    )
    changed = page.replace(b'<div class="panel-documento">', skipped)
    assert changed != page
    check = validator.validate_capture(changed, 200, act=fixture_act)
    assert check.status is CaptureStatus.INCOMPLETE
    assert check.reasons == ("10 character(s) of the page are not in any block",)


def test_repeated_text_in_the_blocks_is_a_difference():
    html = '<div class="panel-documento"><p>Texto.</p></div>'
    blocks = parse_html(html, FIXTURE_ACT_ID).blocks
    assert text_difference(html, SELECTORS, blocks * 2) == (0, 6)


def test_panel_text_leaves_out_menus_scripts_and_comments():
    html = (
        '<div>Menú</div><div class="otro panel-documento"><div>Uno</div><!-- no -->'
        "<script>no</script><p>D&oacute;s</p></div><div>Pie</div>"
    )
    assert panel_text(html, SELECTORS) == "UnoDós"
    assert panel_text(html, ("div.nada", "div.panel-documento")) == "UnoDós"


def test_selector_that_cannot_be_checked_is_an_error():
    with pytest.raises(ValueError, match=r"tag\.class"):
        panel_text("<p>x</p>", ("div > p",))
