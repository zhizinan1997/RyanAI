"""merge RyanAI and upstream v0.14.0 migration heads

Revision ID: 9e4d1c7f3b28
Revises: 3b7e1c9a5f20, 7c1e9b4d2a60
Create Date: 2026-12-15 00:00:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = '9e4d1c7f3b28'
down_revision: str | Sequence[str] | None = ('3b7e1c9a5f20', '7c1e9b4d2a60')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Join the RyanAI credit_log head and the upstream v0.14.0 head."""


def downgrade() -> None:
    pass
