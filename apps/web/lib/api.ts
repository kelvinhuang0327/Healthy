import { requestErrorText, type ErrorDetail } from "./api-text.ts";

// The values the API wrote into one of its English sentences. See api-text.ts.
export type TextParams = Record<string, string | number | null>;

export type Account = {
  id: string;
  normalized_email: string;
  status: string;
  created_at: string;
};

export type SessionSummary = {
  id: string;
  account: Account;
  expires_at: string;
};

export type Person = {
  id: string;
  owner_account_id: string;
  display_name: string;
  relationship: string;
  height_cm: number | null;
  is_default: boolean;
  created_at: string;
  updated_at: string;
};

export type Registration = {
  account: Account;
  default_person: Person;
  session: SessionSummary;
};

export type HealthMetric = {
  id: string;
  person_id: string;
  recorded_at: string;
  systolic_bp_mm_hg: number | null;
  diastolic_bp_mm_hg: number | null;
  heart_rate_bpm: number | null;
  steps: number | null;
  weight_kg: number | null;
  blood_glucose_mg_dl: number | null;
  sleep_hours: number | null;
  note: string | null;
  source_type: "manual" | "external_csv" | string;
  created_at: string;
};

export type HealthMetricInput = Pick<
  HealthMetric,
  | "recorded_at"
  | "systolic_bp_mm_hg"
  | "diastolic_bp_mm_hg"
  | "heart_rate_bpm"
  | "steps"
  | "weight_kg"
  | "blood_glucose_mg_dl"
  | "sleep_hours"
  | "note"
>;

export type ExternalMetricCsvImportSummary = {
  source_type: "external_csv";
  total_rows: number;
  imported_count: number;
  duplicate_count: number;
  voided_skipped_count: number;
};

export type AppleHealthImportSummary = {
  imported: boolean;
  new_count: number;
  duplicate_count: number;
  skipped_count: number;
  ignored_record_count: number;
  kinds: {
    kind: string;
    day_count: number;
    first_date: string | null;
    last_date: string | null;
    new_count: number;
    duplicate_count: number;
    skipped: { reason: string; count: number }[];
  }[];
};

export type HealthAnalyticsPoint = {
  observed_at: string;
  value: number;
  source_type: "manual" | "external_csv" | "report";
  source_id: string;
  source_name: string | null;
};

export type HealthAnalyticsSeries = {
  points: number;
  first_value: number | null;
  last_value: number | null;
  median_value: number | null;
  min_value: number | null;
  max_value: number | null;
  change_percent: number | null;
  slope_per_day: number | null;
  direction: "up" | "down" | "stable" | "unclear" | "insufficient_data" | "no_data";
  series: HealthAnalyticsPoint[];
};

export type HealthAnalyticsMetric = HealthAnalyticsSeries & {
  metric: string;
  label: string;
  unit: string;
  chart: string;
};

export type HealthAnalyticsLabTrend = HealthAnalyticsSeries & {
  code: string;
  label: string;
  unit: string | null;
  other_units: (string | null)[];
};

export type HealthAnalytics = {
  period_days: number;
  trend_method: "theil_sen";
  summaries: HealthAnalyticsMetric[];
  lab_trends: HealthAnalyticsLabTrend[];
};

export type HealthScoreComponent = {
  kind: "cardiovascular" | "metabolic" | "activity" | "weight" | "overall";
  label: string;
  points: number;
  penalty: number;
  evidence_ids: string[];
  rationale: string;
  rationale_params: Record<string, number | null>;
};

export type HealthScoreCoverage = {
  evaluated_inputs: string[];
  missing_inputs: string[];
  unsupported_sources: string[];
};

export type HealthScore = {
  score: number;
  status: "stable" | "monitor" | "attention" | "insufficient_data";
  rule_version: string;
  anchor_at: string | null;
  data_points: number;
  components: HealthScoreComponent[];
  coverage: HealthScoreCoverage;
  limitations: string;
};

