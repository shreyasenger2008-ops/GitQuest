"""Add first_maintainer_response_at columns to pull_requests and issues

Revision ID: 003_maintainer_response
Revises: 002_maintainer_quest
Create Date: 2026-12-16
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "003_maintainer_response"
down_revision: Union[str, None] = "002_maintainer_quest"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "pull_requests",
        sa.Column("first_maintainer_response_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "issues",
        sa.Column("first_maintainer_response_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("issues", "first_maintainer_response_at")
    op.drop_column("pull_requests", "first_maintainer_response_at")
