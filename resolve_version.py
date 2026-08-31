#!/usr/bin/env python3
"""Resolve the version being released from whichever trigger started the run.

Three triggers reach the build, and they carry the version in two different
places. A tag push puts it in GITHUB_REF; workflow_dispatch and workflow_call
put it in an input. This decides which one is authoritative, and the decision
is not symmetric: under workflow_call GITHUB_REF is the CALLER's ref, which for
the scheduled release check is refs/heads/main. Reading the ref first would
break every automated release while leaving tag pushes working, so the input
wins whenever it has a value.

What counts as a valid version is not defined here. split_version already
decides that for `make wheels`, and the two must agree: the version resolved
here names the six wheels that check_dist.py demands before the upload, so a
rule that held in one place and not the other would fail a release after
building everything it needed.

A version that cannot be resolved stops the run before anything is built. The
alternative is a wrong version reaching the wheel filenames, which surfaces
only at the publish gate once six wheels and an end-to-end verification have
already run.
"""

import os
import sys

from openbao_cli import constants
from update_version import split_version

TAG_PREFIX = "refs/tags/v"


class ResolutionError(Exception):
    """Raised when the version being released cannot be determined."""


def resolve(input_version: str | None, ref: str | None) -> tuple[str, str]:
    """Return (package_version, upstream_version) for the run that is starting.

    input_version is the workflow_dispatch or workflow_call input, empty for a
    tag push. ref is GITHUB_REF, which is only a release tag when the tag push
    is what triggered the run.
    """
    requested = (input_version or "").strip()
    source = "the version input"

    if not requested:
        ref = (ref or "").strip()
        if not ref:
            raise ResolutionError(
                "no version to release: neither a version input nor GITHUB_REF "
                "is set. A tag push supplies GITHUB_REF, workflow_dispatch and "
                "workflow_call supply the input."
            )
        if not ref.startswith(TAG_PREFIX):
            raise ResolutionError(
                f"GITHUB_REF is '{ref}', which is not a {TAG_PREFIX}* tag, and "
                "no version input was given."
            )
        requested = ref[len(TAG_PREFIX) :]
        source = f"the tag {ref}"

    try:
        package_version, upstream_version = split_version(requested)
    except ValueError as exc:
        raise ResolutionError(f"{exc} (from {source})") from None

    # Refused here rather than at download time so a release that cannot work
    # fails in seconds. check_release.py already holds the scheduled path to
    # this floor; this is what holds a hand-dispatched build to it too.
    try:
        constants.check_minimum_version(upstream_version)
    except constants.UnsupportedVersionError as exc:
        raise ResolutionError(f"{exc} (from {source})") from None

    return package_version, upstream_version


def write_outputs(path: str | None, **outputs: str) -> None:
    """Append step outputs to the GitHub Actions output file, when there is one."""
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.writelines(f"{name}={value}\n" for name, value in outputs.items())


def main() -> int:
    try:
        package_version, upstream_version = resolve(
            os.environ.get("INPUT_VERSION"), os.environ.get("GITHUB_REF")
        )
    except ResolutionError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # Written before anything is printed, so the summary line in the log is
    # evidence the outputs the later jobs read were actually recorded.
    write_outputs(
        os.environ.get("GITHUB_OUTPUT"),
        package_version=package_version,
        upstream_version=upstream_version,
    )
    summary = f"Package: {package_version}, upstream: {upstream_version}"
    print(summary)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice::{summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
