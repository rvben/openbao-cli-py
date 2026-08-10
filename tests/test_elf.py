import struct

import pytest

from build_support import elf

PT_LOAD = 1
PT_INTERP = 3


def _make_elf64(segment_types, extra_bytes=b""):
    """Build a minimal ELF64 little-endian file with the given program headers.

    Only the fields our parser reads are meaningful: e_ident, e_phoff,
    e_phentsize, e_phnum, and each program header's p_type.
    """
    phentsize = 56
    phoff = 64
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2  # ELFCLASS64
    header[5] = 1  # ELFDATA2LSB
    header[6] = 1  # EV_CURRENT
    struct.pack_into("<H", header, 16, 2)  # e_type = ET_EXEC
    struct.pack_into("<H", header, 18, 0x3E)  # e_machine = x86-64
    struct.pack_into("<Q", header, 32, phoff)  # e_phoff
    struct.pack_into("<H", header, 54, phentsize)  # e_phentsize
    struct.pack_into("<H", header, 56, len(segment_types))  # e_phnum

    program_headers = bytearray()
    for segment_type in segment_types:
        entry = bytearray(phentsize)
        struct.pack_into("<I", entry, 0, segment_type)
        program_headers += entry

    return bytes(header) + bytes(program_headers) + extra_bytes


def test_static_binary_has_no_interpreter(tmp_path):
    path = tmp_path / "static.elf"
    path.write_bytes(_make_elf64([PT_LOAD]))
    assert elf.is_static(str(path)) is True


def test_dynamic_binary_has_an_interpreter(tmp_path):
    path = tmp_path / "dynamic.elf"
    path.write_bytes(_make_elf64([PT_LOAD, PT_INTERP]))
    assert elf.is_static(str(path)) is False


def test_static_binary_passes_the_floor_check(tmp_path):
    path = tmp_path / "static.elf"
    path.write_bytes(_make_elf64([PT_LOAD], extra_bytes=b"no version refs here"))
    elf.check_glibc_floor(str(path), (2, 17))


def test_dynamic_binary_within_the_floor_passes(tmp_path):
    path = tmp_path / "old.elf"
    path.write_bytes(_make_elf64([PT_INTERP], extra_bytes=b"\x00GLIBC_2.14\x00"))
    assert elf.max_glibc_version(str(path)) == (2, 14)
    elf.check_glibc_floor(str(path), (2, 17))


def test_dynamic_binary_above_the_floor_is_rejected(tmp_path):
    # This is the case that must fail loudly: if upstream ever enables CGO for
    # linux, the auto-tagger would otherwise publish a manylinux_2_17 wheel that
    # cannot run on a glibc 2.17 host.
    path = tmp_path / "new.elf"
    path.write_bytes(
        _make_elf64([PT_INTERP], extra_bytes=b"\x00GLIBC_2.14\x00GLIBC_2.34\x00")
    )
    assert elf.max_glibc_version(str(path)) == (2, 34)
    with pytest.raises(elf.GlibcError, match="2.34"):
        elf.check_glibc_floor(str(path), (2, 17))


def test_non_elf_file_is_rejected(tmp_path):
    path = tmp_path / "not-elf"
    path.write_bytes(b"MZ\x90\x00")
    with pytest.raises(elf.GlibcError, match="not an ELF"):
        elf.check_glibc_floor(str(path), (2, 17))
