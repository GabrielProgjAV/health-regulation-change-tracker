import pytest

from hrct.models import BlockKind
from hrct.parse import ParseConfig, decode_html, parse_html
from tests.conftest import FIXTURE_ACT_ID, load_fixture


@pytest.fixture
def basic():
    return parse_html(load_fixture("act_basic.html"), FIXTURE_ACT_ID)


def _by_id(result):
    return {b.block_id: b for b in result.blocks}


def test_title_and_articles(basic):
    assert basic.title == "Resolución 9001 de 2099"
    assert basic.article_labels == ["1", "2", "3", "4"]
    assert basic.container_found
    assert basic.heading_mismatches == []


def test_notes_inside_the_heading_paragraph_become_separate_blocks(basic):
    art3 = [b for b in basic.blocks if b.unit.article == "3"]
    body = [b for b in art3 if b.kind is BlockKind.BODY]
    notes = [b for b in art3 if b.kind is BlockKind.EDITORIAL_NOTE]

    assert [(b.block_id, b.text_normalized) for b in body] == [
        (
            "res-9001-2099/art-3/p-1",
            "ARTÍCULO 3o. REGLA DE PRUEBA. Texto sintético del artículo tercero.",
        )
    ]
    # The first note is bold in the fixture and the second is not: both are found.
    assert [(b.block_id, b.text_normalized) for b in notes] == [
        (
            "res-9001-2099/art-3/n-1",
            "<Resolución derogada por el artículo 7 de la Resolución 9003 de 2099>",
        ),
        (
            "res-9001-2099/art-3/n-2",
            "<Artículo modificado por el artículo 1 de la Resolución 9002 de 2099. "
            "El nuevo texto es el siguiente:>",
        ),
        ("res-9001-2099/art-3/n-3", "Notas de Vigencia"),
    ]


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
    assert ids["res-9001-2099/art-2/num-2/lit-b/p-1"].text_normalized.startswith("b. Otro")
    assert ids["res-9001-2099/art-2/par-unnumbered/p-1"].text_normalized.startswith("PARÁGRAFO")


def test_preamble_and_navigation(basic):
    preamble = [b for b in basic.blocks if b.block_id.startswith("res-9001-2099/preamble/")]
    assert preamble[0].text_normalized == "RESOLUCIÓN 9001 DE 2099"
    assert preamble[-1].text_normalized == "RESUELVE:"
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
    html = """<html><body><div class="panel-documento"><h1>RESOLUCIÓN 9001 DE 2099</h1>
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
    html = """<html><body><div class="panel-documento"><h1>X</h1>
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
    assert not result.container_found
    assert any("container" in w for w in result.warnings)


# ------------------------------------------------- chapters, closing and annexes


def test_chapters_closing_and_annexes_do_not_stick_to_the_previous_article(basic):
    texts = {b.block_id: b.text_normalized for b in basic.body_blocks if b.unit.section}
    assert texts == {
        "res-9001-2099/chapter-1/p-1": "CAPÍTULO 1.",
        "res-9001-2099/chapter-1/p-2": "REGLAS FICTICIAS.",
        "res-9001-2099/chapter-2/p-1": "CAPÍTULO 2.",
        "res-9001-2099/chapter-2/p-2": "OTRAS REGLAS FICTICIAS.",
        "res-9001-2099/closing/p-1": "Publíquese y cúmplase.",
        "res-9001-2099/closing/p-2": "Firma Ficticia",
        "res-9001-2099/annex-1/p-1": "DOCUMENTO TÉCNICO 1.",
        "res-9001-2099/annex-1/p-2": "CAMPOS FICTICIOS.",
        "res-9001-2099/annex-2/p-1": "DOCUMENTO TÉCNICO 2.",
        "res-9001-2099/annex-2/p-2": "Texto sintético del segundo anexo.",
    }


def _page(*paragraphs):
    inner = "".join(f"<p>{p}</p>" for p in paragraphs)
    return parse_html(
        f'<html><body><div class="panel-documento">{inner}</div></body></html>', FIXTURE_ACT_ID
    )


