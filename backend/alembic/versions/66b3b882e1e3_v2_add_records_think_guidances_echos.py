"""v2_add_records_think_guidances_echos

Revision ID: 66b3b882e1e3
Revises: 6fd7061a38aa
Create Date: 2026-07-27 23:06:16.870286

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '66b3b882e1e3'
down_revision: Union[str, None] = '6fd7061a38aa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ### 1. 创建新表 ###
    op.create_table('echos',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('record_id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('related_record_ids', sa.JSON(), nullable=True),
    sa.Column('echo_content', sa.Text(), nullable=True),
    sa.Column('thinker_quote', sa.JSON(), nullable=True),
    sa.Column('harness_score', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_echos_id'), 'echos', ['id'], unique=False)
    op.create_index(op.f('ix_echos_record_id'), 'echos', ['record_id'], unique=False)
    op.create_index(op.f('ix_echos_user_id'), 'echos', ['user_id'], unique=False)
    op.create_table('records',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('keywords', sa.JSON(), nullable=True),
    sa.Column('is_deleted', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_records_id'), 'records', ['id'], unique=False)
    op.create_index(op.f('ix_records_user_id'), 'records', ['user_id'], unique=False)
    op.create_table('think_guidances',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('record_id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('questions', sa.JSON(), nullable=True),
    sa.Column('insight_summary', sa.JSON(), nullable=True),
    sa.Column('harness_score', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_think_guidances_id'), 'think_guidances', ['id'], unique=False)
    op.create_index(op.f('ix_think_guidances_record_id'), 'think_guidances', ['record_id'], unique=False)
    op.create_index(op.f('ix_think_guidances_user_id'), 'think_guidances', ['user_id'], unique=False)

    # ### 1.5 先加 preferences 列，再迁移数据 ###
    op.add_column('users', sa.Column('preferences', sa.JSON(), nullable=True))

    # ### 2. 数据迁移：diaries → records ###
    conn = op.get_bind()
    rows = conn.execute(sa.text('SELECT id, user_id, content, created_at FROM diaries')).fetchall()
    for row in rows:
        conn.execute(sa.text(
            'INSERT INTO records (id, user_id, content, keywords, is_deleted, created_at, updated_at) '
            'VALUES (:id, :user_id, :content, :keywords, :is_deleted, :created_at, :updated_at)'
        ), {
            'id': row[0],
            'user_id': row[1],
            'content': row[2],
            'keywords': '[]',
            'is_deleted': False,
            'created_at': row[3],
            'updated_at': row[3],
        })

    # ### 3. 数据迁移：thinking_records → think_guidances ###
    think_rows = conn.execute(sa.text(
        'SELECT id, user_id, question, answer, ai_analysis, created_at FROM thinking_records'
    )).fetchall()
    for tr in think_rows:
        import json
        questions = [{'text': tr[2], 'style': 'explore'}]
        if tr[3]:
            questions[0]['answer'] = tr[3]
        if tr[4]:
            questions[0]['follow_up'] = tr[4]
        conn.execute(sa.text(
            'INSERT INTO think_guidances (id, record_id, user_id, questions, status, created_at) '
            'VALUES (:id, :record_id, :user_id, :questions, :status, :created_at)'
        ), {
            'id': tr[0],
            'record_id': '',  # 旧数据无 record_id 关联，置空
            'user_id': tr[1],
            'questions': json.dumps(questions),
            'status': 'answered' if tr[3] else 'pending',
            'created_at': tr[5],
        })

    # ### 4. 数据迁移：settings → users.preferences ###
    settings_rows = conn.execute(sa.text('SELECT user_id, theme, language FROM settings')).fetchall()
    for sr in settings_rows:
        import json
        prefs = {}
        if sr[1]:
            prefs['theme'] = sr[1]
        if sr[2]:
            prefs['language'] = sr[2]
        prefs.setdefault('ai_tone', 'gentle')
        prefs.setdefault('auto_guidance', True)
        prefs.setdefault('anonymize', False)
        conn.execute(sa.text('UPDATE users SET preferences = :prefs WHERE id = :uid'),
                     {'prefs': json.dumps(prefs), 'uid': sr[0]})

    # ### 5. 删除旧表 ###
    op.drop_index('ix_feedback_id', table_name='feedback')
    op.drop_index('ix_feedback_user_id', table_name='feedback')
    op.drop_table('feedback')
    op.drop_index('ix_diaries_id', table_name='diaries')
    op.drop_index('ix_diaries_record_date', table_name='diaries')
    op.drop_index('ix_diaries_user_id', table_name='diaries')
    op.drop_table('diaries')
    op.drop_index('ix_thinking_records_id', table_name='thinking_records')
    op.drop_index('ix_thinking_records_user_id', table_name='thinking_records')
    op.drop_table('thinking_records')
    op.drop_index('ix_settings_id', table_name='settings')
    op.drop_index('ix_settings_user_id', table_name='settings')
    op.drop_table('settings')
    op.drop_index('ix_daily_summaries_date', table_name='daily_summaries')
    op.drop_index('ix_daily_summaries_id', table_name='daily_summaries')
    op.drop_index('ix_daily_summaries_user_id', table_name='daily_summaries')
    op.drop_table('daily_summaries')
    op.drop_index('ix_reminders_id', table_name='reminders')
    op.drop_index('ix_reminders_user_id', table_name='reminders')
    op.drop_table('reminders')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_column('users', 'preferences')
    op.create_table('reminders',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('config_json', sa.TEXT(), nullable=False),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_reminders_user_id', 'reminders', ['user_id'], unique=1)
    op.create_index('ix_reminders_id', 'reminders', ['id'], unique=False)
    op.create_table('daily_summaries',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('content', sa.TEXT(), nullable=False),
    sa.Column('date', sa.VARCHAR(length=20), nullable=False),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_daily_summaries_user_id', 'daily_summaries', ['user_id'], unique=False)
    op.create_index('ix_daily_summaries_id', 'daily_summaries', ['id'], unique=False)
    op.create_index('ix_daily_summaries_date', 'daily_summaries', ['date'], unique=False)
    op.create_table('settings',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('theme', sa.VARCHAR(length=20), nullable=True),
    sa.Column('language', sa.VARCHAR(length=10), nullable=True),
    sa.Column('data_backup', sa.BOOLEAN(), nullable=True),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_settings_user_id', 'settings', ['user_id'], unique=1)
    op.create_index('ix_settings_id', 'settings', ['id'], unique=False)
    op.create_table('thinking_records',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('question', sa.TEXT(), nullable=False),
    sa.Column('answer', sa.TEXT(), nullable=True),
    sa.Column('ai_analysis', sa.TEXT(), nullable=True),
    sa.Column('is_answered', sa.BOOLEAN(), nullable=True),
    sa.Column('timestamp', sa.VARCHAR(length=10), nullable=True),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_thinking_records_user_id', 'thinking_records', ['user_id'], unique=False)
    op.create_index('ix_thinking_records_id', 'thinking_records', ['id'], unique=False)
    op.create_table('diaries',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('title', sa.VARCHAR(length=200), nullable=True),
    sa.Column('content', sa.TEXT(), nullable=False),
    sa.Column('category', sa.VARCHAR(length=50), nullable=False),
    sa.Column('mood', sa.VARCHAR(length=20), nullable=True),
    sa.Column('timestamp', sa.VARCHAR(length=10), nullable=True),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.Column('record_date', sa.VARCHAR(length=20), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_diaries_user_id', 'diaries', ['user_id'], unique=False)
    op.create_index('ix_diaries_record_date', 'diaries', ['record_date'], unique=False)
    op.create_index('ix_diaries_id', 'diaries', ['id'], unique=False)
    op.create_table('feedback',
    sa.Column('id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('user_id', sa.VARCHAR(length=64), nullable=False),
    sa.Column('content', sa.TEXT(), nullable=False),
    sa.Column('contact', sa.VARCHAR(length=100), nullable=True),
    sa.Column('status', sa.VARCHAR(length=20), nullable=True),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_feedback_user_id', 'feedback', ['user_id'], unique=False)
    op.create_index('ix_feedback_id', 'feedback', ['id'], unique=False)
    op.drop_index(op.f('ix_think_guidances_user_id'), table_name='think_guidances')
    op.drop_index(op.f('ix_think_guidances_record_id'), table_name='think_guidances')
    op.drop_index(op.f('ix_think_guidances_id'), table_name='think_guidances')
    op.drop_table('think_guidances')
    op.drop_index(op.f('ix_records_user_id'), table_name='records')
    op.drop_index(op.f('ix_records_id'), table_name='records')
    op.drop_table('records')
    op.drop_index(op.f('ix_echos_user_id'), table_name='echos')
    op.drop_index(op.f('ix_echos_record_id'), table_name='echos')
    op.drop_index(op.f('ix_echos_id'), table_name='echos')
    op.drop_table('echos')
    # ### end Alembic commands ###
