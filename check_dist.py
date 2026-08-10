#!/usr/bin/env python3
"""Verify dist/ holds exactly the expected wheels before an upload to PyPI.

publish-test and publish-prod upload dist/* as-is. A PyPI upload cannot be
undone: once a filename is used it is burned forever, even after a yank. This
script is the last gate before that upload. It checks that dist/ contains
exactly the wheel for every platform in openbao_cli.constants.WHEEL_PLATFORM_TAGS,
built for the version being published, and nothing else - so a stale wheel
left over from an earlier ad hoc `make wheel`, a wheel built for the wrong
version, or a leftover sdist cannot ride along into the upload unnoticed.

A source distribution is deliberately treated as unexpected, not merely
tolerated. `make sdist` exists and is still fine to build locally, but this
project has no C/Go toolchain of its own - the CLI is a vendored per-platform
`bao` binary, not something an sdist can build from source. An sdist reaching
PyPI would let pip fall back to a source build on any platform without a
matching wheel, which would fail anyway but only after being offered as an
option. If an sdist on PyPI is ever wanted, that should be a conscious edit to
this script's expected set, not a side effect of a leftover file in dist/.
"""

import os
import sys

from openbao_cli import constants

DIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist")


def expected_wheel_names(version: str) -> set[str]:
    """The exact wheel filenames this version must produce.

    Derived from WHEEL_PLATFORM_TAGS rather than a hardcoded list: a platform
    added there becomes a required wheel here automatically, so this check
    cannot silently drift out of sync with the set of platforms actually built.
    """
    return {
        f"openbao_cli-{version}-py3-none-{tag}.whl"
        for tag in constants.WHEEL_PLATFORM_TAGS.values()
    }


def check_dist(version: str, dist_dir: str = DIST_DIR) -> list[str]:
    """Compare dist_dir against the expected wheel set for version.

    Returns a list of problem descriptions; an empty list means dist_dir holds
    exactly the expected wheels and nothing else.
    """
    expected = expected_wheel_names(version)
    try:
        entries = os.listdir(dist_dir)
    except FileNotFoundError:
        entries = []

    # Model what the upload actually sends. The publish recipes pass `dist/*`,
    # and a shell glob does not match names beginning with a dot, so a dotfile
    # in dist/ never reaches twine. `uv build` writes a `dist/.gitignore`, so
    # counting dotfiles here would reject every legitimate `make wheels` result.
    actual = {name for name in entries if not name.startswith(".")}

    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)

    problems = []
    if missing:
        problems.append("missing:\n" + "\n".join(f"  {name}" for name in missing))
    if unexpected:
        problems.append(
            "unexpectedly present:\n" + "\n".join(f"  {name}" for name in unexpected)
        )
    return problems


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: check_dist.py <package-version>", file=sys.stderr)
        return 2

    version = sys.argv[1]
    expected_count = len(expected_wheel_names(version))
    problems = check_dist(version)

    if problems:
        print(
            f"Error: dist/ does not contain exactly the {expected_count} "
            f"expected wheels for version {version}.",
            file=sys.stderr,
        )
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1

    print(
        f"dist/ contains exactly the {expected_count} expected wheels for version {version}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
