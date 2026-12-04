"""rls on all tenant tables plus tenant lookup functions

Revision ID: c9f4a8b3d6e2
Revises: b8e3f7a2c5d1
"""
from alembic import op

revision = "c9f4a8b3d6e2"
down_revision = "b8e3f7a2c5d1"
branch_labels = None
depends_on = None

T = "NULLIF(current_setting('app.university_id', true), '')::uuid"

# table -> policy expression (USING and WITH CHECK are the same)
POLICIES = {
    "universities": f"id = {T}",
    "university_members": f"university_id = {T}",
    "university_api_keys": f"university_id = {T}",
    "student_import_batches": f"university_id = {T}",
    "election_positions": "election_id IN (SELECT id FROM elections)",
    "election_keys": "election_id IN (SELECT id FROM elections)",
    "voter_participation": "election_id IN (SELECT id FROM elections)",
    "ballots": "election_id IN (SELECT id FROM elections)",
    "candidates": "position_id IN (SELECT id FROM election_positions)",
    "admin_invitation_codes": "member_id IN (SELECT id FROM university_members)",
    "admin_sessions": "member_id IN (SELECT id FROM university_members)",
    "student_auth_tokens": "member_id IN (SELECT id FROM university_members)",
}

FUNCS = {
    "tenant_for_slug(p_slug text)": """
        SELECT id FROM universities WHERE slug = p_slug""",
    "tenant_for_election(p_id uuid)": """
        SELECT university_id FROM elections WHERE id = p_id""",
    "tenant_for_session(p_id uuid)": """
        SELECT m.university_id FROM admin_sessions s
        JOIN university_members m ON m.id = s.member_id WHERE s.id = p_id""",
    "tenant_for_token(p_id uuid)": """
        SELECT m.university_id FROM student_auth_tokens t
        JOIN university_members m ON m.id = t.member_id WHERE t.id = p_id""",
    # NULL when the email is not an admin or is an admin at 2+ universities
    # (limitation 5), so it fails closed.
    "tenant_for_admin_email(p_email text)": """
        SELECT CASE WHEN count(*) = 1 THEN min(university_id::text)::uuid END
        FROM university_members
        WHERE lower(email) = lower(p_email) AND role = 'admin'""",
}


def upgrade() -> None:
    for table, expr in POLICIES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({expr}) WITH CHECK ({expr})"
        )
    for sig, body in FUNCS.items():
        name = sig.split("(")[0]
        op.execute(
            f"CREATE OR REPLACE FUNCTION {sig} RETURNS uuid "
            f"LANGUAGE sql STABLE SECURITY DEFINER "
            f"SET search_path = public, pg_temp AS $f${body}$f$"
        )
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC")
        op.execute(
            f"""DO $d$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
                    GRANT EXECUTE ON FUNCTION {sig} TO lu_app;
                END IF;
            END $d$"""
        )


def downgrade() -> None:
    for sig in FUNCS:
        op.execute(f"DROP FUNCTION IF EXISTS {sig}")
    for table in POLICIES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
