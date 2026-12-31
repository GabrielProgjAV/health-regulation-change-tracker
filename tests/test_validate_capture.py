import re

import pytest

from hrct.models import ActType, CaptureStatus, LegalAct
from hrct.validate_capture import validate_capture
from tests.conftest import load_fixture


def test_valid_page(fixture_act):
    check = validate_capture(load_fixture("act_basic.html"), 200, act=fixture_act)
    assert check.status is CaptureStatus.VALID, check.reasons
    assert check.reasons == ()
    assert check.article_count == 4
    assert check.title == "Resolución 9001 de 2099"


def test_truncated_page_is_incomplete(fixture_act):
    check = validate_capture(load_fixture("act_truncated.html"), 200, act=fixture_act)
    assert check.status is CaptureStatus.INCOMPLETE
    assert any("</html>" in r for r in check.reasons)


def test_429_is_invalid(fixture_act):
    check = validate_capture(b"Too Many Requests", 429, act=fixture_act)
    assert check.status is CaptureStatus.INVALID
    assert check.reasons == ("HTTP status 429 (expected 200)",)


def test_error_page_with_200_is_invalid(fixture_act):
    check = validate_capture(load_fixture("error_200.html"), 200, act=fixture_act)
    assert check.status is CaptureStatus.INVALID
    assert any("acceso denegado" in r for r in check.reasons)


def test_network_error_and_empty_body_are_invalid():
    assert validate_capture(None, None).status is CaptureStatus.INVALID
    assert validate_capture(b"   ", 200).status is CaptureStatus.INVALID


def test_missing_title_is_invalid():
    html = "<html><body><p>ARTÍCULO 1o. Texto ficticio.</p></body></html>"
    check = validate_capture(html, 200)
    assert check.status is CaptureStatus.INVALID
    assert "act title not found" in check.reasons


def test_title_of_another_act_is_invalid():
    other = LegalAct(
        id="co-minsalud-res-9002-2099",
        act_type=ActType.RESOLUCION,
        number="9002",
        year=2099,
        issuer="Entidad ficticia",
        source_url="https://normograma.example.test/x.htm",
    )
    check = validate_capture(load_fixture("act_basic.html"), 200, act=other)
    assert check.status is CaptureStatus.INVALID
    assert any("does not start with" in r for r in check.reasons)


def test_zero_articles_is_incomplete():
    html = "<html><head><title>Resolución 9001 de 2099</title></head><body><p>x</p></body></html>"
    check = validate_capture(html, 200)
    assert check.status is CaptureStatus.INCOMPLETE
    assert "zero articles found" in check.reasons


def test_much_shorter_than_previous_valid_capture_is_incomplete(fixture_act):
    page = load_fixture("act_basic.html")
    baseline = validate_capture(page, 200, act=fixture_act).body_text_length
    check = validate_capture(page, 200, act=fixture_act, previous_body_text_length=baseline * 3)
    assert check.status is CaptureStatus.INCOMPLETE
    assert any("previous valid capture" in r for r in check.reasons)
    # Same size as before is fine.
    same = validate_capture(page, 200, act=fixture_act, previous_body_text_length=baseline)
    assert same.status is CaptureStatus.VALID


def test_bot_challenge_marker_is_invalid(fixture_act):
    page = load_fixture("act_basic.html").replace(
        b"</body>", b'<div class="g-recaptcha"></div></body>'
    )
    check = validate_capture(page, 200, act=fixture_act)
    assert check.status is CaptureStatus.INVALID


# ------------------------------------------------------------- incomplete acts


def _check(*paragraphs, container="panel-documento"):
    inner = "".join(f"<p>{p}</p>" for p in paragraphs)
    html = (
        '<html><body><h1 class="titulo-documento">Resolución 9001 de 2099</h1>'
        f'<div class="{container}">{inner}</div></body></html>'
    )
    return validate_capture(html, 200)


def _article(number, text="Texto ficticio."):
    return f'<a class="bookmarkaj" name="{number}">ARTÍCULO {number}. X.</a> {text}'