export type RiskAlert = {
  rule_code: string;
  risk_type: string;
  severity: "medium" | "high";
  status: "active";
  evidence: {
    source_kind: "health_metric" | "lab_report";
    source_id: string;
    person_id: string;
    observed_at: string;
    observation_id: string | null;
    report_id: string | null;
    report_source_name: string | null;
  };
};

export type RiskAlerts = {
  active_count: number;
  alerts: RiskAlert[];
};

export type ActionRecommendation = {
  recommendation_code: string;
  source_rule_code: string;
  source_risk_type: string;
  source_severity: "medium" | "high";
  title: string;
  rationale: string;
  suggested_action: string;
  matching_alert_count: number;
  rule_version: string;
  limitations: string;
  evidence: RiskAlert["evidence"];
};

export type ActionRecommendations = {
  recommendations: ActionRecommendation[];
};

export type SymptomLog = {
  id: string;
  person_id: string;
  symptom: string;
  occurred_at: string;
  severity: number;
  duration_minutes: number | null;
  estimated_start_date: string | null;
  estimated_duration_days: number | null;
  note: string | null;
  created_at: string;
};

export type SymptomLogInput = Pick<
  SymptomLog,
  | "symptom"
  | "occurred_at"
  | "severity"
  | "duration_minutes"
  | "estimated_start_date"
  | "estimated_duration_days"
  | "note"
>;

