"""merge RyanAI and upstream v0.14.1 migration heads

Revision ID: f6324106a7d6
Revises: 9e4d1c7f3b28, 7d2f4b9c1e60
Create Date: 2026-12-17 00:00:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = 'f6324106a7d6'
down_revision: str | Sequence[str] | None = ('9e4d1c7f3b28', '7d2f4b9c1e60')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Join the RyanAI head (after v0.14.0) and the upstream v0.14.1 head."""


def downgrade() -> None:
    pass
