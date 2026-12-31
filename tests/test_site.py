"""Static site. Every act is fictional; no network."""

import re
from datetime import date
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup
from pydantic import ValidationError
from typer.testing import CliRunner

from hrct.cli import app
from hrct.corpus import load_corpus
from hrct.models import (
    ActType,
    AnnotatedAct,
    ChangeEvent,
    ChangeLabel,
    Effect,
    Extractor,
    LegalAct,
    ReviewStatus,
    Scope,
    UnitRef,
)
from hrct.parse import parse_html
from hrct.site import (
    SiteData,
    build_site,
    collect,
    label,
    load_summaries,
    load_transcription,
    part_name,
    steps,
)
from tests.conftest import FIXTURES

FICTIONAL = FIXTURES / "site_fictional.json"
TEMPLATES = Path(__file__).parent.parent / "src" / "hrct" / "templates"


@pytest.fixture
def data():
    return SiteData.model_validate_json(FICTIONAL.read_text(encoding="utf-8"))


@pytest.fixture
def pages(data, tmp_path):
    files = build_site(data, tmp_path)
    return {
        p.relative_to(tmp_path).as_posix(): BeautifulSoup(p.read_text(encoding="utf-8"), "lxml")
        for p in files
    }


def _text(soup):
    return " ".join(soup.get_text(" ").split())


# ------------------------------------------------------------------------ collect


def _act(number):
    return LegalAct(
        id=f"co-minsalud-res-{number}-2099",
        act_type=ActType.RESOLUCION,
        number=str(number),
        year=2099,
        issuer="Entidad ficticia",
        source_url=f"https://example.test/{number}",
    )


def _collect(reviewed, **event):
    source, incomplete = _act(9001), _act(9000)
    page = (
        '<html><body><h1>X</h1><div class="panel-documento"><p><a class="bookmarkaj" name="1">'
        "ARTÍCULO 1o.</a> Deróguese la Resolución 9000 de 2099.</p><p>Texto que no es evidencia."
        "</p></div></body></html>"
    )
    change = ChangeEvent(
        **{
            "source_act_id": source.id,
            "source_unit": UnitRef(article="1"),
            "target_act_id": incomplete.id,
            "effect": Effect.DEROGA,
            "scope": Scope.WHOLE_ACT,
            "evidence_block_ids": ["res-9001-2099/art-1/p-1"],
            "extractor": Extractor.MANUAL,
            "review_status": ReviewStatus.ACCEPTED,
            "target_in_corpus": True,
        }
        | event
    )
    captures = {
        source.id: (parse_html(page, source.id).blocks, date(2099, 1, 5)),
        incomplete.id: None,
    }
    done = [AnnotatedAct(act_id=source.id)] if reviewed else []
    return collect([incomplete, source], [change], done, captures, incomplete.id)


def test_only_the_evidence_paragraph_is_collected():
    data, left_out = _collect(reviewed=True)
    assert left_out == []
    assert [(a.act_id, a.complete) for a in data.acts] == [
        ("res-9000-2099", False),
        ("res-9001-2099", True),
    ]
    [change] = data.changes
    assert change.evidence[0].text == "ARTÍCULO 1o. Deróguese la Resolución 9000 de 2099."
    assert "no es evidencia" not in data.model_dump_json()


def test_changes_nobody_reviewed_are_not_collected():
    data, left_out = _collect(reviewed=False)
    assert (data.changes, left_out) == ([], ["co-minsalud-res-9001-2099"])
    data, _ = _collect(reviewed=True, review_status=ReviewStatus.CANDIDATE)
    assert data.changes == []


# -------------------------------------------------------------------------- build


def test_labels_and_coverage_are_separate_facts(data):
    labels = {act.act_id: label(act, data.changes) for act in data.acts}
    assert labels["res-9000-2096"] is ChangeLabel.EXPRESS_REPEAL_DETECTED  # and incomplete
    assert labels["res-9002-2097"] is ChangeLabel.EXPRESS_CHANGES_DETECTED
    assert labels["cir-7-2098"] is ChangeLabel.NO_EXPRESS_CHANGES_IN_CORPUS


def test_repeal_of_one_article_is_not_a_repeal_of_the_act(data):
    [repeal] = [c for c in data.changes if c.target == "dec-100-2090"]
    act = data.acts[0].model_copy(update={"act_id": "dec-100-2090"})
    assert label(act, [repeal]) is ChangeLabel.EXPRESS_CHANGES_DETECTED


def test_timeline_is_in_order_and_joins_parts_of_one_act(data):
    found = steps(c for c in reversed(data.changes) if c.target == "res-9000-2096")
    assert [s.source for s in found] == ["res-9001-2097", "res-9002-2097", "res-9011-2098"]
    assert set(found[0].parts) == {"el artículo 5", "el anexo 2"}
    assert [e.article for e in found[0].evidence] == ["1", "2", "3"]  # each paragraph once


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        (UnitRef(section="annex-1"), "el anexo 1"),
        (UnitRef(article="5a"), "el artículo 5A"),
        (UnitRef(article="5", paragraph="unnumbered"), "el parágrafo único del artículo 5"),
        (
            UnitRef(article="5", numeral="3", literal="nn"),
            "el literal ñ del numeral 3 del artículo 5",
        ),
    ],
)
def test_part_names(unit, expected):
    assert part_name(unit) == expected


