"""Selective, path-safe extraction of upstream release archives."""

import os
import tarfile
import zipfile


class ExtractionError(Exception):
    """Raised when an archive does not contain what we need, or is unsafe."""


def _safe_destination(name: str, dest_dir: str) -> str:
    """Resolve a member to a path inside dest_dir, rejecting anything outside."""
    if os.path.isabs(name) or ".." in name.replace("\\", "/").split("/"):
        raise ExtractionError(f"unsafe archive member '{name}'")
    target = os.path.realpath(os.path.join(dest_dir, os.path.basename(name)))
    if os.path.commonpath([target, os.path.realpath(dest_dir)]) != os.path.realpath(
        dest_dir
    ):
        raise ExtractionError(f"unsafe archive member '{name}'")
    return target


def _extract_tar(archive_path, members, dest_dir):
    written = {}
    try:
        with tarfile.open(archive_path, "r:*") as tar:
            available = {member.name: member for member in tar.getmembers()}
            for name in members:
                member = available.get(name)
                if member is None:
                    raise ExtractionError(f"'{name}' is not in {archive_path}")
                if not member.isfile():
                    raise ExtractionError(f"unsafe archive member '{name}': not a file")
                target = _safe_destination(name, dest_dir)
                source = tar.extractfile(member)
                if source is None:
                    raise ExtractionError(f"'{name}' has no content in {archive_path}")
                with open(target, "wb") as handle:
                    handle.write(source.read())
                written[name] = target
    except tarfile.ReadError as exc:
        raise ExtractionError(
            f"{archive_path} is not a valid tar archive: {exc}"
        ) from exc
    return written


def _extract_zip(archive_path, members, dest_dir):
    written = {}
    try:
        with zipfile.ZipFile(archive_path) as zf:
            available = set(zf.namelist())
            for name in members:
                if name not in available:
                    raise ExtractionError(f"'{name}' is not in {archive_path}")
                target = _safe_destination(name, dest_dir)
                with zf.open(name) as source, open(target, "wb") as handle:
                    handle.write(source.read())
                written[name] = target
    except zipfile.BadZipFile as exc:
        raise ExtractionError(
            f"{archive_path} is not a valid zip archive: {exc}"
        ) from exc
    return written


def extract_members(
    archive_path: str, members: list[str], dest_dir: str
) -> dict[str, str]:
    """Extract exactly the named members into dest_dir, flattening paths."""
    os.makedirs(dest_dir, exist_ok=True)
    if archive_path.endswith(".zip"):
        return _extract_zip(archive_path, members, dest_dir)
    return _extract_tar(archive_path, members, dest_dir)
