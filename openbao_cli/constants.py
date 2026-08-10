"""Platform detection and upstream artifact naming for OpenBao releases."""

import platform
import re

GITHUB_REPO = "openbao/openbao"

# Upstream publishes plain .tar.gz/.zip archives only from 2.6.0 onward. Older
# releases ship .deb/.rpm/.pkg.tar.zst only, and used a different name prefix.
MIN_UPSTREAM_VERSION = (2, 6, 0)

# Primary fingerprint of the OpenBao release signing key
# (uid: OpenBao <openbao@lists.lfedge.org>).
GPG_KEY_FINGERPRINT = "66D15FDD87287219C8E15478D200CD702853E6D0"

# Highest glibc symbol version compatible with the manylinux_2_17 tag.
MAX_GLIBC = (2, 17)

WHEEL_PLATFORM_TAGS = {
    ("darwin", "arm64"): "macosx_12_0_arm64",
    ("darwin", "x86_64"): "macosx_12_0_x86_64",
    ("linux", "x86_64"): "manylinux_2_17_x86_64.manylinux2014_x86_64",
    ("linux", "arm64"): "manylinux_2_17_aarch64.manylinux2014_aarch64",
    ("windows", "x86_64"): "win_amd64",
    ("windows", "arm64"): "win_arm64",
}

BUILD_TARGETS = list(WHEEL_PLATFORM_TAGS)

# Upstream arch token for each normalized machine value.
_ARCH_TOKENS = {"x86_64": "amd64", "arm64": "arm64"}

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


class UnsupportedTargetError(Exception):
    """Raised for a system/machine pair this package does not build for."""


class UnsupportedVersionError(Exception):
    """Raised for an upstream version whose artifacts we cannot consume."""


def normalize(system: str, machine: str) -> tuple[str, str]:
    """Normalize raw platform strings to the tokens used throughout the package."""
    system = system.lower()
    machine = machine.lower()

    if system.startswith("darwin"):
        system = "darwin"
    elif system.startswith("linux"):
        system = "linux"
    elif system.startswith("win"):
        system = "windows"

    if machine in ("amd64", "x86_64", "x64"):
        machine = "x86_64"
    elif machine in ("arm64", "aarch64", "armv8"):
        machine = "arm64"

    return system, machine


SYSTEM, MACHINE = normalize(platform.system(), platform.machine())


def parse_version(version: str) -> tuple[int, int, int]:
    """Parse a version into a comparable tuple, ignoring any v prefix or suffix."""
    match = _VERSION_RE.match(version)
    if not match:
        raise UnsupportedVersionError(f"cannot parse version '{version}'")
    return tuple(int(part) for part in match.groups())


def check_minimum_version(version: str) -> None:
    """Reject upstream versions that predate the plain-archive release layout."""
    if parse_version(version) < MIN_UPSTREAM_VERSION:
        minimum = ".".join(str(part) for part in MIN_UPSTREAM_VERSION)
        raise UnsupportedVersionError(
            f"OpenBao {version} is not supported: releases before {minimum} do "
            "not publish plain .tar.gz/.zip archives."
        )


def get_binary_name(system: str = SYSTEM) -> str:
    """Name of the executable inside the release archive."""
    return "bao.exe" if system == "windows" else "bao"


def get_asset_name(version: str, system: str, machine: str) -> str:
    """Filename of the upstream release archive for a target."""
    if (system, machine) not in WHEEL_PLATFORM_TAGS:
        raise UnsupportedTargetError(f"unsupported target {system}-{machine}")
    extension = "zip" if system == "windows" else "tar.gz"
    return f"openbao_{version}_{system}_{_ARCH_TOKENS[machine]}.{extension}"


def _release_base_url(version: str) -> str:
    return f"https://github.com/{GITHUB_REPO}/releases/download/v{version}"


def get_asset_url(version: str, system: str, machine: str) -> str:
    return f"{_release_base_url(version)}/{get_asset_name(version, system, machine)}"


def get_checksums_url(version: str) -> str:
    return f"{_release_base_url(version)}/checksums.txt"


def get_signature_url(version: str) -> str:
    return f"{_release_base_url(version)}/checksums.txt.gpgsig"


def get_wheel_tag(system: str, machine: str) -> str:
    """Wheel platform tag for a target."""
    try:
        return WHEEL_PLATFORM_TAGS[(system, machine)]
    except KeyError:
        raise UnsupportedTargetError(
            f"no wheel platform tag for {system}-{machine}; "
            f"supported: {sorted(WHEEL_PLATFORM_TAGS)}"
        ) from None
