"""Validate offline by default; applying to an empty schema requires two gates."""
import argparse
import json
from pathlib import Path
import sys

# Support both `python -m etl.run_etl` and `python etl/run_etl.py`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from etl.extract import extract_harga, extract_jisdor
from etl.transform import transform_harga, transform_jisdor
from etl.load import load
from warehouse.connection import SCHEMA
from warehouse.loader import prepare_warehouse, warehouse_summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Validate only; default, no database connection.")
    mode.add_argument("--apply", action="store_true", help="Load a newly empty dedicated PostgreSQL schema.")
    parser.add_argument("--confirm-schema", help=f"Required with --apply: {SCHEMA}")
    args = parser.parse_args(argv)
    if args.apply and args.confirm_schema != SCHEMA:
        parser.error(f"--apply requires --confirm-schema {SCHEMA}")
    if not args.apply and args.confirm_schema is not None:
        parser.error("--confirm-schema is only used with --apply")
    try:
        # Preserve the existing extract/transform contract, including zero removal.
        harga = transform_harga(extract_harga())
        jisdor = transform_jisdor(extract_jisdor())
        frames = prepare_warehouse(harga, jisdor)
        report = warehouse_summary(frames)
        report["mode"] = "apply" if args.apply else "dry-run"
        report["database_connected"] = False
        if args.apply:
            report.update(load(harga, jisdor, confirm_schema=args.confirm_schema))
            report["database_connected"] = True
        print(json.dumps(report, indent=2))
    except Exception:
        # Do not leak a driver URL, credentials, or a secret in CLI tracebacks.
        print(
            "ETL failed: check source validation, DATABASE_URL, permissions and an empty "
            "dedicated schema. Connection details are intentionally hidden.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
