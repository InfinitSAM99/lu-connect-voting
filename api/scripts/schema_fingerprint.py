"""Read-only schema fingerprint. Usage: python scripts/schema_fingerprint.py DATABASE_URL"""
import hashlib, os, sys
from sqlalchemy import create_engine, text

def load_env(path=".env"):
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

load_env()
eng = create_engine(os.environ[sys.argv[1]])
Q = {
 "table": "select relname, relrowsecurity::text from pg_class where relnamespace='public'::regnamespace and relkind='r' order by 1",
 "column": "select table_name||'.'||column_name, data_type||'|'||is_nullable||'|'||coalesce(column_default,'') from information_schema.columns where table_schema='public' order by 1",
 "constraint": "select conrelid::regclass::text||'.'||conname, pg_get_constraintdef(oid) from pg_constraint where connamespace='public'::regnamespace order by 1",
 "index": "select tablename||'.'||indexname, indexdef from pg_indexes where schemaname='public' order by 1",
 "trigger": "select tgrelid::regclass::text||'.'||tgname, pg_get_triggerdef(oid) from pg_trigger where not tgisinternal order by 1",
 "policy": "select tablename||'.'||policyname, cmd||coalesce(qual,'')||coalesce(with_check,'') from pg_policies where schemaname='public' order by 1",
 "function": "select proname||'('||pg_get_function_identity_arguments(oid)||')', prosecdef::text||md5(prosrc) from pg_proc where pronamespace='public'::regnamespace order by 1",
}
with eng.connect() as c:
    print("alembic_version", c.execute(text("select version_num from alembic_version")).scalar())
    for kind, sql in Q.items():
        for key, val in c.execute(text(sql)):
            print(f"{kind} {key} {hashlib.md5(str(val).encode()).hexdigest()[:10]}")
