"""Fetcher tests. No real network: every request goes to respx mocks of a fake host."""

from datetime import UTC, datetime

import httpx
import pytest
import respx

from hrct.fetch import DiskCache, FetchConfig, Fetcher, FetchOutcome, RobotsVerdict
from hrct.manifest import read_captures
from hrct.models import CaptureStatus
from tests.conftest import FIXTURE_URL, load_fixture

BASE = "https://normograma.example.test"
PAGE_PATH = FIXTURE_URL.removeprefix(BASE)
ROBOTS_ALLOW = "User-agent: *\nDisallow: /privado/\n"
ROBOTS_DENY = "User-agent: *\nDisallow: /compilacion/\n"
PAGE = load_fixture("act_basic.html")


class FakeTime:
    """Fake clock + sleep so tests run instantly and we can inspect the waits."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


@pytest.fixture
def fake_time():
    return FakeTime()


@pytest.fixture
def make_fetcher(tmp_path, fake_time):
    fetchers = []

    def _make(**config):
        fetcher = Fetcher(
            FetchConfig(data_dir=tmp_path, **config),
            sleep=fake_time.sleep,
            clock=fake_time.clock,
            now=lambda: datetime(2099, 1, 1, tzinfo=UTC),
        )
        fetchers.append(fetcher)
        return fetcher

    yield _make
    for fetcher in fetchers:
        fetcher.close()


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


def test_dry_run_makes_no_requests(mock, make_fetcher, fixture_act, tmp_path):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act])  # execute defaults to False

    assert [r.outcome for r in results] == [FetchOutcome.WOULD_DOWNLOAD]
    assert mock.calls.call_count == 0
    assert not (tmp_path / "manifest.jsonl").exists()


def test_download_records_manifest_and_respects_cache(mock, make_fetcher, fixture_act, tmp_path):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)
    fetcher = make_fetcher()

    first = fetcher.run([fixture_act], execute=True)
    assert first[0].outcome is FetchOutcome.DOWNLOADED
    assert page.call_count == 1

    captures = read_captures(tmp_path / "manifest.jsonl")
    assert len(captures) == 1
    assert captures[0].status is CaptureStatus.VALID
    assert captures[0].article_count == 4
    assert (tmp_path / captures[0].raw_path).read_bytes() == PAGE

    second = fetcher.run([fixture_act], execute=True)
    assert second[0].outcome is FetchOutcome.CACHED
    assert page.call_count == 1  # no new request
    assert len(read_captures(tmp_path / "manifest.jsonl")) == 1

    assert make_fetcher().run([fixture_act])[0].outcome is FetchOutcome.WOULD_USE_CACHE

    refreshed = fetcher.run([fixture_act], execute=True, refresh=True)
    assert refreshed[0].outcome is FetchOutcome.DOWNLOADED
    assert page.call_count == 2


def test_user_agent_identifies_the_project(mock, make_fetcher, fixture_act):
    robots = mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).respond(200, content=PAGE)
    make_fetcher().run([fixture_act], execute=True)
    assert robots.calls.last.request.headers["User-Agent"].startswith("hrct/")


def test_rate_limit_between_requests(mock, make_fetcher, fixture_act, fake_time):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).respond(200, content=PAGE)
    make_fetcher(min_interval_s=5.0).run([fixture_act], execute=True)
    assert fake_time.sleeps == [5.0]  # robots.txt, wait 5 s, page


def test_robots_crawl_delay_raises_the_interval(mock, make_fetcher, fixture_act, fake_time):
    mock.get("/robots.txt").respond(200, text="User-agent: *\nCrawl-delay: 12\n")
    mock.get(PAGE_PATH).respond(200, content=PAGE)
    make_fetcher(min_interval_s=5.0).run([fixture_act], execute=True)
    assert fake_time.sleeps == [12.0]


def test_backoff_on_429_then_success(mock, make_fetcher, fixture_act, fake_time):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, content=PAGE),
        ]
    )
    results = make_fetcher(backoff_base_s=2.0).run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.DOWNLOADED
    assert page.call_count == 2
    assert 7.0 in fake_time.sleeps  # Retry-After (7 s) beats the 2 s base backoff
    assert results[0].capture.attempts == 2


def test_persistent_429_is_recorded_invalid_and_keeps_last_valid(
    mock, make_fetcher, fixture_act, tmp_path, fake_time
):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).mock(
        side_effect=[httpx.Response(200, content=PAGE)] + [httpx.Response(429)] * 4
    )
    fetcher = make_fetcher(max_retries=3, backoff_base_s=2.0)
    fetcher.run([fixture_act], execute=True)
    cache = DiskCache(tmp_path / "cache")
    assert cache.read(fixture_act.source_url) == PAGE

    results = fetcher.run([fixture_act], execute=True, refresh=True)

    assert results[0].outcome is FetchOutcome.FAILED
    assert page.call_count == 1 + 4  # 1 good + (1 try + 3 retries)
    assert [s for s in fake_time.sleeps if s in (2.0, 4.0, 8.0)] == [2.0, 4.0, 8.0]
    last = read_captures(tmp_path / "manifest.jsonl")[-1]
    assert last.status is CaptureStatus.INVALID
    assert last.http_status == 429
    assert cache.read(fixture_act.source_url) == PAGE  # last valid capture untouched


def test_retry_after_longer_than_max_backoff_is_not_retried(mock, make_fetcher, fixture_act):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).respond(429, headers={"Retry-After": "3600"})
    results = make_fetcher(max_backoff_s=120.0).run([fixture_act], execute=True)
    assert results[0].outcome is FetchOutcome.FAILED
    assert page.call_count == 1
    assert any("not retrying" in r for r in results[0].capture.reasons)


def test_error_page_with_200_does_not_replace_cache(mock, make_fetcher, fixture_act, tmp_path):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).mock(
        side_effect=[
            httpx.Response(200, content=PAGE),
            httpx.Response(200, content=load_fixture("error_200.html")),
        ]
    )
    fetcher = make_fetcher()
    fetcher.run([fixture_act], execute=True)
    results = fetcher.run([fixture_act], execute=True, refresh=True)

    assert results[0].outcome is FetchOutcome.FAILED
    assert results[0].capture.status is CaptureStatus.INVALID
    assert DiskCache(tmp_path / "cache").read(fixture_act.source_url) == PAGE


def test_robots_disallow_prevents_download(mock, make_fetcher, fixture_act, tmp_path):
    mock.get("/robots.txt").respond(200, text=ROBOTS_DENY)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.SKIPPED_ROBOTS_DISALLOWED
    assert page.call_count == 0
    assert not (tmp_path / "manifest.jsonl").exists()


@pytest.mark.parametrize("status", [404, 410, 401, 403, 400])
def test_robots_4xx_is_treated_as_allow_all(mock, make_fetcher, fixture_act, status, tmp_path):
    robots = mock.get("/robots.txt").respond(status)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)
    fetcher = make_fetcher()

    results = fetcher.run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.DOWNLOADED
    assert page.call_count == 1
    assert fetcher.robots_verdict(FIXTURE_URL)[0] is RobotsVerdict.ALLOWED
    assert "RFC 9309" in fetcher.robots_verdict(FIXTURE_URL)[1]
    assert robots.call_count == 1  # robots.txt is read once per host


@pytest.mark.parametrize(
    "robots_response",
    [
        httpx.Response(429),
        httpx.Response(500),
        httpx.Response(503),
        httpx.Response(302),
        httpx.Response(200, text="<!DOCTYPE html><html><body>Inicio</body></html>"),
        httpx.ConnectError("boom"),
        httpx.ConnectTimeout("slow"),
    ],
    ids=[
        "429",
        "500",
        "503",
        "redirect-without-location",
        "html-instead-of-robots",
        "connect-error",
        "timeout",
    ],
)
def test_unreadable_robots_is_not_permission(mock, make_fetcher, fixture_act, robots_response):
    mock.get("/robots.txt").mock(side_effect=[robots_response])
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.SKIPPED_ROBOTS_UNREADABLE
    assert "NOT treated as permission" in results[0].message
    assert page.call_count == 0


def _redirect(location, status=301):
    return httpx.Response(status, headers={"Location": location})


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_robots_redirect_on_same_server_is_followed(
    mock, make_fetcher, fixture_act, fake_time, status
):
    mock.get("/robots.txt").mock(return_value=_redirect("/Robots.txt", status))
    final = mock.get("/Robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher(min_interval_s=5.0).run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.DOWNLOADED
    assert (final.call_count, page.call_count) == (1, 1)
    assert fake_time.sleeps == [5.0, 5.0]  # robots, wait, redirected robots, wait, page


def test_rules_of_the_redirected_robots_apply(mock, make_fetcher, fixture_act):
    mock.get("/robots.txt").mock(return_value=_redirect("/Robots.txt"))
    mock.get("/Robots.txt").respond(200, text=ROBOTS_DENY)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.SKIPPED_ROBOTS_DISALLOWED
    assert page.call_count == 0


@pytest.mark.parametrize(
    ("status", "verdict"),
    [
        (404, RobotsVerdict.ALLOWED),
        (429, RobotsVerdict.UNREADABLE),
        (500, RobotsVerdict.UNREADABLE),
    ],
)
def test_status_after_a_redirect_follows_the_same_policy(mock, make_fetcher, status, verdict):
    mock.get("/robots.txt").mock(return_value=_redirect("/Robots.txt"))
    mock.get("/Robots.txt").respond(status)
    assert make_fetcher().robots_verdict(FIXTURE_URL)[0] is verdict


def test_robots_redirect_from_http_to_https_on_same_host_is_followed(mock, make_fetcher):
    http_base = BASE.replace("https://", "http://")
    mock.get(f"{http_base}/robots.txt").mock(return_value=_redirect(f"{BASE}/robots.txt"))
    secure = mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)

    verdict, _ = make_fetcher().robots_verdict(http_base + PAGE_PATH)

    assert verdict is RobotsVerdict.ALLOWED
    assert secure.call_count == 1


def test_robots_redirect_from_https_to_http_stops(mock, make_fetcher, fixture_act):
    insecure_url = BASE.replace("https://", "http://") + "/robots.txt"
    mock.get("/robots.txt").mock(return_value=_redirect(insecure_url))
    insecure = mock.get(insecure_url).respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.SKIPPED_ROBOTS_UNREADABLE
    assert "from https down to http" in results[0].message
    assert (insecure.call_count, page.call_count) == (0, 0)


def test_robots_downgrade_is_checked_on_every_hop(mock, make_fetcher):
    http_base = BASE.replace("https://", "http://")
    mock.get(f"{http_base}/robots.txt").mock(return_value=_redirect(f"{BASE}/robots.txt"))
    mock.get("/robots.txt").mock(return_value=_redirect(f"{http_base}/other.txt"))

    verdict, detail = make_fetcher().robots_verdict(http_base + PAGE_PATH)  # http, https, http

    assert verdict is RobotsVerdict.UNREADABLE
    assert "from https down to http" in detail
    assert mock.calls.call_count == 2


@pytest.mark.parametrize(
    "location",
    [
        "https://elsewhere.example.test/robots.txt",
        "https://www.normograma.example.test/robots.txt",
        "//elsewhere.example.test/robots.txt",
        f"{BASE}:8443/robots.txt",
        "ftp://normograma.example.test/robots.txt",
    ],
    ids=["other-domain", "subdomain", "scheme-relative", "other-port", "other-scheme"],
)
def test_robots_redirect_to_another_server_stops(mock, make_fetcher, fixture_act, location):
    mock.get("/robots.txt").mock(return_value=_redirect(location))
    mock.get(PAGE_PATH).respond(200, content=PAGE)

    results = make_fetcher().run([fixture_act], execute=True)

    assert results[0].outcome is FetchOutcome.SKIPPED_ROBOTS_UNREADABLE
    assert "another server" in results[0].message
    assert mock.calls.call_count == 1  # neither the target nor the page was requested


@pytest.mark.parametrize(
    ("redirects", "verdict"), [(5, RobotsVerdict.ALLOWED), (6, RobotsVerdict.UNREADABLE)]
)
def test_robots_follows_at_most_five_redirects(mock, make_fetcher, redirects, verdict):
    hops = ["/robots.txt", *(f"/robots-{i}.txt" for i in range(1, redirects + 1))]
    for here, there in zip(hops, hops[1:], strict=False):
        mock.get(here).mock(return_value=_redirect(there))
    mock.get(hops[-1]).respond(200, text=ROBOTS_ALLOW)

    result, detail = make_fetcher().robots_verdict(FIXTURE_URL)

    assert result is verdict
    assert mock.calls.call_count == 6  # first request + five redirects, never more
    assert ("more than 5 redirects" in detail) is (redirects > 5)


def test_unverified_url_is_skipped_without_flag(mock, make_fetcher, fixture_act):
    act = fixture_act.model_copy(update={"url_to_verify": True})
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    page = mock.get(PAGE_PATH).respond(200, content=PAGE)
    fetcher = make_fetcher()

    assert fetcher.run([act], execute=True)[0].outcome is FetchOutcome.SKIPPED_UNVERIFIED_URL
    assert page.call_count == 0
    allowed = fetcher.run([act], execute=True, allow_unverified=True)
    assert allowed[0].outcome is FetchOutcome.DOWNLOADED


def test_network_error_is_recorded_and_run_continues(mock, make_fetcher, fixture_act, tmp_path):
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).mock(side_effect=httpx.ConnectTimeout("slow"))
    results = make_fetcher(max_retries=1).run([fixture_act, fixture_act], execute=True)
    assert [r.outcome for r in results] == [FetchOutcome.FAILED, FetchOutcome.FAILED]
    captures = read_captures(tmp_path / "manifest.jsonl")
    assert [c.status for c in captures] == [CaptureStatus.INVALID, CaptureStatus.INVALID]
    assert captures[0].http_status is None


def test_capture_warnings_are_recorded_and_shown(mock, make_fetcher, fixture_act, tmp_path):
    page = PAGE.replace(b"rige a partir de su publicaci", b"se publica en la publicaci")
    assert page != PAGE
    mock.get("/robots.txt").respond(200, text=ROBOTS_ALLOW)
    mock.get(PAGE_PATH).respond(200, content=page)

    result = make_fetcher().run([fixture_act], execute=True)[0]

    assert result.outcome is FetchOutcome.DOWNLOADED
    assert "WARNING: no article deals with the act's own entry into force" in result.message
    assert read_captures(tmp_path / "manifest.jsonl")[0].warnings == list(result.capture.warnings)
