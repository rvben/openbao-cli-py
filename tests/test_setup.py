import pytest
from setuptools import Distribution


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


def test_build_py_succeeds_with_all_three_vendored_files(tmp_path, monkeypatch):
    import setup as setup_module

    bin_dir = tmp_path / "openbao_cli" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "bao").write_bytes(b"\x7fELF")
    (bin_dir / "LICENSE").write_text("license")
    (bin_dir / "NOTICE").write_text("notice")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TARGET_SYSTEM", "darwin")
    monkeypatch.setenv("TARGET_MACHINE", "arm64")

    calls = []
    monkeypatch.setattr(setup_module.build_py, "run", lambda self: calls.append(True))

    class Stub(setup_module.CustomBuildPy):
        def __init__(self):
            self.editable_mode = False

    Stub().run()

    assert calls == [True]


@pytest.mark.parametrize("missing_name", ["bao", "LICENSE", "NOTICE"])
def test_build_py_refuses_to_build_missing_one_vendored_file(
    tmp_path, monkeypatch, missing_name
):
    import setup as setup_module

    bin_dir = tmp_path / "openbao_cli" / "bin"
    bin_dir.mkdir(parents=True)
    for name, content in (
        ("bao", b"\x7fELF"),
        ("LICENSE", b"license"),
        ("NOTICE", b"notice"),
    ):
        if name != missing_name:
            (bin_dir / name).write_bytes(content)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TARGET_SYSTEM", "darwin")
    monkeypatch.setenv("TARGET_MACHINE", "arm64")

    class Stub(setup_module.CustomBuildPy):
        def __init__(self):
            self.editable_mode = False

    with pytest.raises(RuntimeError, match=missing_name):
        Stub().run()


def test_build_py_checks_the_target_platforms_binary_name(tmp_path, monkeypatch):
    """A Windows cross-build must require bao.exe, not the host's bao.

    Without deriving the binary name from TARGET_SYSTEM, a darwin/linux host
    building for windows would accept a stray "bao" left over from a previous
    build instead of catching the missing "bao.exe".
    """
    import setup as setup_module

    bin_dir = tmp_path / "openbao_cli" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "bao").write_bytes(b"\x7fELF")
    (bin_dir / "LICENSE").write_text("license")
    (bin_dir / "NOTICE").write_text("notice")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TARGET_SYSTEM", "windows")
    monkeypatch.setenv("TARGET_MACHINE", "x86_64")

    class Stub(setup_module.CustomBuildPy):
        def __init__(self):
            self.editable_mode = False

    with pytest.raises(RuntimeError, match="bao.exe"):
        Stub().run()


def test_bdist_wheel_marks_the_wheel_as_platform_specific():
    """A wheel built without this is pure by default and installs on any platform.

    pip would then happily place it on a target the vendored binary does not
    match, instead of falling back to a source build or refusing the install.
    """
    import setup as setup_module

    dist = Distribution({"cmdclass": {"bdist_wheel": setup_module.PlatformBdistWheel}})
    cmd = setup_module.PlatformBdistWheel(dist)
    cmd.finalize_options()

    assert cmd.root_is_pure is False


def test_bdist_wheel_get_tag_targets_the_requested_platform(monkeypatch):
    """The filename tag must name the target platform, not the host or "any".

    Asserting the full three-tuple catches a broken python/abi tag too, not
    just a broken platform tag.
    """
    import setup as setup_module

    monkeypatch.setenv("TARGET_SYSTEM", "linux")
    monkeypatch.setenv("TARGET_MACHINE", "x86_64")

    dist = Distribution({"cmdclass": {"bdist_wheel": setup_module.PlatformBdistWheel}})
    cmd = setup_module.PlatformBdistWheel(dist)
    cmd.finalize_options()

    tag = cmd.get_tag()

    assert tag == ("py3", "none", "manylinux_2_17_x86_64.manylinux2014_x86_64")
    assert tag[2] != "any"
