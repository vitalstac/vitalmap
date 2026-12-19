"""Ingest job: validate -> migrate -> upsert -> queryables."""

import glob
import os
import subprocess
import sys

import httpx

if __package__:
    from .ingest_d2 import run_d2_ingest
    from .ingest_d3 import run_d3_ingest
    from .ingest_d4 import run_d4_ingest
    from .ingest_d5 import run_d5_ingest
    from .ingest_d6 import run_d6_ingest
    from .outlines import apply_outlines
else:
    from ingest_d2 import run_d2_ingest
    from ingest_d3 import run_d3_ingest
    from ingest_d4 import run_d4_ingest
    from ingest_d5 import run_d5_ingest
    from ingest_d6 import run_d6_ingest
    from outlines import apply_outlines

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


def _run_source(name, fn, summaries, required_files=()):
    try:
        for path in required_files:
            if not os.path.isfile(path):
                raise FileNotFoundError(f"Required input file not found: {path}")
        fn()
    except (FileNotFoundError, httpx.HTTPError, RuntimeError) as error:
        reason = str(error) or error.__class__.__name__
        if isinstance(error, FileNotFoundError) and error.filename:
            missing_path = str(error.filename)
            if missing_path not in reason:
                reason = f"{reason}: {missing_path}"
        print(f"Skipping {name}: {reason}", flush=True)
        summaries[name] = f"skipped: {reason}"
        return False

    summaries[name] = "ingested"
    return True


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

    skip_d4_d6 = os.environ.get("INGEST_SKIP_D4_D6", "").lower() in {
        "1",
        "true",
        "yes",
    }
    if skip_d4_d6:
        print("Skipping D4-D6 source ingestion (INGEST_SKIP_D4_D6).", flush=True)

    source_files = {
        "D2": ("d2-worldpop-deu-collection.json", run_d2_ingest, ()),
        "D3": ("d3-dwd-hot-days-collection.json", run_d3_ingest, ()),
        "D4": (
            "d4-rki-covid19-collection.json",
            run_d4_ingest,
            (),
        ),
        "D5": (
            "d5-inkar-gp-density-collection.json",
            run_d5_ingest,
            (),
        ),
        "D6": ("d6-osm-hospitals-collection.json", run_d6_ingest, ()),
    }
    valid_files = {os.path.basename(path) for path in valid}
    invalid_files = {os.path.basename(path) for path in invalid}
    source_results = []
    source_summaries = {}
    for name, (collection_file, importer, required_files) in source_files.items():
        if collection_file in invalid_files:
            source_summaries[name] = "skipped: Collection is invalid"
        elif collection_file not in valid_files:
            source_summaries[name] = "skipped: Collection is not configured"
        elif skip_d4_d6 and name in {"D4", "D5", "D6"}:
            source_summaries[name] = "skipped: INGEST_SKIP_D4_D6 is enabled"
        else:
            source_results.append(
                _run_source(name, importer, source_summaries, required_files)
            )
    # Real boundary instead of bbox rectangles (cosmetic; must never fail the job)
    try:
        print(f"Outlines: applied to {apply_outlines()} items", flush=True)
    except Exception as error:  # noqa: BLE001
        print(f"Outlines: skipped: {error}", flush=True)
    # 4. queryables
    queryables_result = run(["pypgstac", "load_queryables", QUERYABLES])

    for name in source_files:
        print(f"{name}: {source_summaries[name]}", flush=True)

    if queryables_result != 0:
        return 1

    if source_results and not any(source_results):
        print("No configured data source could be ingested.", flush=True)
        return 1

    print(f"Done: {len(valid)} loaded, {len(invalid)} rejected.")
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())