def test_consecutive_articles_are_valid():
    check = _check(_article(1), _article(2), _article("2A"), _article(3))
    assert check.status is CaptureStatus.VALID, check.reasons


def test_missing_container_is_incomplete():
    check = _check(_article(1), container="otro-panel")
    assert check.status is CaptureStatus.INCOMPLETE
    assert any("container not found" in r for r in check.reasons)


@pytest.mark.parametrize(
    ("numbers", "reason"),
    [
        ((1, 2, 4), "article numbering jumps from 2 to 4"),
        ((2, 3), "article numbering starts at 2, not 1"),
        ((1, 3, 2), "article numbering jumps from 3 to 2"),
    ],
)
def test_gaps_in_the_numbering_are_incomplete(numbers, reason):
    check = _check(*(_article(n) for n in numbers))
    assert check.status is CaptureStatus.INCOMPLETE
    assert reason in check.reasons


@pytest.mark.parametrize(
    "paragraph",
    [
        '<a class="bookmarkaj" name="2">ARTÍCULO 3. X.</a> Texto.',  # anchor and text disagree
        "ARTÍCULO 2. X. Texto sin ancla.",  # heading without anchor
    ],
)
def test_anchors_that_disagree_with_headings_are_incomplete(paragraph):
    check = _check(_article(1), paragraph)
    assert check.status is CaptureStatus.INCOMPLETE
    assert any("anchors and headings disagree" in r for r in check.reasons)


@pytest.mark.parametrize(
    "text",
    [
        "según el artículo 5 de la presente resolución.",
        "según el artículo 5o de la presente resolución.",
        "según los artículos 2 y 5 de la presente resolución.",
        "según los artículos 1, 2 y 5 del presente acto administrativo.",
        "según el parágrafo 1 del artículo 5 de la presente Resolución.",
        'según el artículo <a href="x.htm#5">5</a> de la presente resolución.',
    ],
)
def test_citing_an_own_article_beyond_the_last_one_is_incomplete(text):
    check = _check(_article(1, text), _article(2))
    assert check.status is CaptureStatus.INCOMPLETE
    assert check.reasons == (
        "res-0-0000/art-1/p-1 cites article 5 of this same act, but the last article found is 2",
    )


@pytest.mark.parametrize(
    "text",
    [
        "según el artículo 2 de la presente resolución.",
        "según el artículo 5 de la Resolución 9002 de 2099.",
        "según el artículo 5 de la Resolución 9002 de 2099 y el objeto de la presente resolución.",
        "según el artículo 2.5.3.1 del Decreto 9003 de 2099.",
        "dice: “según el artículo 5 de la presente resolución”.",  # quoted: another act
        "&lt;Nota: ver artículo 5 de la presente resolución&gt; Texto.",  # not BODY
    ],
)
def test_citations_that_do_not_prove_a_missing_article_are_valid(text):
    check = _check(_article(1, text), _article(2))
    assert check.status is CaptureStatus.VALID, check.reasons


# --------------------------------------------- warning: no entry-into-force article


@pytest.mark.parametrize(
    "text",
    [
        "La presente resolución rige a partir de su publicación.",
        "El presente acto administrativo rige a partir de la fecha de su expedición.",
        "Esta resolución, que es ficticia, entrará en vigencia el 1o de enero de 2099.",
    ],
)
def test_act_that_states_its_own_start_has_no_warning(text):
    check = _check(_article(1), _article(2, text))
    assert check.status is CaptureStatus.VALID
    assert check.warnings == ()


def test_entry_into_force_title_without_naming_the_act_is_enough():
    heading = '<a class="bookmarkaj" name="1">ARTÍCULO 1o. VIGENCIA Y DEROGATORIAS.</a>'
    assert _check(f"{heading} Rige a partir de su publicación.").warnings == ()