def test_home_opens_with_the_featured_act_and_counts_from_the_data(data, tmp_path, pages):
    home = pages["index.html"]
    assert home.select_one(".featured h2").text == "Qué le pasó a la Resolución 9000 de 2096"
    assert [li.select_one(".year").text for li in home.select(".featured li")] == [
        "2096", "2097", "2097", "2098",
    ]  # fmt: skip
    assert home.select_one(".featured a")["href"] == "normas/res-9000-2096.html"
    assert "Las 6 normas" in _text(home)
    fewer = data.model_copy(update={"acts": data.acts[:-1], "changes": data.changes[:-1]})
    build_site(fewer, tmp_path)
    assert "Las 5 normas" in (tmp_path / "index.html").read_text(encoding="utf-8")
    assert not (tmp_path / "normas" / "cir-7-2098.html").exists()


def test_act_page_shows_evidence_coverage_and_doubt(pages):
    page = pages["normas/res-9000-2096.html"]
    assert "Cobertura insuficiente." in _text(page)
    assert "Cambios que hace a otras" not in _text(page)
    quote = page.select("details blockquote")[0].text
    assert quote.startswith("ARTÍCULO 1o. Modifíquese el artículo 5")
    link = page.select_one("details figcaption a")
    assert link["href"] == "https://example.test/res-9001-2097.htm#1"
    assert "el texto no permite saber qué parte" in _text(pages["normas/res-9002-2097.html"])
    assert "Al Decreto 100 de 2090" in _text(pages["normas/cir-7-2098.html"])


def test_results_are_never_mixed(pages):
    final, development = pages["como-funciona.html"].select(".result")
    assert "Todavía no se ha medido" in _text(final)
    assert "no es el resultado final" in _text(development)
    assert "6 de 7" in _text(development)
    assert "7 cambios en 5 normas: es una muestra pequeña" in _text(development)


def test_every_page_has_the_disclaimer_and_basic_accessibility(pages):
    for name, page in pages.items():
        assert "No es asesoría legal" in _text(page), name
        assert "Datos ficticios" in _text(page), name
        assert page.html["lang"] == "es"
        assert len(page.select("h1")) == 1, name
        assert page.select_one("a.skip")["href"] == "#contenido"
        assert not page.select("script"), name
        ids = [tag["id"] for tag in page.select("[id]")]
        assert len(ids) == len(set(ids)), name


def test_internal_links_exist(pages):
    for name, page in pages.items():
        for link in page.select("a[href]"):
            if re.match(r"https://|#", link["href"]):
                continue
            target = link["href"].removeprefix("../")
            assert target in pages, f"{name} -> {link['href']}"


def test_interface_never_says_vigente():
    for template in TEMPLATES.iterdir():
        assert "vigen" not in template.read_text(encoding="utf-8").lower(), template.name


def test_text_is_escaped(data, tmp_path):
    raw = data.model_dump(mode="json")
    raw["changes"][0]["evidence"][0]["text"] = "<script>x</script>"
    build_site(SiteData.model_validate(raw), tmp_path)
    assert "<script>" not in (tmp_path / "normas/res-9000-2096.html").read_text(encoding="utf-8")


def test_act_without_complete_text_cannot_make_changes(data):
    raw = data.model_dump(mode="json")
    raw["changes"][0]["source"] = "res-9000-2096"
    with pytest.raises(ValidationError, match="without a complete text"):
        SiteData.model_validate(raw)


def test_site_command(tmp_path):
    result = CliRunner().invoke(
        app, ["site", "--data", str(FICTIONAL), "--out", str(tmp_path / "site")]
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "site" / "style.css").is_file()


def _card(pages, act_id):
    [link] = pages["index.html"].select(f'.cards a[href="normas/{act_id}.html"]')
    return _text(link.find_parent("li"))


def test_changes_made_are_shown_in_the_list_and_on_the_page(pages):
    assert "Cambia a otras: 2" in _card(pages, "res-9011-2098")  # two acts
    assert "Cambia a otras: 1" in _card(pages, "res-9001-2097")  # two changes, one act
    assert "Cambia a otras: 2" in _text(pages["normas/res-9011-2098.html"])


def test_incomplete_act_never_shows_zero_changes_made(pages):
    assert "Cambia a otras: no se puede saber" in _card(pages, "res-9000-2096")
    assert "Cambia a otras: no se puede saber" in _text(pages["normas/res-9000-2096.html"])


