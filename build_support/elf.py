"""Check that a Linux binary honours the glibc floor the wheel tag promises.

Upstream currently builds linux targets with CGO disabled, so the binaries are
statically linked and any manylinux tag is honest. This check is what keeps that
true: a future upstream switch to CGO would otherwise be published automatically
by the version-watching workflow.
"""

import re
import struct

PT_INTERP = 3
_GLIBC_RE = re.compile(rb"GLIBC_(\d+)\.(\d+)")


class GlibcError(Exception):
    """Raised when a binary needs a newer glibc than the wheel tag allows."""


def _read_program_header_types(data: bytes) -> list[int]:
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise GlibcError("not an ELF file")
    if data[4] != 2 or data[5] != 1:
        raise GlibcError("only 64-bit little-endian ELF files are supported")

    (phoff,) = struct.unpack_from("<Q", data, 32)
    (phentsize,) = struct.unpack_from("<H", data, 54)
    (phnum,) = struct.unpack_from("<H", data, 56)

    types = []
    for index in range(phnum):
        offset = phoff + index * phentsize
        if offset + 4 > len(data):
            break
        (segment_type,) = struct.unpack_from("<I", data, offset)
        types.append(segment_type)
    return types


def is_static(path: str) -> bool:
    """Whether the binary has no dynamic interpreter."""
    with open(path, "rb") as handle:
        data = handle.read()
    return PT_INTERP not in _read_program_header_types(data)


def max_glibc_version(path: str) -> tuple[int, int] | None:
    """Highest GLIBC_x.y version referenced by the binary, or None if there is none."""
    with open(path, "rb") as handle:
        data = handle.read()
    _read_program_header_types(data)  # validates the ELF header
    versions = [(int(major), int(minor)) for major, minor in _GLIBC_RE.findall(data)]
    return max(versions) if versions else None


def check_glibc_floor(path: str, maximum: tuple[int, int]) -> None:
    """Raise unless the binary runs on a host with the given glibc version."""
    if is_static(path):
        return
    required = max_glibc_version(path)
    if required is None:
        return
    if required > maximum:
        required_text = f"{required[0]}.{required[1]}"
        maximum_text = f"{maximum[0]}.{maximum[1]}"
        raise GlibcError(
            f"{path} requires glibc {required_text}, but the wheel tag promises "
            f"{maximum_text}. Upstream has likely enabled CGO for this target; "
            "the manylinux tag must be raised or the target dropped."
        )
