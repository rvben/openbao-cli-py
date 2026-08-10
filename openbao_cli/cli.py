"""Entry point that hands control to the bundled bao binary.

bao runs long-lived processes (`bao server`), prompts interactively
(`bao login`, `bao operator unseal`) and streams logs, so on POSIX this process
is replaced by bao rather than proxying its streams. TTY detection, signal
delivery and exit codes are then exactly the real binary's.
"""

import os
import subprocess
import sys

from . import constants, get_binary_path, is_installed


def _report_missing_binary() -> int:
    print(
        "Error: the bao binary is not bundled in this installation.\n"
        f"Expected it at: {get_binary_path()}\n"
        "This usually means openbao-cli was installed from its source "
        "distribution on a platform we do not publish a wheel for.\n"
        "Supported platforms: macOS 12+ (arm64, x86_64), "
        "Linux (x86_64, arm64), Windows (x86_64, arm64).",
        file=sys.stderr,
    )
    return 1


def main() -> int:
    if not is_installed():
        return _report_missing_binary()

    binary = get_binary_path()
    argv = [binary, *sys.argv[1:]]

    if constants.SYSTEM == "windows":
        # check is left implicit: a non-zero bao exit code must be returned to
        # the caller, not raised, so passing check=True would defeat the point.
        try:
            return subprocess.run(argv).returncode  # noqa: PLW1510
        except KeyboardInterrupt:
            return 130

    try:
        os.execv(binary, argv)
    except OSError as exc:
        print(f"Error: could not execute {binary}: {exc}", file=sys.stderr)
        return 1

    return 0  # unreachable: execv replaces this process


def entry_point() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entry_point()
