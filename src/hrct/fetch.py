"""Polite, cache-first downloader for the corpus pages.

Guarantees:

- Dry run by default: ``Fetcher.run(..., execute=False)`` makes no network request.
- robots.txt is read before any page of a host (policy: docs/adr/0003):
  - 200 with a robots file: its rules apply.
  - 4xx except 429 (404, 401, 403, 410...): "unavailable", treated as allow-all,
    as in RFC 9309.
  - Redirects: up to 5 are followed, only within the same server, and the final
    answer is judged by these same rules. A 6th redirect, another server, or going
    from https down to http stops.
  - 429, 5xx, network error, or HTML instead of a robots file: NOT taken as
    permission; the act is skipped and a human has to decide.
- One request every ``min_interval_s`` seconds (default 5), raised to the
  robots.txt Crawl-delay if that is larger.
- 429 / 5xx / transport errors: a few retries with exponential backoff, honouring
  Retry-After. If the server asks to wait longer than ``max_backoff_s`` we stop.
  We never try to get around a block (no UA rotation, no proxies).
- Redirects of pages are not followed: a 3xx is recorded as an invalid capture.
- Cache keyed by sha256(url). It only ever holds the last VALID body, so an
  invalid or truncated capture can never replace a good one.
- Every download attempt is appended to data/manifest.jsonl; every downloaded
  body is archived under data/raw/<act_id>/ (git-ignored).
"""

import hashlib
import json
import logging
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from hrct import __version__
from hrct.manifest import append_capture, last_valid_capture
from hrct.models import Capture, CaptureStatus, LegalAct
from hrct.validate_capture import DEFAULT_MIN_LENGTH_RATIO, validate_capture

log = logging.getLogger(__name__)

PROJECT_URL = "https://github.com/GabrielProgjAV/health-regulation-change-tracker"
DEFAULT_USER_AGENT = (
    f"hrct/{__version__} (Health Regulation Change Tracker; research portfolio project; "
    f"+{PROJECT_URL})"
)

MAX_ROBOTS_REDIRECTS = 5  # RFC 9309, section 2.3.1.2


@dataclass(frozen=True)
class FetchConfig:
    data_dir: Path = Path("data")
    user_agent: str = DEFAULT_USER_AGENT
    timeout_s: float = 30.0
    min_interval_s: float = 5.0
    max_retries: int = 3
    backoff_base_s: float = 10.0
    max_backoff_s: float = 120.0
    min_length_ratio: float = DEFAULT_MIN_LENGTH_RATIO

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def manifest_path(self) -> Path:
        return self.data_dir / "manifest.jsonl"


class FetchOutcome(StrEnum):
    WOULD_DOWNLOAD = "WOULD_DOWNLOAD"  # dry run
    WOULD_USE_CACHE = "WOULD_USE_CACHE"  # dry run
    CACHED = "CACHED"
    DOWNLOADED = "DOWNLOADED"
    FAILED = "FAILED"  # capture recorded as INVALID/INCOMPLETE; previous valid kept
    SKIPPED_UNVERIFIED_URL = "SKIPPED_UNVERIFIED_URL"
    SKIPPED_ROBOTS_DISALLOWED = "SKIPPED_ROBOTS_DISALLOWED"
    SKIPPED_ROBOTS_UNREADABLE = "SKIPPED_ROBOTS_UNREADABLE"  # needs a human decision


@dataclass(frozen=True)
class FetchResult:
    act_id: str
    url: str
    outcome: FetchOutcome
    message: str = ""
    capture: Capture | None = None


# --------------------------------------------------------------------- helpers


