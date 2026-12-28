"""company owner name (filled from the CRM customer list)"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261228_0001"
down_revision: Union[str, None] = "20260929_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("owner_name", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("companies", "owner_name")
