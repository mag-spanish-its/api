"""create tables"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '36b54e37fd21'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA domain")
    op.execute("CREATE SCHEMA app")
    op.create_table('learners',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('label', sa.Text(), nullable=False),
    sa.Column('email', sa.Text(), nullable=False),
    sa.Column('access_code_hash', sa.Text(), nullable=False),
    sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('last_active_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_learners')),
    sa.UniqueConstraint('access_code_hash', name=op.f('uq_learners_access_code_hash')),
    sa.UniqueConstraint('email', name=op.f('uq_learners_email')),
    schema='app'
    )
    op.create_table('books',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('publisher', sa.Text(), nullable=False),
    sa.Column('file_hash', sa.Text(), nullable=False),
    sa.Column('loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_books')),
    schema='domain'
    )
    op.create_table('login_sessions',
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_login_sessions_learner_id')),
    sa.PrimaryKeyConstraint('token_hash', name=op.f('pk_login_sessions')),
    schema='app'
    )
    op.create_index(op.f('ix_login_sessions_learner_id'), 'login_sessions', ['learner_id'], unique=False, schema='app')
    op.create_table('practice_exercises',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('concept_ids', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('lesson', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('teacher', sa.Text(), nullable=False),
    sa.Column('generator', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_practice_exercises_learner_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_practice_exercises')),
    schema='app'
    )
    op.create_index(op.f('ix_practice_exercises_learner_id_id'), 'practice_exercises', ['learner_id', 'id'], unique=False, schema='app')
    op.create_index('uq_practice_exercises_open', 'practice_exercises', ['learner_id'], unique=True, schema='app', postgresql_where=sa.text('finished_at IS NULL'))
    op.create_table('lessons',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('book_id', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('unit_number', sa.Integer(), nullable=False),
    sa.Column('unit_title', sa.Text(), nullable=False),
    sa.Column('unit_title_en', sa.Text(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('title_en', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['domain.books.id'], name=op.f('fk_lessons_book_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_lessons')),
    schema='domain'
    )
    op.create_table('concepts',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('lesson_id', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('title_en', sa.Text(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('tracked', sa.Boolean(), nullable=False),
    sa.Column('explanation', sa.Text(), nullable=False),
    sa.Column('explanation_en', sa.Text(), nullable=False),
    sa.Column('pages', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('rules', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.ForeignKeyConstraint(['lesson_id'], ['domain.lessons.id'], name=op.f('fk_concepts_lesson_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_concepts')),
    schema='domain'
    )
    op.create_table('exercises',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('lesson_id', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('page', sa.Integer(), nullable=False),
    sa.Column('number', sa.Text(), nullable=False),
    sa.Column('type', sa.Text(), nullable=False),
    sa.Column('instruction', sa.Text(), nullable=False),
    sa.Column('instruction_en', sa.Text(), nullable=False),
    sa.Column('example', sa.Text(), nullable=True),
    sa.Column('example_en', sa.Text(), nullable=True),
    sa.Column('word_bank', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.ForeignKeyConstraint(['lesson_id'], ['domain.lessons.id'], name=op.f('fk_exercises_lesson_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_exercises')),
    schema='domain'
    )
    op.create_table('words',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('lesson_id', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('es', sa.Text(), nullable=False),
    sa.Column('en', sa.Text(), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.ForeignKeyConstraint(['lesson_id'], ['domain.lessons.id'], name=op.f('fk_words_lesson_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_words')),
    schema='domain'
    )
    op.create_table('learner_words',
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('word_id', sa.Text(), nullable=False),
    sa.Column('first_exercise_id', sa.Integer(), nullable=False),
    sa.Column('first_met_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_met_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('times_met', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['first_exercise_id'], ['app.practice_exercises.id'], name=op.f('fk_learner_words_first_exercise_id')),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_learner_words_learner_id')),
    sa.ForeignKeyConstraint(['word_id'], ['domain.words.id'], name=op.f('fk_learner_words_word_id')),
    sa.PrimaryKeyConstraint('learner_id', 'word_id', name=op.f('pk_learner_words')),
    schema='app'
    )
    op.create_table('mastery',
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('concept_id', sa.Text(), nullable=False),
    sa.Column('p_known', sa.Double(), nullable=False),
    sa.Column('n_obs', sa.Integer(), nullable=False),
    sa.Column('n_correct', sa.Integer(), nullable=False),
    sa.Column('n_exercises', sa.Integer(), nullable=False),
    sa.Column('mastered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('review_step', sa.Integer(), nullable=True),
    sa.Column('review_due', sa.Date(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['concept_id'], ['domain.concepts.id'], name=op.f('fk_mastery_concept_id')),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_mastery_learner_id')),
    sa.PrimaryKeyConstraint('learner_id', 'concept_id', name=op.f('pk_mastery')),
    schema='app'
    )
    op.create_table('items',
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('exercise_id', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('text_en', sa.Text(), nullable=False),
    sa.Column('options', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('answers', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.ForeignKeyConstraint(['exercise_id'], ['domain.exercises.id'], name=op.f('fk_items_exercise_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_items')),
    schema='domain'
    )
    op.create_index(op.f('ix_items_exercise_id'), 'items', ['exercise_id'], unique=False, schema='domain')
    op.create_table('attempts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('exercise_id', sa.Integer(), nullable=False),
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.Text(), nullable=False),
    sa.Column('answers', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('results', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False),
    sa.Column('domain_version', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['exercise_id'], ['app.practice_exercises.id'], name=op.f('fk_attempts_exercise_id')),
    sa.ForeignKeyConstraint(['item_id'], ['domain.items.id'], name=op.f('fk_attempts_item_id')),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_attempts_learner_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_attempts')),
    sa.UniqueConstraint('exercise_id', 'item_id', name=op.f('uq_attempts_exercise_id_item_id')),
    schema='app'
    )
    op.create_index(op.f('ix_attempts_learner_id_item_id'), 'attempts', ['learner_id', 'item_id'], unique=False, schema='app')
    op.create_table('practice_lines',
    sa.Column('exercise_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['exercise_id'], ['app.practice_exercises.id'], name=op.f('fk_practice_lines_exercise_id')),
    sa.ForeignKeyConstraint(['item_id'], ['domain.items.id'], name=op.f('fk_practice_lines_item_id')),
    sa.PrimaryKeyConstraint('exercise_id', 'position', name=op.f('pk_practice_lines')),
    schema='app'
    )
    op.create_table('item_targets',
    sa.Column('item_id', sa.Text(), nullable=False),
    sa.Column('gap', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('concept_id', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['concept_id'], ['domain.concepts.id'], name=op.f('fk_item_targets_concept_id')),
    sa.ForeignKeyConstraint(['item_id'], ['domain.items.id'], name=op.f('fk_item_targets_item_id')),
    sa.PrimaryKeyConstraint('item_id', 'gap', 'position', name=op.f('pk_item_targets')),
    schema='domain'
    )
    op.create_index(op.f('ix_item_targets_concept_id'), 'item_targets', ['concept_id'], unique=False, schema='domain')
    op.create_table('item_words',
    sa.Column('item_id', sa.Text(), nullable=False),
    sa.Column('word_id', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['item_id'], ['domain.items.id'], name=op.f('fk_item_words_item_id')),
    sa.ForeignKeyConstraint(['word_id'], ['domain.words.id'], name=op.f('fk_item_words_word_id')),
    sa.PrimaryKeyConstraint('item_id', 'word_id', name=op.f('pk_item_words')),
    schema='domain'
    )
    op.create_index(op.f('ix_item_words_word_id'), 'item_words', ['word_id'], unique=False, schema='domain')
    op.create_table('evidence',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('attempt_id', sa.Uuid(), nullable=False),
    sa.Column('learner_id', sa.Integer(), nullable=False),
    sa.Column('concept_id', sa.Text(), nullable=False),
    sa.Column('gap', sa.Integer(), nullable=False),
    sa.Column('correct', sa.Boolean(), nullable=False),
    sa.Column('guess', sa.Double(), nullable=False),
    sa.Column('p_before', sa.Double(), nullable=False),
    sa.Column('p_after', sa.Double(), nullable=False),
    sa.Column('params_version', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['attempt_id'], ['app.attempts.id'], name=op.f('fk_evidence_attempt_id')),
    sa.ForeignKeyConstraint(['concept_id'], ['domain.concepts.id'], name=op.f('fk_evidence_concept_id')),
    sa.ForeignKeyConstraint(['learner_id'], ['app.learners.id'], name=op.f('fk_evidence_learner_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_evidence')),
    sa.UniqueConstraint('attempt_id', 'gap', name=op.f('uq_evidence_attempt_id_gap')),
    schema='app'
    )
    op.create_index(op.f('ix_evidence_learner_id_concept_id'), 'evidence', ['learner_id', 'concept_id'], unique=False, schema='app')


def downgrade() -> None:
    op.drop_index(op.f('ix_evidence_learner_id_concept_id'), table_name='evidence', schema='app')
    op.drop_table('evidence', schema='app')
    op.drop_index(op.f('ix_item_words_word_id'), table_name='item_words', schema='domain')
    op.drop_table('item_words', schema='domain')
    op.drop_index(op.f('ix_item_targets_concept_id'), table_name='item_targets', schema='domain')
    op.drop_table('item_targets', schema='domain')
    op.drop_table('practice_lines', schema='app')
    op.drop_index(op.f('ix_attempts_learner_id_item_id'), table_name='attempts', schema='app')
    op.drop_table('attempts', schema='app')
    op.drop_index(op.f('ix_items_exercise_id'), table_name='items', schema='domain')
    op.drop_table('items', schema='domain')
    op.drop_table('mastery', schema='app')
    op.drop_table('learner_words', schema='app')
    op.drop_table('words', schema='domain')
    op.drop_table('exercises', schema='domain')
    op.drop_table('concepts', schema='domain')
    op.drop_table('lessons', schema='domain')
    op.drop_index('uq_practice_exercises_open', table_name='practice_exercises', schema='app', postgresql_where=sa.text('finished_at IS NULL'))
    op.drop_index(op.f('ix_practice_exercises_learner_id_id'), table_name='practice_exercises', schema='app')
    op.drop_table('practice_exercises', schema='app')
    op.drop_index(op.f('ix_login_sessions_learner_id'), table_name='login_sessions', schema='app')
    op.drop_table('login_sessions', schema='app')
    op.drop_table('books', schema='domain')
    op.drop_table('learners', schema='app')
    op.execute("DROP SCHEMA app")
    op.execute("DROP SCHEMA domain")
