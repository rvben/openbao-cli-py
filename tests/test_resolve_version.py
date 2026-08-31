import pytest

import check_dist
import resolve_version


@pytest.fixture(autouse=True)
def _clean_actions_env(monkeypatch):
    """Start every test from outside Actions.

    These tests call main(), which reads GITHUB_OUTPUT and appends to whatever
    it names. On a runner that variable points at the real step output file, so
    a test that inherited it would write junk into the running job's outputs and
    pass while doing it.
    """
    for name in ("INPUT_VERSION", "GITHUB_REF", "GITHUB_OUTPUT", "GITHUB_ACTIONS"):
        monkeypatch.delenv(name, raising=False)


class TestPrecedence:
    """Which of the two carriers wins, which is the whole reason this exists."""

    def test_the_input_wins_over_the_ref(self):
        """The workflow_call case: the ref belongs to the caller, not the release.

        check-version.yml calls the release workflow from a scheduled run on
        main, so GITHUB_REF is refs/heads/main while the version being released
        is in the input. Reading the ref first would fail every automated
        release and still leave tag pushes working, which is why this is the
        one ordering that cannot be swapped.
        """
        package, upstream = resolve_version.resolve("2.6.3", "refs/heads/main")

        assert (package, upstream) == ("2.6.3", "2.6.3")

    def test_the_input_wins_even_over_a_valid_tag_ref(self):
        package, upstream = resolve_version.resolve("2.7.0", "refs/tags/v2.6.2")

        assert (package, upstream) == ("2.7.0", "2.7.0")

    def test_the_ref_is_used_when_there_is_no_input(self):
        package, upstream = resolve_version.resolve(None, "refs/tags/v2.6.2")

        assert (package, upstream) == ("2.6.2", "2.6.2")

    def test_an_empty_input_falls_back_to_the_ref(self):
        """`${{ inputs.version }}` renders as an empty string on a tag push."""
        package, upstream = resolve_version.resolve("", "refs/tags/v2.6.2")

        assert (package, upstream) == ("2.6.2", "2.6.2")

    def test_a_whitespace_only_input_falls_back_to_the_ref(self):
        package, upstream = resolve_version.resolve("   ", "refs/tags/v2.6.2")

        assert (package, upstream) == ("2.6.2", "2.6.2")


class TestPostReleases:
    def test_a_post_release_input_keeps_the_suffix_off_the_upstream_version(self):
        package, upstream = resolve_version.resolve("2.6.1.post1", None)

        assert package == "2.6.1.post1"
        assert upstream == "2.6.1"

    def test_a_post_release_tag_keeps_the_suffix_off_the_upstream_version(self):
        package, upstream = resolve_version.resolve(None, "refs/tags/v2.6.1.post2")

        assert package == "2.6.1.post2"
        assert upstream == "2.6.1"

    def test_the_two_versions_name_different_things(self):
        """A swap between them is silent, so the difference is asserted directly.

        upstream_version selects the binaries to vendor and package_version
        names the wheels. Feeding one where the other belongs still produces a
        complete build, just of the wrong thing.
        """
        package, upstream = resolve_version.resolve("2.6.1.post1", None)

        assert package != upstream

    def test_the_wheels_are_named_for_the_package_version(self):
        """Ties this step to the gate that runs six jobs later.

        check_dist derives the required filenames from the version it is given,
        and the publish job gives it this package_version. If a .postN release
        resolved to the bare upstream version here, every wheel would be built
        under a name the gate does not expect and the release would fail after
        building and verifying all six.
        """
        package, _ = resolve_version.resolve("2.6.1.post1", None)

        names = check_dist.expected_wheel_names(package)

        assert names
        assert all(".post1-" in name for name in names)


