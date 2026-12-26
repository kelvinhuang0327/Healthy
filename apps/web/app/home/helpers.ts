import type {
  ActionRecommendation,
  HealthAction,
  HealthMetric,
  RiskAlert,
  SymptomLog,
} from "../../lib/api";

export function sortMetrics(rows: HealthMetric[]): HealthMetric[] {
  return [...rows].sort(
    (left, right) =>
      new Date(right.recorded_at).getTime() - new Date(left.recorded_at).getTime() ||
      new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
  );
}

export function sortSymptoms(rows: SymptomLog[]): SymptomLog[] {
  return [...rows].sort(
    (left, right) =>
      new Date(right.occurred_at).getTime() - new Date(left.occurred_at).getTime() ||
      new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
  );
}

export function compareRiskAlerts(left: RiskAlert, right: RiskAlert): number {
  const severityRank = { high: 0, medium: 1 } as const;
  const severityDifference =
    severityRank[left.severity] - severityRank[right.severity];
  if (severityDifference !== 0) {
    return severityDifference;
  }

  const observedAtDifference =
    new Date(right.evidence.observed_at).getTime() -
    new Date(left.evidence.observed_at).getTime();
  if (observedAtDifference !== 0) {
    return observedAtDifference;
  }

  if (left.rule_code !== right.rule_code) {
    return left.rule_code < right.rule_code ? -1 : 1;
  }
  if (left.evidence.source_id !== right.evidence.source_id) {
    return left.evidence.source_id < right.evidence.source_id ? -1 : 1;
  }
  return 0;
}

export function recommendationIdentityKey(recommendation: ActionRecommendation): string {
  return JSON.stringify([
    recommendation.evidence.person_id,
    recommendation.recommendation_code,
    recommendation.rule_version,
    recommendation.evidence.source_kind,
    recommendation.evidence.source_id,
    recommendation.evidence.observation_id,
    recommendation.evidence.report_id,
  ]);
}

export function acceptedActionIdentityKey(action: HealthAction): string | null {
  if (
    action.origin_type !== "action_recommendation" ||
    action.recommendation_code === null ||
    action.recommendation_rule_version === null ||
    action.source_evidence_kind === null ||
    action.source_evidence_id === null
  ) {
    return null;
  }
  return JSON.stringify([
    action.person_id,
    action.recommendation_code,
    action.recommendation_rule_version,
    action.source_evidence_kind,
    action.source_evidence_id,
    action.source_observation_id,
    action.source_report_id,
  ]);
}
