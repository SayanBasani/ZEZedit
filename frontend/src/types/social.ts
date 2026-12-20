export interface SocialPlatformSpecs {
  max_duration_seconds: number;
  aspect_ratios: string[];
  max_file_size_mb: number;
  recommended_codecs: string;
  rate_limits: string;
  requirements: string[];
}

export interface SocialPlatformInfo {
  platform: 'youtube' | 'instagram' | 'facebook' | string;
  name: string;
  description: string;
  icon: string;
  supported: boolean;
  direct_api_supported: boolean;
  manual_fallback_supported: boolean;
  manual_upload_url: string;
  specs: SocialPlatformSpecs;
  is_connected: boolean;
  connected_count?: number;
  connected_account_name?: string | null;
  connected_account_id?: string | null;
  oauth_configured?: boolean;
  missing_config_fields?: string[];
  redirect_uri?: string;
}

export interface PlatformConfigStatus {
  platform: string;
  configured: boolean;
  encryption_ready: boolean;
  missing_fields: string[];
  redirect_uri: string;
  client_id_configured?: boolean;
  client_secret_configured?: boolean;
  required_scopes?: string[];
  redirect_uri_consistent?: boolean;
  callback_route_available?: boolean;
}

export interface SocialConfigStatusResponse {
  social_publishing_enabled: boolean;
  encryption_ready: boolean;
  encryption_key_present?: boolean;
  encryption_key_valid?: boolean;
  platforms: PlatformConfigStatus[];
}

export interface YouTubePreflightResponse {
  feature_flag_enabled: boolean;
  encryption_key_present: boolean;
  encryption_key_valid: boolean;
  google_client_id_present: boolean;
  google_client_secret_present: boolean;
  redirect_uri: string;
  redirect_uri_consistent: boolean;
  required_scopes: string[];
  callback_route_available: boolean;
  status: 'ready' | 'blocked' | 'disabled';
  blocking_reasons: string[];
}

export interface MediaCompatibilityResult {
  export_id: string;
  compatible: boolean;
  platform: string;
  duration_seconds?: number | null;
  width?: number | null;
  height?: number | null;
  aspect_ratio?: string | null;
  file_size_bytes?: number | null;
  container_format?: string | null;
  video_codec?: string | null;
  audio_codec?: string | null;
  issues: string[];
  warnings: string[];
}

export interface PlatformPreflightResponse {
  platform: string;
  status: 'ready' | 'action_required' | 'blocked' | 'not_configured' | 'unknown';
  feature_flag_enabled: boolean;
  encryption_key_present: boolean;
  encryption_key_valid: boolean;
  app_credentials_present: boolean;
  client_id_present: boolean;
  client_secret_present: boolean;
  platform_enabled: boolean;
  configuration_source?: string | null;
  redirect_uri: string;
  redirect_uri_consistent: boolean;
  required_scopes: string[];
  callback_route_available: boolean;
  public_delivery_url_ready: boolean;
  public_delivery_url?: string | null;
  connected_accounts_count: number;
  eligible_accounts_count: number;
  ineligible_accounts_count: number;
  accounts_readiness_summary?: string | null;
  blocking_reasons: string[];
  actionable_guidance: string[];
  media_compatibility?: MediaCompatibilityResult | null;
}

export interface SocialAccountConnectRequest {
  platform: string;
  account_name: string;
  access_token: string;
  refresh_token?: string;
  account_id?: string;
  user_label?: string;
  account_type?: string;
  scopes?: string[];
  expires_in_seconds?: number;
  metadata?: Record<string, unknown>;
}

export interface SocialAccountUpdateRequest {
  user_label?: string;
}

