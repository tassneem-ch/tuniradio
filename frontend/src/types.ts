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
