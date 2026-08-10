#!/usr/bin/env python3
"""Download, verify and vendor one platform's bao binary before a wheel build.

Every step is a hard failure. The build must not produce a wheel from an
artifact we could not verify.
"""

import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request

from build_support import archive, elf, notice, verify
from openbao_cli import constants

KEY_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "keys", "openbao-gpg-pub-20240618.asc"
)


def _fetch(url: str, dest: str) -> None:
    print(f"  fetching {url}")
    try:
        urllib.request.urlretrieve(url, dest)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"failed to download {url}: HTTP {exc.code}") from exc


def _verify_release_signature(
    version: str, checksums_path: str, signature_path: str
) -> None:
    """Verify checksums.txt against the public key committed to this repository."""
    with verify.ephemeral_gnupg_home() as gnupg_home:
        fingerprint = verify.import_key(KEY_PATH, gnupg_home)
        verify.assert_fingerprint(fingerprint, constants.GPG_KEY_FINGERPRINT)
        verify.verify_signature(signature_path, checksums_path, gnupg_home)
    print(f"  checksums.txt signature verified against {constants.GPG_KEY_FINGERPRINT}")


def _trusted_checksums(version: str, work_dir: str) -> dict[str, str]:
    """Download checksums.txt plus its signature, verify, and parse."""
    checksums_path = os.path.join(work_dir, "checksums.txt")
    signature_path = os.path.join(work_dir, "checksums.txt.gpgsig")
    _fetch(constants.get_checksums_url(version), checksums_path)
    _fetch(constants.get_signature_url(version), signature_path)
    _verify_release_signature(version, checksums_path, signature_path)
    with open(checksums_path, encoding="utf-8") as handle:
        return verify.parse_checksums(handle.read())


def download_binary(version: str, system: str, machine: str, bin_dir: str) -> None:
    """Vendor the bao binary, its LICENSE and a NOTICE into bin_dir."""
    constants.check_minimum_version(version)
    asset_name = constants.get_asset_name(version, system, machine)
    binary_name = constants.get_binary_name(system)

    print(f"Vendoring OpenBao {version} for {system}-{machine}")

    with tempfile.TemporaryDirectory(prefix="openbao-build-") as work_dir:
        checksums = _trusted_checksums(version, work_dir)

        asset_path = os.path.join(work_dir, asset_name)
        _fetch(constants.get_asset_url(version, system, machine), asset_path)
        verify.verify_checksum(asset_path, asset_name, checksums)
        print(f"  {asset_name} checksum verified")

        staging = os.path.join(work_dir, "staging")
        written = archive.extract_members(asset_path, [binary_name, "LICENSE"], staging)

        if system == "linux":
            elf.check_glibc_floor(written[binary_name], constants.MAX_GLIBC)
            print(
                f"  glibc floor ok (<= {constants.MAX_GLIBC[0]}.{constants.MAX_GLIBC[1]})"
            )

        # Only now, with every check passed, publish into the package directory.
        if os.path.isdir(bin_dir):
            shutil.rmtree(bin_dir)
        os.makedirs(bin_dir, exist_ok=True)
        for name, path in written.items():
            shutil.copyfile(path, os.path.join(bin_dir, name))
        notice.write_notice(version, bin_dir)

    if system != "windows":
        os.chmod(os.path.join(bin_dir, binary_name), 0o755)

    print(f"  wrote {binary_name}, LICENSE and NOTICE to {bin_dir}")


def main() -> int:
    version = os.environ.get("OPENBAO_VERSION")
    if not version:
        print("Error: OPENBAO_VERSION is not set", file=sys.stderr)
        return 1

    system, machine = constants.normalize(
        os.environ.get("TARGET_SYSTEM", constants.SYSTEM),
        os.environ.get("TARGET_MACHINE", constants.MACHINE),
    )
    bin_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "openbao_cli", "bin"
    )

    try:
        download_binary(version, system, machine, bin_dir)
    except (
        constants.UnsupportedVersionError,
        constants.UnsupportedTargetError,
        verify.VerificationError,
        archive.ExtractionError,
        elf.GlibcError,
        RuntimeError,
        OSError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