class TestRejection:
    def test_a_branch_ref_is_rejected_as_not_being_a_tag(self):
        with pytest.raises(resolve_version.ResolutionError) as excinfo:
            resolve_version.resolve(None, "refs/heads/main")

        assert "refs/heads/main" in str(excinfo.value)
        assert "not a refs/tags/v* tag" in str(excinfo.value)

    def test_neither_carrier_set_is_rejected_by_name(self):
        with pytest.raises(resolve_version.ResolutionError) as excinfo:
            resolve_version.resolve(None, None)

        assert "GITHUB_REF" in str(excinfo.value)

    def test_an_upstream_prerelease_is_refused(self):
        """Upstream tags -betaYYYYMMDD, which is not a valid PEP 440 version."""
        with pytest.raises(resolve_version.ResolutionError):
            resolve_version.resolve("2.6.0-beta20250101", None)

    def test_a_two_component_version_is_refused(self):
        with pytest.raises(resolve_version.ResolutionError):
            resolve_version.resolve("2.6", None)

    def test_a_non_version_is_refused(self):
        with pytest.raises(resolve_version.ResolutionError):
            resolve_version.resolve("latest", None)

    def test_a_version_below_the_supported_floor_is_refused(self):
        with pytest.raises(resolve_version.ResolutionError) as excinfo:
            resolve_version.resolve("2.5.0", None)

        assert "2.5.0" in str(excinfo.value)

    def test_the_floor_itself_is_accepted(self):
        """The other bound: the floor must not reject the version it allows."""
        package, upstream = resolve_version.resolve("2.6.0", None)

        assert (package, upstream) == ("2.6.0", "2.6.0")

    def test_the_failure_names_which_carrier_it_came_from(self):
        from_input = str(
            _error(resolve_version.resolve, "nonsense", "refs/tags/v2.6.2")
        )
        from_tag = str(_error(resolve_version.resolve, None, "refs/tags/vnonsense"))

        assert "the version input" in from_input
        assert "refs/tags/vnonsense" in from_tag


class TestOutputs:
    def test_outputs_are_written_in_the_key_value_form_actions_reads(
        self, tmp_path, monkeypatch
    ):
        output_file = tmp_path / "output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
        monkeypatch.setenv("INPUT_VERSION", "2.6.1.post1")

        assert resolve_version.main() == 0

        assert output_file.read_text().splitlines() == [
            "package_version=2.6.1.post1",
            "upstream_version=2.6.1",
        ]

    def test_outputs_are_appended_and_never_truncate_what_is_there(
        self, tmp_path, monkeypatch
    ):
        output_file = tmp_path / "output"
        output_file.write_text("written_earlier=keep\n")
        monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
        monkeypatch.setenv("INPUT_VERSION", "2.6.2")

        assert resolve_version.main() == 0

        assert output_file.read_text().splitlines()[0] == "written_earlier=keep"

    def test_a_version_that_cannot_be_resolved_writes_no_output_at_all(
        self, tmp_path, monkeypatch
    ):
        """A partial write would leave the build reading a version nobody chose."""
        output_file = tmp_path / "output"
        output_file.write_text("written_earlier=keep\n")
        monkeypatch.setenv("GITHUB_OUTPUT", str(output_file))
        monkeypatch.setenv("GITHUB_REF", "refs/heads/main")

        assert resolve_version.main() == 1

        assert output_file.read_text() == "written_earlier=keep\n"

    def test_a_local_run_still_reports_what_it_resolved(self, monkeypatch, capsys):
        """No GITHUB_OUTPUT is not an error; `make resolve-version` runs anywhere."""
        monkeypatch.setenv("INPUT_VERSION", "2.6.2")

        assert resolve_version.main() == 0
        assert capsys.readouterr().out == "Package: 2.6.2, upstream: 2.6.2\n"

    def test_the_failure_is_reported_on_stderr(self, monkeypatch, capsys):
        monkeypatch.setenv("INPUT_VERSION", "latest")

        assert resolve_version.main() == 1

        captured = capsys.readouterr()
        assert "latest" in captured.err
        assert captured.out == ""

    def test_the_summary_is_annotated_only_when_actions_is_reading(
        self, monkeypatch, capsys
    ):
        monkeypatch.setenv("INPUT_VERSION", "2.6.1.post1")

        assert resolve_version.main() == 0
        assert "::notice::" not in capsys.readouterr().out

        monkeypatch.setenv("GITHUB_ACTIONS", "true")

        assert resolve_version.main() == 0
        assert "::notice::Package: 2.6.1.post1, upstream: 2.6.1" in (
            capsys.readouterr().out
        )


def _error(func, *args):
    with pytest.raises(resolve_version.ResolutionError) as excinfo:
        func(*args)
    return excinfo.value
