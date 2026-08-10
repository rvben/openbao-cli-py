import pytest

from openbao_cli import constants as c


@pytest.mark.parametrize(
    "raw_system,raw_machine,expected",
    [
        ("Darwin", "arm64", ("darwin", "arm64")),
        ("Darwin", "x86_64", ("darwin", "x86_64")),
        ("Linux", "aarch64", ("linux", "arm64")),
        ("Linux", "armv8", ("linux", "arm64")),
        ("Linux", "AMD64", ("linux", "x86_64")),
        ("Windows", "x64", ("windows", "x86_64")),
        ("win32", "ARM64", ("windows", "arm64")),
    ],
)
def test_normalize(raw_system, raw_machine, expected):
    assert c.normalize(raw_system, raw_machine) == expected


def test_parse_version_strips_prefix_and_post():
    assert c.parse_version("v2.6.1") == (2, 6, 1)
    assert c.parse_version("2.6.1.post3") == (2, 6, 1)


def test_minimum_version_accepts_2_6_0():
    c.check_minimum_version("2.6.0")


def test_minimum_version_rejects_older_release():
    # 2.5.5 and earlier publish no plain .tar.gz/.zip archive.
    with pytest.raises(c.UnsupportedVersionError):
        c.check_minimum_version("2.5.5")


def test_binary_name_per_system():
    assert c.get_binary_name("linux") == "bao"
    assert c.get_binary_name("darwin") == "bao"
    assert c.get_binary_name("windows") == "bao.exe"


@pytest.mark.parametrize(
    "system,machine,expected",
    [
        ("darwin", "arm64", "openbao_2.6.1_darwin_arm64.tar.gz"),
        ("darwin", "x86_64", "openbao_2.6.1_darwin_amd64.tar.gz"),
        ("linux", "x86_64", "openbao_2.6.1_linux_amd64.tar.gz"),
        ("linux", "arm64", "openbao_2.6.1_linux_arm64.tar.gz"),
        ("windows", "x86_64", "openbao_2.6.1_windows_amd64.zip"),
        ("windows", "arm64", "openbao_2.6.1_windows_arm64.zip"),
    ],
)
def test_asset_name_for_every_target(system, machine, expected):
    assert c.get_asset_name("2.6.1", system, machine) == expected


BASE_URL = "https://github.com/openbao/openbao/releases/download/v2.6.1"


@pytest.mark.parametrize(
    "system,machine,expected_file",
    [
        ("darwin", "arm64", "openbao_2.6.1_darwin_arm64.tar.gz"),
        ("darwin", "x86_64", "openbao_2.6.1_darwin_amd64.tar.gz"),
        ("linux", "x86_64", "openbao_2.6.1_linux_amd64.tar.gz"),
        ("linux", "arm64", "openbao_2.6.1_linux_arm64.tar.gz"),
        ("windows", "x86_64", "openbao_2.6.1_windows_amd64.zip"),
        ("windows", "arm64", "openbao_2.6.1_windows_arm64.zip"),
    ],
)
def test_asset_url_for_every_target(system, machine, expected_file):
    assert c.get_asset_url("2.6.1", system, machine) == f"{BASE_URL}/{expected_file}"


def test_checksums_and_signature_urls():
    assert c.get_checksums_url("2.6.1") == f"{BASE_URL}/checksums.txt"
    assert c.get_signature_url("2.6.1") == f"{BASE_URL}/checksums.txt.gpgsig"


def test_asset_name_rejects_unsupported_target():
    with pytest.raises(c.UnsupportedTargetError):
        c.get_asset_name("2.6.1", "linux", "s390x")


@pytest.mark.parametrize(
    "target,expected",
    [
        (("darwin", "arm64"), "macosx_12_0_arm64"),
        (("darwin", "x86_64"), "macosx_12_0_x86_64"),
        (("linux", "x86_64"), "manylinux_2_17_x86_64.manylinux2014_x86_64"),
        (("linux", "arm64"), "manylinux_2_17_aarch64.manylinux2014_aarch64"),
        (("windows", "x86_64"), "win_amd64"),
        (("windows", "arm64"), "win_arm64"),
    ],
)
def test_wheel_tag_for_every_target(target, expected):
    assert c.get_wheel_tag(*target) == expected


def test_wheel_tag_rejects_unsupported_target():
    with pytest.raises(c.UnsupportedTargetError):
        c.get_wheel_tag("linux", "riscv64")


def test_build_targets_are_exactly_the_six_supported():
    assert len(c.BUILD_TARGETS) == 6
    assert set(c.BUILD_TARGETS) == set(c.WHEEL_PLATFORM_TAGS)


def test_macos_floor_is_12_not_11():
    # The upstream Mach-O binaries carry LC_BUILD_VERSION minos 12.0.0. A lower
    # floor lets pip install a wheel that macOS then refuses to launch.
    assert "12_0" in c.get_wheel_tag("darwin", "arm64")
    assert "12_0" in c.get_wheel_tag("darwin", "x86_64")
