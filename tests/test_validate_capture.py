from hrct.models import ActType, CaptureStatus, LegalAct
from hrct.validate_capture import validate_capture
from tests.conftest import load_fixture


def test_valid_page(fixture_act):
    check = validate_capture(load_fixture("act_basic.html"), 200, act=fixture_act)
    assert check.status is CaptureStatus.VALID, check.reasons
    assert check.reasons == ()
    assert check.article_count == 4
    assert check.title == "RESOLUCIÓN 9001 DE 2099"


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
    assert any("does not mention" in r for r in check.reasons)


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
