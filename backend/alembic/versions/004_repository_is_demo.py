"""Add is_demo flag to repositories

Revision ID: 004_repo_is_demo
Revises: 003_maintainer_response
Create Date: 2026-12-18
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "004_repo_is_demo"
down_revision: Union[str, None] = "003_maintainer_response"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("repositories", "is_demo")
