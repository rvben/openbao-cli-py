import email.message
import http.client
import json
import urllib.error

import pytest

import check_release
from openbao_cli import constants


class _Response:
    """A urlopen result. Accepts a payload to encode, or raw bytes as-is."""

    def __init__(self, payload):
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload)
        if isinstance(self._body, str):
            self._body = self._body.encode()

    def read(self, *args):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _http_error(code, headers=None):
    message = email.message.Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(
        "https://example.invalid", code, "Server said no", message, None
    )


class _Opener:
    """Answers each call with the next scripted result, recording every request.

    Recording the requests is what lets a test assert how many attempts were
    made, which is the only way to tell a retried failure from a repeated one.
    """

    def __init__(self, *results):
        self.results = list(results)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if not self.results:
            raise AssertionError("the code made more requests than the test scripted")
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return _Response(result)


class _Sleeper:
    def __init__(self):
        self.delays = []

    def __call__(self, seconds):
        self.delays.append(seconds)


def _fetch(monkeypatch, *results, **kwargs):
    opener = _Opener(*results)
    sleeper = _Sleeper()
    monkeypatch.setattr(check_release, "_urlopen", opener)
    kwargs.setdefault("sleep", sleeper)
    return opener, sleeper, kwargs


# --- Retrying ----------------------------------------------------------
#
# The check runs unattended every six hours, so a single transient refusal
# must not become a failed run and a notification.


def test_transient_failure_is_retried_and_then_succeeds(monkeypatch):
    opener, sleeper, kwargs = _fetch(
        monkeypatch, _http_error(503), {"tag_name": "v2.6.2"}
    )

    assert check_release.latest_upstream_version(**kwargs) == "2.6.2"
    assert len(opener.requests) == 2
    assert sleeper.delays == [check_release.BACKOFF_SECONDS]


def test_every_attempt_failing_raises_after_the_full_budget(monkeypatch):
    opener, sleeper, kwargs = _fetch(
        monkeypatch, _http_error(503), _http_error(503), _http_error(503)
    )

    with pytest.raises(check_release.FetchError):
        check_release.latest_upstream_version(**kwargs)

    assert len(opener.requests) == check_release.ATTEMPTS
    # The last attempt must not be followed by a pointless wait.
    assert len(sleeper.delays) == check_release.ATTEMPTS - 1
    assert sleeper.delays == sorted(sleeper.delays), "backoff must not shrink"


def test_a_settled_refusal_is_not_retried(monkeypatch):
    """401 cannot become a 200 by asking again.

    Without this, a retry set that swallowed every status would still pass the
    transient-failure test above while turning every real refusal into three
    requests and a delayed failure.
    """
    opener, sleeper, kwargs = _fetch(monkeypatch, _http_error(401))

    with pytest.raises(check_release.FetchError):
        check_release.latest_upstream_version(**kwargs)

    assert len(opener.requests) == 1
    assert sleeper.delays == []


def test_exhausted_rate_limit_names_itself(monkeypatch):
    """The failure that actually happens in CI must read as what it is."""
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1787840095"}
    _, _, kwargs = _fetch(monkeypatch, _http_error(403, headers))

    with pytest.raises(check_release.FetchError) as raised:
        check_release.latest_upstream_version(**kwargs)

    assert "rate limit exhausted" in str(raised.value)
    assert "2026-08-27" in str(raised.value), "the reset time must be readable"


def test_a_spent_quota_is_not_retried(monkeypatch):
    """A quota refills on a schedule, never inside a six-second backoff.

    Retrying it spends two more requests that are refused anyway and delays a
    failure that is already certain.
    """
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1787840095"}
    opener, sleeper, kwargs = _fetch(monkeypatch, _http_error(403, headers))

    with pytest.raises(check_release.FetchError):
        check_release.latest_upstream_version(**kwargs)

    assert len(opener.requests) == 1
    assert sleeper.delays == []


