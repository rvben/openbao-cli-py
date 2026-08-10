"""Check that a Linux binary honours the glibc floor the wheel tag promises.

Upstream currently builds linux targets with CGO disabled, so the binaries are
statically linked and any manylinux tag is honest. This check is what keeps that
true: a future upstream switch to CGO would otherwise be published automatically
by the version-watching workflow.
"""

import re
import struct

PT_INTERP = 3

_ELF64_EHDR_SIZE = 64
# sizeof(Elf64_Phdr): the fixed size of one ELF64 program header entry. A
# declared entry size smaller than this cannot hold a real program header.
_ELF64_PHDR_SIZE = 56

# Captures the full dot-separated version, not just the first two components:
# GLIBC_2.2.5 is a real symbol version, and truncating it to (2, 2) instead of
# (2, 2, 5) would be absent data quietly becoming a different, wrong value.
_GLIBC_RE = re.compile(rb"GLIBC_(\d+(?:\.\d+)+)")


class GlibcError(Exception):
    """Raised when a binary needs a newer glibc than the wheel tag allows."""


def _read_file(path: str) -> bytes:
    """Read a binary's full contents, failing closed on any read error."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise GlibcError(f"cannot read {path}: {exc}") from exc


def _read_program_header_types(data: bytes) -> list[int]:
    """Parse the ELF64 program header table, raising on any structural defect.

    A short or corrupted file must never be read as "no program headers": that
    would let a truncated dynamic binary parse as static and skip the glibc
    check entirely. Every place the table could run past the data we actually
    have is a hard error, not a truncated result.
    """
    if len(data) < _ELF64_EHDR_SIZE or data[:4] != b"\x7fELF":
        raise GlibcError("not an ELF file")
    if data[4] != 2 or data[5] != 1:
        raise GlibcError("only 64-bit little-endian ELF files are supported")

    (phoff,) = struct.unpack_from("<Q", data, 32)
    (phentsize,) = struct.unpack_from("<H", data, 54)
    (phnum,) = struct.unpack_from("<H", data, 56)

    if phentsize < _ELF64_PHDR_SIZE:
        raise GlibcError(
            f"program header entry size {phentsize} is smaller than the "
            f"{_ELF64_PHDR_SIZE}-byte ELF64 program header"
        )
    if phoff > len(data):
        raise GlibcError(
            f"program header offset {phoff} is past the end of the file "
            f"({len(data)} bytes)"
        )

    table_end = phoff + phnum * phentsize
    if table_end > len(data):
        raise GlibcError(
            "program header table extends past the end of the file: "
            f"needs {table_end} bytes, file has {len(data)}"
        )

    types = []
    for index in range(phnum):
        offset = phoff + index * phentsize
        (segment_type,) = struct.unpack_from("<I", data, offset)
        types.append(segment_type)
    return types


def is_static(path: str) -> bool:
    """Whether the binary has no dynamic interpreter."""
    data = _read_file(path)
    return PT_INTERP not in _read_program_header_types(data)


def max_glibc_version(path: str) -> tuple[int, ...] | None:
    """Highest GLIBC_x.y[.z...] version referenced by the binary, or None if
    the binary references none."""
    data = _read_file(path)
    _read_program_header_types(data)  # validates the ELF header
    versions = [
        tuple(int(part) for part in match.split(b"."))
        for match in _GLIBC_RE.findall(data)
    ]
    return max(versions) if versions else None


def check_glibc_floor(path: str, maximum: tuple[int, int]) -> None:
    """Raise unless the binary runs on a host with the given glibc version.

    A statically linked binary needs no glibc at all, so a silent pass is
    correct there. A dynamically linked binary with no GLIBC_x.y references is
    a different fact and not one we can read as "no glibc dependency": it is
    just as likely to be linked against musl, or built with version info
    stripped, either of which would make the binary unable to run on the glibc
    hosts a manylinux tag promises. That case must fail, not pass.
    """
    if is_static(path):
        return
    required = max_glibc_version(path)
    if required is None:
        raise GlibcError(
            f"{path} is dynamically linked but references no GLIBC_x.y "
            "symbol version. What is established: this binary is not "
            "static. What is not established: any glibc floor it needs, so "
            "manylinux compatibility cannot be verified. Likely causes: a "
            "non-glibc libc (e.g. musl) or a binary with version info "
            "stripped."
        )
    if required > maximum:
        required_text = ".".join(str(part) for part in required)
        maximum_text = ".".join(str(part) for part in maximum)
        raise GlibcError(
            f"{path} requires glibc {required_text}, but the wheel tag promises "
            f"{maximum_text}. Upstream has likely enabled CGO for this target; "
            "the manylinux tag must be raised or the target dropped."
        )
