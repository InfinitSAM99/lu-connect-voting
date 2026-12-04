"""grant least-privilege table access to lu_app

Revision ID: a7d2e5b8c1f4
Revises: f6a1c4d8b2e9
"""
from alembic import op

revision = "a7d2e5b8c1f4"
down_revision = "f6a1c4d8b2e9"
branch_labels = None
depends_on = None

GRANTS = {
    "universities": "SELECT",
    "elections": "SELECT, INSERT, UPDATE",
    "election_positions": "SELECT, INSERT, UPDATE",
    "candidates": "SELECT, INSERT, UPDATE, DELETE",
    "university_members": "SELECT, INSERT, UPDATE",
    "university_api_keys": "SELECT, INSERT, UPDATE",
    "student_import_batches": "SELECT, INSERT, UPDATE",
    "admin_invitation_codes": "SELECT, INSERT, UPDATE",
    "admin_sessions": "SELECT, INSERT, UPDATE, DELETE",
    "student_auth_tokens": "SELECT, INSERT, UPDATE",
    "election_keys": "SELECT, INSERT, UPDATE",
    "voter_participation": "SELECT, INSERT",
    "ballots": "SELECT, INSERT",
    "rate_limit_hits": "SELECT, INSERT, UPDATE, DELETE",
}


def upgrade() -> None:
    lines = ["GRANT USAGE ON SCHEMA public TO lu_app;"]
    for table, privs in GRANTS.items():
        lines.append(f"GRANT {privs} ON {table} TO lu_app;")
    body = "\n    ".join(lines)
    op.execute(f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
            {body}
          END IF;
        END $$
    """)


def downgrade() -> None:
    tables = ", ".join(GRANTS)
    op.execute(f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
            REVOKE ALL ON {tables} FROM lu_app;
          END IF;
        END $$
    """)
