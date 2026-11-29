"""Restore a curated export once, then run the reader against its volume."""

import fcntl
import os
from pathlib import Path
import shutil
import sys

from ailectures.core import checksum, file_digest, read_json
from ailectures.storage import restore_library


def initialize_library(data, seed, expected):
    checksum(expected)
    library = data / "library"
    with (data / ".restore.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if library.exists():
            marker = library / ".export-sha256"
            if not marker.is_file() or marker.read_text().strip() != expected:
                raise ValueError("This volume belongs to a different export or library. Choose a new Docker Compose project with -p.")
            if not (library / "state/catalog.sqlite3").is_file():
                raise ValueError("The restored library is missing its catalog database.")
            return library

        print("Verifying and restoring the curated library…", flush=True)
        if file_digest(seed) != expected:
            raise ValueError("Checksum mismatch for content.zip. Verify or re-extract the export.")
        staging = data / ".restore-staging"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        try:
            staged = restore_library(seed, staging / "library")
            if not (staged / "state/catalog.sqlite3").is_file():
                raise ValueError("The curated export is missing its catalog database.")
            (staged / ".export-sha256").write_text(expected + "\n")
            staged.rename(library)
        finally:
            shutil.rmtree(staging)
    return library


def main():
    try:
        manifest = read_json(Path(__file__).with_name("manifest.json"))
        library = initialize_library(Path("/data"), Path("/seed/content.zip"),
                                     manifest["files"]["content.zip"]["sha256"])
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from error
    os.execv(sys.executable, [sys.executable, "-m", "ailectures", "--library", str(library), *sys.argv[1:]])


if __name__ == "__main__":
    main()