def test_throttling_with_quota_left_is_still_retried(monkeypatch):
    """The negative control for the test above.

    A 403 that is not a spent quota is the short-lived kind that clears in
    seconds, so treating every 403 as final would give up on a recoverable one.
    """
    opener, _, kwargs = _fetch(
        monkeypatch,
        _http_error(403, {"x-ratelimit-remaining": "58"}),
        {"tag_name": "v2.6.2"},
    )

    assert check_release.latest_upstream_version(**kwargs) == "2.6.2"
    assert len(opener.requests) == 2


def test_a_truncated_response_is_reported_as_a_failed_lookup(monkeypatch):
    """A connection dropped mid-body raises from http.client, not urllib.

    Left uncaught it escapes as a traceback from inside the decision path
    instead of a named lookup failure.
    """
    _, _, kwargs = _fetch(
        monkeypatch,
        http.client.IncompleteRead(b"{"),
        http.client.IncompleteRead(b"{"),
        http.client.IncompleteRead(b"{"),
    )

    with pytest.raises(check_release.FetchError) as raised:
        check_release.latest_upstream_version(**kwargs)

    assert "IncompleteRead" in str(raised.value)


# --- An unanswered lookup is not an answer -----------------------------
#
# Coercing a failed lookup to a version is the defect these guard: it makes
# a network blip start a build that ends in a rejected upload.


def test_an_unpublished_project_reads_as_nothing_published(monkeypatch):
    _, _, kwargs = _fetch(monkeypatch, _http_error(404))

    assert check_release.published_version(**kwargs) is None


def test_a_pypi_outage_is_never_read_as_nothing_published(monkeypatch):
    """503 and 404 must not collapse into the same result.

    A missing project means the first release is due; an unreachable PyPI means
    nothing is known and nothing may be released. Returning None here would
    make an outage indistinguishable from an empty index.
    """
    _, _, kwargs = _fetch(
        monkeypatch, _http_error(503), _http_error(503), _http_error(503)
    )

    with pytest.raises(check_release.FetchError):
        check_release.published_version(**kwargs)


def test_an_empty_response_body_is_reported_as_a_failed_lookup(monkeypatch):
    """An empty body is what a silently failed fetch delivers.

    It must surface as a named lookup failure rather than a JSON parse error
    raised from inside the decision path.
    """
    _, _, kwargs = _fetch(monkeypatch, b"", b"", b"")

    with pytest.raises(check_release.FetchError):
        check_release.published_version(**kwargs)


def test_a_response_without_a_version_is_a_failed_lookup(monkeypatch):
    _, _, kwargs = _fetch(monkeypatch, {"info": {}})

    with pytest.raises(check_release.FetchError):
        check_release.published_version(**kwargs)


# --- Reading versions --------------------------------------------------


def test_a_post_release_reports_the_upstream_version_it_wraps(monkeypatch):
    _, _, kwargs = _fetch(monkeypatch, {"info": {"version": "2.6.1.post1"}})

    assert check_release.published_version(**kwargs) == "2.6.1"


def test_the_tag_v_prefix_is_stripped(monkeypatch):
    _, _, kwargs = _fetch(monkeypatch, {"tag_name": "v2.6.2"})

    assert check_release.latest_upstream_version(**kwargs) == "2.6.2"


def test_a_prerelease_tag_is_refused(monkeypatch):
    """A -betaYYYYMMDD tag is not a valid PEP 440 version and cannot be published.

    This is the second line of defense behind /releases/latest, so it is tested
    on a tag that endpoint should never have returned in the first place.
    """
    _, _, kwargs = _fetch(monkeypatch, {"tag_name": "v2.7.0-beta20260101"})

    with pytest.raises(check_release.FetchError) as raised:
        check_release.latest_upstream_version(**kwargs)

    assert "2.7.0-beta20260101" in str(raised.value)


def test_a_repository_without_a_stable_release_is_a_failed_lookup(monkeypatch):
    _, _, kwargs = _fetch(monkeypatch, _http_error(404))

    with pytest.raises(check_release.FetchError):
        check_release.latest_upstream_version(**kwargs)


# --- Authenticating the GitHub API call --------------------------------


def test_a_token_is_sent_as_a_bearer_credential(monkeypatch):
    opener, _, kwargs = _fetch(monkeypatch, {"tag_name": "v2.6.2"}, token="s3cret")

    check_release.latest_upstream_version(**kwargs)

    assert opener.requests[0].get_header("Authorization") == "Bearer s3cret"


