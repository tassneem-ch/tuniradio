export type Role = 'admin' | 'researcher' | 'user';

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  created_at?: string;
  last_login_at?: string;
}

export interface StationClaim {
  id: string;
  field_name: string;
  value: unknown;
  origin: string;
  verification_status: string;
  confidence: number | null;
  source_id: string;
  source_url: string | null;
  checked_at: string | null;
}

export interface Station {
  id: string;
  slug: string;
  name: string;
  name_ar: string | null;
  name_fr: string | null;
  station_type: string;
  country_code: string;
  website_url: string | null;
  description: string | null;
  headquarters: string | null;
  status: string;
  last_verified_at: string | null;
  aliases: string[];
  region_codes: string[];
  languages: string[];
  claims_count: number;
  claims?: StationClaim[];
}

export interface JobEvent {
  from_status: string | null;
  to_status: string;
  attempt: number;
  message: string | null;
  created_at: string | null;
}

export interface Job {
  id: string;
  job_type: string;
  audio_id: string;
  broadcast_id: string;
  status: string;
  progress_pct: number;
  attempts: number;
  max_attempts: number;
  blocked_reason: string | null;
  error_code: string | null;
  error_message: string | null;
  failure_class: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  events?: JobEvent[];
}

export interface AnalysisTopic {
  id: string;
  slug: string;
  name_en: string;
  name_ar: string | null;
  name_fr: string | null;
  score: number;
  method: string;
  verification_status: string;
  evidence_segment_ids?: string[];
}

export interface BroadcastAnalysis {
  topics: AnalysisTopic[];
  keywords: { keyword: string; score: number; method: string }[];
  summaries: { type: string; content: { text?: string; points?: { text: string; start_ms: number; end_ms: number }[] }; method: string; is_ai_generated: boolean; verification_status: string }[];
  languages: { language_code: string; share: number; method: string }[];
  entities: { id: string; canonical_name: string; entity_type: string; verification_status: string; mention_count: number; segments: string[] }[];
}

export interface Topic {
  id: string;
  slug: string;
  name_en: string;
  name_ar: string | null;
  name_fr: string | null;
  broadcast_count: number;
}

export interface EntitySummary {
  id: string;
  canonical_name: string;
  entity_type: string;
  name_ar: string | null;
  name_fr: string | null;
  website_url: string | null;
  description: string | null;
  verification_status: string;
  mention_count: number;
}

export interface Broadcast {
  id: string;
  station_id: string;
  station_slug: string | null;
  station_name: string | null;
  title: string;
  description: string | null;
  broadcast_date: string | null;
  broadcast_time: string | null;
  timezone: string;
  visibility: string;
  created_by: string;
  created_at: string | null;
  has_transcript: boolean;
  transcript_id: string | null;
  language_code: string | null;
  duration_ms: number | null;
  audio?: {
    id: string;
    original_filename: string;
    mime_type: string;
    size_bytes: number;
    duration_ms: number | null;
  };
  source_note?: string | null;
  full_text?: string | null;
  segments?: TranscriptSegment[];
  analysis?: BroadcastAnalysis;
}

export interface TranscriptSegment {
  id: string;
  seq: number;
  start_ms: number;
  end_ms: number;
  text: string;
  speaker_label: string | null;
  language_code: string | null;
  confidence: number | null;
}

export interface Overview {
  totals: {
    stations: number;
    processed_broadcasts: number;
    audio_duration_ms: number;
    broadcasts_with_transcripts: number;
  };
  usage: {
    jobs_today: number;
    daily_job_limit: number;
    storage_bytes: number;
    storage_limit_bytes: number;
  };
  recent_jobs: Job[];
  recent_broadcasts: Broadcast[];
  topics: { slug: string; name: string; count: number }[];
  organizations: { id: string; name: string; count: number }[];
  phase_note: string;
}

export interface LoginResponse {
  user: User;
  csrf_token: string;
}

export const EVIDENCE_DISCLAIMER =
  'Rule-based suggestion generated from public broadcast evidence. It is not a confirmed collaboration, and reviewing or accepting it does not create a partnership record.';

export const EXPERTISE_RULE =
  'Only people with verified expertise backed by interview participation (guest, interviewee or expert) or a registered public source are listed. Incidental mentions never qualify.';

export const CO_MENTION_NOTE =
  'Co-mentions are deterministic auto-extractions: entities appearing in the same accessible broadcast transcript. They do not imply any relationship or endorsement.';

export interface StationBrief {
  id: string;
  slug: string;
  name: string;
  station_type: string;
  country_code: string;
  status: string;
}

