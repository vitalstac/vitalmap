"""Ingest job: validate -> migrate -> upsert -> queryables."""
import glob
import os
import subprocess
import sys

DATA_DIR = os.environ.get("INGEST_DATA_DIR", "/data/collections")
PATTERN = os.environ.get("INGEST_PATTERN", "d[0-9]-*.json")
SCHEMA = os.environ.get("HEALTH_SCHEMA", "/schemas/json-schema/schema.json")
QUERYABLES = os.environ.get("QUERYABLES_FILE", "/config/queryables.json")


def run(cmd):
    """Run a command, print it, and return its exit code."""
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd).returncode


def main():
    files = sorted(glob.glob(os.path.join(DATA_DIR, PATTERN)))
    if not files:
        print(f"No files matching {PATTERN} in {DATA_DIR}")
        return 1

    # 1. validate: core STAC schema and the health extension schema
    valid, invalid = [], []
    for f in files:
        core_ok = run(["stac-validator", f]) == 0
        health_ok = run(["stac-validator", f, "--custom", SCHEMA]) == 0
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

    # 4. queryables
    if run(["pypgstac", "load_queryables", QUERYABLES]) != 0:
        return 1

    print(f"Done: {len(valid)} loaded, {len(invalid)} rejected.")
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())