export type HealthAction = {
  id: string;
  person_id: string;
  title: string;
  description: string | null;
  due_at: string | null;
  origin_type: "manual" | "action_recommendation";
  recommendation_code: string | null;
  recommendation_rule_version: string | null;
  source_rule_code: string | null;
  source_evidence_kind: "health_metric" | "lab_report" | null;
  source_evidence_id: string | null;
  source_observation_id: string | null;
  source_report_id: string | null;
  source_evidence_observed_at: string | null;
  status: "todo" | "done";
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type HealthActionReminder = {
  id: string;
  action_id: string;
  timezone_name: string;
  local_time: string;
  email_enabled: boolean;
  snoozed_until: string | null;
  last_acknowledged_local_date: string | null;
  created_at: string;
  updated_at: string;
};

export type NotificationCapabilities = {
  email_available: boolean;
};

export type DueHealthActionReminder = {
  reminder_id: string;
  action_id: string;
  action_title: string;
  action_origin_type: "manual" | "action_recommendation";
  timezone_name: string;
  local_time: string;
  local_date: string;
  snoozed_until: string | null;
  last_acknowledged_local_date: string | null;
};

export type ActionRecommendationAcceptance = {
  action: HealthAction;
  created: boolean;
};

export type HealthActionOutcome = {
  id: string;
  action_id: string;
  note: string;
  observed_at: string;
  created_at: string;
};

export type DailyAttentionItem = {
  kind: string;
  title: string;
  rationale: string;
  evidence_ids: string[];
  confidence: "low" | "medium" | "high";
  limitations: string;
  rule_version: string;
  rationale_code: string;
  rationale_params: TextParams;
};

export type InsightEvidence = {
  source_kind: "metric" | "symptom" | "report_observation";
  source_record_id: string;
  occurred_at: string;
  role: string | null;
  report_id: string | null;
  report_source_name: string | null;
};

export type Insight = {
  id: string;
  insight_type: "metric_change" | "symptom_pattern" | "report_observation_update";
  headline: string;
  observed_at: string;
  evidence: InsightEvidence[];
  headline_params: TextParams;
};

export type AssistantToday = {
  generated_at: string;
  lookback_days: number;
  latest_metric: HealthMetric | null;
  recent_symptoms: SymptomLog[];
  open_or_recent_actions: HealthAction[];
  recent_outcomes: HealthActionOutcome[];
  daily_attention: DailyAttentionItem[];
  insights: Insight[];
};

export type HealthHistoryKind =
  | "symptom"
  | "metric"
  | "report_observation"
  | "action_outcome";

export type HealthHistoryItem = {
  id: string;
  kind: HealthHistoryKind;
  occurred_at: string;
  title: string;
  primary_value: string | null;
  unit: string | null;
  detail: string | null;
  source: {
    type: HealthHistoryKind;
    id: string;
    report_id: string | null;
    report_source_name: string | null;
  };
  text_params: TextParams;
};

function csrfToken(): string {
  const row = document.cookie
    .split("; ")
    .find((cookie) => cookie.startsWith("healthy_csrf="));
  return row ? decodeURIComponent(row.slice("healthy_csrf=".length)) : "";
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// A message for the person, such as one about a field they filled in.
export class InputError extends Error {}

// What to show when something failed. Browser errors such as a lost connection are in
// English, so they are replaced by the caller's own sentence.
export function errorText(reason: unknown, fallback: string): string {
  return reason instanceof ApiError || reason instanceof InputError ? reason.message : fallback;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = csrfToken();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    method,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: ErrorDetail } | null;
    const message = requestErrorText(
      response.status,
      response.headers.get("X-Healthy-Error-Code"),
      body?.detail,
    );
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export type HealthReportObservation = {
  id: string;
  report_id: string;
  person_id: string;
  code: string;
  display_name: string;
  value_numeric: number | null;
  value_text: string | null;
  unit: string | null;
  reference_range: string | null;
  observed_at: string;
  created_at: string;
};

export type HealthReportSummary = {
  id: string;
  person_id: string;
  schema_version: string;
  source_name: string;
  reported_at: string;
  canonical_sha256: string;
  status: "pending" | "confirmed";
  created_at: string;
  confirmed_at: string | null;
  voided_at: string | null;
};

export type HealthReportDetail = {
  id: string;
  person_id: string;
  schema_version: string;
  source_name: string;
  reported_at: string;
  canonical_sha256: string;
  status: "pending" | "confirmed";
  created_at: string;
  confirmed_at: string | null;
  voided_at: string | null;
  observations: HealthReportObservation[];
};

export type RecordCollection = "metrics" | "symptoms" | "reports";

export type RecordVoidState = {
  collection: RecordCollection;
  id: string;
  voided_at: string | null;
};

export type VoidedRecords = {
  metrics: (HealthMetric & { voided_at: string })[];
  symptoms: (SymptomLog & { voided_at: string })[];
  reports: HealthReportSummary[];
};

export type ReportIntakeObservation = {
  id: string;
  intake_id: string;
  ordinal: number;
  code: string;
  display_name: string;
  value_numeric: number | null;
  value_text: string | null;
  unit: string | null;
  reference_range: string | null;
  observed_at: string | null;
  parser_provenance: string;
  parser_confidence: number | null;
  created_at: string;
  updated_at: string;
};

export type ReportIntake = {
  id: string;
  person_id: string;
  source_filename: string;
  source_name: string;
  file_sha256: string;
  media_type: string;
  extraction_method: "digital_pdf" | "ocr_image" | "ocr_pdf" | "mixed_pdf";
  parser_metadata: Record<string, number | string | null>;
  status: "pending_review" | "confirmed" | "failed";
  pending_review: boolean;
  reported_at: string | null;
  error_message: string | null;
  error_code: string | null;
  error_page: number | null;
  report_id: string | null;
  report_voided_at: string | null;
  previous_intake_id: string | null;
  next_intake_id: string | null;
  created_at: string;
  updated_at: string;
  confirmed_at: string | null;
};

export type ReportIntakeDetail = ReportIntake & {
  observations: ReportIntakeObservation[];
};

export type ReportIntakeObservationEdit = {
  id?: string;
  code: string;
  display_name: string;
  value_numeric: number | null;
  value_text: string | null;
  unit: string | null;
  reference_range: string | null;
  observed_at: string | null;
};

export const api = {
  register: (payload: {
    email: string;
    password: string;
    display_name: string;
  }) =>
    request<Registration>("/accounts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: { email: string; password: string }) =>
    request<SessionSummary>("/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  logout: () =>
    request<void>("/sessions/current", {
      method: "DELETE",
    }),
  session: () => request<SessionSummary>("/session"),
  changePassword: (payload: { current_password: string; new_password: string }) =>
    request<void>("/accounts/current/password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  summaryExportUrl: (personId: string) => `/api/v1/persons/${encodeURIComponent(personId)}/summary-export`,
  persons: () => request<Person[]>("/persons"),
  notificationCapabilities: () =>
    request<NotificationCapabilities>("/notification-capabilities"),
  person: (personId: string) => request<Person>(`/persons/${personId}`),
  updatePersonHeight: (personId: string, heightCm: number | null) =>
    request<Person>(`/persons/${personId}/profile`, {
      method: "PATCH",
      body: JSON.stringify({ height_cm: heightCm }),
    }),
  createPerson: (payload: { display_name: string; relationship: string }) =>
    request<Person>("/persons", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  voidedRecords: (personId: string) =>
    request<VoidedRecords>(`/persons/${personId}/voided-records`),
  voidRecord: (personId: string, collection: RecordCollection, recordId: string) =>
    request<RecordVoidState>(
      `/persons/${personId}/${collection}/${recordId}/void`,
      { method: "POST" },
    ),
  restoreRecord: (personId: string, collection: RecordCollection, recordId: string) =>
    request<RecordVoidState>(
      `/persons/${personId}/${collection}/${recordId}/restore`,
      { method: "POST" },
    ),
  healthMetrics: (personId: string) =>
    request<HealthMetric[]>(`/persons/${personId}/metrics`),
  updateHealthMetric: (
    personId: string,
    metricId: string,
    payload: HealthMetricInput,
  ) =>
    request<HealthMetric>(`/persons/${personId}/metrics/${metricId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  healthScore: (personId: string) =>
    request<HealthScore>(`/persons/${personId}/health-score`),
  riskAlerts: (personId: string) =>
    request<RiskAlerts>(`/persons/${personId}/risk-alerts`),
  actionRecommendations: (personId: string) =>
    request<ActionRecommendations>(`/persons/${personId}/action-recommendations`),
  acceptActionRecommendation: (
    personId: string,
    recommendationCode: string,
    payload: {
      rule_version: string;
      source_kind: "health_metric" | "lab_report";
      source_id: string;
      observation_id: string | null;
      report_id: string | null;
      observed_at: string;
    },
  ) =>
    request<ActionRecommendationAcceptance>(
      `/persons/${personId}/action-recommendations/${recommendationCode}/accept`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),
  createHealthMetric: (
    personId: string,
    payload: HealthMetricInput,
  ) =>
    request<HealthMetric>(`/persons/${personId}/metrics`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  importMetricCsv: (personId: string, csvPayload: string | Blob) =>
    request<ExternalMetricCsvImportSummary>(
      `/persons/${personId}/metrics/imports/csv`,
      {
        method: "POST",
        headers: {
          "Content-Type": "text/csv",
        },
        body: csvPayload,
      },
    ),
  // The preview writes nothing. The same file is then sent again to import it.
  importAppleHealth: (personId: string, file: File, confirmed: boolean) =>
    request<AppleHealthImportSummary>(
      `/persons/${personId}/metrics/imports/apple-health${confirmed ? "" : "/preview"}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      },
    ),
  symptomLogs: (personId: string) =>
    request<SymptomLog[]>(`/persons/${personId}/symptoms`),
  symptomLog: (personId: string, symptomId: string) =>
    request<SymptomLog>(`/persons/${personId}/symptoms/${symptomId}`),
  updateSymptomLog: (
    personId: string,
    symptomId: string,
    payload: SymptomLogInput,
  ) =>
    request<SymptomLog>(`/persons/${personId}/symptoms/${symptomId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  createSymptomLog: (
    personId: string,
    payload: SymptomLogInput,
  ) =>
    request<SymptomLog>(`/persons/${personId}/symptoms`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  healthActions: (personId: string) =>
    request<HealthAction[]>(`/persons/${personId}/actions`),
  healthAction: (personId: string, actionId: string) =>
    request<HealthAction>(`/persons/${personId}/actions/${actionId}`),
  createHealthAction: (
    personId: string,
    payload: {
      title: string;
      description: string | null;
      due_at: string | null;
    },
  ) =>
    request<HealthAction>(`/persons/${personId}/actions`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  completeHealthAction: (personId: string, actionId: string) =>
    request<HealthAction>(
      `/persons/${personId}/actions/${actionId}/complete`,
      { method: "POST" },
    ),
  healthActionReminder: (personId: string, actionId: string) =>
    request<HealthActionReminder>(
      `/persons/${personId}/actions/${actionId}/reminder`,
    ),
  upsertHealthActionReminder: (
    personId: string,
    actionId: string,
    payload: { timezone_name: string; local_time: string },
  ) =>
    request<HealthActionReminder>(
      `/persons/${personId}/actions/${actionId}/reminder`,
      { method: "PUT", body: JSON.stringify(payload) },
    ),
  setHealthActionEmailNotification: (
    personId: string,
    actionId: string,
    enabled: boolean,
  ) =>
    request<HealthActionReminder>(
      `/persons/${personId}/actions/${actionId}/reminder/channels/email`,
      { method: "PUT", body: JSON.stringify({ enabled }) },
    ),
  deleteHealthActionReminder: (personId: string, actionId: string) =>
    request<void>(
      `/persons/${personId}/actions/${actionId}/reminder`,
      { method: "DELETE" },
    ),
  acknowledgeHealthActionReminder: (personId: string, actionId: string) =>
    request<HealthActionReminder>(
      `/persons/${personId}/actions/${actionId}/reminder/acknowledge`,
      { method: "POST" },
    ),
  snoozeHealthActionReminder: (
    personId: string,
    actionId: string,
    until: string,
  ) =>
    request<HealthActionReminder>(
      `/persons/${personId}/actions/${actionId}/reminder/snooze`,
      { method: "POST", body: JSON.stringify({ until }) },
    ),
  dueHealthActionReminders: (personId: string) =>
    request<DueHealthActionReminder[]>(`/persons/${personId}/reminders/due`),
  createHealthActionOutcome: (
    personId: string,
    actionId: string,
    payload: { note: string; observed_at: string },
  ) =>
    request<HealthActionOutcome>(
      `/persons/${personId}/actions/${actionId}/outcomes`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  importReport: (personId: string, payload: unknown) =>
    request<HealthReportDetail>(`/persons/${personId}/reports`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  healthReports: (personId: string) =>
    request<HealthReportSummary[]>(`/persons/${personId}/reports`),
  healthReport: (personId: string, reportId: string) =>
    request<HealthReportDetail>(`/persons/${personId}/reports/${reportId}`),
  confirmReport: (personId: string, reportId: string) =>
    request<HealthReportDetail>(
      `/persons/${personId}/reports/${reportId}/confirm`,
      { method: "POST" },
    ),
  reportIntakes: (personId: string) =>
    request<ReportIntake[]>(`/persons/${personId}/report-intakes`),
  reportIntake: (personId: string, intakeId: string) =>
    request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}`,
    ),
  createReportIntake: (personId: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<ReportIntakeDetail>(`/persons/${personId}/report-intakes`, {
      method: "POST",
      body: form,
    });
  },
  retryReportIntake: (personId: string, intakeId: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}/retry`,
      { method: "POST", body: form },
    );
  },
  updateReportIntake: (
    personId: string,
    intakeId: string,
    payload: {
      source_name?: string;
      reported_at?: string;
      observations?: ReportIntakeObservationEdit[];
    },
  ) =>
    request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    ),
  confirmReportIntake: (personId: string, intakeId: string) =>
    request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}/confirm`,
      { method: "POST" },
    ),
  reviewReportAgain: (personId: string, intakeId: string) =>
    request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}/re-review`,
      { method: "POST" },
    ),
  abandonReportReReview: (personId: string, intakeId: string) =>
    request<ReportIntakeDetail>(
      `/persons/${personId}/report-intakes/${intakeId}/abandon`,
      { method: "POST" },
    ),
  assistantToday: (personId: string) =>
    request<AssistantToday>(`/persons/${personId}/assistant/today`),
  healthHistory: (personId: string) =>
    request<HealthHistoryItem[]>(`/persons/${personId}/history`),
  healthAnalytics: (personId: string, days = 90) =>
    request<HealthAnalytics>(`/persons/${personId}/analytics?days=${days}`),
};
