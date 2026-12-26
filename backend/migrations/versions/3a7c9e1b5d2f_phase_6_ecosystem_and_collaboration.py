"""phase 6 ecosystem and collaboration

Revision ID: 3a7c9e1b5d2f
Revises: 2cb6ccca2db0
Create Date: 2026-12-26 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '3a7c9e1b5d2f'
down_revision = '2cb6ccca2db0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'broadcast_participants',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('broadcast_id', sa.String(length=36), nullable=False),
        sa.Column('person_id', sa.String(length=36), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('evidence_segment_id', sa.String(length=36), nullable=True),
        sa.Column('source_id', sa.String(length=36), nullable=True),
        sa.Column('verification_status', sa.String(length=20), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('model_run_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            'evidence_segment_id IS NOT NULL OR source_id IS NOT NULL',
            name='ck_participant_has_evidence',
        ),
        sa.ForeignKeyConstraint(['broadcast_id'], ['broadcasts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['person_id'], ['entities.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['evidence_segment_id'], ['transcript_segments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['data_sources.id']),
        sa.ForeignKeyConstraint(['model_run_id'], ['model_runs.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('broadcast_id', 'person_id', 'role', name='uq_broadcast_participant_role'),
    )
    op.create_index('ix_broadcast_participants_person', 'broadcast_participants', ['person_id'], unique=False)
    op.create_index('ix_broadcast_participants_broadcast', 'broadcast_participants', ['broadcast_id'], unique=False)

    op.create_table(
        'person_expertise',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('person_id', sa.String(length=36), nullable=False),
        sa.Column('topic_id', sa.String(length=36), nullable=True),
        sa.Column('keyword', sa.String(length=160), nullable=True),
        sa.Column('evidence_segment_id', sa.String(length=36), nullable=True),
        sa.Column('source_id', sa.String(length=36), nullable=True),
        sa.Column('verification_status', sa.String(length=20), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "topic_id IS NOT NULL OR (keyword IS NOT NULL AND keyword <> '')",
            name='ck_expertise_has_topic_or_keyword',
        ),
        sa.CheckConstraint(
            'evidence_segment_id IS NOT NULL OR source_id IS NOT NULL',
            name='ck_expertise_has_evidence',
        ),
        sa.ForeignKeyConstraint(['person_id'], ['entities.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id']),
        sa.ForeignKeyConstraint(['evidence_segment_id'], ['transcript_segments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['data_sources.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_person_expertise_person', 'person_expertise', ['person_id'], unique=False)
    op.create_index('ix_person_expertise_topic', 'person_expertise', ['topic_id'], unique=False)

    op.create_table(
        'entity_relationships',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('source_entity_id', sa.String(length=36), nullable=False),
        sa.Column('target_entity_id', sa.String(length=36), nullable=False),
        sa.Column('relationship_type', sa.String(length=60), nullable=False),
        sa.Column('evidence_broadcast_id', sa.String(length=36), nullable=True),
        sa.Column('evidence_segment_id', sa.String(length=36), nullable=True),
        sa.Column('source_id', sa.String(length=36), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('valid_from', sa.Date(), nullable=True),
        sa.Column('valid_to', sa.Date(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('verification_status', sa.String(length=20), nullable=False),
        sa.Column('method', sa.String(length=40), nullable=False),
        sa.Column('model_run_id', sa.String(length=36), nullable=True),
        sa.Column('created_by', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('source_entity_id <> target_entity_id', name='ck_relationship_distinct_entities'),
        sa.CheckConstraint(
            'evidence_broadcast_id IS NOT NULL OR evidence_segment_id IS NOT NULL OR source_id IS NOT NULL',
            name='ck_relationship_has_evidence',
        ),
        sa.ForeignKeyConstraint(['source_entity_id'], ['entities.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['target_entity_id'], ['entities.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['evidence_broadcast_id'], ['broadcasts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['evidence_segment_id'], ['transcript_segments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['data_sources.id']),
        sa.ForeignKeyConstraint(['model_run_id'], ['model_runs.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_entity_relationships_source', 'entity_relationships', ['source_entity_id'], unique=False)
    op.create_index('ix_entity_relationships_target', 'entity_relationships', ['target_entity_id'], unique=False)
    op.create_index('ix_entity_relationships_type', 'entity_relationships', ['relationship_type'], unique=False)

    op.create_table(
        'collaboration_recommendations',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('recommendation_type', sa.String(length=30), nullable=False),
        sa.Column('source_station_id', sa.String(length=36), nullable=True),
        sa.Column('target_station_id', sa.String(length=36), nullable=True),
        sa.Column('target_entity_id', sa.String(length=36), nullable=True),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('score', sa.Float(), nullable=False),
        sa.Column('score_breakdown', sa.JSON(), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=False),
        sa.Column('algorithm_version', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('generated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reviewed_by', sa.String(length=36), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(recommendation_type = 'station_org' AND source_station_id IS NOT NULL AND target_station_id IS NULL AND target_entity_id IS NOT NULL) OR "
            "(recommendation_type = 'station_station' AND source_station_id IS NOT NULL AND target_station_id IS NOT NULL AND target_entity_id IS NULL) OR "
            "(recommendation_type IN ('expert_station', 'brand_station') AND source_station_id IS NULL AND target_station_id IS NOT NULL AND target_entity_id IS NOT NULL)",
            name='ck_recommendation_target_shape',
        ),
        sa.ForeignKeyConstraint(['source_station_id'], ['stations.id']),
        sa.ForeignKeyConstraint(['target_station_id'], ['stations.id']),
        sa.ForeignKeyConstraint(['target_entity_id'], ['entities.id']),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_collaboration_recommendations_status', 'collaboration_recommendations', ['status'], unique=False)
    op.create_index('ix_recommendations_status_type', 'collaboration_recommendations', ['status', 'recommendation_type'], unique=False)
    op.create_index('ix_recommendations_source_station', 'collaboration_recommendations', ['source_station_id'], unique=False)
    op.create_index('ix_recommendations_target_station', 'collaboration_recommendations', ['target_station_id'], unique=False)
    op.create_index('ix_recommendations_target_entity', 'collaboration_recommendations', ['target_entity_id'], unique=False)

    op.create_table(
        'recommendation_evidence',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('recommendation_id', sa.String(length=36), nullable=False),
        sa.Column('broadcast_id', sa.String(length=36), nullable=True),
        sa.Column('transcript_segment_id', sa.String(length=36), nullable=True),
        sa.Column('entity_id', sa.String(length=36), nullable=True),
        sa.Column('evidence_type', sa.String(length=40), nullable=False),
        sa.Column('weight', sa.Float(), nullable=False),
        sa.Column('note', sa.String(length=600), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            'broadcast_id IS NOT NULL OR transcript_segment_id IS NOT NULL OR entity_id IS NOT NULL',
            name='ck_recommendation_evidence_ref',
        ),
        sa.ForeignKeyConstraint(['recommendation_id'], ['collaboration_recommendations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['broadcast_id'], ['broadcasts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['transcript_segment_id'], ['transcript_segments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['entity_id'], ['entities.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_recommendation_evidence_recommendation', 'recommendation_evidence', ['recommendation_id'], unique=False)

    op.create_table(
        'collaborations',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('collaboration_type', sa.String(length=30), nullable=False),
        sa.Column('station_id', sa.String(length=36), nullable=False),
        sa.Column('partner_station_id', sa.String(length=36), nullable=True),
        sa.Column('partner_entity_id', sa.String(length=36), nullable=True),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('started_at', sa.Date(), nullable=True),
        sa.Column('ended_at', sa.Date(), nullable=True),
        sa.Column('source_id', sa.String(length=36), nullable=True),
        sa.Column('evidence_url', sa.String(length=500), nullable=True),
        sa.Column('verification_status', sa.String(length=20), nullable=False),
        sa.Column('created_by', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            '(partner_station_id IS NOT NULL AND partner_entity_id IS NULL) OR '
            '(partner_station_id IS NULL AND partner_entity_id IS NOT NULL)',
            name='ck_collaboration_one_partner',
        ),
        sa.ForeignKeyConstraint(['station_id'], ['stations.id']),
        sa.ForeignKeyConstraint(['partner_station_id'], ['stations.id']),
        sa.ForeignKeyConstraint(['partner_entity_id'], ['entities.id']),
        sa.ForeignKeyConstraint(['source_id'], ['data_sources.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_collaborations_status', 'collaborations', ['status'], unique=False)
    op.create_index('ix_collaborations_station_status', 'collaborations', ['station_id', 'status'], unique=False)
    op.create_index('ix_collaborations_partner_station', 'collaborations', ['partner_station_id'], unique=False)
    op.create_index('ix_collaborations_partner_entity', 'collaborations', ['partner_entity_id'], unique=False)


def downgrade():
    op.drop_index('ix_collaborations_partner_entity', table_name='collaborations')
    op.drop_index('ix_collaborations_partner_station', table_name='collaborations')
    op.drop_index('ix_collaborations_station_status', table_name='collaborations')
    op.drop_index('ix_collaborations_status', table_name='collaborations')
    op.drop_table('collaborations')

    op.drop_index('ix_recommendation_evidence_recommendation', table_name='recommendation_evidence')
    op.drop_table('recommendation_evidence')

    op.drop_index('ix_recommendations_target_entity', table_name='collaboration_recommendations')
    op.drop_index('ix_recommendations_target_station', table_name='collaboration_recommendations')
    op.drop_index('ix_recommendations_source_station', table_name='collaboration_recommendations')
    op.drop_index('ix_recommendations_status_type', table_name='collaboration_recommendations')
    op.drop_index('ix_collaboration_recommendations_status', table_name='collaboration_recommendations')
    op.drop_table('collaboration_recommendations')

    op.drop_index('ix_entity_relationships_type', table_name='entity_relationships')
    op.drop_index('ix_entity_relationships_target', table_name='entity_relationships')
    op.drop_index('ix_entity_relationships_source', table_name='entity_relationships')
    op.drop_table('entity_relationships')

    op.drop_index('ix_person_expertise_topic', table_name='person_expertise')
    op.drop_index('ix_person_expertise_person', table_name='person_expertise')
    op.drop_table('person_expertise')

    op.drop_index('ix_broadcast_participants_broadcast', table_name='broadcast_participants')
    op.drop_index('ix_broadcast_participants_person', table_name='broadcast_participants')
    op.drop_table('broadcast_participants')