def test_sections_without_anchors_are_found_by_their_text():
    result = _page(
        "ARTÍCULO 1o. Texto.",
        "CAPÍTULO II",
        "ARTÍCULO 2o. Texto.",
        "PUBLÍQUESE, COMUNÍQUESE Y CÚMPLASE.",
        "ANEXO TÉCNICO 1.",
    )
    assert [b.unit.path() for b in result.blocks] == [
        "art-1",
        "chapter-ii",
        "art-2",
        "closing",
        "annex-1",
    ]


def test_text_that_only_mentions_a_section_stays_in_the_article():
    result = _page(
        "ARTÍCULO 1o. Texto.",
        "Anexo 1 de esta fixture se cita aquí.",
        "Capítulo 2 citado en una frase.",
        "Publíquese el listado ficticio en la web.",
    )
    assert {b.unit.path() for b in result.blocks} == {"art-1"}


# ----------------------------------------------------------- inline "<...>" notes

REPEAL = "&lt;Resolución derogada por el artículo 7 de la Resolución 9003 de 2099&gt;"


@pytest.mark.parametrize(
    "paragraph",
    [
        REPEAL,
        f"ARTÍCULO 1o. TÍTULO. {REPEAL} Texto del artículo.",
        f"Texto antes. {REPEAL}",
        f'Texto. <span class="b_aj">{REPEAL}</span> Más texto.',
        "Texto. &lt;Resolución <b>derogada</b> por el artículo <a href='x'>7</a> de otra&gt; Más.",
        "Texto. &lt;Resolución&nbsp;derogada\n por el artículo 7 de otra&gt; Más.",
        "Texto. &lt; Resolución derogada por el artículo 7 de otra&gt; Más.",
        "Texto. &lt;RESOLUCION DEROGADA por el artículo 7 de otra&gt; Más.",
        "Texto. &lt;Resolución derogada por la norma &lt;sic&gt; 9003 de 2099&gt; Más.",
        "Texto con 3 &lt; 5 y nota. &lt;Resolución derogada por el artículo 7 de otra&gt; Más.",
        "&lt;Resolución derogada por el artículo 7 de otra",
        "Texto. &lt;Resolución derogada por el artículo 7 de otra",
    ],
)
def test_repeal_note_is_never_body(paragraph):
    """Mandatory rule (ADR 0002): "<Resolución derogada por...>" never ends up in BODY."""
    result = _page("ARTÍCULO 9o. Otro.", paragraph)
    body = " ".join(b.text_normalized for b in result.body_blocks).casefold()
    assert "derogada" not in body
    assert "9003" not in body
    set_apart = result.note_blocks + result.review_blocks
    assert any("derogada" in b.text_normalized.casefold() for b in set_apart)


def test_unknown_note_is_set_apart_for_review_with_a_warning():
    result = _page("ARTÍCULO 1o. Texto &lt;Algo que no conocemos&gt; sigue.")
    assert [(b.kind, b.block_id, b.text_normalized) for b in result.blocks] == [
        (BlockKind.BODY, "res-9001-2099/art-1/p-1", "ARTÍCULO 1o. Texto sigue."),
        (BlockKind.NEEDS_REVIEW, "res-9001-2099/art-1/r-1", "<Algo que no conocemos>"),
    ]
    assert any("for review" in w for w in result.warnings)


@pytest.mark.parametrize("text", ["valor &lt;5 unidades", "valor &lt; 5 y &gt; 3", "valor &lt;"])
def test_less_than_sign_before_a_number_or_space_stays_in_body(text):
    result = _page(f"ARTÍCULO 1o. {text}")
    assert [b.kind for b in result.blocks] == [BlockKind.BODY]
    assert "<" in result.blocks[0].text_normalized
    assert result.warnings == []


def test_unclosed_note_takes_its_paragraph_and_the_pdf_link_only(basic):
    notes = [b.text_normalized for b in basic.note_blocks if b.unit.section == "annex-1"]
    assert notes == [
        "<Consultar documento ficticio en el siguiente enlace:",
        "https://normograma.example.test/pdf/ficticia_9001_2099.pdf",
    ]
    assert any("without closing" in w for w in basic.warnings)


def test_unclosed_note_does_not_take_the_next_paragraph():
    result = _page(
        "ANEXO 1.", "&lt;Consultar el documento:", "ANEXO 2.", "https://example.test/otro.pdf"
    )
    assert [b.text_normalized for b in result.note_blocks] == ["<Consultar el documento:"]
    assert [b.text_normalized for b in result.body_blocks] == [
        "ANEXO 1.",
        "ANEXO 2.",
        "https://example.test/otro.pdf",  # not right after the note
    ]


