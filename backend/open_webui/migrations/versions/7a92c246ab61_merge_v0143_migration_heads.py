"""merge RyanAI and upstream v0.14.3 migration heads

Revision ID: 7a92c246ab61
Revises: f6324106a7d6, a8c3e5f2d917
Create Date: 2026-12-21 00:00:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = '7a92c246ab61'
down_revision: str | Sequence[str] | None = ('f6324106a7d6', 'a8c3e5f2d917')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Join the RyanAI head (after v0.14.1) and the upstream v0.14.3 head."""


def downgrade() -> None:
    pass
