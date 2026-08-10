import io
import tarfile
import zipfile

import pytest

from build_support import archive


def _make_tar(tmp_path, entries):
    path = tmp_path / "release.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, payload in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return str(path)


def _make_zip(tmp_path, entries):
    path = tmp_path / "release.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
    return str(path)


def test_extracts_requested_members_from_tar(tmp_path):
    src = _make_tar(tmp_path, {"bao": b"ELF", "LICENSE": b"MPL", "README.md": b"x"})
    dest = tmp_path / "out"
    dest.mkdir()
    written = archive.extract_members(src, ["bao", "LICENSE"], str(dest))
    assert (dest / "bao").read_bytes() == b"ELF"
    assert (dest / "LICENSE").read_bytes() == b"MPL"
    assert not (dest / "README.md").exists()
    assert set(written) == {"bao", "LICENSE"}


def test_extracts_requested_members_from_zip(tmp_path):
    src = _make_zip(tmp_path, {"bao.exe": b"MZ", "LICENSE": b"MPL"})
    dest = tmp_path / "out"
    dest.mkdir()
    archive.extract_members(src, ["bao.exe", "LICENSE"], str(dest))
    assert (dest / "bao.exe").read_bytes() == b"MZ"


def test_missing_member_is_an_error(tmp_path):
    src = _make_tar(tmp_path, {"LICENSE": b"MPL"})
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(archive.ExtractionError, match="bao"):
        archive.extract_members(src, ["bao"], str(dest))


def test_path_traversal_member_is_rejected(tmp_path):
    src = _make_tar(tmp_path, {"../../evil": b"pwn"})
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(archive.ExtractionError, match="unsafe"):
        archive.extract_members(src, ["../../evil"], str(dest))


def test_symlink_member_is_rejected(tmp_path):
    path = tmp_path / "release.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo("bao")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(archive.ExtractionError, match="unsafe"):
        archive.extract_members(str(path), ["bao"], str(dest))


def test_corrupt_tar_archive_is_rejected(tmp_path):
    path = tmp_path / "release.tar.gz"
    path.write_bytes(b"not a real gzip or tar stream" * 10)
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(archive.ExtractionError, match="not a valid tar archive"):
        archive.extract_members(str(path), ["bao"], str(dest))


def test_corrupt_zip_archive_is_rejected(tmp_path):
    path = tmp_path / "release.zip"
    path.write_bytes(b"not a real zip stream" * 10)
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(archive.ExtractionError, match="not a valid zip archive"):
        archive.extract_members(str(path), ["bao"], str(dest))
