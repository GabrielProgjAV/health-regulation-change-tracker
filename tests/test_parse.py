import pytest

from hrct.models import BlockKind
from hrct.parse import ParseConfig, parse_html
from tests.conftest import FIXTURE_ACT_ID, load_fixture


@pytest.fixture
def basic():
    return parse_html(load_fixture("act_basic.html"), FIXTURE_ACT_ID)


def _by_id(result):
    return {b.block_id: b for b in result.blocks}


def test_title_and_articles(basic):
    assert basic.title == "RESOLUCIÓN 9001 DE 2099"
    assert basic.article_count == 4
    assert basic.warnings == []


def test_note_attached_to_heading_becomes_separate_blocks(basic):
    art3 = [b for b in basic.blocks if b.unit.article == "3"]
    body = [b for b in art3 if b.kind is BlockKind.BODY]
    notes = [b for b in art3 if b.kind is BlockKind.EDITORIAL_NOTE]

    assert [b.block_id for b in body] == ["res-9001-2099/art-3/p-1"]
    assert body[0].text_normalized == (
        "ARTÍCULO 3o. REGLA DE PRUEBA. Texto original sintético del artículo tercero."
    )
    assert "derogado" not in body[0].text_normalized.lower()

    assert [b.block_id for b in notes] == ["res-9001-2099/art-3/n-1", "res-9001-2099/art-3/n-2"]
    assert notes[0].text_normalized == (
        "<Artículo derogado por el artículo 7 de la Resolución 9002 de 2099>"
    )
    assert notes[1].text_normalized.startswith("Notas de Vigencia:")


def test_no_note_text_leaks_into_body(basic):
    body_text = " ".join(b.text_normalized for b in basic.body_blocks)
    for note in basic.note_blocks:
        assert note.text_normalized not in body_text


def test_block_ids_are_stable_between_runs():
    html = load_fixture("act_basic.html")
    first = [(b.block_id, b.text_original) for b in parse_html(html, FIXTURE_ACT_ID).blocks]
    second = [(b.block_id, b.text_original) for b in parse_html(html, FIXTURE_ACT_ID).blocks]
    assert first == second
    assert len({block_id for block_id, _ in first}) == len(first)  # unique


def test_block_ids_do_not_depend_on_text():
    html = load_fixture("act_basic.html")
    edited = html.replace(b"tiene por objeto servir de fixture", b"dice algo distinto ahora")
    assert edited != html
    original_ids = [b.block_id for b in parse_html(html, FIXTURE_ACT_ID).blocks]
    edited_ids = [b.block_id for b in parse_html(edited, FIXTURE_ACT_ID).blocks]
    assert original_ids == edited_ids


def test_unit_paths(basic):
    ids = _by_id(basic)
    assert ids["res-9001-2099/art-2/num-1/p-1"].text_normalized.startswith("1. Bloque")
    assert ids["res-9001-2099/art-2/num-2/lit-a/p-1"].text_normalized.startswith("a) Literal")
    assert ids["res-9001-2099/art-2/num-2/lit-b/p-1"].text_normalized.startswith("b) Otro")
    assert ids["res-9001-2099/art-2/par-unnumbered/p-1"].text_normalized.startswith("PARÁGRAFO")


def test_preamble_and_navigation(basic):
    preamble = [b for b in basic.blocks if b.block_id.startswith("res-9001-2099/preamble/")]
    assert preamble[0].text_normalized == "RESOLUCIÓN 9001 DE 2099"
    assert all(b.unit.is_empty() for b in preamble)
    all_text = " ".join(b.text_normalized for b in basic.blocks)
    assert "Inicio" not in all_text  # menu is outside the content container
    assert "Fixture sintética para pruebas" not in all_text  # footer too


def test_anchor_and_nbsp(basic):
    art1 = _by_id(basic)["res-9001-2099/art-1/p-1"]
    assert art1.anchor == "1"
    assert " " in art1.text_original  # original keeps the non-breaking space
    assert art1.text_normalized.startswith("ARTÍCULO 1o. OBJETO.")


def test_seq_follows_document_order(basic):
    assert [b.seq for b in basic.blocks] == list(range(len(basic.blocks)))


def test_repeated_heading_is_flagged_not_merged():
    html = """<html><body><div id="contenido"><h1>RESOLUCIÓN 9001 DE 2099</h1>
    <p>ARTÍCULO 1o. Modifíquese el texto ficticio, el cual quedará así:</p>
    <p>"ARTÍCULO 1o. Texto citado ficticio."</p>
    <p>ARTÍCULO 1o. Otro encabezado repetido.</p>
    </div></body></html>"""
    result = parse_html(html, FIXTURE_ACT_ID)
    # The quoted heading starts with a quote mark, so it is NOT taken as a heading,
    # but a bare repeated heading is flagged and gets its own unit (never merged).
    assert [b.block_id for b in result.body_blocks] == [
        "res-9001-2099/preamble/p-1",
        "res-9001-2099/art-1/p-1",
        "res-9001-2099/art-1/p-2",
        "res-9001-2099/art-1-dup2/p-1",
    ]
    assert any("seen 2 times" in w for w in result.warnings)


def test_running_text_mentioning_an_article_is_not_a_heading():
    html = """<html><body><div id="contenido"><h1>X</h1>
    <p>ARTÍCULO 2o. Texto.</p>
    <p>Artículo 5 de la Resolución 9002 de 2099 ficticia se cita aquí.</p>
    </div></body></html>"""
    result = parse_html(html, FIXTURE_ACT_ID)
    assert result.article_count == 1
    assert result.body_blocks[-1].block_id == "res-9001-2099/art-2/p-2"


def test_missing_container_falls_back_to_body_with_warning():
    html = "<html><body><p>ARTÍCULO 1o. Texto.</p></body></html>"
    result = parse_html(html, FIXTURE_ACT_ID, ParseConfig(container_selectors=("#nope",)))
    assert result.article_count == 1
    assert any("container" in w for w in result.warnings)
