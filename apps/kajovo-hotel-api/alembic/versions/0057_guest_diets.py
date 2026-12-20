"""Append-only guest diets. Existing order and reservation flags stay untouched."""

import sqlalchemy as sa

from alembic import op

revision = "0057_guest_diets"
down_revision = "0056_reception"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "guest_breakfast_diet",
        sa.Column("reservation_id", sa.String(128), primary_key=True),
        sa.Column("guest_id", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("operation_id", sa.String(36), nullable=False, unique=True),
        sa.Column("effective", sa.Date, nullable=False),
        sa.Column("lactose", sa.Boolean, nullable=False),
        sa.Column("gluten", sa.Boolean, nullable=False),
        sa.Column("pork", sa.Boolean, nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("guest_breakfast_diet")
