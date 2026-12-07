"""Load database/kenya_universities.csv into the universities table.

Idempotent: ON CONFLICT (slug) DO NOTHING, so existing rows are never changed.
Run as the OWNER role. Reads the target URL from the environment variable you
name (default SEED_DATABASE_URL). Never prints the URL.

  python scripts/seed_universities.py --yes
  python scripts/seed_universities.py --env TEST_DATABASE_URL --yes
  python scripts/seed_universities.py --env DATABASE_URL --yes --i-know-this-is-production
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine, text

CSV_PATH = Path(__file__).resolve().parents[2] / "database" / "kenya_universities.csv"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="SEED_DATABASE_URL")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--i-know-this-is-production", action="store_true")
    args = ap.parse_args()

    if not args.yes:
        print("Refusing to run without --yes.")
        return 2
    url = os.environ.get(args.env)
    if not url:
        print(f"Environment variable {args.env} is not set.")
        return 2
    prod = None
    envfile = Path(__file__).resolve().parents[1] / ".env"
    if envfile.exists():
        for line in envfile.read_text().splitlines():
            if line.startswith("DATABASE_URL="):
                prod = line.split("=", 1)[1].strip().strip('"')
    if prod and url == prod and not args.i_know_this_is_production:
        print("Target looks like DATABASE_URL (production). Add --i-know-this-is-production to continue.")
        return 2

    with CSV_PATH.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    slugs = [r["slug"].strip() for r in rows]
    if len(set(slugs)) != len(slugs):
        print("Duplicate slugs in the CSV.")
        return 1

    engine = create_engine(url)
    inserted = 0
    with engine.begin() as conn:
        for r in rows:
            res = conn.execute(
                text(
                    "INSERT INTO universities (id, name, slug, country) "
                    "VALUES (:id, :name, :slug, 'KE') ON CONFLICT (slug) DO NOTHING"
                ),
                {"id": uuid.uuid4(), "name": r["name"].strip(), "slug": r["slug"].strip()},
            )
            inserted += res.rowcount
    print(f"{len(rows)} rows in CSV, {inserted} inserted, {len(rows) - inserted} already present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
