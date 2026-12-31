"""Domain models (Pydantic v2).

Design rules encoded here (see docs/adr/):

- We track *explicit changes* as events per affected unit. There is deliberately no
  "validity" / "vigencia" field anywhere in the data model.
- Editorial notes are blocks of kind EDITORIAL_NOTE, and text that might be a note but is
  not recognised is NEEDS_REVIEW. Neither ever feeds extraction: only BODY does.
- An UNRESOLVED scope is never promoted to WHOLE_ACT.
- A target outside the corpus is kept, flagged with ``target_in_corpus=False``.
"""

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from hrct.normalize import normalize_text

ACT_ID_RE = re.compile(r"^co-[a-z0-9]+-(res|dec|ley|cir)-[0-9]+-[0-9]{4}$")
_UNIT_LABEL = r"[0-9a-z][0-9a-z.\-]*"

ActId = Annotated[str, StringConstraints(pattern=ACT_ID_RE.pattern)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
UnitLabel = Annotated[str, StringConstraints(pattern=rf"^{_UNIT_LABEL}$")]
# Act without its issuer, as in block ids: the pages do not always say who issued it.
ShortActId = Annotated[str, StringConstraints(pattern=r"^(res|dec|ley|cir)-[1-9][0-9]*-[0-9]{4}$")]
BlockId = Annotated[str, StringConstraints(pattern=rf"^[a-z]+-[0-9]+-[0-9]{{4}}(/{_UNIT_LABEL})+$")]


def short_act_id(act_id: str) -> str:
    """``"co-minsalud-res-948-2026"`` -> ``"res-948-2026"`` (prefix used in block ids)."""
    if not ACT_ID_RE.match(act_id):
        raise ValueError(f"not a canonical act id: {act_id!r}")
    return act_id.split("-", 2)[2]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- acts


class ActType(StrEnum):
    RESOLUCION = "RESOLUCION"
    DECRETO = "DECRETO"
    LEY = "LEY"
    CIRCULAR = "CIRCULAR"


ACT_TYPE_SLUG: dict[ActType, str] = {
    ActType.RESOLUCION: "res",
    ActType.DECRETO: "dec",
    ActType.LEY: "ley",
    ActType.CIRCULAR: "cir",
}


class EvalGroup(StrEnum):
    DEVELOPMENT = "desarrollo"  # seen while writing the parser and the rules
    TEST = "prueba"  # only for the final result


class LegalAct(_Frozen):
    """A regulation in the corpus. ``id`` is canonical, e.g. ``co-minsalud-res-2275-2023``."""

    id: ActId
    act_type: ActType
    number: Annotated[str, StringConstraints(pattern=r"^[0-9]+$")]
    year: int = Field(ge=1800, le=2100)
    issuer: str = Field(min_length=1)
    source_url: Annotated[str, StringConstraints(pattern=r"^https://")]
    url_to_verify: bool = True
    eval_group: EvalGroup = EvalGroup.DEVELOPMENT

    @model_validator(mode="after")
    def _id_matches_fields(self) -> Self:
        expected = f"{ACT_TYPE_SLUG[self.act_type]}-{int(self.number)}-{self.year}"
        if short_act_id(self.id) != expected:
            raise ValueError(
                f"id {self.id!r} does not match act_type/number/year (expected '...-{expected}')"
            )
        return self

    @property
    def short_id(self) -> str:
        return short_act_id(self.id)


# ----------------------------------------------------------------------- captures


class CaptureStatus(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    INCOMPLETE = "INCOMPLETE"


class Capture(_Frozen):
    """One download attempt of one act, as recorded in ``data/manifest.jsonl``.

    Only VALID captures may ever be parsed into blocks. A capture that is INVALID or
    INCOMPLETE is recorded (with its reasons) and the last VALID one is kept.
    """

    act_id: ActId
    url: str
    captured_at: datetime
    http_status: int | None = None
    content_sha256: Sha256Hex | None = None
    content_length: int | None = Field(default=None, ge=0)
    status: CaptureStatus
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)  # worth a human look; allowed when VALID
    attempts: int = Field(default=1, ge=1)
    raw_path: str | None = None  # relative to the data dir, POSIX separators
    title: str | None = None
    article_count: int | None = Field(default=None, ge=0)
    body_text_length: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.captured_at.tzinfo is None:
            raise ValueError("captured_at must be timezone-aware")
        if self.status is CaptureStatus.VALID:
            if self.reasons:
                raise ValueError("a VALID capture cannot carry failure reasons")
            if self.http_status != 200 or self.content_sha256 is None:
                raise ValueError("a VALID capture needs HTTP 200 and a content hash")
        elif not self.reasons:
            raise ValueError(f"a {self.status} capture must say why (reasons)")
        return self


# ------------------------------------------------------------------------- blocks


class UnitRef(_Frozen):
    """Path to a unit inside an act: article -> paragraph (parágrafo) -> numeral -> literal.

    Every level is optional because it is filled only when it can be determined.
    ``section`` is for text outside any article: ``chapter-2`` (chapter heading),
    ``closing`` (closing formula and signatures) or ``annex-1``.
    """

    section: UnitLabel | None = None
    article: UnitLabel | None = None
    paragraph: UnitLabel | None = None
    numeral: UnitLabel | None = None
    literal: UnitLabel | None = None

    @model_validator(mode="after")
    def _section_is_outside_articles(self) -> Self:
        if self.section and (self.article or self.paragraph or self.numeral or self.literal):
            raise ValueError("section is only for text outside any article")
        return self

    def path(self) -> str:
        if self.section is not None:
            return self.section
        parts = [
            f"{prefix}-{value}"
            for prefix, value in (
                ("art", self.article),
                ("par", self.paragraph),
                ("num", self.numeral),
                ("lit", self.literal),
            )
            if value is not None
        ]
        return "/".join(parts)

    def is_empty(self) -> bool:
        return not self.path()


class BlockKind(StrEnum):
    BODY = "BODY"
    EDITORIAL_NOTE = "EDITORIAL_NOTE"
    NEEDS_REVIEW = "NEEDS_REVIEW"  # "<...>" text we do not recognise; a human decides


# Last segment of a block id: res-948-2026/art-23/p-1 is a BODY block.
BLOCK_ID_PREFIX: dict[BlockKind, str] = {
    BlockKind.BODY: "p",
    BlockKind.EDITORIAL_NOTE: "n",
    BlockKind.NEEDS_REVIEW: "r",
}


class ArticleRef(_Frozen):
    """An article of some act. A part that cannot be determined is ``None``, never guessed."""

    act: ShortActId | None = None
    article: UnitLabel | None = None


def _is_kind(block_id: str, kind: BlockKind) -> bool:
    return block_id.rsplit("/", 1)[-1].startswith(f"{BLOCK_ID_PREFIX[kind]}-")


class Block(_Frozen):
    """A piece of text of an act, e.g. ``res-948-2026/art-23/p-1``.

    ``text_original`` is kept exactly as extracted; ``text_normalized`` is always
    ``normalize_text(text_original)`` (checked on construction).

    ``quoted`` is set when the block is new text for another act ("el cual quedará así: ...")
    and names the article that receives it. The ``unit`` of a quoted block hangs from the
    quoting article: ``art-1/lit-e`` is literal e of the quoted article, written in article 1.

    ``text_from`` is set when an editorial note says that another act gave this text, and
    names the article that did. Notes are used for this mark only (ADR 0002).
    """

    block_id: BlockId
    act_id: ActId
    unit: UnitRef
    kind: BlockKind
    seq: int = Field(ge=0)  # position in document order
    anchor: str | None = None  # HTML anchor (name/id) closest before the block, if any
    text_original: str
    text_normalized: str = Field(min_length=1)
    quoted: ArticleRef | None = None
    text_from: ArticleRef | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.quoted or self.text_from) and self.kind is not BlockKind.BODY:
            raise ValueError("only BODY blocks can be quoted or given by another act")
        if not self.block_id.startswith(short_act_id(self.act_id) + "/"):
            raise ValueError(f"block_id {self.block_id!r} does not belong to {self.act_id!r}")
        if not _is_kind(self.block_id, self.kind):
            raise ValueError(f"block_id {self.block_id!r} does not match kind {self.kind}")
        if self.text_normalized != normalize_text(self.text_original):
            raise ValueError("text_normalized must equal normalize_text(text_original)")
        return self