def test_no_token_sends_no_authorization_header(monkeypatch):
    """The negative control for the test above.

    An implementation that always set the header, with an empty credential when
    no token exists, would pass the positive test and send an unusable header.
    """
    opener, _, kwargs = _fetch(monkeypatch, {"tag_name": "v2.6.2"}, token=None)

    check_release.latest_upstream_version(**kwargs)

    assert opener.requests[0].get_header("Authorization") is None


def test_pypi_is_queried_without_a_token(monkeypatch):
    """PyPI needs no credential, and must not be handed a GitHub one."""
    opener, _, kwargs = _fetch(monkeypatch, {"info": {"version": "2.6.2"}})
    monkeypatch.setenv("GITHUB_TOKEN", "s3cret")

    check_release.published_version(**kwargs)

    assert opener.requests[0].get_header("Authorization") is None


# --- Deciding ----------------------------------------------------------

# Derived from the constant rather than written out, so raising the supported
# floor moves these cases with it instead of leaving them asserting the old one.
_FLOOR = ".".join(str(part) for part in constants.MIN_UPSTREAM_VERSION)
_BELOW_FLOOR = (
    f"{constants.MIN_UPSTREAM_VERSION[0]}.{constants.MIN_UPSTREAM_VERSION[1] - 1}.99"
)


def test_a_newer_upstream_release_is_published():
    should_release, reason = check_release.decide("2.6.1", "2.6.2")

    assert should_release
    assert "2.6.2" in reason


def test_the_published_version_is_not_republished():
    should_release, reason = check_release.decide("2.6.2", "2.6.2")

    assert not should_release
    assert "2.6.2" in reason


def test_an_older_upstream_release_is_not_published():
    """A yanked or retracted upstream release must not walk the version back."""
    should_release, _ = check_release.decide("2.6.2", "2.6.1")

    assert not should_release


def test_nothing_published_yet_makes_the_first_release_due():
    should_release, reason = check_release.decide(None, "2.6.2")

    assert should_release
    assert "2.6.2" in reason


def test_upstream_below_the_supported_floor_is_skipped():
    should_release, reason = check_release.decide(None, _BELOW_FLOOR)

    assert not should_release
    assert _FLOOR in reason


def test_the_floor_itself_is_supported():
    """The negative control for the floor check: it must exclude nothing above it."""
    should_release, _ = check_release.decide(None, _FLOOR)

    assert should_release


# --- Reporting to the workflow -----------------------------------------


def test_outputs_are_appended_in_the_key_value_form_actions_reads(tmp_path):
    output_file = tmp_path / "github_output"
    output_file.write_text("existing=kept\n")

    check_release.write_outputs(
        str(output_file), version="2.6.2", has_new_version="true"
    )

    assert output_file.read_text() == (
        "existing=kept\nversion=2.6.2\nhas_new_version=true\n"
    )


def test_running_outside_actions_writes_no_output_file():
    check_release.write_outputs(None, version="2.6.2")


def test_main_reports_a_failed_lookup_as_a_failure(monkeypatch, capsys):
    """A lookup that could not be completed must exit non-zero.

    The release job is gated on this job succeeding, so an exit code of 0 with
    no outputs would read as "nothing to do" rather than "nothing is known".
    """
    monkeypatch.setattr(
        check_release,
        "published_version",
        lambda **kwargs: (_ for _ in ()).throw(
            check_release.FetchError("pypi is down")
        ),
    )

    assert check_release.main() == 1
    assert "pypi is down" in capsys.readouterr().err


def test_main_writes_the_decision_for_the_release_job(monkeypatch, tmp_path):
    output_file = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
    monkeypatch.setattr(check_release, "published_version", lambda **kwargs: "2.6.1")
    monkeypatch.setattr(
        check_release, "latest_upstream_version", lambda **kwargs: "2.6.2"
    )

    assert check_release.main() == 0

    written = output_file.read_text()
    assert "version=2.6.2" in written
    assert "has_new_version=true" in written