export interface SocialAccountResponse {
  id: string;
  platform: string;
  account_name: string;
  user_label?: string | null;
  account_id?: string | null;
  account_type?: string | null;
  scopes?: string[];
  has_refresh_token: boolean;
  token_expires_at?: string | null;
  is_expired: boolean;
  requires_reconnection?: boolean;
  connection_status?: string;
  status_reason?: string | null;
  suggested_action?: string | null;
  eligible_for_publishing?: boolean;
  eligibility_status?: string;
  eligibility_reason?: string | null;
  authorized_at?: string | null;
  last_validated_at?: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface OAuthStartRequest {
  platform: 'youtube' | 'instagram' | 'facebook';
  redirect_uri?: string;
}

export interface OAuthStartResponse {
  session_id: string;
  platform: string;
  authorization_url: string;
  redirect_uri: string;
  scopes: string[];
  expires_at: string;
}

export interface DiscoveredAccountItem {
  account_id: string;
  account_name: string;
  account_type: string;
  eligible: boolean;
  eligibility_reason?: string | null;
  thumbnail_url?: string | null;
  granted_scopes: string[];
  metadata: Record<string, unknown>;
}

export interface OAuthSessionStatusResponse {
  session_id: string;
  platform: string;
  status: string;
  discovered_accounts: DiscoveredAccountItem[];
  connected_account_ids: string[];
  error_code?: string | null;
  error_message?: string | null;
  expires_at: string;
}

export interface OAuthFinalizeRequest {
  selected_account_ids: string[];
  labels?: Record<string, string>;
}

export interface OAuthFinalizeResponse {
  session_id: string;
  platform: string;
  connected_accounts: SocialAccountResponse[];
}

export interface TroubleshootingItem {
  code: string;
  title: string;
  platforms: string[];
  cause: string;
  resolution: string;
}

export type DestinationPreferenceMode =
  | 'all_eligible_connected_accounts'
  | 'remember_last_selected';

export interface DestinationPreferencesResponse {
  preference_mode: DestinationPreferenceMode;
  last_selected_account_ids: string[];
  updated_at?: string | null;
}

export interface DestinationNotice {
  account_id: string;
  account_name: string;
  platform: string;
  reason: string;
}

export interface DestinationSessionResponse {
  preference_mode: DestinationPreferenceMode;
  accounts: SocialAccountResponse[];
  default_selected_account_ids: string[];
  eligible_count: number;
  ineligible_count: number;
  notices: DestinationNotice[];
}

export interface DestinationSelectionValidationRequest {
  project_id: string;
  export_id: string;
  selected_account_ids: string[];
  preference_mode?: DestinationPreferenceMode;
  idempotency_key?: string;
}

export interface DestinationAccountValidationResult {
  account_id: string;
  platform: string;
  account_name: string;
  user_label?: string | null;
  connection_status: string;
  eligible: boolean;
  eligibility_status: string;
  reason?: string | null;
}

export interface DestinationSelectionValidationResponse {
  valid: boolean;
  project_id: string;
  export_id: string;
  preference_mode: DestinationPreferenceMode;
  idempotency_key?: string | null;
  total_selected: number;
  eligible_count: number;
  ineligible_count: number;
  results: DestinationAccountValidationResult[];
}

export type MetadataReviewStatus = 'passed' | 'warning' | 'needs_review' | 'blocked';

export interface TagCandidateDetail {
  text: string;
  category: string;
  source: string;
  relevance_score: number;
  confidence: 'high' | 'medium' | 'low' | 'uncertain';
  reason: string;
  is_spelling_variant: boolean;
  included: boolean;
}

export interface MetadataQualityIndicators {
  content_grounding: number;
  entity_accuracy: number;
  title_relevance: number;
  description_factuality: number;
  tag_relevance: number;
  language_consistency: number;
  parent_confidence: number;
  api_validity: number;
  overall_score: number;
  missing_context: string[];
  notes: string[];
  disclaimer: string;
}

export interface ClipEvidenceBundle {
  export_id: string;
  project_id: string;
  media_asset_id: string;
  candidate_id?: string | null;
  clip_start_time: number;
  clip_end_time: number;
  duration_seconds: number;
  aspect_ratio: string;
  export_title: string;
  candidate_title?: string | null;
  candidate_description?: string | null;
  highlight_reason?: string | null;
  language?: string | null;
  spoken_language?: string | null;
  spoken_language_confidence?: 'high' | 'medium' | 'low' | 'uncertain';
  is_short?: boolean;
  project_name?: string | null;
  parent_relationship_status?: 'verified' | 'user_confirmed' | 'unknown' | 'unavailable';
  parent_video_title?: string | null;
  parent_video_url?: string | null;
  parent_topic_terms?: string[];
  parent_relationship_reason?: string | null;
  transcript_segments: Array<{ start_time: number; end_time: number; text: string }>;
  scene_descriptions: Array<{ timestamp: number; category?: string; description: string }>;
  detected_entities: string[];
  thumbnail_ref?: string | null;
  missing_evidence: string[];
  evidence_summary?: string | null;
}

export interface PublishingMetadataFormState {
  title: string;
  description: string;
  caption?: string;
  tags: string[];
  hashtags: string[];
  pinnedComment?: string;
  privacyStatus: string;
  audience: string;
  accessibilityDescription?: string;
}

export interface MetadataVariant {
  variant_id: string;
  style_label: string;
  metadata: Record<string, any>;
}

export interface RiskReviewIssue {
  issue_id?: string;
  rule_id?: string;
  code: string;
  category?: string;
  severity: MetadataReviewStatus;
  status?: MetadataReviewStatus;
  platform?: 'youtube' | 'instagram' | 'facebook' | null;
  affected_field?: string | null;
  matched_text?: string | null;
  evidence_reference?: string | null;
  message: string;
  short_explanation?: string;
  reason?: string;
  suggestion?: string | null;
  suggested_remediation?: string | null;
  suggested_replacement?: string | null;
  confidence?: 'high' | 'medium' | 'low' | 'uncertain';
  human_review_recommended?: boolean;
  is_uncertain_risk: boolean;
  rule_source_type?:
    | 'technical_requirement'
    | 'published_policy'
    | 'advisory_best_practice'
    | 'internal_heuristic';
  source_url?: string | null;
  verified_date?: string | null;
}

export interface MetadataValidationResult {
  status: MetadataReviewStatus;
  status_explanation?: string;
  is_valid: boolean;
  character_counts: Record<string, number>;
  character_limits: Record<string, number>;
  warnings: string[];
  errors: string[];
  risk_issues: RiskReviewIssue[];
  warning_count?: number;
  needs_review_count?: number;
  blocked_count?: number;
  policy_config_version?: string;
  metadata_hash?: string;
  evidence_hash?: string;
  review_cache_key?: string;
  review_mode?: string;
  cached?: boolean;
  reviewed_at?: string | null;
  acknowledged_by_user?: boolean;
  acknowledged_at?: string | null;
  acknowledged_metadata_hash?: string | null;
  disclaimer: string;
}

export interface PlatformReviewContract {
  platform: 'youtube' | 'instagram' | 'facebook';
  review_exists: boolean;
  status: MetadataReviewStatus;
  reviewed_metadata_hash: string;
  current_metadata_hash: string;
  reviewed_evidence_hash: string;
  current_evidence_hash: string;
  is_stale: boolean;
  unresolved_warnings_count: number;
  needs_review_count: number;
  has_blocking_issues: boolean;
  user_acknowledged: boolean;
  acknowledgement_valid: boolean;
  blocking_reasons: string[];
  disclaimer: string;
}

export interface ExportReviewContractResponse {
  export_id: string;
  project_id: string;
  overall_status: MetadataReviewStatus;
  any_blocked: boolean;
  any_needs_review: boolean;
  any_stale: boolean;
  platforms: PlatformReviewContract[];
  disclaimer: string;
}

export interface SocialMetadataDraftResponse {
  id: string;
  project_id: string;
  export_id: string;
  platform: 'youtube' | 'instagram' | 'facebook';
  recommended: Record<string, any>;
  alternatives: MetadataVariant[];
  current: Record<string, any>;
  active_variant_id: string;
  is_user_edited: boolean;
  provider_name?: string | null;
  model_name?: string | null;
  generation_mode: string;
  generation_latency_ms?: number | null;
  locked_fields?: string[];
  quality_indicators?: MetadataQualityIndicators | null;
  tag_details?: TagCandidateDetail[];
  evidence: ClipEvidenceBundle;
  validation: MetadataValidationResult;
  grounding_summary?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SocialPublishRequest {
  project_id: string;
  export_id: string;
  platform: string;
  account_id?: string;
  title?: string;
  caption?: string;
  tags?: string[];
  privacy_status?: string;
  is_test_mode?: boolean;
  allow_reupload?: boolean;
}

export interface SocialPublishResponse {
  publication_id: string;
  export_id: string;
  project_id: string;
  platform: string;
  external_post_id?: string | null;
  post_url?: string | null;
  status: string;
  error_message?: string | null;
  published_at: string;
}

export interface ManualFallbackDataRequest {
  project_id: string;
  export_id: string;
  platform: string;
  custom_title?: string;
  custom_caption?: string;
}

export interface ManualFallbackDataResponse {
  export_id: string;
  project_id: string;
  platform: string;
  download_url: string;
  title: string;
  caption: string;
  hashtags: string[];
  hashtags_text: string;
  manual_upload_url: string;
  upload_guidance: string[];
}

export interface SocialPublicationRecord {
  id: string;
  export_id: string;
  project_id: string;
  platform: string;
  external_post_id?: string | null;
  post_url?: string | null;
  title?: string | null;
  caption?: string | null;
  status: string;
  error_message?: string | null;
  published_at: string;
  metadata: Record<string, unknown>;
}

export type PublishJobStatus =
  | 'queued'
  | 'validating'
  | 'uploading'
  | 'processing'
  | 'publishing'
  | 'scheduled'
  | 'published'
  | 'failed'
  | 'cancelled'
  | 'requires_user_action'
  | 'outcome_unknown';

export type RemoteProcessingStatus =
  | 'not_submitted'
  | 'processing'
  | 'processed'
  | 'processing_failed'
  | 'unknown'
  | 'not_applicable';

export type RemotePublicationStatus =
  | 'not_published'
  | 'scheduled'
  | 'published'
  | 'rejected'
  | 'deleted'
  | 'unknown';

export type VisibilityStatus =
  | 'private'
  | 'unlisted'
  | 'public'
  | 'restricted'
  | 'unknown';

export interface MultiPublishSubmitRequest {
  project_id: string;
  export_id: string;
  selected_account_ids: string[];
  idempotency_key: string;
  confirmed_by_user: boolean;
  privacy_settings?: Record<string, string>;
  acknowledged_warnings?: boolean;
  is_test_upload?: boolean;
  allow_reupload?: boolean;
  publish_at?: string;
}

export interface PublishJobResponse {
  id: string;
  request_id: string;
  account_id: string;
  account_name?: string | null;
  user_label?: string | null;
  platform: string;
  project_id: string;
  export_id: string;
  privacy_status: string;
  status: PublishJobStatus;
  current_stage: string;
  upload_bytes_sent: number;
  upload_total_bytes: number;
  upload_progress_pct?: number | null;
  remote_session_id?: string | null;
  remote_media_id?: string | null;
  remote_publication_id?: string | null;
  published_url?: string | null;
  retry_count: number;
  retry_strategy?: string | null;
  error_category?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  metadata_snapshot: Record<string, any>;
  review_snapshot: Record<string, any>;
  can_retry: boolean;
  can_cancel: boolean;
  can_reconcile: boolean;
  manual_fallback_recommended: boolean;
  sha256?: string | null;
  remote_processing_status?: RemoteProcessingStatus;
  remote_publication_status?: RemotePublicationStatus;
  visibility_status?: VisibilityStatus;
  last_synced_at?: string | null;
  sync_error?: string | null;
  publish_at?: string | null;
  next_retry_at?: string | null;
  retry_reason?: string | null;
  quota_reset_required?: boolean;
  requires_reconciliation?: boolean;
  api_operation?: string | null;
  observed_remote_privacy?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface PublishRequestResponse {
  id: string;
  project_id: string;
  export_id: string;
  idempotency_key: string;
  selected_account_ids: string[];
  overall_status: PublishJobStatus;
  confirmed_by_user: boolean;
  confirmed_at: string;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
  jobs: PublishJobResponse[];
}

export interface JobSyncResponse {
  job: PublishJobResponse;
  synced: boolean;
  message: string;
}

export interface RequestSyncResponse {
  request: PublishRequestResponse;
  synced_count: number;
  failed_count: number;
  message: string;
}

// =============================================================================
// Stage 8B: Platform Configuration Center Types
// =============================================================================

export interface PlatformCredentialSaveRequest {
  client_id: string;
  client_secret?: string;
  is_enabled?: boolean;
}

export interface PlatformToggleRequest {
  is_enabled: boolean;
}

export interface PlatformConfigSummary {
  platform: string;
  name: string;
  client_id?: string | null;
  has_secret: boolean;
  is_enabled: boolean;
  config_source: 'database' | 'imported_env' | 'environment' | 'none';
  last_validated_at?: string | null;
  validation_status: 'valid' | 'invalid' | 'not_validated';
  validation_error?: string | null;
  dependent_accounts_count: number;
  redirect_uri: string;
  required_scopes: string[];
  updated_at?: string | null;
}

export interface ConfigurationCenterStatusResponse {
  social_publishing_enabled: boolean;
  encryption_key_status: 'valid' | 'missing' | 'invalid';
  encryption_key_present: boolean;
  encryption_key_valid: boolean;
  platforms: PlatformConfigSummary[];
  has_env_credentials: boolean;
  env_platforms_available: string[];
  callback_url_match: boolean;
  overall_status: 'ready' | 'partially_configured' | 'missing_credentials' | 'disabled' | 'blocked';
  required_actions: string[];
}

export interface EnvImportRequest {
  overwrite?: boolean;
}

export interface EnvImportConflictItem {
  platform: string;
  existing_source: string;
  env_client_id: string;
}

export interface EnvImportResultResponse {
  imported_platforms: string[];
  conflicts: EnvImportConflictItem[];
  skipped_platforms: string[];
  message: string;
}

export interface PlatformValidationResponse {
  platform: string;
  status: 'valid' | 'invalid';
  message: string;
  checks: Record<string, boolean>;
  last_validated_at: string;
}

export interface PlatformRemovalImpactResponse {
  platform: string;
  affected_accounts_count: number;
  warning_message: string;
  can_remove: boolean;
}

export interface SetupGuideStep {
  step_number: number;
  title: string;
  instructions: string;
  target_field?: string | null;
  copyable_value?: string | null;
}

export interface SetupGuideSection {
  platform: string;
  title: string;
  portal_name: string;
  portal_url: string;
  steps: SetupGuideStep[];
  redirect_uri: string;
  scopes: string[];
  common_errors: Array<{ error: string; solution: string }>;
}

export type DuplicateMatchType = 'exact_file_match' | 'similar_content';

export interface DuplicateMatchItem {
  publication_id: string;
  export_id: string;
  platform: string;
  account_id?: string | null;
  account_name?: string | null;
  published_at?: string | null;
  status: string;
  title?: string | null;
  remote_id?: string | null;
  post_url?: string | null;
  match_type: DuplicateMatchType;
  match_reason: string;
}

export interface DuplicateCheckResponse {
  has_duplicates: boolean;
  export_id: string;
  file_sha256?: string | null;
  matches: DuplicateMatchItem[];
  exact_matches: DuplicateMatchItem[];
  similar_matches: DuplicateMatchItem[];
}

// =============================================================================
// Stage 8 Part C Phase 2: Publishing History, Management & Recovery Types
// =============================================================================

export interface PublishingHistoryItemResponse {
  id: string;
  request_id?: string | null;
  export_id: string;
  project_id: string;
  export_title?: string | null;
  export_filename?: string | null;
  export_duration_seconds?: number | null;
  export_file_size_bytes?: number | null;
  export_created_at?: string | null;
  platform: string;
  account_id?: string | null;
  account_name?: string | null;
  user_label?: string | null;
  privacy_status: string;
  status: string;
  current_stage: string;
  upload_bytes_sent: number;
  upload_total_bytes: number;
  upload_progress_pct?: number | null;
  remote_session_id?: string | null;
  remote_media_id?: string | null;
  remote_publication_id?: string | null;
  published_url?: string | null;
  remote_processing_status: RemoteProcessingStatus;
  remote_publication_status: RemotePublicationStatus;
  visibility_status: VisibilityStatus;
  last_synced_at?: string | null;
  sync_error?: string | null;
  retry_count: number;
  retry_strategy?: string | null;
  can_retry: boolean;
  can_reconcile: boolean;
  can_cancel: boolean;
  error_category?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  is_intentional_reupload: boolean;
  published_at?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface PublishingHistoryListResponse {
  items: PublishingHistoryItemResponse[];
  total_count: number;
  limit: number;
  offset: number;
}

export interface RetryEligibilityResponse {
  job_id: string;
  eligible: boolean;
  status: string;
  retry_strategy?: string | null;
  reason: string;
  recommended_action: string;
}

export interface AuditLifecycleEvent {
  stage: string;
  status: string;
  timestamp: string;
  message: string;
}

export interface PublishingJobDetailResponse {
  job: PublishingHistoryItemResponse;
  export: Record<string, any>;
  account?: Record<string, any> | null;
  request?: Record<string, any> | null;
  previous_attempts: PublishingHistoryItemResponse[];
  retry_eligibility: RetryEligibilityResponse;
  audit_lifecycle: AuditLifecycleEvent[];
}

export type BulkScheduleMode = 'immediate' | 'sequential' | 'custom';

export interface BulkScheduleItemInput {
  project_id: string;
  export_id: string;
  account_id: string;
  platform: 'youtube' | 'facebook' | 'instagram';
  privacy_status: 'private' | 'unlisted' | 'public';
  metadata: Record<string, any>;
  custom_scheduled_at?: string;
  fold?: 0 | 1;
}

export interface BulkBatchCreateRequest {
  name: string;
  idempotency_key: string;
  schedule_mode: BulkScheduleMode;
  interval_minutes?: number;
  timezone: string;
  start_at?: string;
  start_fold?: 0 | 1;
  upload_strategy?: 'local_queue' | 'youtube_native_publish_at';
  confirmed_by_user: boolean;
  items: BulkScheduleItemInput[];
}

export interface BulkItemEligibility {
  export_id: string;
  account_id: string;
  platform: string;
  eligible: boolean;
  reason_code?: string | null;
  reason_message?: string | null;
}

export interface BulkBatchValidateResponse {
  all_eligible: boolean;
  items: BulkItemEligibility[];
}

export interface ScheduledPublicationResponse {
  id: string;
  batch_id: string;
  owner_key: string;
  project_id: string;
  export_id: string;
  account_id: string;
  account_name?: string | null;
  export_title?: string | null;
  platform: string;
  order_index: number;
  schedule_mode: string;
  scheduled_at_utc: string;
  timezone: string;
  privacy_status: string;
  metadata_snapshot: Record<string, any>;
  status: string;
  attempt_count: number;
  publish_request_id?: string | null;
  publish_job_id?: string | null;
  bytes_uploaded?: number;
  total_bytes?: number;
  progress_percent?: number | null;
  upload_stage?: string | null;
  remote_media_id?: string | null;
  published_url?: string | null;
  last_error_code?: string | null;
  last_error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface PublicationBatchResponse {
  id: string;
  owner_key: string;
  name: string;
  idempotency_key: string;
  schedule_mode: string;
  interval_minutes?: number | null;
  timezone: string;
  start_at_utc?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  jobs: ScheduledPublicationResponse[];
}