# ------------------------------------------------------------------ change events


class Effect(StrEnum):
    """Operative effect of an explicit change, named after the verb used by the source act."""

    DEROGA = "DEROGA"
    MODIFICA = "MODIFICA"
    SUSTITUYE = "SUSTITUYE"
    ADICIONA = "ADICIONA"


class Scope(StrEnum):
    WHOLE_ACT = "WHOLE_ACT"
    SPECIFIC_UNIT = "SPECIFIC_UNIT"
    UNRESOLVED = "UNRESOLVED"  # never silently promoted to WHOLE_ACT


class ReviewStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class Extractor(StrEnum):
    RULES = "RULES"
    LLM = "LLM"
    MANUAL = "MANUAL"


# Section of an annex as the target of a change: "annex-1", or "annex" if it has no number.
ANNEX_SECTION_RE = re.compile(r"^annex(-[0-9a-z]+)?$")


class ChangeEvent(_Frozen):
    """An explicit change that ``source`` makes to ``target``, backed by evidence blocks.

    Not populated yet (day 1): extractors come later.
    """

    source_act_id: ActId
    source_unit: UnitRef
    target_act_id: ActId
    target_unit: UnitRef | None = None
    effect: Effect
    scope: Scope
    evidence_block_ids: list[BlockId] = Field(min_length=1)
    publication_date: date | None = None
    effective_date: date | None = None
    review_status: ReviewStatus = ReviewStatus.CANDIDATE
    extractor: Extractor
    target_in_corpus: bool

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.scope is Scope.SPECIFIC_UNIT and (
            self.target_unit is None or self.target_unit.is_empty()
        ):
            raise ValueError("scope SPECIFIC_UNIT requires a non-empty target_unit")
        if self.scope is Scope.WHOLE_ACT and self.target_unit is not None:
            raise ValueError("scope WHOLE_ACT must not carry a target_unit")
        section = self.target_unit.section if self.target_unit else None
        if section and not ANNEX_SECTION_RE.match(section):
            raise ValueError(f"outside articles only an annex can be changed, not {section!r}")
        prefix = short_act_id(self.source_act_id) + "/"
        foreign = [b for b in self.evidence_block_ids if not b.startswith(prefix)]
        if foreign:
            raise ValueError(f"evidence blocks must come from the source act: {foreign}")
        not_body = [b for b in self.evidence_block_ids if not _is_kind(b, BlockKind.BODY)]
        if not_body:
            raise ValueError(f"evidence must be BODY blocks, never notes: {not_body}")
        return self


