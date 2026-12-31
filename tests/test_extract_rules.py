"""Rules-based extractor. Every act and sentence is fictional; no network."""

import pytest

from hrct.extract_rules import extract_changes
from hrct.models import ActType, Extractor, LegalAct, ReviewStatus, Scope
from hrct.parse import parse_html

SOURCE = "co-minsalud-res-9002-2099"
KNOWN = LegalAct(
    id="co-minsalud-res-9000-2098",
    act_type=ActType.RESOLUCION,
    number="9000",
    year=2098,
    issuer="Entidad ficticia",
    source_url="https://example.test/9000",
)
ACT = "la Resolución número 9000 de 2098"
RULES = "La presente resolución rige a partir de su publicación y"


def _extract(*paragraphs):
    inner = "".join(f"<p>{p}</p>" for p in paragraphs)
    html = f'<html><body><h1>X</h1><div class="panel-documento">{inner}</div></body></html>'
    return extract_changes(parse_html(html, SOURCE), [KNOWN])


def _article(number, text):
    return f'<a class="bookmarkaj" name="{number}">ARTÍCULO {number}o.</a> {text}'


def _found(text):
    """{(effect, act, unit, scope)} of an act with one article, and the reasons."""
    out = _extract(_article(1, text))
    found = {
        (
            e.effect.value,
            e.target_act_id.split("-", 2)[2],
            e.target_unit.path() if e.target_unit else None,
            e.scope.value,
        )
        for e in out.events
    }
    return found, [n.reason for n in out.not_understood]


def _part(effect, unit, act="res-9000-2098"):
    return (effect, act, unit, "SPECIFIC_UNIT")


def _whole(act):
    return ("DEROGA", act, None, "WHOLE_ACT")


def _unclear(effect, act="res-9000-2098"):
    return (effect, act, None, "UNRESOLVED")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"Modifíquese el artículo 5 de {ACT}, el cual quedará así:", {_part("MODIFICA", "art-5")}),
        (f"Modificar el anexo técnico 2 de {ACT}.", {_part("MODIFICA", "annex-2")}),
        (
            f"VIGENCIA. {RULES} modifica los artículos 5 y 7 y el Anexo Técnico número 1o "
            f"de {ACT}.",
            {_part("MODIFICA", u) for u in ("art-5", "art-7", "annex-1")},
        ),
        (
            f"Sustitúyase el literal b) del numeral 3 del artículo 5A de {ACT} por el siguiente:",
            {_part("SUSTITUYE", "art-5a/num-3/lit-b")},
        ),
        (
            f"Adiciónese un parágrafo 3 al artículo 5 de {ACT}, el cual quedará así:",
            {_part("ADICIONA", "art-5/par-3")},
        ),
        (
            f"Modifíquense los numerales 1, 2 y 3.1 del artículo 5 de {ACT}.",
            {_part("MODIFICA", f"art-5/num-{n}") for n in ("1", "2", "3.1")},
        ),
        (
            f"Modifíquese el parágrafo único del artículo 5o de {ACT}.",
            {_part("MODIFICA", "art-5/par-unnumbered")},
        ),
    ],
)
def test_named_parts(text, expected):
    assert _found(text) == (expected, [])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            f"{RULES} deroga las Resoluciones números 9000 de 2097, 9001 y 9002 de 2098.",
            {_whole(a) for a in ("res-9000-2097", "res-9001-2098", "res-9002-2098")},
        ),
        (
            "Quedan expresamente derogadas las Resoluciones 9000 y 9001 de 2098.",
            {_whole("res-9000-2098"), _whole("res-9001-2098")},
        ),
        (
            f"Deróganse el artículo 3 de {ACT} y la Resolución 9001 de 2098.",
            {_part("DEROGA", "art-3"), _whole("res-9001-2098")},
        ),
        (
            "Deróguese la Resolución 1.234 del 5 de mayo de 2098, la Circular Externa 5 de 2097 "
            "y el Decreto Ley 19 de 2012.",
            {_whole("res-1234-2098"), _whole("cir-5-2097"), _whole("dec-19-2012")},
        ),
        (f"Deróguese {ACT} a partir del 1 de julio de 2099.", {_whole("res-9000-2098")}),
        (
            f"{RULES} deroga {ACT} y las demás disposiciones que le sean contrarias.",
            {_whole("res-9000-2098")},
        ),
    ],
)
def test_repeals(text, expected):
    assert _found(text) == (expected, [])


