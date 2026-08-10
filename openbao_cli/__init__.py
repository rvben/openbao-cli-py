"""openbao-cli - Python wrapper for the OpenBao command line interface.

Bundles the platform-specific `bao` binary so it can be installed with pip or uv.
"""

import os

from . import constants as constants
from .constants import MACHINE as MACHINE
from .constants import SYSTEM as SYSTEM
from .version import __openbao_version__ as __openbao_version__
from .version import __version__ as __version__

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
BIN_DIR = os.path.join(PACKAGE_DIR, "bin")


def get_binary_path() -> str:
    """Absolute path to the bundled bao binary."""
    return os.path.join(BIN_DIR, constants.get_binary_name())


def is_installed() -> bool:
    """Whether the bundled binary is present."""
    return os.path.isfile(get_binary_path())
