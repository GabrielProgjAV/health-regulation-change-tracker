"""Annotation sheet. Every act and text is fictional; no network."""

import pytest
from openpyxl import load_workbook

from hrct.models import ActType, Effect, LegalAct, Scope
from hrct.parse import parse_html
from hrct.sheet import CHANGES, CONTROL, READING, convert_sheet, create_sheet, read_part


def _legal_act(number):
    return LegalAct(
        id=f"co-minsalud-res-{number}-2099",
        act_type=ActType.RESOLUCION,
        number=str(number),
        year=2099,
        issuer="Entidad ficticia",
        source_url=f"https://example.test/{number}",
        url_to_verify=False,
    )


ACTS = [_legal_act(n) for n in (9001, 9002, 9003)]
PAGE = """<html><body><h1>X</h1><div class="panel-documento"><p>Preámbulo ficticio.</p>
<p><a class="bookmarkaj" name="1">ARTÍCULO 1o.</a> Modifíquese el artículo 5, que quedará así:</p>
<p>“Artículo <a href="resolucion_x_9002_2099.htm#5">5</a>. Deroga la Resolución 9000 de 2098”.</p>
<p><a class="bookmarkaj" name="2">ARTÍCULO 2o.</a> &lt;Artículo modificado por el artículo 7 de la
Resolución 9777 de 2099&gt; Texto modificado.</p>
<p><a class="bookmarkaj" name="3">ARTÍCULO 3o.</a> Deroga dos normas ficticias.</p>
<p>=1+1 no es una fórmula.</p>
<p><a class="bookmarkaj" name="ANEXO 1">ANEXO 1.</a></p><p>Texto del anexo.</p>
</div></body></html>"""
RESULTS = [parse_html(PAGE, ACTS[0].id), parse_html(PAGE, ACTS[1].id), None]
OWN, QUOTED = "res-9001-2099/art-3/p-1", "res-9001-2099/art-1/p-2"

GOOD_ROW = {
    "Norma que cambia": "Resolución 9001 de 2099",
    "Bloques de evidencia": OWN,
    "Efecto": "Deroga",
    "Norma afectada": "Resolución 9002 de 2099",
    "Alcance": "Toda la norma",
}


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "annotation" / "sheet.xlsx"
    create_sheet(path, list(zip(ACTS, RESULTS, strict=True)))
    return path


def _fill(path, *changes, reviewed="sí", minutes=12):
    book = load_workbook(path)
    header = [c.value for c in book[CHANGES][1]]
    for number, change in enumerate(changes, start=2):
        for column, value in change.items():
            book[CHANGES].cell(number, header.index(column) + 1, value)
    control = book[CONTROL]
    control["D2"], control["E2"], control["F2"] = reviewed, "2099-01-05", minutes
    book.save(path)


def _convert(path):
    return convert_sheet(path, ACTS, [r for r in RESULTS if r])


def _reading(path):
    return list(load_workbook(path)[READING].iter_rows(min_row=2, values_only=True))


# ------------------------------------------------------------------------- create


def test_reading_tab_keeps_every_body_block_with_annexes_after_articles(path):
    rows = [r for r in _reading(path) if r[0] == "Resolución 9001 de 2099" and r[4]]
    assert [r[4] for r in rows] == [b.block_id for b in RESULTS[0].body_blocks]
    assert [r[1] for r in rows] == ["Artículos"] * 6 + ["Anexos"] * 2
    assert "=1+1 no es una fórmula." in [r[5] for r in rows]


def test_marks_do_not_name_the_other_act_nor_show_notes(path):
    rows = {r[4]: r for r in _reading(path)}
    assert rows[QUOTED][3] == "Citado"
    assert rows["res-9001-2099/art-2/p-1"][3] == "Dado por otra norma"
    assert rows[OWN][3] is None
    assert "9777" not in str(_reading(path))  # it is only in the editorial note


def test_answers_start_empty_and_incomplete_acts_are_not_annotated(path):
    book = load_workbook(path)
    assert [c.value for row in book[CHANGES].iter_rows(min_row=2) for c in row if c.value] == []
    assert [row[3].value for row in book[CONTROL].iter_rows(min_row=2)] == [
        None, None, "no se anota",
    ]  # fmt: skip


def test_links_jump_to_the_articles_and_the_annexes(path):
    control, rows = load_workbook(path)[CONTROL], _reading(path)
    for cell, zone in ((control["B2"], "ARTÍCULOS"), (control["C2"], "ANEXOS")):
        row = int(cell.hyperlink.location.rsplit("A", 1)[1])
        assert rows[row - 2][5] == f"RESOLUCIÓN 9001 DE 2099 · {zone}"


def test_an_existing_sheet_is_never_overwritten(path):
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        create_sheet(path, [])
    assert path.read_bytes() == before


# ------------------------------------------------------------------------ convert


def test_rows_become_manual_events(path):
    outside = GOOD_ROW | {
        "Norma afectada": "resolucion 09000 de 2098",
        "Entidad": "Minsalud",
        "Alcance": "Una parte",
        "Parte afectada": "art 5 par único",
        "Fecha de efecto": "2099-07-01",
    }
    _fill(path, GOOD_ROW, outside)
    out = _convert(path)
    assert (out.problems, out.pending) == ([], [])
    first, second = out.events
    assert (first.effect, first.scope, first.target_unit) == (Effect.DEROGA, Scope.WHOLE_ACT, None)
    assert first.source_unit.path() == "art-3"
    assert (first.extractor, first.review_status) == ("MANUAL", "ACCEPTED")
    assert first.target_in_corpus
    assert second.target_act_id == "co-minsalud-res-9000-2098"
    assert second.target_unit.path() == "art-5/par-unnumbered"
    assert not second.target_in_corpus
    assert str(second.effective_date) == "2099-07-01"


