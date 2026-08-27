#!/usr/bin/env python3
"""Decide whether the latest upstream OpenBao release still needs publishing.

The already-released version comes from PyPI, not from a git tag or from
openbao_cli/version.py. PyPI is the thing this package keeps in sync with, so it
is the only source of truth that cannot drift. A tag-based check would record
"done" the moment a tag existed, so a release that tagged but failed to publish
would be skipped forever; reading PyPI means such a release is retried on the
next run.

Both lookups are network calls that fail for reasons unrelated to which versions
exist, and neither failure may be mistaken for an answer:

  - "PyPI has no such project" is an answer, and means the first release is due.
  - "PyPI did not respond" is the absence of an answer. Reading it as version
    0.0.0 would make every upstream release look new and start a full build that
    ends in a rejected upload of a version already published.

A lookup that cannot be completed therefore raises, and nothing is released.

The GitHub API call carries a token whenever one is in the environment. Callers
without one share a budget of 60 requests per hour keyed on the source IP, which
hosted runners exhaust between themselves; a token raises that to 5000 per hour
for this repository alone.
"""

import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from openbao_cli import constants

PYPI_URL = "https://pypi.org/pypi/openbao-cli/json"
LATEST_RELEASE_URL = (
    f"https://api.github.com/repos/{constants.GITHUB_REPO}/releases/latest"
)

# A version this package can publish is exactly X.Y.Z. Upstream also tags
# -betaYYYYMMDD prereleases, which are not valid PEP 440 versions and must never
# reach PyPI. /releases/latest excludes them; this is the check that holds if
# that filtering ever slips.
_RELEASE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# Statuses a later attempt can still answer: the throttling that clears in
# seconds, and the transient 5xx both PyPI and the GitHub API return under load.
# Everything else is a settled refusal, and repeating it only delays the failure.
_RETRYABLE_STATUS = frozenset({403, 429, 500, 502, 503, 504})

ATTEMPTS = 3
BACKOFF_SECONDS = 2.0
TIMEOUT_SECONDS = 30


class FetchError(Exception):
    """Raised when a lookup could not be completed and its answer is unknown."""


def _urlopen(request: urllib.request.Request, timeout: int):
    """Perform the request. Kept to one line so faking it in tests stays honest."""
    return urllib.request.urlopen(request, timeout=timeout)


def _quota_exhausted(exc: urllib.error.HTTPError) -> bool:
    """Whether this refusal is a spent request quota rather than throttling."""
    return exc.code in (403, 429) and exc.headers.get("x-ratelimit-remaining") == "0"


def _describe(exc: urllib.error.HTTPError) -> str:
    """Name the cause of an HTTP failure.

    A spent quota is the one failure here that is neither a bug nor an outage,
    and it is worth reading as itself rather than as a bare 403.
    """
    if _quota_exhausted(exc):
        reset = exc.headers.get("x-ratelimit-reset", "")
        resets_at = ""
        if reset.isdigit():
            resets_at = time.strftime(
                " (resets %Y-%m-%d %H:%M:%S UTC)", time.gmtime(int(reset))
            )
        return f"HTTP {exc.code}: API rate limit exhausted{resets_at}"
    return f"HTTP {exc.code} {exc.reason}"


def _worth_retrying(exc: urllib.error.HTTPError) -> bool:
    """Whether another attempt, seconds later, could answer differently.

    A spent quota is excluded even though its status is retryable: the quota
    refills on a fixed schedule that is minutes away at best, never inside this
    backoff, so further attempts only spend requests that are refused anyway.
    """
    if _quota_exhausted(exc):
        return False
    return exc.code in _RETRYABLE_STATUS


def get_json(
    url: str,
    token: str | None = None,
    attempts: int = ATTEMPTS,
    sleep=time.sleep,
) -> dict | None:
    """Fetch and parse JSON, retrying only failures a later attempt can answer.

    Returns None when the resource does not exist, which is an answer. Every
    other unresolved failure raises FetchError, so no caller can mistake a
    lookup that broke for one that came back empty.
    """
    headers = {
        "Accept": "application/json",
        "User-Agent": f"{constants.GITHUB_REPO} release check",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    last_error = "no attempt was made"
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(url, headers=headers)
        try:
            with _urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            last_error = _describe(exc)
            if not _worth_retrying(exc):
                break
        # A lookup also breaks mid-response: OSError covers the connection and
        # DNS failures urllib raises, HTTPException a truncated or malformed
        # response, and ValueError a body that is not the JSON it claims to be.
        except (OSError, http.client.HTTPException, ValueError) as exc:
            last_error = f"{exc.__class__.__name__}: {exc}"
        if attempt < attempts:
            sleep(BACKOFF_SECONDS * attempt)

    raise FetchError(f"{url}: {last_error}")


def published_version(**kwargs) -> str | None:
    """The upstream version currently published to PyPI, or None if there is none.

    A .postN release repackages the same upstream version, so the suffix is
    dropped: 2.6.1.post1 on PyPI means upstream 2.6.1 is published.
    """
    data = get_json(PYPI_URL, **kwargs)
    if data is None:
        return None

    version = ""
    if isinstance(data, dict):
        version = str(data.get("info", {}).get("version", ""))
    version = version.split(".post")[0]
    if not _RELEASE_VERSION_RE.match(version):
        raise FetchError(f"{PYPI_URL}: no plain X.Y.Z version in the response")
    return version


def latest_upstream_version(**kwargs) -> str:
    """The newest stable upstream release, without its v prefix."""
    data = get_json(LATEST_RELEASE_URL, **kwargs)
    if data is None:
        raise FetchError(f"{LATEST_RELEASE_URL}: upstream has no stable release")

    tag = ""
    if isinstance(data, dict):
        tag = str(data.get("tag_name", "")).lstrip("v")
    if not _RELEASE_VERSION_RE.match(tag):
        raise FetchError(f"latest upstream tag '{tag}' is not a plain X.Y.Z version")
    return tag


def decide(published: str | None, latest: str) -> tuple[bool, str]:
    """Whether latest needs publishing, with the reason either way.

    published is None when the project has never been published, which makes
    the first release due rather than blocking it.
    """
    if constants.parse_version(latest) < constants.MIN_UPSTREAM_VERSION:
        minimum = ".".join(str(part) for part in constants.MIN_UPSTREAM_VERSION)
        return False, (
            f"Upstream {latest} predates the {minimum} archive layout; skipping."
        )
    if published is None:
        return True, f"Releasing {latest} (nothing published yet)."
    if constants.parse_version(latest) > constants.parse_version(published):
        return True, f"Releasing {latest} (PyPI has {published})."
    return False, f"Up to date at {published}."


def write_outputs(path: str | None, **outputs: str) -> None:
    """Append step outputs to the GitHub Actions output file, when there is one."""
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.writelines(f"{name}={value}\n" for name, value in outputs.items())


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    try:
        published = published_version()
        latest = latest_upstream_version(token=token)
    except FetchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    should_release, reason = decide(published, latest)
    print(f"Published on PyPI: {published or 'nothing published yet'}")
    print(f"Latest upstream:   {latest}")
    print(reason)

    write_outputs(
        os.environ.get("GITHUB_OUTPUT"),
        version=latest,
        has_new_version="true" if should_release else "false",
    )
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice::{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
