"""
Export the encrypted ballots of a CLOSED election, one base64 line each.

  LU_EXPORT_DATABASE_URL=... python scripts/export_ballots.py ELECTION_ID --out ballots.txt

Use the owner (migration) role: lu_app is row-level-security scoped and
sees nothing without a tenant. Ciphertexts alone reveal nothing. The URL
is read from the environment and never printed.
"""
import argparse
import base64
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("election_id")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    url = os.environ.get("LU_EXPORT_DATABASE_URL")
    if not url:
        print("Set LU_EXPORT_DATABASE_URL.", file=sys.stderr)
        return 2
    engine = create_engine(url)
    with engine.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM elections WHERE id = :e"),
            {"e": args.election_id}).scalar_one_or_none()
        if status not in ("closed", "certified", "archived"):
            print(f"Refusing: election status is {status!r}.", file=sys.stderr)
            return 2
        rows = conn.execute(
            text("SELECT ciphertext FROM ballots WHERE election_id = :e"),
            {"e": args.election_id}).scalars().all()
    args.out.write_text("".join(base64.b64encode(bytes(r)).decode() + "\n" for r in rows))
    print(f"Wrote {len(rows)} ballots to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
