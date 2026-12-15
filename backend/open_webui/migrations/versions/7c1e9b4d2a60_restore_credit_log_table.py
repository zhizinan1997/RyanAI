"""restore the credit log table and order its rows by a sequence column

Revision c4d5e6f7a8b9 dropped credit_log in v0.11.0.6 and was later turned into a
no-op, so databases upgraded through that release lost the table while the code
still writes every debit to it. Recreate it where it is missing, and add a
nanosecond sequence so rows written within the same second keep their order.

Revision ID: 7c1e9b4d2a60
Revises: 5e7a2c9d4b13
"""

import sqlalchemy as sa
from alembic import op

from open_webui.migrations.util import get_existing_tables

revision = '7c1e9b4d2a60'
down_revision = '5e7a2c9d4b13'
branch_labels = None
depends_on = None


def _index_names() -> set[str]:
    return {index['name'] for index in sa.inspect(op.get_bind()).get_indexes('credit_log')}


def upgrade() -> None:
    if 'credit_log' not in get_existing_tables():
        op.create_table(
            'credit_log',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('credit', sa.Numeric(precision=24, scale=12), nullable=True),
            sa.Column('detail', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=True),
            sa.Column('seq', sa.BigInteger(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
        )
    else:
        columns = {column['name'] for column in sa.inspect(op.get_bind()).get_columns('credit_log')}
        if 'seq' not in columns:
            op.add_column('credit_log', sa.Column('seq', sa.BigInteger(), nullable=True))
        # Older rows only have second precision; keep them in time order.
        op.execute('UPDATE credit_log SET seq = created_at * 1000000000 WHERE seq IS NULL AND created_at IS NOT NULL')

    indexes = _index_names()
    if 'ix_credit_log_user_id' not in indexes:
        op.create_index('ix_credit_log_user_id', 'credit_log', ['user_id'], unique=False)
    if 'ix_credit_log_created_at' not in indexes:
        op.create_index('ix_credit_log_created_at', 'credit_log', ['created_at'], unique=False)
    if 'ix_credit_log_seq' not in indexes:
        op.create_index('ix_credit_log_seq', 'credit_log', ['seq'], unique=False)
    if 'ix_credit_log_user_id_seq' not in indexes:
        op.create_index('ix_credit_log_user_id_seq', 'credit_log', ['user_id', 'seq'], unique=False)


def downgrade() -> None:
    # Billing history stays; only the ordering helpers added here are removed.
    indexes = _index_names()
    if 'ix_credit_log_user_id_seq' in indexes:
        op.drop_index('ix_credit_log_user_id_seq', table_name='credit_log')
    if 'ix_credit_log_seq' in indexes:
        op.drop_index('ix_credit_log_seq', table_name='credit_log')
    with op.batch_alter_table('credit_log') as batch_op:
        batch_op.drop_column('seq')
