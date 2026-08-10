#!/usr/bin/env python
"""Build customization: platform-tagged wheels around a vendored binary."""

import os
import shutil
import sys

# setuptools.build_meta executes this file directly, in a subprocess whose
# sys.path holds only the isolated build environment (setuptools and its
# vendored deps), not the current working directory. Without this, the
# self-import below raises ModuleNotFoundError even though setup.py and
# openbao_cli sit side by side in the same source tree.
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

from openbao_cli import constants

BIN_DIR = os.path.join("openbao_cli", "bin")


def get_platform_tag() -> str:
    """Wheel platform tag for the target being built."""
    system, machine = constants.normalize(
        os.environ.get("TARGET_SYSTEM", constants.SYSTEM),
        os.environ.get("TARGET_MACHINE", constants.MACHINE),
    )
    return constants.get_wheel_tag(system, machine)


class CustomBuildPy(build_py):
    """Refuse to build a distributable wheel missing any vendored file.

    A wheel that ships `bao` but silently drops `NOTICE` would still pass
    `bao version`, yet redistributing the binary under MPL-2.0 obliges us to
    carry that notice. Check each required file by name instead of just
    confirming the directory is non-empty.
    """

    def run(self):
        if not self.editable_mode:
            system, _machine = constants.normalize(
                os.environ.get("TARGET_SYSTEM", constants.SYSTEM),
                os.environ.get("TARGET_MACHINE", constants.MACHINE),
            )
            required = (constants.get_binary_name(system), "LICENSE", "NOTICE")
            missing = [
                name
                for name in required
                if not os.path.isfile(os.path.join(BIN_DIR, name))
            ]
            if missing:
                raise RuntimeError(
                    f"Missing {', '.join(missing)} in {BIN_DIR}. "
                    "Run 'make download-binary' first."
                )
        build_py.run(self)


class CustomSdist(sdist):
    """Keep the platform binary out of the source distribution."""

    def make_release_tree(self, base_dir, files):
        sdist.make_release_tree(self, base_dir, files)
        bin_dir = os.path.join(base_dir, BIN_DIR)
        if os.path.exists(bin_dir):
            shutil.rmtree(bin_dir)
        os.makedirs(bin_dir, exist_ok=True)


class PlatformBdistWheel(bdist_wheel):
    """Tag the wheel for one platform instead of publishing it as pure Python."""

    def finalize_options(self):
        bdist_wheel.finalize_options(self)
        self.root_is_pure = False

    def get_tag(self):
        return "py3", "none", get_platform_tag()


if __name__ == "__main__":
    setup(
        cmdclass={
            "build_py": CustomBuildPy,
            "sdist": CustomSdist,
            "bdist_wheel": PlatformBdistWheel,
        },
    )