def test_unclosed_note_that_shares_its_paragraph_with_body_needs_review():
    result = _page("ARTÍCULO 1o. TÍTULO. &lt;Artículo modificado por otra norma. Texto del cuerpo.")
    assert result.note_blocks == []
    assert [b.text_normalized for b in result.review_blocks] == [
        "<Artículo modificado por otra norma. Texto del cuerpo."
    ]


def test_empty_note_boxes_are_reported_and_filled_ones_are_notes(basic):
    assert any("1 editorial note box(es) are empty" in w for w in basic.warnings)
    html = """<html><body><div class="panel-documento"><p>ARTÍCULO 1o. Texto.</p>
    <table class="caja_vja_v"><tr><td><p>- Nota ficticia dentro del recuadro.</p></td></tr></table>
    </div></body></html>"""
    result = parse_html(html, FIXTURE_ACT_ID)
    assert [b.text_normalized for b in result.note_blocks] == [
        "- Nota ficticia dentro del recuadro."
    ]
    assert len(result.body_blocks) == 1
    assert result.warnings == []


# ------------------------------------------------------- anchors vs heading text


def _anchor(name, text):
    return f'<a class="bookmarkaj" name="{name}">{text}</a>'


def test_unexpected_heading_without_anchor_is_reported():
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + " Texto.",
        "ARTÍCULO 5o. Texto ficticio.",
        _anchor("2", "ARTÍCULO 2o.") + " Texto.",
    )
    assert result.article_labels == ["1", "2"]
    assert result.heading_mismatches == ["heading of article 5 has no anchor (quoted text?)"]


def test_anchor_that_disagrees_with_the_heading_is_reported():
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + " Texto.", _anchor("2", "ARTÍCULO 3o.") + " Texto."
    )
    assert result.article_labels == ["1", "2"]  # the anchor decides
    assert len(result.heading_mismatches) == 1
    assert "anchor '2'" in result.heading_mismatches[0]


# ------------------------------------------------ new text for another act ("quedará así")

INTRO = _anchor("1", "ARTÍCULO 1o.") + " Modifíquese el artículo 5, el cual quedará así:"
LINK_5 = 'Artículo <a href="resolucion_ficticia_9002_2099.htm#5">5</a>.'
LAST = _anchor("2", "ARTÍCULO 2o.") + " Texto propio."


def _quoted_ids(result):
    return [b.block_id.split("/", 1)[1] for b in result.quoted_blocks]


@pytest.mark.parametrize(("start", "end"), [("“", "”."), ('"', '".'), ('"', '."')])
def test_quotation_ends_at_its_closing_mark(start, end):
    result = _page(
        INTRO,
        f"{start}{LINK_5} Texto citado.",
        'a. Literal citado con un "término interno".',
        f"PARÁGRAFO. Fin de la cita{end}",
        "Texto propio del artículo primero.",
        LAST,
    )
    assert _quoted_ids(result) == ["art-1/p-2", "art-1/lit-a/p-1", "art-1/par-unnumbered/p-1"]
    target = result.quoted_blocks[0].quoted
    assert (target.act, target.article) == ("res-9002-2099", "5")
    assert all(b.quoted == target for b in result.quoted_blocks)
    # Nothing is deleted, and own text after the quotation goes back to article 1.
    assert result.body_blocks[4].block_id == "res-9001-2099/art-1/p-3"
    assert result.body_blocks[4] in result.extraction_blocks
    assert len(result.extraction_blocks) == 3
    assert result.article_labels == ["1", "2"]


def test_quotation_without_closing_mark_ends_at_the_next_own_article():
    result = _page(INTRO, f"“{LINK_5} Texto citado.", "Más texto citado.", LAST)
    assert _quoted_ids(result) == ["art-1/p-2", "art-1/p-3"]
    assert result.body_blocks[-1].quoted is None


def test_quotation_without_any_marks_is_still_marked():
    result = _page(INTRO, f"{LINK_5} Texto citado.", "Más texto citado.", LAST)
    assert _quoted_ids(result) == ["art-1/p-2", "art-1/p-3"]
    assert result.heading_mismatches == []


