"""rls pilot on elections

Revision ID: b8e3f7a2c5d1
Revises: a7d2e5b8c1f4
"""
from alembic import op

revision = "b8e3f7a2c5d1"
down_revision = "a7d2e5b8c1f4"
branch_labels = None
depends_on = None

_TENANT = "NULLIF(current_setting('app.university_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("ALTER TABLE elections ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON elections "
        f"USING (university_id = {_TENANT}) "
        f"WITH CHECK (university_id = {_TENANT})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON elections")
    op.execute("ALTER TABLE elections DISABLE ROW LEVEL SECURITY")
