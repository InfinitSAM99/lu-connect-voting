"""Apply the lu_app grants that the migrations skipped when the role was missing.

Grants only: never creates the role. Reads the lists from the migration files.
Idempotent. Prints the masked host first, never the URL.

  python scripts/grant_lu_app.py --env DATABASE_URL --dump
  python scripts/grant_lu_app.py --env DATABASE_URL --yes
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

VERS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
EXTRA_TABLES = {
    "trustee_signatures": "SELECT, INSERT",
    "election_results": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
}
EXTRA_FUNCS = ["public_university_list()"]


def load(prefix: str):
    files = list(VERS.glob(prefix + "_*.py"))
    if len(files) != 1:
        raise SystemExit(f"expected one migration file for {prefix}, found {len(files)}")
    spec = importlib.util.spec_from_file_location("m_" + prefix, files[0])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dump(conn) -> None:
    print("schema usage:", conn.execute(text("SELECT has_schema_privilege('lu_app','public','USAGE')")).scalar())
    for t, p in conn.execute(text(
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee='lu_app' ORDER BY 1,2")):
        print("table", t, p)
    for (f,) in conn.execute(text(
        "SELECT p.proname||'('||pg_get_function_identity_arguments(p.oid)||')' FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' "
        "AND has_function_privilege('lu_app', p.oid, 'EXECUTE') ORDER BY 1")):
        print("function", f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    url = os.environ.get(a.env)
    if not url:
        print(f"{a.env} is not set.")
        return 2
    print("host:", re.sub(r"//[^@]*@", "//***@", url)[:70])
    engine = create_engine(url)
    with engine.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_roles WHERE rolname='lu_app'")).scalar():
            print("Role lu_app does not exist. Create it by hand first.")
            return 1
        if a.dump:
            dump(c)
            return 0
    if not a.yes:
        print("Refusing to change anything without --yes (use --dump to look).")
        return 2
    tables = dict(load("a7d2e5b8c1f4").GRANTS)
    tables.update(EXTRA_TABLES)
    funcs = list(load("c9f4a8b3d6e2").FUNCS) + EXTRA_FUNCS
    with engine.begin() as c:
        c.execute(text("GRANT USAGE ON SCHEMA public TO lu_app"))
        for t, privs in tables.items():
            c.execute(text(f"GRANT {privs} ON {t} TO lu_app"))
        for f in funcs:
            c.execute(text(f"GRANT EXECUTE ON FUNCTION {f} TO lu_app"))
    print(f"granted: {len(tables)} tables, {len(funcs)} functions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