def test_two_quoted_articles_in_a_row_keep_their_own_target():
    other = LINK_5.replace("5", "6")
    result = _page(INTRO, f"“{LINK_5} Uno”.", f"“{other} Dos”.", "Texto propio.", LAST)
    assert [b.quoted.article for b in result.quoted_blocks] == ["5", "6"]


@pytest.mark.parametrize(
    "heading",
    ["Artículo 5.", 'Artículo <a href="resolucion_ficticia_9002_2099.htm#7">5</a>.'],
)
def test_target_act_is_not_guessed_when_the_link_does_not_confirm_it(heading):
    result = _page(INTRO, f"“{heading} Texto citado”.", LAST)
    target = result.quoted_blocks[0].quoted
    assert (target.act, target.article) == (None, "5")
    assert any("no link confirms" in w for w in result.warnings)


def test_a_list_that_amends_nothing_is_not_a_quotation():
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + " El cronograma quedará así:", "a. Fase uno.", LAST
    )
    assert result.quoted_blocks == []


def test_new_text_in_the_same_paragraph_as_its_introduction_is_reported():
    result = _page(INTRO + f" “{LINK_5} Texto citado”.", LAST)
    assert result.quoted_blocks == []
    assert any("shares a paragraph" in w for w in result.warnings)


# --------------------------------------------------- text given by another act (notes)

GIVEN = "&lt;{unit} modificado por el artículo 1o de la Resolución número 9002 de 2099&gt;"


def _given(result):
    return [b.block_id.split("/", 1)[1] for b in result.body_blocks if b.text_from]


def test_amended_article_names_the_act_that_gave_its_text(basic):
    [block] = [b for b in basic.body_blocks if b.text_from]
    assert block.unit.article == "3"
    assert (block.text_from.act, block.text_from.article) == ("res-9002-2099", "1")
    assert block not in basic.extraction_blocks
    # "<Resolución derogada por...>" gives no text, and no note becomes evidence.
    assert not any(b.text_from for b in basic.note_blocks)


def test_note_about_an_article_marks_all_of_it_and_nothing_else():
    note = GIVEN.format(unit="Artículo")
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + f" {note} Texto.", "a. Literal.", "PARÁGRAFO. Texto.", LAST
    )
    assert _given(result) == ["art-1/p-1", "art-1/lit-a/p-1", "art-1/par-unnumbered/p-1"]


def test_note_about_a_part_marks_only_that_part():
    note = GIVEN.format(unit="Parágrafo")
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + " Texto.", f"PARÁGRAFO 1o. {note} Texto.", "a. Literal.",
        "PARÁGRAFO 2o. Texto propio.", LAST,
    )  # fmt: skip
    assert _given(result) == ["art-1/par-1/p-1", "art-1/par-1/lit-a/p-1"]


def test_note_about_an_unclear_part_marks_the_whole_article():
    note = GIVEN.format(unit="Inciso")
    result = _page(_anchor("1", "ARTÍCULO 1o.") + " Texto.", f"{note} Inciso.", LAST)
    assert _given(result) == ["art-1/p-1", "art-1/p-2"]


@pytest.mark.parametrize(
    "note",
    [
        "&lt;Artículo modificado. El nuevo texto es el siguiente:&gt;",
        "&lt;Artículo modificado por la Resolución 9002 de 2099 y el Decreto 9003 de 2099&gt;",
    ],
)
def test_source_act_is_not_guessed(note):
    result = _page(_anchor("1", "ARTÍCULO 1o.") + f" {note} Texto.", LAST)
    [block] = [b for b in result.body_blocks if b.text_from]
    assert (block.text_from.act, block.text_from.article) == (None, None)
    assert any("cannot tell which act" in w for w in result.warnings)


# --------------------------------------------------------------- bytes that are not UTF-8


