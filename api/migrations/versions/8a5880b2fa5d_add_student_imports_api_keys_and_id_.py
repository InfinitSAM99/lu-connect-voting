"""add student imports api keys and id_number update

Revision ID: 8a5880b2fa5d
Revises: 7567fe78e6ac
Create Date: 2026-12-03 18:47:18.755144

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8a5880b2fa5d'
down_revision: Union[str, Sequence[str], None] = '7567fe78e6ac'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Create new tables
    op.create_table('university_api_keys',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('university_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('key_hash', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['university_id'], ['universities.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_university_api_keys_university_id'), 'university_api_keys', ['university_id'], unique=False)

    op.create_table('student_import_batches',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('university_id', sa.Uuid(), nullable=False),
    sa.Column('uploaded_by', sa.Uuid(), nullable=False),
    sa.Column('filename', sa.String(length=255), nullable=False),
    sa.Column('total_rows', sa.Integer(), nullable=False),
    sa.Column('success_count', sa.Integer(), nullable=False),
    sa.Column('error_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['university_id'], ['universities.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['university_members.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_student_import_batches_university_id'), 'student_import_batches', ['university_id'], unique=False)

    # 2. Safely drop old CHECK constraints BEFORE dropping the column they depend on
    op.drop_constraint('ck_member_student_fields_only_for_students', 'university_members', type_='check')
    op.drop_constraint('ck_member_student_fields_required', 'university_members', type_='check')

    # 3. Add new columns
    op.add_column('university_members', sa.Column('id_number_hash', sa.Text(), nullable=True))
    op.add_column('university_members', sa.Column('course', sa.String(length=150), nullable=True))
    op.add_column('university_members', sa.Column('profile_picture_url', sa.Text(), nullable=True))

    # 4. Replace the index
    op.drop_index(op.f('uq_member_university_national_id_hash'), table_name='university_members', postgresql_where='(national_id_hash IS NOT NULL)')
    op.create_index('uq_member_university_id_number_hash', 'university_members', ['university_id', 'id_number_hash'], unique=True, postgresql_where=sa.text('id_number_hash IS NOT NULL'))

    # 5. Now it is safe to drop the old column
    op.drop_column('university_members', 'national_id_hash')

    # 6. Add the new CHECK constraints
    op.create_check_constraint(
        'ck_member_student_fields_only_for_students',
        'university_members',
        "role = 'student' OR (id_number_hash IS NULL AND admission_number IS NULL AND course IS NULL AND profile_picture_url IS NULL)"
    )
    op.create_check_constraint(
        'ck_member_student_admission_required',
        'university_members',
        "role <> 'student' OR admission_number IS NOT NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 1. Drop new CHECK constraints
    op.drop_constraint('ck_member_student_admission_required', 'university_members', type_='check')
    op.drop_constraint('ck_member_student_fields_only_for_students', 'university_members', type_='check')

    # 2. Restore old column
    op.add_column('university_members', sa.Column('national_id_hash', sa.TEXT(), autoincrement=False, nullable=True))

    # 3. Restore old index
    op.drop_index('uq_member_university_id_number_hash', table_name='university_members', postgresql_where=sa.text('id_number_hash IS NOT NULL'))
    op.create_index(op.f('uq_member_university_national_id_hash'), 'university_members', ['university_id', 'national_id_hash'], unique=True, postgresql_where='(national_id_hash IS NOT NULL)')

    # 4. Drop new columns
    op.drop_column('university_members', 'profile_picture_url')
    op.drop_column('university_members', 'course')
    op.drop_column('university_members', 'id_number_hash')

    # 5. Restore old CHECK constraints
    op.create_check_constraint(
        'ck_member_student_fields_only_for_students',
        'university_members',
        "role = 'student' OR (national_id_hash IS NULL AND admission_number IS NULL)"
    )
    op.create_check_constraint(
        'ck_member_student_fields_required',
        'university_members',
        "role <> 'student' OR (national_id_hash IS NOT NULL AND admission_number IS NOT NULL)"
    )

    # 6. Drop new tables
    op.drop_index(op.f('ix_student_import_batches_university_id'), table_name='student_import_batches')
    op.drop_table('student_import_batches')
    op.drop_index(op.f('ix_university_api_keys_university_id'), table_name='university_api_keys')
    op.drop_table('university_api_keys')
