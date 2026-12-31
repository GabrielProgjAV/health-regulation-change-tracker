"""Static site: what each act received and made, with its evidence (issue #17).

Two steps, so the site can be built without the downloaded pages:

1. ``collect`` gathers everything the site shows into ``SiteData`` (one JSON file). Only changes
   reviewed by a person get in, with the evidence paragraphs and no other legal text (ADR 0006).
2. ``build_site`` turns that file into HTML. No JavaScript, no server.
"""

import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Annotated, Self

import yaml
from jinja2 import Environment, PackageLoader, StrictUndefined
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from hrct.fetch import PROJECT_URL
from hrct.models import (
    CHANGE_LABEL_DISPLAY_ES,
    AnnotatedAct,
    Block,
    ChangeEvent,
    ChangeLabel,
    Effect,
    LegalAct,
    ReviewStatus,
    Scope,
    UnitRef,
    short_act_id,
)

TYPE_NAMES = {"res": "Resolución", "dec": "Decreto", "ley": "Ley", "cir": "Circular"}
VERBS = {
    Effect.DEROGA: "deroga",
    Effect.MODIFICA: "modifica",
    Effect.SUSTITUYE: "sustituye",
    Effect.ADICIONA: "adiciona",
}
UNKNOWN_PART = "el texto no permite saber qué parte"


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SiteAct(_Data):
    act_id: str  # short id: res-9000-2098
    url: Annotated[str, StringConstraints(pattern=r"^https://")]
    captured_on: date | None = None
    complete: bool  # False: "cobertura insuficiente"
    summary: Annotated[str, StringConstraints(min_length=1, max_length=140)] | None = None

    @property
    def name(self) -> str:
        return act_name(self.act_id)


class PdfSource(_Data):
    """Where a person copied a paragraph that the source does not have (ADR 0004)."""

    pdf_url: Annotated[str, StringConstraints(pattern=r"^https://\S+$")]
    page: Annotated[int, Field(ge=1)]
    read_on: date


class Transcription(PdfSource):
    paragraph: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    repeals: Annotated[
        dict[Annotated[str, StringConstraints(pattern=r"^\d+ de \d{4}$")], date | None],
        Field(min_length=1),
    ]


class Evidence(_Data):
    article: str
    text: str
    pdf: PdfSource | None = None  # None: it comes from our capture


class SiteChange(_Data):
    source: str  # short ids
    target: str
    effect: Effect
    scope: Scope
    part: UnitRef | None = None
    since: date | None = None  # only an exact date written in the text
    evidence: list[Evidence]


class SiteScore(_Data):
    acts: int
    hits: int
    false_positives: int
    missed: int


class SiteData(_Data):
    fictional: bool = False  # shows a banner on every page
    featured: str
    acts: list[SiteAct]
    changes: list[SiteChange]
    development: SiteScore | None = None
    final: SiteScore | None = None

    @model_validator(mode="after")
    def _known_acts(self) -> Self:
        complete = {act.act_id for act in self.acts if act.complete}
        if self.featured not in {act.act_id for act in self.acts}:
            raise ValueError(f"featured act {self.featured!r} is not in the site")
        if wrong := sorted(
            {c.source for c in self.changes if any(not e.pdf for e in c.evidence)} - complete
        ):
            raise ValueError(f"changes made by acts without a complete text: {wrong}")
        return self


# ------------------------------------------------------------------------ collect


