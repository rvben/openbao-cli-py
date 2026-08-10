#!/usr/bin/env python3
"""Regenerate openbao_cli/version.py from a package version string.

The package version tracks upstream exactly, with an optional .postN suffix for
wrapper-only fixes. The upstream version is the package version without .postN.
"""

import os
import re
import sys

VERSION_RE = re.compile(r"^(\d+\.\d+\.\d+)(\.post\d+)?$")

TEMPLATE = '''"""Version information for the OpenBao Python wrapper."""

__version__ = "{package_version}"
__openbao_version__ = "{upstream_version}"
'''


def split_version(package_version: str) -> tuple[str, str]:
    """Return (package_version, upstream_version), rejecting anything else.

    Upstream publishes -betaYYYYMMDD prereleases which are not valid PEP 440
    versions; refusing them here stops the auto-tagger from shipping one.
    """
    match = VERSION_RE.match(package_version)
    if not match:
        raise ValueError(
            f"'{package_version}' is not a supported version. "
            "Expected X.Y.Z or X.Y.Z.postN."
        )
    return package_version, match.group(1)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: update_version.py <package-version>", file=sys.stderr)
        return 2

    try:
        package_version, upstream_version = split_version(sys.argv[1])
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    path = os.path.join("openbao_cli", "version.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            TEMPLATE.format(
                package_version=package_version,
                upstream_version=upstream_version,
            )
        )
    print(f"{path}: package {package_version}, upstream {upstream_version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