def test_reviewed_act_without_changes_is_recorded(path):
    _fill(path)
    out = _convert(path)
    assert out.events == []
    [act] = out.reviewed
    assert (act.act_id, act.minutes, str(act.reviewed_on)) == (ACTS[0].id, 12, "2099-01-05")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"Bloques de evidencia": QUOTED}, "inside marked text"),
        ({"Bloques de evidencia": "res-9001-2099/art-2/p-1"}, "inside marked text"),
        ({"Duda": "sí"}, "Duda"),
    ],
)
def test_rows_left_out_are_reported_and_not_lost(path, change, reason):
    _fill(path, GOOD_ROW | change)
    out = _convert(path)
    assert (out.events, out.problems) == ([], [])
    assert len(out.pending) == 1
    assert "row 2" in out.pending[0]
    assert reason in out.pending[0]


def test_changes_of_an_act_not_reviewed_yet_wait(path):
    _fill(path, GOOD_ROW, reviewed=None)
    out = _convert(path)
    assert out.events == []
    assert "not marked as 'Revisada'" in out.pending[0]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"Efecto": None}, "empty: Efecto"),
        ({"Efecto": "Cambia"}, "'Efecto' must be one of"),
        ({"Bloques de evidencia": "res-9001-2099/art-9/p-1"}, "does not exist"),
        ({"Bloques de evidencia": OWN.replace("9001", "9002")}, "is not from"),
        ({"Bloques de evidencia": f"{OWN}, {QUOTED}"}, "mixes marked and unmarked"),
        ({"Norma afectada": "Resolución 9001 de 2099"}, "changes itself"),
        ({"Norma afectada": "Resolución 9000 de 2098"}, "'Entidad' is needed"),
        ({"Norma afectada": "la anterior"}, "must read like"),
        ({"Alcance": "Una parte"}, "'Parte afectada' is empty"),
        ({"Parte afectada": "art 5"}, "is not empty"),
        ({"Fecha de efecto": "seis meses después"}, "date"),
    ],
)
def test_mistakes_name_the_row(path, change, problem):
    _fill(path, GOOD_ROW | change)
    [message] = _convert(path).problems
    assert message.startswith("Cambios row 2: ")
    assert problem in message


def test_repeated_change_is_a_problem(path):
    _fill(path, GOOD_ROW, GOOD_ROW)
    assert _convert(path).problems == ["Cambios row 3: same change as row 2"]


def test_block_whose_text_changed_after_creating_the_sheet_is_a_problem(path):
    _fill(path, GOOD_ROW)
    newer = parse_html(PAGE.replace("dos normas", "tres normas"), ACTS[0].id)
    [message] = convert_sheet(path, ACTS, [newer]).problems
    assert "has changed since the sheet was created" in message


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("art 5", "art-5"),
        ("Artículo 5o, parágrafo 2, numeral 3.1, literal b", "art-5/par-2/num-3.1/lit-b"),
        ("literal ñ del artículo 7", "art-7/lit-nn"),
        ("Anexo 1", "annex-1"),
        ("anexo técnico 1", "annex-1"),
        ("Anexo Técnico número 1o", "annex-1"),
        ("Anexo Técnico No. 2", "annex-2"),
        ("anexo", "annex"),
    ],
)
def test_affected_part(text, expected):
    assert read_part(text).path() == expected


@pytest.mark.parametrize(
    "text", ["5", "par 2", "art 3 y 5", "art 3, art 5", "capítulo 2", "anexo 1 y 2"]
)
def test_affected_part_that_is_unclear_is_rejected(text):
    with pytest.raises(ValueError, match="Parte afectada"):
        read_part(text)


def test_change_to_an_annex_becomes_an_event(path):
    _fill(path, GOOD_ROW | {"Alcance": "Una parte", "Parte afectada": "Anexo técnico 1"})
    out = _convert(path)
    assert (out.problems, out.pending) == ([], [])
    assert out.events[0].target_unit.path() == "annex-1"


def test_act_without_a_usable_capture_cannot_be_reviewed(path):
    _fill(path)
    book = load_workbook(path)
    book[CONTROL]["D4"] = "sí"
    book.save(path)
    out = _convert(path)
    assert out.problems == [
        "Control row 4: 'Revisada' cannot be 'sí': Resolución 9003 de 2099 has no usable capture"
    ]
    assert [a.act_id for a in out.reviewed] == [ACTS[0].id]


@pytest.mark.parametrize(
    ("entity", "warned"),
    [(None, False), ("MinSalud", False), ("Entidad ficticia", False), ("Supersalud", True)],
)
def test_entity_that_contradicts_the_corpus_is_a_warning(path, entity, warned):
    _fill(path, GOOD_ROW | {"Entidad": entity})
    out = _convert(path)
    assert out.problems == []
    assert out.events[0].target_act_id == ACTS[1].id
    assert len(out.warnings) == warned
    if warned:
        assert out.warnings[0].startswith("Cambios row 2: 'Entidad' says 'Supersalud'")


@pytest.mark.parametrize(
    ("column", "formula"), [("Fecha de efecto", "=DATE(2099,7,1)"), ("Duda", '="sí"')]
)
def test_formula_without_a_saved_result_is_a_problem(path, column, formula):
    _fill(path, GOOD_ROW | {column: formula})  # openpyxl saves formulas without their result
    [message] = _convert(path).problems
    assert message.startswith(f"Cambios row 2: {column!r} is a formula without a saved result")
