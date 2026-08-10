import pathlib
import runpy
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _run_update(tmp_path, monkeypatch, argv_version):
    """Run update_version.py against a throwaway copy of version.py.

    Returns (exit_code, version_py_text). The script ends in sys.exit(), so the
    SystemExit is caught here rather than by each test; asserting on the code is
    what separates a rejected version from an accepted one.
    """
    pkg = tmp_path / "openbao_cli"
    pkg.mkdir()
    original = '__version__ = "0.0.0"\n__openbao_version__ = "0.0.0"\n'
    (pkg / "version.py").write_text(original)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["update_version.py", argv_version])

    try:
        runpy.run_path(str(REPO_ROOT / "update_version.py"), run_name="__main__")
        code = 0
    except SystemExit as exc:
        code = exc.code or 0
    return code, (pkg / "version.py").read_text()


def test_plain_version_sets_both_fields(tmp_path, monkeypatch):
    code, out = _run_update(tmp_path, monkeypatch, "2.6.1")
    assert code == 0
    assert '__version__ = "2.6.1"' in out
    assert '__openbao_version__ = "2.6.1"' in out


def test_post_release_strips_suffix_for_upstream(tmp_path, monkeypatch):
    code, out = _run_update(tmp_path, monkeypatch, "2.6.1.post2")
    assert code == 0
    assert '__version__ = "2.6.1.post2"' in out
    assert '__openbao_version__ = "2.6.1"' in out


def test_rejects_upstream_prerelease_tag(tmp_path, monkeypatch):
    # Upstream publishes -betaYYYYMMDD tags. They are not valid PEP 440 versions
    # and must never reach a published wheel.
    code, out = _run_update(tmp_path, monkeypatch, "2.6.0-beta20260622")
    assert code == 1
    assert '__version__ = "0.0.0"' in out  # file left untouched
