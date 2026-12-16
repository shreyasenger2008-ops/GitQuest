"""Add maintainer confidence/method and issue contention fields

Revision ID: 002_maintainer_quest
Revises: 001_initial
Create Date: 2026-12-16
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002_maintainer_quest"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "repo_contributors",
        sa.Column("role_method", sa.String(length=40), nullable=False, server_default="external_pr"),
    )
    op.add_column(
        "repo_contributors",
        sa.Column("role_confidence", sa.String(length=20), nullable=False, server_default="medium"),
    )
    op.add_column(
        "issues",
        sa.Column("assignees_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "issues",
        sa.Column("has_linked_pr", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "issues",
        sa.Column("maintainer_responded", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("issues", "maintainer_responded")
    op.drop_column("issues", "has_linked_pr")
    op.drop_column("issues", "assignees_count")
    op.drop_column("repo_contributors", "role_confidence")
    op.drop_column("repo_contributors", "role_method")
