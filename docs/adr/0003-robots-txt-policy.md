# ADR 0003: robots.txt policy for unavailable and unreachable files

- Status: accepted
- Date: 2026-12-21
- Related: issue #2 (the real normogram robots.txt has not been read yet)

## Context

The fetcher reads `robots.txt` before requesting any page of a host. On day 1 every answer other
than `200` was treated as "unreadable" and stopped fetching. That is stricter than the web
standard: a site without a robots.txt (HTTP 404) would block the project forever, even though
the standard says such a site sets no restrictions.

RFC 9309 (Robots Exclusion Protocol) distinguishes:

- **"Unavailable"** (HTTP 400-499): the crawler MAY access any resource.
- **"Unreachable"** (HTTP 500-599, network errors): the crawler MUST assume complete
  disallow.

HTTP 429 (Too Many Requests) is technically a 4xx, but it means "slow down", not "there is no
robots file". Major crawlers (e.g. Google) handle it like a 5xx.

## Decision

| robots.txt answer | Verdict | Effect |
|---|---|---|
| `200` with a robots file | rules apply | allowed or disallowed per rules; Crawl-delay honoured |
| `4xx` except `429` (404, 410, 401, 403, 400...) | `ALLOWED` (allow-all) | the page is fetched; the reason is logged |
| `429` | `UNREADABLE` | the act is skipped; a human decides |
| `5xx` | `UNREADABLE` | the act is skipped; a human decides |
| `3xx` (redirects are not followed) | `UNREADABLE` | the act is skipped; a human decides |
| network error / timeout | `UNREADABLE` | the act is skipped; a human decides |
| `200` with an HTML page instead of a robots file | `UNREADABLE` | the act is skipped; a human decides |

Unchanged: the per-request rate limit (default 5 s), backoff on the page request, dry run by
default, the `url_to_verify` guard, and no attempt to get around any block.

## Consequences

- Positive: aligned with RFC 9309 for missing robots files; the project is not blocked by a
  plain 404.
- Positive: anything that looks like an overloaded or failing server still stops the run.
- Negative: 401/403 on robots.txt also means allow-all (as in the RFC). Python's
  `urllib.robotparser` treats them as disallow-all instead; we deliberately do not follow it.
- Negative: redirects of robots.txt are not followed (the RFC allows up to five). Revisit if the
  real normogram redirects it.
- Tests: `tests/test_fetch.py` covers 404/410/401/403/400 (allowed) and 429/500/503/redirect/
  HTML/connect error/timeout (stopped), all mocked with respx.
