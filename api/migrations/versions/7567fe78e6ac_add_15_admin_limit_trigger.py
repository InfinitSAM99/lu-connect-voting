"""add 15 admin limit trigger

Revision ID: 7567fe78e6ac
Revises: a2605fff22ff
Create Date: 2026-12-03 16:00:27.452011
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7567fe78e6ac'
down_revision: Union[str, Sequence[str], None] = 'a2605fff22ff'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ---------------------------------------------------------------
# 15-admin cap trigger
#
# Rationale:
# - The rule "at most 15 admins per university" is a count-based
#   invariant. A CHECK constraint cannot span rows, so we use a
#   BEFORE INSERT OR UPDATE trigger.
# - A row-level trigger alone does not lock rows, so two concurrent
#   transactions could both see 14 admins and both insert, ending
#   with 16. We take a per-university advisory lock keyed on
#   university_id so admin-inserts for the SAME university serialize,
#   while inserts for different universities proceed in parallel.
#   The lock is released automatically at transaction end.
# - We count rows where role='admin' AND status IN ('pending','active').
#   Revoked admins do not occupy a seat.
# - On UPDATE, we exclude the row being updated so promoting a row
#   that is already an admin does not falsely trip the cap.
# ---------------------------------------------------------------

UPGRADE_SQL = """
CREATE OR REPLACE FUNCTION enforce_university_admin_limit()
RETURNS TRIGGER AS $$
DECLARE
    admin_count INTEGER;
BEGIN
    -- Only applies to rows that would count as an admin seat.
    IF NEW.role = 'admin' AND NEW.status IN ('pending', 'active') THEN
        -- Serialize admin inserts per university to close the
        -- count-then-insert race. Transaction-scoped: released on
        -- commit or rollback. Does NOT block different universities.
        PERFORM pg_advisory_xact_lock(hashtext(NEW.university_id::text));

        SELECT COUNT(*) INTO admin_count
        FROM university_members
        WHERE university_id = NEW.university_id
          AND role = 'admin'
          AND status IN ('pending', 'active')
          AND (TG_OP = 'INSERT' OR id <> NEW.id);

        IF admin_count >= 15 THEN
            RAISE EXCEPTION
                'university_admin_limit_reached: university % already has 15 admins',
                NEW.university_id
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_enforce_university_admin_limit
    ON university_members;

CREATE TRIGGER trg_enforce_university_admin_limit
    BEFORE INSERT OR UPDATE OF role, status, university_id
    ON university_members
    FOR EACH ROW
    EXECUTE FUNCTION enforce_university_admin_limit();
"""

DOWNGRADE_SQL = """
DROP TRIGGER IF EXISTS trg_enforce_university_admin_limit
    ON university_members;
DROP FUNCTION IF EXISTS enforce_university_admin_limit();
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
