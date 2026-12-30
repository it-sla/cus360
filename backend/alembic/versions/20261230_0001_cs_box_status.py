"""CS tracker status per box (tracking number)"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261230_0001"
down_revision: Union[str, None] = "20261228_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cs_box_status",
        sa.Column("tracking", sa.String(), primary_key=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("issue", sa.String(), nullable=True),
        sa.Column("last_scan", sa.Date(), nullable=True),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("problem", sa.Boolean(), nullable=False),
        sa.Column("claim", sa.Boolean(), nullable=False),
        sa.Column("late", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cs_box_status")
