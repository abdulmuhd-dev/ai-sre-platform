"""incident monitoring status

Revision ID: 5bbcbd186019
Revises: 8dd4f78a8429
Create Date: 2026-11-27 06:33:28.802097

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5bbcbd186019'
down_revision: Union[str, Sequence[str], None] = '8dd4f78a8429'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("uq_open_incident_per_group", table_name="incidents")
    op.alter_column("incidents", "resolved_at", new_column_name="alert_resolved_at")
    op.add_column("incidents", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("incidents", sa.Column("closed_by", sa.String(length=255), nullable=True))
    op.add_column(
        "incidents", sa.Column("reopen_count", sa.Integer(), server_default="0", nullable=False)
    )
    # Old "resolved" rows were closed automatically, so they map to "closed".
    op.execute(
        "UPDATE incidents SET status = 'closed', closed_at = alert_resolved_at, "
        "closed_by = 'migration' WHERE status = 'resolved'"
    )
    op.create_index(
        "uq_open_incident_per_group",
        "incidents",
        ["group_key"],
        unique=True,
        postgresql_where=sa.text("status <> 'closed'"),
    )


def downgrade() -> None:
    op.drop_index("uq_open_incident_per_group", table_name="incidents")
    op.execute("UPDATE incidents SET status = 'resolved' WHERE status IN ('closed', 'monitoring')")
    op.drop_column("incidents", "reopen_count")
    op.drop_column("incidents", "closed_by")
    op.drop_column("incidents", "closed_at")
    op.alter_column("incidents", "alert_resolved_at", new_column_name="resolved_at")
    op.create_index(
        "uq_open_incident_per_group",
        "incidents",
        ["group_key"],
        unique=True,
        postgresql_where=sa.text("status <> 'resolved'"),
    )
