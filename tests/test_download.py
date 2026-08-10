import io
import tarfile
from unittest import mock

import pytest

import download_binaries
from openbao_cli import constants


def _tarball(tmp_path, binary_bytes=b"\x7fELF-fake"):
    path = tmp_path / "openbao_2.6.1_linux_amd64.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, payload in (
            ("bao", binary_bytes),
            ("LICENSE", b"MPL text"),
            ("README.md", b"readme"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return path


def test_rejects_upstream_version_below_the_floor(tmp_path):
    with pytest.raises(constants.UnsupportedVersionError):
        download_binaries.download_binary("2.5.5", "linux", "x86_64", str(tmp_path))


def test_rejects_unsupported_target(tmp_path):
    with pytest.raises(constants.UnsupportedTargetError):
        download_binaries.download_binary("2.6.1", "linux", "riscv64", str(tmp_path))


def test_happy_path_writes_binary_license_and_notice(tmp_path, monkeypatch):
    archive_path = _tarball(tmp_path)
    bin_dir = tmp_path / "bin"

    monkeypatch.setattr(
        download_binaries, "_fetch", lambda url, dest: _fake_fetch(archive_path, dest)
    )
    monkeypatch.setattr(download_binaries, "_verify_release_signature", lambda *a: None)
    monkeypatch.setattr(
        download_binaries,
        "_trusted_checksums",
        lambda *a: {
            "openbao_2.6.1_linux_amd64.tar.gz": download_binaries.verify.sha256_file(
                str(archive_path)
            )
        },
    )
    monkeypatch.setattr(download_binaries.elf, "check_glibc_floor", lambda *a: None)

    download_binaries.download_binary("2.6.1", "linux", "x86_64", str(bin_dir))

    assert (bin_dir / "bao").read_bytes() == b"\x7fELF-fake"
    assert (bin_dir / "LICENSE").read_bytes() == b"MPL text"
    assert "2.6.1" in (bin_dir / "NOTICE").read_text()
    assert not (bin_dir / "README.md").exists()


def _fake_fetch(source_path, dest):
    import shutil

    shutil.copyfile(source_path, dest)


def test_checksum_failure_leaves_no_binary_behind(tmp_path, monkeypatch):
    archive_path = _tarball(tmp_path)
    bin_dir = tmp_path / "bin"

    monkeypatch.setattr(
        download_binaries, "_fetch", lambda url, dest: _fake_fetch(archive_path, dest)
    )
    monkeypatch.setattr(download_binaries, "_verify_release_signature", lambda *a: None)
    monkeypatch.setattr(
        download_binaries,
        "_trusted_checksums",
        lambda *a: {"openbao_2.6.1_linux_amd64.tar.gz": "0" * 64},
    )

    with pytest.raises(download_binaries.verify.VerificationError):
        download_binaries.download_binary("2.6.1", "linux", "x86_64", str(bin_dir))

    assert not (bin_dir / "bao").exists()


def test_glibc_failure_aborts_the_build(tmp_path, monkeypatch):
    archive_path = _tarball(tmp_path)
    bin_dir = tmp_path / "bin"

    monkeypatch.setattr(
        download_binaries, "_fetch", lambda url, dest: _fake_fetch(archive_path, dest)
    )
    monkeypatch.setattr(download_binaries, "_verify_release_signature", lambda *a: None)
    monkeypatch.setattr(
        download_binaries,
        "_trusted_checksums",
        lambda *a: {
            "openbao_2.6.1_linux_amd64.tar.gz": download_binaries.verify.sha256_file(
                str(archive_path)
            )
        },
    )
    monkeypatch.setattr(
        download_binaries.elf,
        "check_glibc_floor",
        mock.Mock(side_effect=download_binaries.elf.GlibcError("requires glibc 2.34")),
    )

    with pytest.raises(download_binaries.elf.GlibcError):
        download_binaries.download_binary("2.6.1", "linux", "x86_64", str(bin_dir))


# --- Ordering guarantees -----------------------------------------------
#
# These tests exist because a passing happy path does not prove the steps
# run in the required order. Each test is built so a reordering or a
# skipped step in the implementation makes it fail, not just pass quietly.


def test_glibc_check_runs_after_checksum_verification_and_extraction(
    tmp_path, monkeypatch
):
    """check_glibc_floor must run on bytes that came from a checksum-verified
    archive, after extraction, never before either step."""
    archive_path = _tarball(tmp_path)
    bin_dir = tmp_path / "bin"
    call_order = []

    real_verify_checksum = download_binaries.verify.verify_checksum
    real_extract_members = download_binaries.archive.extract_members

    def spy_verify_checksum(*args, **kwargs):
        call_order.append("verify_checksum")
        return real_verify_checksum(*args, **kwargs)

    def spy_extract_members(*args, **kwargs):
        call_order.append("extract_members")
        return real_extract_members(*args, **kwargs)

    def spy_check_glibc_floor(*args, **kwargs):
        call_order.append("check_glibc_floor")

    monkeypatch.setattr(
        download_binaries, "_fetch", lambda url, dest: _fake_fetch(archive_path, dest)
    )
    monkeypatch.setattr(download_binaries, "_verify_release_signature", lambda *a: None)
    monkeypatch.setattr(
        download_binaries,
        "_trusted_checksums",
        lambda *a: {
            "openbao_2.6.1_linux_amd64.tar.gz": download_binaries.verify.sha256_file(
                str(archive_path)
            )
        },
    )
    monkeypatch.setattr(
        download_binaries.verify, "verify_checksum", spy_verify_checksum
    )
    monkeypatch.setattr(
        download_binaries.archive, "extract_members", spy_extract_members
    )
    monkeypatch.setattr(
        download_binaries.elf, "check_glibc_floor", spy_check_glibc_floor
    )

    download_binaries.download_binary("2.6.1", "linux", "x86_64", str(bin_dir))

    assert call_order == ["verify_checksum", "extract_members", "check_glibc_floor"]


def test_checksum_failure_prevents_extraction_and_glibc_check(tmp_path, monkeypatch):
    """A checksum mismatch must stop the pipeline before extract_members or
    check_glibc_floor ever run, so the glibc check never sees unverified
    bytes. Only observing the final bin_dir state (as the happy-path test
    does) would not catch a reordering that extracts first and checks the
    checksum after; this asserts the two later steps are never reached."""
    archive_path = _tarball(tmp_path)
    bin_dir = tmp_path / "bin"

    extract_spy = mock.Mock(wraps=download_binaries.archive.extract_members)
    glibc_spy = mock.Mock(wraps=download_binaries.elf.check_glibc_floor)

    monkeypatch.setattr(
        download_binaries, "_fetch", lambda url, dest: _fake_fetch(archive_path, dest)
    )
    monkeypatch.setattr(download_binaries, "_verify_release_signature", lambda *a: None)
    monkeypatch.setattr(
        download_binaries,
        "_trusted_checksums",
        lambda *a: {"openbao_2.6.1_linux_amd64.tar.gz": "0" * 64},
    )
    monkeypatch.setattr(download_binaries.archive, "extract_members", extract_spy)
    monkeypatch.setattr(download_binaries.elf, "check_glibc_floor", glibc_spy)

    with pytest.raises(download_binaries.verify.VerificationError):
        download_binaries.download_binary("2.6.1", "linux", "x86_64", str(bin_dir))

    extract_spy.assert_not_called()
    glibc_spy.assert_not_called()


def test_release_signature_check_runs_import_then_fingerprint_then_verify(
    tmp_path, monkeypatch
):
    """import_key -> assert_fingerprint -> verify_signature must run in that
    exact order against a fresh single-key home, so the pinned fingerprint
    gates trust in the signature rather than merely being checked alongside
    it."""
    checksums_path = tmp_path / "checksums.txt"
    checksums_path.write_text("deadbeef  openbao_2.6.1_linux_amd64.tar.gz\n")
    signature_path = tmp_path / "checksums.txt.gpgsig"
    signature_path.write_bytes(b"fake signature bytes")

    call_order = []

    def spy_import_key(*args, **kwargs):
        call_order.append("import_key")
        return constants.GPG_KEY_FINGERPRINT

    def spy_assert_fingerprint(*args, **kwargs):
        call_order.append("assert_fingerprint")

    def spy_verify_signature(*args, **kwargs):
        call_order.append("verify_signature")

    monkeypatch.setattr(download_binaries.verify, "import_key", spy_import_key)
    monkeypatch.setattr(
        download_binaries.verify, "assert_fingerprint", spy_assert_fingerprint
    )
    monkeypatch.setattr(
        download_binaries.verify, "verify_signature", spy_verify_signature
    )

    download_binaries._verify_release_signature(
        "2.6.1", str(checksums_path), str(signature_path)
    )

    assert call_order == ["import_key", "assert_fingerprint", "verify_signature"]


def test_fingerprint_mismatch_is_rejected_even_when_signature_check_would_pass(
    tmp_path, monkeypatch
):
    """The fingerprint pin is what ties a signature to OpenBao's key, not
    verify_signature alone: gpg accepts a signature made by any key present
    in the home. Even with verify_signature mocked to always succeed, a key
    whose fingerprint does not match constants.GPG_KEY_FINGERPRINT must still
    be rejected. If assert_fingerprint were skipped, or the pinned check
    dropped, this would pass through and the test would fail to raise."""
    checksums_path = tmp_path / "checksums.txt"
    checksums_path.write_text("deadbeef  openbao_2.6.1_linux_amd64.tar.gz\n")
    signature_path = tmp_path / "checksums.txt.gpgsig"
    signature_path.write_bytes(b"fake signature bytes")

    monkeypatch.setattr(download_binaries.verify, "import_key", lambda *a: "0" * 40)
    monkeypatch.setattr(download_binaries.verify, "verify_signature", lambda *a: None)

    with pytest.raises(download_binaries.verify.VerificationError):
        download_binaries._verify_release_signature(
            "2.6.1", str(checksums_path), str(signature_path)
        )
