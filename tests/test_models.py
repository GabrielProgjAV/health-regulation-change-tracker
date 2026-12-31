from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from hrct.models import (
    CHANGE_LABEL_DISPLAY_ES,
    ActType,
    Block,
    BlockKind,
    Capture,
    CaptureStatus,
    ChangeEvent,
    ChangeLabel,
    Effect,
    Extractor,
    LegalAct,
    Scope,
    UnitRef,
    short_act_id,
)

SOURCE = "co-minsalud-res-9002-2099"  # fictional
TARGET = "co-minsalud-res-9001-2099"  # fictional


def _event(**overrides):
    data = {
        "source_act_id": SOURCE,
        "source_unit": UnitRef(article="7"),
        "target_act_id": TARGET,
        "effect": Effect.DEROGA,
        "scope": Scope.WHOLE_ACT,
        "evidence_block_ids": ["res-9002-2099/art-7/p-1"],
        "extractor": Extractor.MANUAL,
        "target_in_corpus": True,
    }
    data.update(overrides)
    return ChangeEvent(**data)


def test_change_event_rejects_specific_unit_without_target_unit():
    with pytest.raises(ValidationError, match="SPECIFIC_UNIT requires"):
        _event(scope=Scope.SPECIFIC_UNIT, target_unit=None)


def test_change_event_rejects_specific_unit_with_empty_target_unit():
    with pytest.raises(ValidationError, match="SPECIFIC_UNIT requires"):
        _event(scope=Scope.SPECIFIC_UNIT, target_unit=UnitRef())


def test_change_event_accepts_specific_unit_with_target_unit():
    event = _event(scope=Scope.SPECIFIC_UNIT, target_unit=UnitRef(article="3"))
    assert event.target_unit.path() == "art-3"


def test_change_event_rejects_whole_act_with_target_unit():
    with pytest.raises(ValidationError, match="WHOLE_ACT"):
        _event(scope=Scope.WHOLE_ACT, target_unit=UnitRef(article="3"))


def test_unresolved_scope_is_kept_as_is():
    event = _event(scope=Scope.UNRESOLVED)
    assert event.scope is Scope.UNRESOLVED


def test_change_event_requires_evidence_from_the_source_act():
    with pytest.raises(ValidationError):
        _event(evidence_block_ids=[])
    with pytest.raises(ValidationError, match="source act"):
        _event(evidence_block_ids=["res-9001-2099/art-3/p-1"])


def test_target_outside_corpus_is_allowed_and_flagged():
    assert _event(target_in_corpus=False).target_in_corpus is False


def test_legal_act_id_must_match_fields():
    with pytest.raises(ValidationError, match="does not match"):
        LegalAct(
            id="co-minsalud-res-9001-2099",
            act_type=ActType.RESOLUCION,
            number="9003",
            year=2099,
            issuer="Entidad ficticia",
            source_url="https://normograma.example.test/x.htm",
        )


def test_legal_act_accepts_zero_padded_number():
    act = LegalAct(
        id="co-minsalud-res-48-2099",
        act_type=ActType.RESOLUCION,
        number="0048",
        year=2099,
        issuer="Entidad ficticia",
        source_url="https://normograma.example.test/x.htm",
    )
    assert act.short_id == "res-48-2099"
    assert act.url_to_verify is True  # unverified by default


def test_short_act_id():
    assert short_act_id("co-minsalud-res-948-2026") == "res-948-2026"
    with pytest.raises(ValueError):
        short_act_id("res-948-2026")


def test_capture_not_valid_requires_reasons():
    with pytest.raises(ValidationError, match="reasons"):
        Capture(
            act_id=TARGET,
            url="https://normograma.example.test/x.htm",
            captured_at=datetime.now(UTC),
            http_status=429,
            status=CaptureStatus.INVALID,
        )


def test_capture_valid_requires_200_and_hash():
    with pytest.raises(ValidationError, match="HTTP 200"):
        Capture(
            act_id=TARGET,
            url="https://normograma.example.test/x.htm",
            captured_at=datetime.now(UTC),
            http_status=200,
            status=CaptureStatus.VALID,
        )


def test_capture_requires_timezone_aware_datetime():
    with pytest.raises(ValidationError, match="timezone"):
        Capture(
            act_id=TARGET,
            url="https://normograma.example.test/x.htm",
            captured_at=datetime(2099, 1, 1),
            status=CaptureStatus.INVALID,
            reasons=["test"],
        )


def test_block_rejects_inconsistent_normalized_text():
    with pytest.raises(ValidationError, match="normalize_text"):
        Block(
            block_id="res-9001-2099/art-1/p-1",
            act_id=TARGET,
            unit=UnitRef(article="1"),
            kind=BlockKind.BODY,
            seq=0,
            text_original="ARTÍCULO  1.",
            text_normalized="ARTICULO 1.",
        )


@pytest.mark.parametrize("last", ["n-1", "r-1"])
def test_notes_and_text_under_review_cannot_be_evidence(last):
    with pytest.raises(ValidationError, match="evidence must be BODY"):
        _event(evidence_block_ids=[f"res-9002-2099/art-7/{last}"])


def test_block_id_must_match_its_kind():
    with pytest.raises(ValidationError, match="does not match kind"):
        Block(
            block_id="res-9001-2099/art-1/p-1",
            act_id="co-minsalud-res-9001-2099",
            unit=UnitRef(article="1"),
            kind=BlockKind.EDITORIAL_NOTE,
            seq=0,
            text_original="Nota",
            text_normalized="Nota",
        )


def test_section_is_only_for_text_outside_articles():
    assert UnitRef(section="annex-1").path() == "annex-1"
    with pytest.raises(ValidationError, match="outside any article"):
        UnitRef(section="annex-1", article="1")


def test_block_id_must_belong_to_act():
    with pytest.raises(ValidationError, match="does not belong"):
        Block(
            block_id="res-9002-2099/art-1/p-1",
            act_id=TARGET,
            unit=UnitRef(article="1"),
            kind=BlockKind.BODY,
            seq=0,
            text_original="x",
            text_normalized="x",
        )


def test_labels_never_claim_validity():
    texts = " ".join(CHANGE_LABEL_DISPLAY_ES.values()).lower()
    assert "vigente" not in texts
    assert set(CHANGE_LABEL_DISPLAY_ES) == set(ChangeLabel)


@pytest.mark.parametrize("section", ["annex", "annex-1"])
def test_change_event_accepts_an_annex_as_target(section):
    event = _event(scope=Scope.SPECIFIC_UNIT, target_unit=UnitRef(section=section))
    assert event.target_unit.path() == section


@pytest.mark.parametrize("section", ["closing", "chapter-2", "annex-tecnico-1"])
def test_change_event_rejects_other_sections_as_target(section):
    with pytest.raises(ValidationError, match="only an annex"):
        _event(scope=Scope.SPECIFIC_UNIT, target_unit=UnitRef(section=section))