export interface EntityBrief {
  id: string;
  canonical_name: string;
  name_ar: string | null;
  name_fr: string | null;
  entity_type: string;
  verification_status: string;
}

export interface Source {
  id: string;
  name: string;
  source_type: string;
  url: string | null;
  country_codes: string[] | null;
  categories: string[] | null;
  access_method: string | null;
  license_terms: string | null;
  reliability_notes: string | null;
  is_active: boolean;
}

export interface RecommendationEvidence {
  id: string;
  broadcast_id: string | null;
  broadcast_title: string | null;
  transcript_segment_id: string | null;
  entity_id: string | null;
  evidence_type: string;
  weight: number;
  note: string | null;
}

export interface ScoreBreakdown {
  total?: number;
  components?: Record<string, number>;
  weights?: Record<string, number>;
  topic_slugs?: string[];
  topic_labels?: string[];
  shared_topics?: { slug: string; name_en: string }[];
  expertise?: { topic?: string | null; keyword?: string | null }[];
  [key: string]: unknown;
}

export interface Recommendation {
  id: string;
  recommendation_type: string;
  title: string;
  score: number;
  score_breakdown: ScoreBreakdown;
  rationale: string;
  algorithm_version: string;
  status: 'suggested' | 'reviewed' | 'accepted' | 'dismissed' | string;
  source_station: StationBrief | null;
  target_station: StationBrief | null;
  target_entity: EntityBrief | null;
  generated_at: string | null;
  expires_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  evidence: RecommendationEvidence[];
  disclaimer: string;
  workflow_note?: string;
}

export interface Collaboration {
  id: string;
  collaboration_type: string;
  title: string;
  description: string | null;
  status: string;
  station: StationBrief | null;
  partner_station: StationBrief | null;
  partner_entity: EntityBrief | null;
  started_at: string | null;
  ended_at: string | null;
  source_id: string | null;
  evidence_url: string | null;
  verification_status: string;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ExpertiseEvidence {
  type: string;
  broadcast_id?: string | null;
  broadcast_title?: string | null;
  segment_id?: string | null;
  segment_text?: string | null;
  source_id?: string | null;
  source_name?: string | null;
  source_url?: string | null;
  [key: string]: unknown;
}

export interface Expertise {
  id: string;
  person_id: string;
  topic: { id: string; slug: string; name_en: string } | null;
  keyword: string | null;
  verification_status: string;
  confidence: number | null;
  created_at: string | null;
  evidence: ExpertiseEvidence;
}

export interface Expert {
  id: string;
  canonical_name: string;
  name_ar: string | null;
  name_fr: string | null;
  entity_type: string;
  verification_status: string;
  aliases?: { alias: string; language_code?: string | null }[];
  expertise: Expertise[];
}

export interface EntityRelationship {
  id: string;
  relationship_type: string;
  source_entity: EntityBrief | null;
  target_entity: EntityBrief | null;
  description: string | null;
  valid_from: string | null;
  valid_to: string | null;
  confidence: number | null;
  verification_status: string;
  method: string;
  source_id: string | null;
  source_name: string | null;
  evidence_broadcast_id: string | null;
  evidence_broadcast_title: string | null;
  evidence_segment_id: string | null;
  created_by: string | null;
  created_at: string | null;
  direction?: string;
}

export interface EntityDetail {
  id: string;
  canonical_name: string;
  entity_type: string;
  name_ar: string | null;
  name_fr: string | null;
  country_code: string | null;
  website_url: string | null;
  description: string | null;
  verification_status: string;
  aliases: { alias: string; language_code: string | null }[];
  mentions: {
    broadcast_id: string;
    broadcast_title: string;
    visibility: string;
    segment_id: string | null;
    surface_text: string | null;
    verification_status: string;
  }[];
  topics: { id: string; slug: string; name_en: string; broadcast_count: number }[];
  co_mentioned_entities: {
    id: string;
    canonical_name: string;
    entity_type: string;
    verification_status: string;
    shared_broadcasts: number;
    co_mentions: number;
  }[];
  co_mention_method: string;
  expertise: Expertise[];
  expertise_rule: string;
  relationships: EntityRelationship[];
  collaborations: Collaboration[];
  recommendations: Recommendation[];
}

export interface GraphNode {
  id: string;
  type: string;
  label: string;
  [key: string]: unknown;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
  id?: string;
  label: string;
  method?: string;
  status?: string;
  verification_status?: string;
  [key: string]: unknown;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  method: string;
  note: string;
}