def collect(
    corpus: Iterable[LegalAct],
    events: Iterable[ChangeEvent],
    reviewed: Iterable[AnnotatedAct],
    captures: dict[str, tuple[list[Block], date] | None],
    featured: str,
    summaries: dict[str, str] | None = None,
    transcribed: Iterable[SiteChange] = (),
    development: SiteScore | None = None,
    final: SiteScore | None = None,
) -> tuple[SiteData, list[str]]:
    """The data of the site, and the acts left out because nobody has reviewed them yet.

    ``captures``: act id -> its blocks and capture date, or ``None`` without a complete text.
    """
    corpus = list(corpus)
    summaries = summaries or {}
    if unknown := sorted(summaries.keys() - {act.id for act in corpus}):
        raise ValueError(f"summaries of acts that are not in the corpus: {unknown}")
    done = {act.act_id for act in reviewed}
    acts: list[SiteAct] = []
    left_out: list[str] = []
    blocks: dict[str, Block] = {}
    for act in corpus:
        capture = captures[act.id]
        if capture is not None and act.id not in done:
            left_out.append(act.id)
            continue
        acts.append(
            SiteAct(
                act_id=act.short_id,
                url=act.source_url,
                captured_on=capture[1] if capture else None,
                complete=capture is not None,
                summary=summaries.get(act.id),
            )
        )
        blocks |= {b.block_id: b for b in capture[0]} if capture else {}
    shown = {act.act_id for act in acts if act.complete}
    changes = [
        SiteChange(
            source=short_act_id(event.source_act_id),
            target=short_act_id(event.target_act_id),
            effect=event.effect,
            scope=event.scope,
            part=event.target_unit,
            since=event.effective_date,
            evidence=[
                Evidence(
                    article=blocks[i].unit.article or "", text=blocks[i].text_normalized
                )
                for i in event.evidence_block_ids
            ],
        )
        for event in events
        if event.review_status is ReviewStatus.ACCEPTED
        and short_act_id(event.source_act_id) in shown
    ]  # fmt: skip
    data = SiteData(
        featured=short_act_id(featured),
        acts=acts,
        changes=[*changes, *transcribed],
        development=development,
        final=final,
    )
    return data, left_out


def load_summaries(path: Path) -> dict[str, str]:
    """Act id -> its one-line summary, written by a person. Empty ones are left out."""
    if not path.is_file():
        return {}
    found = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {act_id: " ".join(text.split()) for act_id, text in found.items() if text}


def load_transcription(path: Path) -> list[SiteChange]:
    """Repeals of article 23 of Res. 2275 de 2023, copied by a person from the official PDF."""
    found = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not any(found.values()):
        return []
    copied = Transcription.model_validate(found)
    pdf = PdfSource(**copied.model_dump(include={"pdf_url", "page", "read_on"}))
    return [
        SiteChange(
            source="res-2275-2023",
            target=f"res-{act.replace(' de ', '-')}",
            effect=Effect.DEROGA,
            scope=Scope.WHOLE_ACT,
            since=since,
            evidence=[Evidence(article="23", text=copied.paragraph, pdf=pdf)],
        )
        for act, since in copied.repeals.items()
    ]


# -------------------------------------------------------------------------- build


class Step(_Data):
    """Changes that one act makes to another with the same verb: one entry of the timeline."""

    source: str
    target: str
    effect: Effect
    parts: list[str]
    unclear: bool
    whole: bool
    since: date | None
    evidence: list[Evidence]

    @property
    def year(self) -> str:
        return self.source.rsplit("-", 1)[1]

    @property
    def verb(self) -> str:
        return VERBS[self.effect]


