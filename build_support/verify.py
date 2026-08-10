"""Verification of upstream OpenBao release artifacts.

Trust chain: a public key committed to this repository verifies the detached
signature over checksums.txt, and the now-trusted checksums.txt verifies the
release archive. Checking the archive against an unsigned checksums.txt fetched
from the same release would not help, since an attacker able to replace one
asset could replace both.
"""

import contextlib
import hashlib
import os
import shutil
import subprocess
import tempfile


class VerificationError(Exception):
    """Raised when an upstream artifact fails verification."""


@contextlib.contextmanager
def ephemeral_gnupg_home():
    """Yield a throwaway GnuPG home, removed on exit.

    Anchored at a short base path: gpg-agent's socket lives inside the home
    directory and Unix socket paths are limited to about 104 characters, which
    a nested temporary directory can exceed.
    """
    base = "/tmp" if os.path.isdir("/tmp") else None
    home = tempfile.mkdtemp(prefix="obgpg-", dir=base)
    os.chmod(home, 0o700)
    try:
        yield home
    finally:
        subprocess.run(
            ["gpgconf", "--homedir", home, "--kill", "all"],
            capture_output=True,
            check=False,
        )
        shutil.rmtree(home, ignore_errors=True)


def _gpg(args: list[str], gnupg_home: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["gpg", "--homedir", gnupg_home, "--batch", "--no-tty", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def import_key(key_path: str, gnupg_home: str) -> str:
    """Import a public key and return its primary fingerprint."""
    result = _gpg(["--import", key_path], gnupg_home)
    if result.returncode != 0:
        raise VerificationError(f"failed to import {key_path}: {result.stderr.strip()}")

    listing = _gpg(["--list-keys", "--with-colons"], gnupg_home)
    for line in listing.stdout.splitlines():
        if line.startswith("fpr:"):
            return line.split(":")[9]
    raise VerificationError(f"no key found after importing {key_path}")


def assert_fingerprint(actual: str, expected: str) -> None:
    """Compare fingerprints ignoring case and the spacing gpg prints them with."""
    normalized_actual = actual.replace(" ", "").upper()
    normalized_expected = expected.replace(" ", "").upper()
    if normalized_actual != normalized_expected:
        raise VerificationError(
            f"unexpected key fingerprint {normalized_actual}, "
            f"expected {normalized_expected}"
        )


def verify_signature(signature_path: str, data_path: str, gnupg_home: str) -> None:
    """Verify a detached signature, raising if it does not check out."""
    result = _gpg(["--verify", signature_path, data_path], gnupg_home)
    if result.returncode != 0:
        raise VerificationError(
            f"bad signature for {os.path.basename(data_path)}: {result.stderr.strip()}"
        )


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_checksums(text: str) -> dict[str, str]:
    """Parse a `<sha256>  <filename>` listing into a mapping."""
    checksums = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2:
            checksums[parts[1]] = parts[0]
    return checksums


def verify_checksum(path: str, asset_name: str, checksums: dict[str, str]) -> None:
    """Verify a downloaded asset against a trusted checksum listing."""
    if asset_name not in checksums:
        raise VerificationError(f"{asset_name} is not listed in checksums.txt")
    actual = sha256_file(path)
    if actual != checksums[asset_name]:
        raise VerificationError(
            f"checksum mismatch for {asset_name}: "
            f"got {actual}, expected {checksums[asset_name]}"
        )