@pytest.mark.parametrize(
    "text",
    [
        "Texto ficticio.",
        "Las atenciones que inicien antes de la entrada en vigencia del mecanismo ficticio.",
        "La Resolución 9002 de 2099 rige a partir de su publicación.",
        "dice: “la presente resolución rige a partir de su publicación”.",  # quoted
        "&lt;Nota: la presente resolución rige a partir de 2099&gt; Texto.",  # not BODY
    ],
)
def test_act_without_its_own_start_is_valid_with_a_warning(text):
    check = _check(_article(1, text), _article(2))
    assert check.status is CaptureStatus.VALID, check.reasons
    assert len(check.warnings) == 1
    assert "entry into force" in check.warnings[0]


# ---------------------------------------------------- text quoted for another act (#6)


def _amending(quoted):
    intro = _article(1, "Modifíquese el artículo 5, el cual quedará así:")
    return [intro, f"“Artículo 5. {quoted}", "Más texto citado.”"]


def test_citations_inside_quoted_text_do_not_count_as_own():
    own_start = _article(2, "La presente resolución rige a partir de su publicación.")
    quoted = _amending("Según el artículo 30 de la presente resolución.")
    check = _check(*quoted, own_start)
    assert check.status is CaptureStatus.VALID, check.reasons
    assert check.warnings == ()


def test_own_citation_after_the_quotation_still_counts():
    check = _check(*_amending("Texto."), "Ver el artículo 9 de la presente resolución.")
    assert check.status is CaptureStatus.INCOMPLETE


def test_entry_into_force_inside_quoted_text_is_not_the_own_one():
    check = _check(*_amending("La presente resolución rige a partir de 2099."), _article(2))
    assert len(check.warnings) == 1


def test_invalid_bytes_are_a_warning_and_the_whole_page_is_measured(fixture_act):
    check = validate_capture(load_fixture("act_invalid_bytes.html"), 200, act=fixture_act)
    assert check.status is CaptureStatus.VALID, check.reasons
    assert check.warnings == ("3 character(s) are not valid UTF-8 and were replaced with U+FFFD",)
    assert check.body_text_length > 250


def test_images_and_annexes_outside_the_page_do_not_make_an_act_incomplete():
    check = _check(
        _article(1, "La presente resolución rige a partir de su publicación."),
        '<a class="bookmarkaj" name="ANEXO 1">ANEXO 1.</a>',
        '&lt;Anexo publicado en el Diario Oficial&gt; <img src="tabla_ficticia.gif">',
    )
    assert check.status is CaptureStatus.VALID, check.reasons


@pytest.mark.parametrize(
    ("title", "same_act"),
    [
        ("Resolución 9001 de 2099 MSPS", True),
        ("RESOLUCIÓN NÚMERO 09001 DEL 5 DE ENERO DE 2099", True),
        ("Resolución 9001 de 2099 (modifica la Resolución 9000 de 2098)", True),
        ("Resolución 9002 de 2099 (modifica la Resolución 9001 de 2098)", False),
        ("Resolución 9002 de 2098 (modifica la Resolución 9001 de 2099)", False),
        ("Decreto 9001 de 2099", False),
        ("Resolución 9001 (modifica la Resolución 9000 de 2099)", False),
    ],
)
def test_title_must_start_with_the_act(title, same_act, fixture_act):
    page = load_fixture("act_basic.html").replace(
        '<h1 class="titulo-documento">Resolución 9001 de 2099</h1>'.encode(),
        f'<h1 class="titulo-documento">{title}</h1>'.encode(),
    )
    expected = CaptureStatus.VALID if same_act else CaptureStatus.INVALID
    assert validate_capture(page, 200, act=fixture_act).status is expected


def test_page_without_article_anchors_is_incomplete(fixture_act):
    page = load_fixture("act_basic.html").decode("utf-8")
    without = re.sub(r'<a class="bookmarkaj" name="[^"]+"', "<a", page)
    assert without != page
    check = validate_capture(without, 200, act=fixture_act)
    assert check.status is CaptureStatus.INCOMPLETE
    assert any("no article anchors" in r for r in check.reasons)