def build_site(data: SiteData, out: Path) -> list[Path]:
    """Write the pages. Returns them."""
    environment = Environment(
        loader=PackageLoader("hrct"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.globals |= {
        "data": data,
        "act_name": act_name,
        "label": lambda act: label(act, data.changes),
        "label_text": lambda act: CHANGE_LABEL_DISPLAY_ES[label(act, data.changes)],
        "received": lambda act: steps(c for c in data.changes if c.target == act.act_id),
        "made": lambda act: steps(c for c in data.changes if c.source == act.act_id),
        "targets": lambda act: len({c.target for c in data.changes if c.source == act.act_id}),
        "unread": lambda act: [a for a in data.acts if not a.complete and a.act_id != act.act_id],
        "project_url": PROJECT_URL,
        "sources": {act.act_id: act for act in data.acts},
        "join": join,
        "pronoun": pronoun,
        "to": lambda short_id: "al" if pronoun(short_id) == "lo" else "a la",
        "spanish_date": spanish_date,
        "unknown_part": UNKNOWN_PART,
    }
    pages = {
        "index.html": ("index.html", {}),
        "como-funciona.html": ("about.html", {}),
        **{f"normas/{act.act_id}.html": ("act.html", {"act": act}) for act in data.acts},
    }
    (out / "normas").mkdir(parents=True, exist_ok=True)
    for old in (out / "normas").glob("*.html"):
        old.unlink()  # a page of an act that is no longer shown
    written = []
    for name, (template, context) in pages.items():
        root = "../" if "/" in name else ""
        html = environment.get_template(template).render(root=root, page=name, **context)
        (out / name).write_text(html, encoding="utf-8", newline="\n")
        written.append(out / name)
    css = environment.get_template("style.css").render()
    (out / "style.css").write_text(css, encoding="utf-8", newline="\n")
    return written


def label(act: SiteAct, changes: Iterable[SiteChange]) -> ChangeLabel:
    """What the act received. Its own coverage is a separate fact (ADR 0004)."""
    received = [c for c in changes if c.target == act.act_id]
    if any(c.effect is Effect.DEROGA and c.scope is Scope.WHOLE_ACT for c in received):
        return ChangeLabel.EXPRESS_REPEAL_DETECTED
    if received:
        return ChangeLabel.EXPRESS_CHANGES_DETECTED
    return ChangeLabel.NO_EXPRESS_CHANGES_IN_CORPUS


def steps(changes: Iterable[SiteChange]) -> list[Step]:
    """In order of year and number of the act that makes the change."""
    groups: dict[tuple[str, str, Effect, date | None], list[SiteChange]] = {}
    for change in changes:
        key = (change.source, change.target, change.effect, change.since)
        groups.setdefault(key, []).append(change)
    found = [
        Step(
            source=source,
            target=target,
            effect=effect,
            parts=list(dict.fromkeys(part_name(c.part) for c in group if c.part)),
            unclear=any(c.scope is Scope.UNRESOLVED for c in group),
            since=since,
            whole=any(c.scope is Scope.WHOLE_ACT for c in group),
            evidence=sorted(
                {(e.article, e.text): e for c in group for e in c.evidence}.values(),
                key=lambda e: int(re.match(r"\d*", e.article)[0] or 0),
            ),
        )
        for (source, target, effect, since), group in groups.items()
    ]
    return sorted(found, key=lambda step: (_order(step.source), _order(step.target)))


def act_name(short_id: str) -> str:
    kind, number, year = short_id.split("-")
    return f"{TYPE_NAMES[kind]} {number} de {year}"


def pronoun(short_id: str, masculine: str = "lo") -> str:
    """ "la Resolución ... la deroga", "el Decreto ... lo deroga"."""
    return masculine if short_id.startswith("dec-") else "la"


def part_name(unit: UnitRef) -> str:
    """``art-5/par-2`` -> "el parágrafo 2 del artículo 5"."""
    if unit.section:
        return f"el {unit.section.replace('annex', 'anexo').replace('-', ' ')}"
    levels = (
        ("literal", unit.literal and unit.literal.replace("nn", "ñ")),
        ("numeral", unit.numeral),
        ("parágrafo", unit.paragraph),
        ("artículo", unit.article and unit.article.upper()),
    )
    names = [f"{n} {'único' if v == 'unnumbered' else v}" for n, v in levels if v]
    return "el " + " del ".join(names)


def join(items: list[str]) -> str:
    return " y ".join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def spanish_date(day: date) -> str:
    months = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    return f"{day.day} {months[day.month - 1]} {day.year}"


def _order(short_id: str) -> tuple[int, int, str]:
    kind, number, year = short_id.split("-")
    return int(year), int(number), kind
