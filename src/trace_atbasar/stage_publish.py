"""Atomically publish a table and its provenance manifest in a local bundle."""

import fcntl
import hashlib
import json
import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Bundle:
    root: Path
    table: Path
    manifest: Path


class IntegrityError(ValueError):
    """A bundle is missing or fails its format or checksum checks."""


class DurabilityError(OSError):
    """The bundle is visible but syncing its directory entry failed."""


def _layout(root: Path, name: str) -> Bundle:
    return Bundle(root, root / "data" / name, root / "manifest.json")


def _destination(target: Path) -> Bundle:
    if not target.name or target.name == "..":
        raise ValueError("target must include an output filename")
    return _layout(target.with_name(target.name + ".bundle"), target.name)


def _digest(path: Path, *, sync: bool = False) -> str:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise IntegrityError(f"expected a regular file at {path}")
    with path.open("rb") as stream:
        if sync:
            os.fsync(stream.fileno())
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checksums(bundle: Bundle, *, sync: bool = False) -> dict[str, str]:
    return {
        path.relative_to(bundle.root).as_posix(): _digest(path, sync=sync)
        for path in (bundle.table, bundle.manifest)
    }


def sync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(
    target: Path,
    write_table: Callable[[Path], None],
    write_manifest: Callable[[Path, Path], None],
) -> Bundle:
    """Write to staging, then publish once. The target parent must exist."""
    final = _destination(target)
    staging = Path(tempfile.mkdtemp(prefix=".stage-", dir=target.parent))
    staged = _layout(staging, target.name)
    committed = False
    try:
        staged.table.parent.mkdir()
        write_table(staged.table)
        write_manifest(staged.table, staged.manifest)
        sums = _checksums(staged, sync=True)
        with (staging / "sha256.json").open("x", encoding="utf-8") as index:
            json.dump(sums, index, sort_keys=True)
            index.write("\n")
            index.flush()
            os.fsync(index.fileno())
        sync_directory(staged.table.parent)
        sync_directory(staging)

        parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(parent_fd, fcntl.LOCK_EX)
            if os.path.lexists(final.root):
                raise FileExistsError(f"bundle path already exists: {final.root}")
            os.rename(staging, final.root)
            committed = True
            try:
                os.fsync(parent_fd)
            except OSError as exc:
                raise DurabilityError(f"published {final.root}, directory sync failed") from exc
        finally:
            os.close(parent_fd)
        return final
    finally:
        if not committed:
            shutil.rmtree(staging)


def verify(target: Path) -> Bundle:
    """Return the published paths after checking both payloads against the index."""
    bundle = _destination(target)
    try:
        for directory in (bundle.root, bundle.table.parent):
            if not stat.S_ISDIR(directory.lstat().st_mode):
                raise IntegrityError(f"expected a directory at {directory}")
        index = bundle.root / "sha256.json"
        if not stat.S_ISREG(index.lstat().st_mode):
            raise IntegrityError(f"expected a regular file at {index}")
        expected = json.loads(index.read_text(encoding="utf-8"))
        actual = _checksums(bundle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise IntegrityError(f"could not verify {bundle.root}: {exc}") from exc
    if actual != expected:
        raise IntegrityError(f"checksum index does not match {bundle.root}")
    return bundle