class RateLimiter:
    """Ensures at least ``min_interval_s`` seconds between consecutive requests."""

    def __init__(
        self,
        min_interval_s: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self._last + self.min_interval_s - self._clock()
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()


class DiskCache:
    """Last VALID body per URL: ``<sha256(url)>.html`` plus ``<sha256(url)>.json`` metadata."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def key(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def body_path(self, url: str) -> Path:
        return self.root / f"{self.key(url)}.html"

    def meta_path(self, url: str) -> Path:
        return self.root / f"{self.key(url)}.json"

    def has(self, url: str) -> bool:
        return self.body_path(url).is_file() and self.meta_path(url).is_file()

    def read(self, url: str) -> bytes:
        return self.body_path(url).read_bytes()

    def write(self, url: str, body: bytes, meta: dict[str, object]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.body_path(url), body)
        _atomic_write(
            self.meta_path(url), json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
        )


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class RobotsVerdict(StrEnum):
    ALLOWED = "ALLOWED"
    DISALLOWED = "DISALLOWED"
    UNREADABLE = "UNREADABLE"


@dataclass(frozen=True)
class _RobotsFile:
    parser: RobotFileParser | None
    detail: str = ""
    crawl_delay: float | None = None
    allow_all: bool = False  # robots.txt "unavailable" (4xx except 429), RFC 9309


@dataclass
class _Response:
    response: httpx.Response | None
    error: Exception | None
    attempts: int
    notes: list[str] = field(default_factory=list)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _same_server(a: httpx.URL, b: httpx.URL) -> bool:
    """Same host and port. httpx drops default ports, so http -> https on one host matches."""
    return b.scheme in ("http", "https") and (a.host, a.port) == (b.host, b.port)


def _looks_like_html(text: str) -> bool:
    head = text.lstrip()[:512].lower()
    return head.startswith("<!doctype html") or "<html" in head


def _retry_after_seconds(response: httpx.Response | None, now: datetime) -> float | None:
    if response is None or "retry-after" not in response.headers:
        return None
    value = response.headers["retry-after"].strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, (parsedate_to_datetime(value) - now).total_seconds())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------- fetcher


class Fetcher:
    def __init__(
        self,
        config: FetchConfig | None = None,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.config = config or FetchConfig()
        self._owns_client = client is None
        self.client = client or httpx.Client(
            headers={"User-Agent": self.config.user_agent},
            timeout=self.config.timeout_s,
            follow_redirects=False,
        )
        self.sleep = sleep
        self.now = now
        self.limiter = RateLimiter(self.config.min_interval_s, clock=clock, sleep=sleep)
        self.cache = DiskCache(self.config.cache_dir)
        self._robots: dict[str, _RobotsFile] = {}

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    # ------------------------------------------------------------------ public

    def run(
        self,
        acts: Iterable[LegalAct],
        *,
        execute: bool = False,
        refresh: bool = False,
        allow_unverified: bool = False,
    ) -> list[FetchResult]:
        """Dry run unless ``execute`` is True. Failures are recorded and the run goes on."""
        if not execute:
            return [
                self.plan(act, refresh=refresh, allow_unverified=allow_unverified) for act in acts
            ]
        return [
            self.fetch_act(act, refresh=refresh, allow_unverified=allow_unverified) for act in acts
        ]

    def plan(self, act: LegalAct, *, refresh: bool, allow_unverified: bool) -> FetchResult:
        """What ``fetch_act`` would do, without any network access."""
        url = act.source_url
        if act.url_to_verify and not allow_unverified:
            return self._unverified(act)
        if self.cache.has(url) and not refresh:
            return FetchResult(act.id, url, FetchOutcome.WOULD_USE_CACHE, "cached; no request")
        return FetchResult(
            act.id, url, FetchOutcome.WOULD_DOWNLOAD, "would check robots.txt, then download"
        )

    def fetch_act(
        self, act: LegalAct, *, refresh: bool = False, allow_unverified: bool = False
    ) -> FetchResult:
        url = act.source_url
        if act.url_to_verify and not allow_unverified:
            return self._unverified(act)
        if self.cache.has(url) and not refresh:
            return FetchResult(act.id, url, FetchOutcome.CACHED, "cached; no request made")

        verdict, detail = self.robots_verdict(url)
        if verdict is RobotsVerdict.UNREADABLE:
            message = (
                f"robots.txt could not be read ({detail}). This is NOT treated as permission: "
                "check it by hand and decide before fetching this host."
            )
            log.warning("%s: %s", act.id, message)
            return FetchResult(act.id, url, FetchOutcome.SKIPPED_ROBOTS_UNREADABLE, message)
        if verdict is RobotsVerdict.DISALLOWED:
            return FetchResult(
                act.id, url, FetchOutcome.SKIPPED_ROBOTS_DISALLOWED, "robots.txt disallows this URL"
            )

        result = self._get_with_retries(url)
        capture = self._record(act, result)
        if capture.status is CaptureStatus.VALID:
            message = "; ".join(["valid capture", *(f"WARNING: {w}" for w in capture.warnings)])
            return FetchResult(act.id, url, FetchOutcome.DOWNLOADED, message, capture)
        message = (
            f"capture marked {capture.status}: {'; '.join(capture.reasons)}. "
            "The previous valid capture (if any) is kept."
        )
        log.warning("%s: %s", act.id, message)
        return FetchResult(act.id, url, FetchOutcome.FAILED, message, capture)

    def robots_verdict(self, url: str) -> tuple[RobotsVerdict, str]:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._read_robots(origin)
        robots = self._robots[origin]
        if robots.allow_all:
            return RobotsVerdict.ALLOWED, robots.detail
        if robots.parser is None:
            return RobotsVerdict.UNREADABLE, robots.detail
        if robots.crawl_delay and robots.crawl_delay > self.limiter.min_interval_s:
            self.limiter.min_interval_s = robots.crawl_delay
        if robots.parser.can_fetch(self.config.user_agent, url):
            return RobotsVerdict.ALLOWED, ""
        return RobotsVerdict.DISALLOWED, ""

    # --------------------------------------------------------------- internals

    def _unverified(self, act: LegalAct) -> FetchResult:
        return FetchResult(
            act.id,
            act.source_url,
            FetchOutcome.SKIPPED_UNVERIFIED_URL,
            "url_to_verify is true; check the URL by hand or pass --allow-unverified",
        )

    def _read_robots(self, origin: str) -> _RobotsFile:
        robots_url = f"{origin}/robots.txt"
        redirects = 0
        while True:
            self.limiter.wait()  # every hop is a request and respects the rate limit
            try:
                response = self.client.get(robots_url, follow_redirects=False)
            except httpx.HTTPError as exc:
                return _RobotsFile(None, f"{robots_url}: {type(exc).__name__}: {exc}")
            if response.next_request is None:  # not a redirect
                break
            target = response.next_request.url
            hop = f"{robots_url} redirects (HTTP {response.status_code}) to {target}"
            if not _same_server(httpx.URL(origin), target):
                return _RobotsFile(None, f"{hop}, on another server; not followed")
            if httpx.URL(robots_url).scheme == "https" and target.scheme == "http":
                return _RobotsFile(None, f"{hop}, from https down to http; not followed")
            if redirects == MAX_ROBOTS_REDIRECTS:
                return _RobotsFile(None, f"{hop}; more than {MAX_ROBOTS_REDIRECTS} redirects")
            log.info(hop)
            redirects += 1
            robots_url = str(target)
        status = response.status_code
        if 400 <= status < 500 and status != 429:
            detail = f"{robots_url} returned HTTP {status}; treated as allow-all (RFC 9309)"
            log.info(detail)
            return _RobotsFile(None, detail, allow_all=True)
        if status != 200:
            return _RobotsFile(None, f"{robots_url} returned HTTP {status}")
        text = response.text
        if _looks_like_html(text):
            return _RobotsFile(None, f"{robots_url} returned an HTML page, not a robots file")
        parser = RobotFileParser(robots_url)
        parser.parse(text.splitlines())
        delay = parser.crawl_delay(self.config.user_agent)
        return _RobotsFile(parser, crawl_delay=float(delay) if delay is not None else None)

    def _get_with_retries(self, url: str) -> _Response:
        cfg = self.config
        total = cfg.max_retries + 1
        notes: list[str] = []
        response: httpx.Response | None = None
        error: Exception | None = None
        attempt = 0
        for attempt in range(1, total + 1):
            self.limiter.wait()
            try:
                response, error = self.client.get(url), None
            except httpx.TransportError as exc:
                response, error = None, exc
            else:
                if response.status_code != 429 and response.status_code < 500:
                    break
            if attempt == total:
                break
            delay = min(cfg.backoff_base_s * 2 ** (attempt - 1), cfg.max_backoff_s)
            retry_after = _retry_after_seconds(response, self.now())
            if retry_after is not None:
                if retry_after > cfg.max_backoff_s:
                    notes.append(
                        f"server asked to wait {retry_after:.0f}s (Retry-After), more than "
                        f"max_backoff_s={cfg.max_backoff_s:.0f}; not retrying"
                    )
                    break
                delay = max(delay, retry_after)
            what = f"HTTP {response.status_code}" if response is not None else repr(error)
            notes.append(f"attempt {attempt}: {what}; waited {delay:.0f}s")
            log.warning("%s for %s; retrying in %.0fs (%d/%d)", what, url, delay, attempt, total)
            self.sleep(delay)
        return _Response(response, error, attempt, notes)

    def _record(self, act: LegalAct, result: _Response) -> Capture:
        """Validate, archive, append to the manifest and (only if VALID) update the cache."""
        cfg = self.config
        captured_at = self.now()

        if result.response is None:
            capture = Capture(
                act_id=act.id,
                url=act.source_url,
                captured_at=captured_at,
                status=CaptureStatus.INVALID,
                reasons=[f"network error: {result.error!r}", *result.notes],
                attempts=result.attempts,
            )
            append_capture(cfg.manifest_path, capture)
            return capture

        response = result.response
        body = response.content
        sha = hashlib.sha256(body).hexdigest()
        raw_path = self._archive_raw(act.id, captured_at, sha, body) if body else None
        previous = last_valid_capture(cfg.manifest_path, act.id)
        check = validate_capture(
            body,
            response.status_code,
            act=act,
            previous_body_text_length=previous.body_text_length if previous else None,
            min_length_ratio=cfg.min_length_ratio,
        )
        reasons = list(check.reasons)
        if check.status is not CaptureStatus.VALID:
            reasons += result.notes
            if 300 <= response.status_code < 400 and "location" in response.headers:
                reasons.append(f"redirect to {response.headers['location']} (not followed)")
        capture = Capture(
            act_id=act.id,
            url=act.source_url,
            captured_at=captured_at,
            http_status=response.status_code,
            content_sha256=sha,
            content_length=len(body),
            status=check.status,
            reasons=reasons,
            warnings=list(check.warnings),
            attempts=result.attempts,
            raw_path=raw_path,
            title=check.title,
            article_count=check.article_count,
            body_text_length=check.body_text_length,
        )
        append_capture(cfg.manifest_path, capture)
        if capture.status is CaptureStatus.VALID:
            self.cache.write(
                act.source_url,
                body,
                {
                    "url": act.source_url,
                    "act_id": act.id,
                    "captured_at": captured_at.isoformat(),
                    "content_sha256": sha,
                    "raw_path": raw_path,
                },
            )
        return capture

    def _archive_raw(self, act_id: str, captured_at: datetime, sha: str, body: bytes) -> str:
        directory = self.config.raw_dir / act_id
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{captured_at:%Y%m%dT%H%M%SZ}-{sha[:12]}.html"
        if not path.exists():
            _atomic_write(path, body)
        return path.relative_to(self.config.data_dir).as_posix()