@pytest.mark.parametrize(
    ("text", "effects"),
    [
        (f"Modifíquese parcialmente {ACT}.", ["MODIFICA"]),
        (f"Modifíquese {ACT}.", ["MODIFICA"]),
        (f"Modifíquese y adiciónese {ACT}.", ["MODIFICA", "ADICIONA"]),
        (f"Deróguese {ACT}, salvo el artículo 5.", ["DEROGA"]),
        (f"Deróguese {ACT} en lo relacionado con tarifas.", ["DEROGA"]),
        (f"Modifíquese el inciso 2 del artículo 5 de {ACT}.", ["MODIFICA"]),
        (f"Modifíquese el parágrafo del artículo 5 de {ACT}.", ["MODIFICA"]),
        (f"Adiciónese un artículo nuevo a {ACT}.", ["ADICIONA"]),
    ],
)
def test_unclear_part_is_unresolved_never_the_whole_act(text, effects):
    assert _found(text) == ({_unclear(e) for e in effects}, [])


def test_part_that_could_belong_to_either_act_is_unresolved():
    found, _ = _found("Deróganse los artículos 3 y 5 de las Resoluciones 9000 y 9001 de 2098.")
    assert found == {_unclear("DEROGA"), _unclear("DEROGA", "res-9001-2098")}
    found, _ = _found(f"Deróganse los artículos 3 de {ACT} y 5 de la Resolución 9001 de 2098.")
    assert found == {_part("DEROGA", "art-3"), _unclear("DEROGA", "res-9001-2098")}


@pytest.mark.parametrize(
    "text",
    [
        "Las entidades no podrán modificar la Resolución 9000 de 2098.",
        "La norma “Por la cual se modifica la Resolución 9000 de 2098” se aplicará a todos.",
        "Se aplicará la Resolución 9001 de 2098, modificada por la Resolución 9000 de 2098.",
        f"{RULES} deroga todas las disposiciones que le sean contrarias.",
        "Modifíquese el anexo 1 de la presente resolución.",
        "Deróguese el artículo 3 de la Resolución 9002 de 2099.",  # the act itself
    ],
)
def test_no_order_to_another_act(text):
    assert _found(text) == (set(), [])


@pytest.mark.parametrize("history", ["modificado por el artículo 1o de", "modificatoria de"])
def test_history_of_the_affected_part_is_not_a_change(history):
    found, reasons = _found(
        f"Modifíquese el artículo 5 de {ACT}, {history} la Resolución 1 de 2099."
    )
    assert (found, reasons) == ({_part("MODIFICA", "art-5")}, [])


@pytest.mark.parametrize(
    ("unnamed"),
    ["y sus modificatorias", "y las normas que la modifiquen, adicionen o sustituyan"],
)
def test_unnamed_acts_give_no_event_and_are_reported(unnamed):
    found, reasons = _found(f"{RULES} deroga {ACT} {unnamed}.")
    assert found == {_whole("res-9000-2098")}
    assert reasons == ["it affects acts that are not named"]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Quedan derogadas las siguientes resoluciones:", "no act is named"),
        ("Deróguese el artículo 5 de la citada resolución.", "no act is named"),
        ("Deróguese la Resolución 9000.", "act without a year"),
        (f"Déjese sin efectos {ACT}.", "without an effect in the model"),
        (f"El Decreto 1 de 2098 modifica {ACT}.", "cannot tell who makes the change"),
        (f"La Resolución 9001 de 2098, que modifica {ACT}, se aplica.", "cannot tell who"),
    ],
)
def test_orders_that_are_not_understood_are_reported(text, reason):
    found, [given] = _found(text)
    assert found == set()
    assert reason in given


def test_same_change_in_two_articles_is_one_event_with_both_blocks():
    out = _extract(
        _article(1, f"Modifíquese el artículo 5 de {ACT}."),
        _article(2, f"{RULES} modifica el artículo 5 de {ACT}."),
    )
    [event] = out.events
    assert event.evidence_block_ids == ["res-9002-2099/art-1/p-1", "res-9002-2099/art-2/p-1"]
    assert event.source_unit.path() == "art-1"
    assert (event.extractor, event.review_status) == (Extractor.RULES, ReviewStatus.CANDIDATE)
    assert (event.target_act_id, event.target_in_corpus) == (KNOWN.id, True)


def test_act_outside_the_corpus_has_an_unknown_issuer():
    [event] = _extract(_article(1, "Deróguese la Resolución 7 de 2098.")).events
    assert (event.target_act_id, event.target_in_corpus) == ("co-unknown-res-7-2098", False)
    assert event.scope is Scope.WHOLE_ACT


def test_only_unmarked_blocks_inside_articles_are_read():
    order = f"Deróguese {ACT}."
    out = _extract(
        order,
        _article(1, "Modifíquese el artículo 2 de la Resolución 7 de 2098, el cual quedará así:"),
        f"“Artículo 2. {order}”",
        _article(2, "&lt;Artículo modificado por el artículo 1 de la Resolución 8 de 2099&gt; X."),
        order,
        '<a class="bookmarkaj" name="ANEXO 1">ANEXO 1.</a>',
        order,
    )
    assert [e.target_act_id for e in out.events] == ["co-unknown-res-7-2098"]
    assert out.not_understood == []
