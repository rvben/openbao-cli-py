import hashlib
import shutil

import pytest

from build_support import verify

CHECKSUMS = """\
7e648d6c93320ab66ced394fd88528c7122b7c1d991605c8e9b3845262459905  openbao_2.6.1_darwin_arm64.tar.gz
ea202839f2019dfc368802a940984a6ca7427409b11715a66d8173871c5a82df  openbao_2.6.1_windows_amd64.zip
"""


def test_parse_checksums_maps_name_to_digest():
    parsed = verify.parse_checksums(CHECKSUMS)
    assert parsed["openbao_2.6.1_windows_amd64.zip"].startswith("ea202839")
    assert len(parsed) == 2


def test_sha256_file(tmp_path):
    target = tmp_path / "blob"
    target.write_bytes(b"openbao")
    assert verify.sha256_file(str(target)) == hashlib.sha256(b"openbao").hexdigest()


def test_verify_checksum_accepts_matching_digest(tmp_path):
    target = tmp_path / "asset.tar.gz"
    target.write_bytes(b"payload")
    checksums = {"asset.tar.gz": hashlib.sha256(b"payload").hexdigest()}
    verify.verify_checksum(str(target), "asset.tar.gz", checksums)


def test_verify_checksum_rejects_tampered_file(tmp_path):
    target = tmp_path / "asset.tar.gz"
    target.write_bytes(b"tampered")
    checksums = {"asset.tar.gz": hashlib.sha256(b"payload").hexdigest()}
    with pytest.raises(verify.VerificationError, match="checksum mismatch"):
        verify.verify_checksum(str(target), "asset.tar.gz", checksums)


def test_verify_checksum_rejects_asset_absent_from_checksums(tmp_path):
    target = tmp_path / "asset.tar.gz"
    target.write_bytes(b"payload")
    with pytest.raises(verify.VerificationError, match="not listed"):
        verify.verify_checksum(str(target), "asset.tar.gz", {})


def test_assert_fingerprint_rejects_wrong_key():
    with pytest.raises(verify.VerificationError, match="fingerprint"):
        verify.assert_fingerprint("A" * 40, "B" * 40)


def test_assert_fingerprint_is_case_and_space_insensitive():
    verify.assert_fingerprint(
        "66d15fdd 87287219 c8e15478 d200cd70 2853e6d0",
        "66D15FDD87287219C8E15478D200CD702853E6D0",
    )


requires_gpg = pytest.mark.skipif(
    shutil.which("gpg") is None, reason="gpg not installed"
)


@pytest.fixture
def signing_setup(tmp_path):
    """Create a throwaway key, a signed file, and an exported public key."""
    import subprocess

    with verify.ephemeral_gnupg_home() as home:
        subprocess.run(
            [
                "gpg",
                "--homedir",
                home,
                "--batch",
                "--yes",
                "--passphrase",
                "",
                "--quick-generate-key",
                "Test Signer",
                "default",
                "default",
                "never",
            ],
            check=True,
            capture_output=True,
        )
        data = tmp_path / "checksums.txt"
        data.write_text(CHECKSUMS)
        signature = tmp_path / "checksums.txt.gpgsig"
        subprocess.run(
            [
                "gpg",
                "--homedir",
                home,
                "--batch",
                "--yes",
                "--detach-sign",
                "--output",
                str(signature),
                str(data),
            ],
            check=True,
            capture_output=True,
        )
        public_key = tmp_path / "pub.asc"
        exported = subprocess.run(
            ["gpg", "--homedir", home, "--armor", "--export"],
            check=True,
            capture_output=True,
        ).stdout
        public_key.write_bytes(exported)
        yield public_key, data, signature


@requires_gpg
def test_signature_verification_accepts_untampered_file(signing_setup):
    public_key, data, signature = signing_setup
    with verify.ephemeral_gnupg_home() as home:
        verify.import_key(str(public_key), home)
        verify.verify_signature(str(signature), str(data), home)


@requires_gpg
def test_signature_verification_rejects_tampered_file(signing_setup):
    public_key, data, signature = signing_setup
    data.write_text(CHECKSUMS.replace("7e648d6c", "deadbeef"))
    with verify.ephemeral_gnupg_home() as home:
        verify.import_key(str(public_key), home)
        with pytest.raises(verify.VerificationError, match="signature"):
            verify.verify_signature(str(signature), str(data), home)


@requires_gpg
def test_import_key_returns_primary_fingerprint(signing_setup):
    public_key, _, _ = signing_setup
    with verify.ephemeral_gnupg_home() as home:
        fingerprint = verify.import_key(str(public_key), home)
    assert len(fingerprint) == 40
    assert fingerprint == fingerprint.upper()
