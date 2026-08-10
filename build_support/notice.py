"""Generate the redistribution notice shipped alongside the binary.

MPL-2.0 section 3.2 requires a distributor of Executable Form to make the
corresponding Source Code Form available and to tell recipients how to obtain
it. Shipping upstream's LICENSE file alone does not satisfy that.
"""

import os

TEMPLATE = """\
OpenBao redistribution notice
=============================

This package bundles the `bao` executable from OpenBao {version}, unmodified.

OpenBao is licensed under the Mozilla Public License 2.0 (MPL-2.0). The full
license text is in the LICENSE file next to this notice.

Corresponding source code for this exact version is available at:

  https://github.com/openbao/openbao/tree/v{version}

and as the release asset:

  https://github.com/openbao/openbao/releases/download/v{version}/openbao-dist-v{version}.tar.xz

The openbao-cli Python package is an unofficial repackaging that exists to make
`bao` installable with pip and uv. It is not affiliated with, endorsed by, or
supported by the OpenBao project or the Linux Foundation. Wrapper code is
licensed MIT; see the top-level LICENSE of the wrapper repository at
https://github.com/rvben/openbao-cli-py
"""


def render_notice(version: str) -> str:
    """Render the notice text for an upstream version."""
    return TEMPLATE.format(version=version)


def write_notice(version: str, dest_dir: str) -> str:
    """Write NOTICE into dest_dir and return its path."""
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, "NOTICE")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_notice(version))
    return path
