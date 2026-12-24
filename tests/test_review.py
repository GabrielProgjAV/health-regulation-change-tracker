"""A change inside quoted text is never lost (all acts and texts are fictional)."""

import pytest

from hrct.parse import parse_html
from hrct.review import changes_to_review, mentions_change

NOTE = (
    "&lt;Artículo modificado por el artículo 2 de la Resolución {n} de 2099. "
    "El nuevo texto es el siguiente:&gt;"
)
REPEAL = "Derogatorias. El presente acto administrativo deroga la Resolución 9000 de 2098"


def _act(number, *paragraphs):
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    html = f'<html><body><h1>X</h1><div class="panel-documento">{body}</div></body></html>'
    return parse_html(html, f"co-minsalud-res-{number}-2099")


def _article(number, text):
    return f'<a class="bookmarkaj" name="{number}">ARTÍCULO {number}.</a> {text}'


def _amending(number, text):
    link = 'Artículo <a href="resolucion_ficticia_9001_2099.htm#1">1</a>.'
    intro = "Modifíquese el artículo 1 de la Resolución 9001 de 2099, el cual quedará así:"
    return _act(number, _article(1, intro), f"“{link} {text}”.", _article(2, "Texto."))


def test_repeal_in_quoted_text_is_kept_with_the_evidence_of_every_act():
    amended = _act(9001, _article(1, f"{NOTE.format(n=9003)} {REPEAL}, desde 2101."))
    first = _amending(9002, f"{REPEAL}, desde 2100")
    second = _amending(9003, f"{REPEAL}, desde 2101")
    acts = [amended, first, second]

    # No extractor may read it anywhere...
    assert not any("9000" in b.text_normalized for a in acts for b in a.extraction_blocks)

    # ...so it has to be here, once, with what each act says and no act chosen.
    [item] = changes_to_review(acts)
    assert (item.article.act, item.article.article) == ("res-9001-2099", "1")
    assert [(e.block_id, e.origin) for e in item.evidence] == [
        ("res-9001-2099/art-1/p-1", "TEXT_FROM_ANOTHER_ACT"),
        ("res-9002-2099/art-1/p-2", "QUOTED"),
        ("res-9003-2099/art-1/p-2", "QUOTED"),
    ]
    assert item.evidence[0].text_from.act == "res-9003-2099"


def test_repeal_is_kept_even_if_only_one_act_was_captured():
    [item] = changes_to_review([_amending(9002, REPEAL)])
    assert [e.block_id for e in item.evidence] == ["res-9002-2099/art-1/p-2"]


def test_quoted_repeal_without_a_known_target_is_kept_on_its_own():
    act = _act(9002, _article(1, "Modifíquese lo siguiente, que quedará así:"), f"“{REPEAL}”.")
    [item] = changes_to_review([act])
    assert (item.article.act, item.article.article) == (None, None)


def test_own_repeals_and_quoted_text_without_changes_are_not_listed():
    assert changes_to_review([_act(9001, _article(1, REPEAL)), _amending(9002, "Plazos.")]) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Deróguese el artículo 5.", True),
        ("Modifíquese el artículo 5.", True),
        ("Quedan sustituidos los anexos.", True),
        ("La Resolución 9000 de 2098 o la que la modifique o sustituya.", False),
        ("Las normas que los modifiquen, adicionen o sustituyan.", False),
        ("La norma que la modifique. Deroga la Resolución 9000 de 2098.", True),
        ("Los campos de datos adicionales.", False),
        ("Lo dispuesto en la Resolución 9000 de 2098 y sus modificatorias.", False),
        ("Deroga la Resolución 9000 de 2098 y sus modificatorias.", True),
    ],
)
def test_change_wording(text, expected):
    assert mentions_change(text) is expected
