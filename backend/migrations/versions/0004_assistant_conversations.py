"""saved Ask Vaani conversations (v3.2)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'assistant_conversations',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('turns', sa.Text(), nullable=False),
        sa.Column('turn_count', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_assistant_conversations_user_id', 'assistant_conversations', ['user_id'])
    op.create_index('ix_assistant_conversations_updated_at', 'assistant_conversations', ['updated_at'])


def downgrade():
    op.drop_index('ix_assistant_conversations_updated_at', table_name='assistant_conversations')
    op.drop_index('ix_assistant_conversations_user_id', table_name='assistant_conversations')
    op.drop_table('assistant_conversations')
