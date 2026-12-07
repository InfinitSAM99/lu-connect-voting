"""public university list for the login picker

SECURITY DEFINER lookup returning only name and slug, because RLS on
universities hides every row from a request with no tenant set.

Revision ID: e6a0d4b8f2c3
Revises: d5f9c3b7e1a2
"""
from alembic import op

revision = "e6a0d4b8f2c3"
down_revision = "d5f9c3b7e1a2"
branch_labels = None
depends_on = None

SIG = "public_university_list()"


def upgrade() -> None:
    op.execute(
        f"CREATE OR REPLACE FUNCTION {SIG} "
        "RETURNS TABLE(name text, slug text) "
        "LANGUAGE sql STABLE SECURITY DEFINER "
        "SET search_path = public, pg_temp AS $f$ "
        "SELECT u.name::text, u.slug::text FROM universities u "
        "ORDER BY u.name $f$"
    )
    op.execute(f"REVOKE ALL ON FUNCTION {SIG} FROM PUBLIC")
    op.execute(
        f"""DO $d$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
                GRANT EXECUTE ON FUNCTION {SIG} TO lu_app;
            END IF;
        END $d$"""
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {SIG}")