class AnnotatedAct(_Frozen):
    """An act a person has read completely, so an act without events really has none."""

    act_id: ActId
    reviewed_on: date | None = None
    minutes: int | None = Field(default=None, ge=0)


class EvidenceOrigin(StrEnum):
    QUOTED = "QUOTED"  # an act quotes it as new text for the article
    TEXT_FROM_ANOTHER_ACT = "TEXT_FROM_ANOTHER_ACT"  # the article itself, as another act left it


class ReviewEvidence(_Frozen):
    block_id: BlockId
    origin: EvidenceOrigin
    text_from: ArticleRef | None = None  # who gave the text, according to the editorial note


class ReviewItem(_Frozen):
    """An article that mentions a change in text we cannot credit to an act. Not an event."""

    article: ArticleRef  # whose text it is
    evidence: list[ReviewEvidence] = Field(min_length=1)


class ChangeLabel(StrEnum):
    """Per-act summary label. There is intentionally no 'in force' / 'vigente' label."""

    EXPRESS_REPEAL_DETECTED = "EXPRESS_REPEAL_DETECTED"
    EXPRESS_CHANGES_DETECTED = "EXPRESS_CHANGES_DETECTED"
    NO_EXPRESS_CHANGES_IN_CORPUS = "NO_EXPRESS_CHANGES_IN_CORPUS"
    INSUFFICIENT_COVERAGE = "INSUFFICIENT_COVERAGE"


CHANGE_LABEL_DISPLAY_ES: dict[ChangeLabel, str] = {
    ChangeLabel.EXPRESS_REPEAL_DETECTED: "derogatoria expresa detectada",
    ChangeLabel.EXPRESS_CHANGES_DETECTED: "cambios expresos detectados",
    ChangeLabel.NO_EXPRESS_CHANGES_IN_CORPUS: "sin cambios expresos detectados en el corpus",
    ChangeLabel.INSUFFICIENT_COVERAGE: "cobertura insuficiente",
}
