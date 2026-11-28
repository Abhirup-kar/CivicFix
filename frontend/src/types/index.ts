export type IssueCategory =
  | "pothole"
  | "garbage"
  | "streetlight"
  | "waterlogging"
  | "footpath"
  | "other";

export type IssueStatus =
  | "submitted"
  | "verified"
  | "assigned"
  | "in_progress"
  | "resolved"
  | "closed"
  | "rejected"
  | "merged"
  | "reopened";

export type UserRole = "citizen" | "moderator" | "department_staff" | "admin";

export interface DemoAccount {
  auth_subject: string;
  display_name: string;
  email: string;
  role: UserRole;
  tenant_slug: string;
  department_code: string | null;
  mfa_verified: boolean;
}

export interface AuthUser {
  id: string;
  auth_subject: string;
  display_name: string;
  role: UserRole;
  tenant_id: string;
  tenant_slug: string;
  tenant_name: string;
  department_id: string | null;
  mfa_verified: boolean;
}

export interface MediaItem {
  id: string;
  kind: "report_photo" | "resolution_evidence";
  review_state: "quarantined" | "sanitized" | "approved" | "redacted" | "rejected";
  width: number;
  height: number;
  url: string;
  thumb_url: string | null;
  redaction_boxes: RedactionBox[] | null;
  created_at: string;
}

export interface RedactionBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface IssueEventItem {
  id: string;
  actor_role: string;
  event_type: string;
  old_status: string | null;
  new_status: string | null;
  reason: string | null;
  metadata_json: Record<string, unknown> | null;
  created_at: string;
}

export interface MergedIntoSummary {
  canonical_id: string;
  canonical_reference_code: string;
  canonical_status: IssueStatus;
  canonical_visibility: string;
}

export interface IssueRecord {
  id: string;
  reference_code: string;
  category: IssueCategory;
  status: IssueStatus;
  visibility: "private" | "public" | "hidden";
  description: string;
  original_language: string;
  landmark: string | null;
  pole_number: string | null;
  observed_at: string;
  lat?: number;
  lon?: number;
  gps_accuracy_m?: number | null;
  public_lat: number | null;
  public_lon: number | null;
  public_consent?: boolean;
  ward_id: string | null;
  ward_name: string | null;
  ward_ambiguous?: boolean;
  department_id: string | null;
  department_name: string | null;
  assignee_id?: string | null;
  assignee_name?: string | null;
  due_date?: string | null;
  corroboration_count: number;
  follower_count: number;
  priority_score: number;
  severity?: number;
  exposure?: number;
  priority_override?: number | null;
  priority_override_reason?: string | null;
  ai_suggestion?: Record<string, unknown> | null;
  reopen_requested?: boolean;
  reopen_request_reason?: string | null;
  merged_into?: MergedIntoSummary | null;
  version?: number;
  is_following?: boolean;
  media: MediaItem[];
  events: IssueEventItem[];
  duplicate_candidates?: DuplicateCandidate[];
  created_at: string;
  updated_at: string;
  verified_at: string | null;
  resolved_at: string | null;
  closed_at: string | null;
}

export interface DuplicateCandidate {
  issue_id: string;
  reference_code: string;
  category: IssueCategory;
  status: IssueStatus;
  summary: string;
  public_lat: number | null;
  public_lon: number | null;
  distance_band: string;
  distance_m: number | null;
  score: number;
  suggested: boolean;
  why_shown: string[];
}

export interface HeatmapCell {
  ward_id: string;
  ward_code: string;
  ward_name: string;
  geojson: { type: "Polygon"; coordinates: number[][][] };
  count: number | null;
  suppressed: boolean;
}

export interface NotificationItem {
  id: string;
  issue_id: string;
  title: string;
  body: string;
  channel: string;
  read_at: string | null;
  created_at: string;
}

export interface NotificationPreference {
  in_app_enabled: boolean;
  push_enabled: boolean;
  email_enabled: boolean;
  push_token: string | null;
}

export interface StaffMetrics {
  open_count: number;
  awaiting_review_count: number;
  in_progress_count: number;
  resolved_7d_count: number;
  unresolved_count: number;
  total_unique_count: number;
  closed_cohort_denominator: number;
  verification_denominator: number;
  median_verification_hours: number | null;
  median_resolution_hours: number | null;
  p90_resolution_hours: number | null;
  reopened_percentage: number;
  duplicate_merges_count: number;
  median_backlog_age_hours: number | null;
  ward_coverage: {
    ward_id: string;
    ward_code: string;
    ward_name: string;
    total_unique: number;
    open_count: number;
    resolved_count: number;
  }[];
}

export interface DepartmentItem {
  id: string;
  code: string;
  name: string;
  default_categories: string[];
  active: boolean;
}

export interface WardItem {
  id: string;
  code: string;
  name: string;
  source: string;
  version: string;
  active: boolean;
}

export interface StaffAssignee {
  id: string;
  display_name: string;
  role: UserRole;
  department_id: string | null;
}

export interface AISuggestion {
  status: "suggested" | "manual_review_required";
  abstained: boolean;
  recommended_category: IssueCategory | null;
  suggestions: { category: string; confidence: number; box: number[] }[];
  model_version: string;
  latency_ms: number;
}
