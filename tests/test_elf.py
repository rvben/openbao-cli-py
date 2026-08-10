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
    # 64 bytes, the minimum ELF header length, so the magic-byte comparison is
    # what rejects this, not the separate too-short-to-be-an-ELF-header check.
    path = tmp_path / "not-elf"
    path.write_bytes(b"MZ\x90\x00" + b"\x00" * 60)
    with pytest.raises(elf.GlibcError, match="not an ELF"):
        elf.check_glibc_floor(str(path), (2, 17))


def test_truncated_after_pt_load_is_rejected(tmp_path):
    # The reviewer's reproduction: e_phnum claims two segments (PT_LOAD, then
    # PT_INTERP), but the file is cut off right after the first program header
    # entry. Silently treating the missing second entry as "no more segments"
    # would read a truncated dynamic binary as static, and check_glibc_floor
    # would then pass without ever looking for a GLIBC_ version.
    full = _make_elf64([PT_LOAD, PT_INTERP])
    truncated = full[:120]  # 64-byte ELF header + exactly one 56-byte phdr
    path = tmp_path / "truncated.elf"
    path.write_bytes(truncated)
    with pytest.raises(elf.GlibcError, match="program header table"):
        elf.is_static(str(path))
    with pytest.raises(elf.GlibcError, match="program header table"):
        elf.check_glibc_floor(str(path), (2, 17))


def test_program_header_offset_past_eof_is_rejected(tmp_path):
    data = bytearray(_make_elf64([PT_LOAD]))
    struct.pack_into("<Q", data, 32, len(data) + 1000)  # e_phoff far past EOF
    path = tmp_path / "bad-phoff.elf"
    path.write_bytes(bytes(data))
    with pytest.raises(elf.GlibcError, match="program header offset"):
        elf.is_static(str(path))


def test_program_header_entry_size_too_small_is_rejected(tmp_path):
    # A phentsize below the 56-byte ELF64 program header struct is malformed
    # even though, at this tiny entry size, every individual field read would
    # technically stay in-bounds; the ABI-defined struct size is the contract.
    phentsize = 4
    phoff = 64
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    header[6] = 1
    struct.pack_into("<H", header, 16, 2)
    struct.pack_into("<H", header, 18, 0x3E)
    struct.pack_into("<Q", header, 32, phoff)
    struct.pack_into("<H", header, 54, phentsize)
    struct.pack_into("<H", header, 56, 1)
    entry = bytearray(phentsize)
    struct.pack_into("<I", entry, 0, PT_LOAD)
    path = tmp_path / "bad-phentsize.elf"
    path.write_bytes(bytes(header) + bytes(entry))
    with pytest.raises(elf.GlibcError, match="program header entry size"):
        elf.is_static(str(path))


def test_well_formed_binary_still_parses_after_the_truncation_guards(tmp_path):
    # Twin of the truncation/offset/entry-size guards above: a complete,
    # correctly laid out multi-segment binary must still parse cleanly.
    path = tmp_path / "well-formed.elf"
    path.write_bytes(
        _make_elf64([PT_LOAD, PT_INTERP], extra_bytes=b"\x00GLIBC_2.14\x00")
    )
    assert elf.is_static(str(path)) is False
    assert elf.max_glibc_version(str(path)) == (2, 14)
    elf.check_glibc_floor(str(path), (2, 17))


def test_dynamic_binary_with_no_glibc_reference_is_rejected(tmp_path):
    # A dynamic binary with zero GLIBC_ strings is not proof of "no glibc
    # dependency" - it is the musl-linked (or version-stripped) case this
    # check exists to catch, and it must fail closed rather than pass through
    # to an automated manylinux publish.
    path = tmp_path / "no-glibc-refs.elf"
    path.write_bytes(_make_elf64([PT_INTERP], extra_bytes=b"no version refs here"))
    assert elf.max_glibc_version(str(path)) is None
    with pytest.raises(elf.GlibcError, match="references no GLIBC_"):
        elf.check_glibc_floor(str(path), (2, 17))


def test_missing_binary_is_rejected(tmp_path):
    path = tmp_path / "does-not-exist.elf"
    with pytest.raises(elf.GlibcError, match="cannot read"):
        elf.check_glibc_floor(str(path), (2, 17))


def test_three_component_glibc_version_within_the_floor_passes(tmp_path):
    # GLIBC_2.2.5 is a real, common x86-64 symbol version (e.g. memcpy). A
    # regex that only captured the first two components would silently
    # truncate this to (2, 2), which happens to still pass and would mask the
    # truncation bug; assert the full three-component tuple is what compares.
    path = tmp_path / "old3.elf"
    path.write_bytes(_make_elf64([PT_INTERP], extra_bytes=b"\x00GLIBC_2.2.5\x00"))
    assert elf.max_glibc_version(str(path)) == (2, 2, 5)
    elf.check_glibc_floor(str(path), (2, 17))


def test_three_component_glibc_version_above_the_floor_is_rejected(tmp_path):
    path = tmp_path / "new3.elf"
    path.write_bytes(_make_elf64([PT_INTERP], extra_bytes=b"\x00GLIBC_2.32.1\x00"))
    assert elf.max_glibc_version(str(path)) == (2, 32, 1)
    with pytest.raises(elf.GlibcError, match="2.32.1"):
        elf.check_glibc_floor(str(path), (2, 17))
