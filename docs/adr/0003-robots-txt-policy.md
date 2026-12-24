# ADR 0003: robots.txt policy for unavailable and unreachable files

- Status: accepted
- Date: 2026-12-21; amended 2026-12-24 (redirects are followed within the same server)
- Related: issue #2. The normogram's robots.txt was read once on 2026-12-21: HTTP 404, no redirect.

## Context

The fetcher reads `robots.txt` before requesting any page of a host. On day 1 every answer other
than `200` was treated as "unreadable" and stopped fetching. That is stricter than the web
standard: a site without a robots.txt (HTTP 404) would block the project forever, even though
the standard says such a site sets no restrictions.

RFC 9309 (Robots Exclusion Protocol) distinguishes:

- **"Unavailable"** (HTTP 400-499): the crawler MAY access any resource.
- **"Unreachable"** (HTTP 500-599, network errors): the crawler MUST assume complete
  disallow.

For redirects, the RFC says crawlers SHOULD follow at least five consecutive ones, even across
authorities (hosts), and MAY treat the file as unavailable beyond five.

HTTP 429 (Too Many Requests) is technically a 4xx, but it means "slow down", not "there is no
robots file". Major crawlers (e.g. Google) handle it like a 5xx.

## Decision

| robots.txt answer | Verdict | Effect |
|---|---|---|
| `200` with a robots file | rules apply | allowed or disallowed per rules; Crawl-delay honoured |
| `4xx` except `429` (404, 410, 401, 403, 400...) | `ALLOWED` (allow-all) | the page is fetched; the reason is logged |
| `429` | `UNREADABLE` | the act is skipped; a human decides |
| `5xx` | `UNREADABLE` | the act is skipped; a human decides |
| redirect within the same server, up to 5 in a row | that of the final answer | followed; each hop is one request and respects the rate limit |
| redirect to another server, from `https` down to `http`, or a 6th redirect | `UNREADABLE` | not followed; the act is skipped; a human decides |
| other `3xx`, or a redirect without a usable `Location` | `UNREADABLE` | the act is skipped; a human decides |
| network error / timeout | `UNREADABLE` | the act is skipped; a human decides |
| `200` with an HTML page instead of a robots file | `UNREADABLE` | the act is skipped; a human decides |

"Same server" means the same host and port, where the default ports of `http` and `https` count as
the same one, so `http://host` → `https://host` is followed. A subdomain or an explicit different
port is another server. The final file applies to the original host.

`https` → `http` always stops, even on the same host and at any hop: over plain HTTP anyone on the
network path could alter the file that grants permission.

This only concerns robots.txt: redirects of *pages* are still not followed.

Unchanged: the per-request rate limit (default 5 s), backoff on the page request, dry run by
default, the `url_to_verify` guard, and no attempt to get around any block.

## Consequences

- Positive: aligned with RFC 9309 for missing robots files; the project is not blocked by a
  plain 404.
- Positive: anything that looks like an overloaded or failing server still stops the run.
- Negative: 401/403 on robots.txt also means allow-all (as in the RFC). Python's
  `urllib.robotparser` treats them as disallow-all instead; we deliberately do not follow it.
- Negative: stricter than the RFC in three cases. We do not follow redirects to another host (we do
  not want a different site to grant us permission) nor from `https` to `http`, and beyond five
  redirects we stop instead of assuming allow-all.
- Tests: `tests/test_fetch.py` covers 404/410/401/403/400 (allowed), 429/500/503/HTML/connect
  error/timeout (stopped), and redirects (same server, other server, http/https both ways, five vs.
  six, final status), all mocked with respx.
