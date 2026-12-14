"""Ingest job: validate -> migrate -> upsert -> queryables."""

import glob
import os
import subprocess
import sys

from ingest_d3 import run_d3_ingest

DATA_DIR = os.environ.get("INGEST_DATA_DIR", "/data/collections")
PATTERN = os.environ.get("INGEST_PATTERN", "d[0-9]-*.json")
SCHEMA = os.environ.get("HEALTH_SCHEMA", "/schemas/json-schema/schema.json")
QUERYABLES = os.environ.get("QUERYABLES_FILE", "/config/queryables.json")


def run(cmd):
    """Run a command, print it, and return its exit code."""
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=False).returncode


def validate(path, *options):
    """Run stac-validator on one file.

    Exit code 0 means valid, 1 means invalid. Any other exit code means the
    command itself failed, which must not be mistaken for an invalid file.
    """
    rc = run(["stac-validator", "validate", path, *options])
    if rc not in (0, 1):
        raise SystemExit(f"stac-validator could not be run (exit code {rc})")
    return rc == 0


def main():
    files = sorted(glob.glob(os.path.join(DATA_DIR, PATTERN)))
    if not files:
        print(f"No files matching {PATTERN} in {DATA_DIR}")
        return 1

    # 1. validate: core STAC object and the health extension schema (local file)
    valid, invalid = [], []
    for f in files:
        core_ok = validate(f, "--core")
        health_ok = validate(f, "--custom", SCHEMA)
        (valid if core_ok and health_ok else invalid).append(f)

    for f in invalid:
        print(f"REJECTED (invalid): {f}")

    # 2. migrate: make sure the pgstac schema is installed in the right version
    if run(["pypgstac", "migrate"]) != 0:
        return 1

    # 3. upsert: insert new collections, update existing ones
    for f in valid:
        if run(["pypgstac", "load", "collections", f, "--method", "upsert"]) != 0:
            return 1

    for f in valid:
        if run(["pypgstac", "load", "collections", f, "--method", "upsert"]) != 0:
            return 1

    if any(os.path.basename(f) == "d3-dwd-hot-days-collection.json" for f in valid):
        run_d3_ingest()

    # 4. queryables
    if run(["pypgstac", "load_queryables", QUERYABLES]) != 0:
        return 1

    print(f"Done: {len(valid)} loaded, {len(invalid)} rejected.")
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())