def test_text_after_invalid_bytes_is_not_lost():
    # On Windows, giving these bytes to BeautifulSoup ended the page at the first one.
    page = load_fixture("act_invalid_bytes.html")
    assert page.count(b"\x81") == 3
    result = parse_html(page, FIXTURE_ACT_ID)
    assert [b.block_id.split("/", 1)[1] for b in result.body_blocks] == [
        "art-1/p-1", "art-2/p-1", "annex-1/p-1", "annex-1/p-2", "annex-1/p-3",
    ]  # fmt: skip
    texts = [b.text_normalized for b in result.body_blocks]
    assert texts[-1] == "Último párrafo del anexo, después de los bytes dañados."
    assert texts[-2] == 'El campo (\ufffdgFicticio\ufffdh) usa la tabla \ufffd"Inventada".'
    assert any(w.startswith("3 character(s) are not valid UTF-8") for w in result.warnings)


def test_valid_bytes_and_text_give_the_same_blocks_without_a_warning():
    page = load_fixture("act_basic.html")
    from_bytes, from_text = (parse_html(p, FIXTURE_ACT_ID) for p in (page, page.decode()))
    assert from_bytes.blocks == from_text.blocks
    assert not any("UTF-8" in w for w in from_bytes.warnings)


def test_replacement_characters_already_in_the_page_are_not_counted():
    assert decode_html("\ufeffcaf\ufffd".encode() + b"\x81") == ("caf\ufffd\ufffd", 1)


# ------------------------------------------------ content that is not in the HTML text


def test_images_are_reported_with_their_unit_but_icons_are_not():
    icon = '<div class="ir-arriba"><a href="#top"><img src="arrow.gif"></a></div>'
    image = '<img src="tabla_ficticia.gif">'
    result = _page(
        _anchor("1", "ARTÍCULO 1o.") + f" Texto. {icon}", LAST,
        _anchor("ANEXO 1", "ANEXO 1."), "La tabla es la siguiente:", image, f"{image}{image}",
    )  # fmt: skip
    found = [w for w in result.warnings if "image" in w]
    assert found == ["3 image(s) in annex-1 are not read; their content is unknown"]


@pytest.mark.parametrize(
    ("note", "missing"),
    [
        ("&lt;Anexo publicado en el Diario Oficial&gt;", True),
        ("&lt;Anexo sustituido por el ANEXO 1 publicado en la Resolución 9002 de 2099&gt;", True),
        ("&lt;Anexo modificado por la Resolución 9002 de 2099. El nuevo texto es:&gt;", False),
        ("&lt;Resolución derogada por el artículo 7 de la Resolución 9003 de 2099&gt;", False),
    ],
)
def test_annex_that_is_not_on_the_page_is_reported(note, missing):
    result = _page(LAST, _anchor("ANEXO 1", "ANEXO 1."), note)
    assert any("annex-1 is not on the page" in w for w in result.warnings) is missing


@pytest.mark.parametrize(
    ("after_article", "review", "body"),
    [
        (
            "&lt;Resolución derogada &lt; Nota de vigencia&gt; "
            "Deroga la Resolución 9000 de 2098.&gt;",
            "<Resolución derogada < Nota de vigencia> Deroga la Resolución 9000 de 2098.>",
            "ARTÍCULO 1o.",
        ),
        (
            "&lt;Resolución derogada &lt; Nota&gt; Deroga dos.&gt; Texto propio.",
            "<Resolución derogada < Nota> Deroga dos.>",
            "ARTÍCULO 1o. Texto propio.",
        ),
        (
            "&lt;Numeral modificado, valor &lt; 5&gt; Texto dudoso.",
            "<Numeral modificado, valor < 5> Texto dudoso.",
            "ARTÍCULO 1o.",
        ),
        (
            "&lt;Numeral modificado, valor &gt; 5. Deroga la Resolución 9000 de 2098.&gt; Propio.",
            "<Numeral modificado, valor > 5. Deroga la Resolución 9000 de 2098.>",
            "ARTÍCULO 1o. Propio.",
        ),
    ],
)
def test_note_with_two_possible_ends_goes_to_review(after_article, review, body):
    html = (
        '<html><body><h1>X</h1><div class="panel-documento"><p>'
        f'<a class="bookmarkaj" name="1">ARTÍCULO 1o.</a> {after_article}</p></div></body></html>'
    )
    result = parse_html(html, FIXTURE_ACT_ID)
    assert [b.text_normalized for b in result.review_blocks] == [review]
    assert [b.text_normalized for b in result.extraction_blocks] == [body]
    assert result.note_blocks == []
    assert any("cannot tell where this note ends" in w for w in result.warnings)