def test_no_changes_warns_about_incomplete_acts(data, tmp_path, pages):
    warning = "Ojo: no pudimos confirmar que 1 norma del corpus esté completa"
    home = _text(pages["index.html"])
    assert home.count(warning) == 1  # once, above the list
    assert home.index(warning) < home.index("Circular 7 de 2098")
    page = pages["normas/cir-7-2098.html"]
    assert warning in _text(page)
    assert "Resolución 9000 de 2096" in _text(page.select_one(".notice"))
    changed = _text(pages["normas/res-9002-2097.html"])  # it has changes
    assert warning in changed
    assert "Podría haber más cambios" in changed
    whole = [act.model_copy(update={"complete": True}) for act in data.acts]
    build_site(data.model_copy(update={"acts": whole}), tmp_path)
    assert "Ojo:" not in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_every_page_says_it_is_not_official(pages):
    for page in pages.values():
        assert "No es una página oficial del gobierno" in _text(page)


def test_summary_is_shown_only_if_a_person_wrote_it(pages):
    assert "Frase de prueba" in _card(pages, "res-9000-2096")
    assert "Frase de prueba" in _text(pages["normas/res-9000-2096.html"])
    assert len(pages["index.html"].select(".summary")) == 1
    assert not pages["normas/res-9001-2097.html"].select(".lead")


def test_summaries_file(tmp_path):
    path = tmp_path / "summaries.yaml"
    assert load_summaries(path) == {}
    path.write_text('a: ""\nb: Una frase.\nc:\n', encoding="utf-8")
    assert load_summaries(path) == {"b": "Una frase."}
    with pytest.raises(ValueError, match="not in the corpus"):
        collect([_act(9000)], [], [], {_act(9000).id: None}, _act(9000).id, summaries={"b": "x"})


def test_repository_summaries_belong_to_the_corpus():
    root = Path(__file__).parent.parent
    listed = yaml.safe_load((root / "summaries.yaml").read_text(encoding="utf-8"))
    assert listed.keys() <= {act.id for act in load_corpus(root / "corpus.yaml")}


def test_source_and_author_are_named(pages):
    about = _text(pages["como-funciona.html"])
    assert "normograma de la Superintendencia Nacional de Salud" in about
    for page in pages.values():
        link = page.select_one("footer a")
        assert link.text == "Hecho por Gabriel Ramos"
        assert link["href"].endswith("/health-regulation-change-tracker")


def test_a_date_written_in_the_text_is_shown(data, tmp_path):
    raw = data.model_dump(mode="json")
    raw["changes"][-1]["since"] = "2099-06-30"
    build_site(SiteData.model_validate(raw), tmp_path)
    page = (tmp_path / "normas" / "cir-7-2098.html").read_text(encoding="utf-8")
    assert "deroga el artículo 12 desde el 30 jun 2099." in page


def test_published_data_is_real_and_has_a_page_for_each_act(tmp_path):
    path = Path(__file__).parent.parent / "data" / "site.json"
    published = SiteData.model_validate_json(path.read_text(encoding="utf-8"))
    assert not published.fictional
    assert len(build_site(published, tmp_path)) == len(published.acts) + 2


def test_paragraph_copied_by_hand_is_told_apart(data, tmp_path):
    path = tmp_path / "transcription.yaml"
    path.write_text("paragraph: >-\n\npdf_url:\nrepeals:\n", encoding="utf-8")
    assert load_transcription(path) == []
    path.write_text(
        "paragraph: Texto ficticio.\nrepeals: {9010 de 2098: 2099-06-30}\n", encoding="utf-8"
    )
    with pytest.raises(ValidationError, match="page"):
        load_transcription(path)
    path.write_text(
        "paragraph: Texto ficticio.\npdf_url: https://example.test/a.pdf\npage: 12\n"
        "read_on: 2099-12-31\nrepeals: {9010 de 2098: 2099-06-30}\n",
        encoding="utf-8",
    )
    [change] = load_transcription(path)
    acts = [*data.acts, data.acts[0].model_copy(update={"act_id": "res-2275-2023"})]
    raw = data.model_copy(update={"acts": acts, "changes": [*data.changes, change]})
    build_site(SiteData.model_validate(raw.model_dump()), tmp_path)
    page = BeautifulSoup((tmp_path / "normas/res-9010-2098.html").read_bytes(), "lxml")
    assert "Derogatoria expresa detectada" in _text(page)
    assert (
        "Tomado del PDF oficial y revisado a mano. Resolución 2275 de 2023, artículo 23"
        in _text(page)
    )
    assert "la deroga desde el 30 jun 2099" in _text(page)
    assert "Leído el 31 dic 2099" in _text(page)
    source = (tmp_path / "normas/res-2275-2023.html").read_text(encoding="utf-8")
    assert "Cobertura insuficiente" in source
    assert "Cambia a otras: al menos 1" in source


def test_evidence_names_the_affected_part_for_screen_readers(pages):
    def spoken(act_id):
        return [tag.text for tag in pages[f"normas/{act_id}.html"].select("summary .hidden")]

    [first, *_] = spoken("res-9000-2096")
    assert "9001 de 2097 modifica el artículo 5 y el anexo 2 de la Resolución 9000 de 2096" in first
    assert ": Resolución 9011 de 2098 deroga la Resolución 9000 de 2096" in spoken("res-9011-2098")
    assert spoken("cir-7-2098") == [
        ": Circular 7 de 2098 deroga el artículo 12 del Decreto 100 de 2090"
    ]
