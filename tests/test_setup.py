import pytest


def test_platform_tag_follows_target_env(monkeypatch):
    import setup as setup_module

    monkeypatch.setenv("TARGET_SYSTEM", "windows")
    monkeypatch.setenv("TARGET_MACHINE", "arm64")
    assert setup_module.get_platform_tag() == "win_arm64"


def test_platform_tag_uses_macos_12_floor(monkeypatch):
    import setup as setup_module

    monkeypatch.setenv("TARGET_SYSTEM", "darwin")
    monkeypatch.setenv("TARGET_MACHINE", "arm64")
    assert setup_module.get_platform_tag() == "macosx_12_0_arm64"


def test_platform_tag_rejects_unsupported_target(monkeypatch):
    import setup as setup_module

    monkeypatch.setenv("TARGET_SYSTEM", "linux")
    monkeypatch.setenv("TARGET_MACHINE", "s390x")
    with pytest.raises(setup_module.constants.UnsupportedTargetError):
        setup_module.get_platform_tag()


def test_sdist_strips_the_vendored_binary(tmp_path, monkeypatch):
    """The sdist must never carry a platform binary.

    Without this, `uv build` after a wheel build would ship whichever platform's
    binary happened to be sitting in openbao_cli/bin, inside a distribution that
    pip installs on every platform.
    """
    import setup as setup_module

    base = tmp_path / "release"
    bin_dir = base / "openbao_cli" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "bao").write_bytes(b"\x7fELF")

    class Stub(setup_module.CustomSdist):
        def __init__(self):
            pass  # bypass the distutils command constructor

    monkeypatch.setattr(
        setup_module.sdist, "make_release_tree", lambda self, base_dir, files: None
    )
    Stub().make_release_tree(str(base), [])

    assert bin_dir.is_dir()
    assert not (bin_dir / "bao").exists()


def test_build_py_refuses_to_build_without_a_binary(tmp_path, monkeypatch):
    import setup as setup_module

    class Stub(setup_module.CustomBuildPy):
        def __init__(self):
            self.editable_mode = False

    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="download-binary"):
        Stub().run()
