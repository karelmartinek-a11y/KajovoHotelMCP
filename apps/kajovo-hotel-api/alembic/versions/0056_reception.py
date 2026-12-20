"""Verified room changes and recorded contact attempts. No inferred history."""
import sqlalchemy as sa
from alembic import op

revision = "0056_reception"
down_revision = "0055_hotel_mcp_oauth"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reception_room_change",
        sa.Column("room_id", sa.String(128), primary_key=True),
        sa.Column("status_key", sa.String(64), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "reception_contact",
        sa.Column("item_id", sa.Integer, sa.ForeignKey("lost_found_items.id"), primary_key=True),
        sa.Column("operation_id", sa.String(36), unique=True, nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(1000), nullable=False),
        sa.Column("contacted_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("reception_contact")
    op.drop_table("reception_room_change")
