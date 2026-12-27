import type {
  ActionRecommendation,
  DailyAttentionItem,
  HealthHistoryItem,
  HealthScoreComponent,
  Insight,
  Person,
  ReportIntake,
  TextParams,
} from "./api";
import { formatDateTime, formatNumber, metricReadings, unitLabel } from "./format.ts";
import { strings } from "./strings.ts";

// The API writes its sentences in English and sends a code and the values beside
// them. These functions word the sentence from the code. Anything they do not know,
// such as a new rule or a missing value, is shown as the API wrote it.

const api = strings.api;

const SCORE_RULE_VERSION = "deterministic-health-score-v1";
const RECOMMENDATION_RULE_VERSION = "risk-action-recommendations-v1";
const ATTENTION_RULE_VERSION = "assistant-today-v1";

function lookUp<T>(table: Record<string, T>, code: string | null | undefined): T | undefined {
  return code != null && Object.hasOwn(table, code) ? table[code] : undefined;
}

// Reads the values a sentence needs. A missing or unexpected one gives up on the
// translation, so a sentence never shows a gap.
class MissingValue extends Error {}

function reader(params: TextParams | undefined) {
  function read(name: string): string | number | null {
    const value = params?.[name];
    if (value === undefined) {
      throw new MissingValue(name);
    }
    return value;
  }
  return {
    text(name: string): string {
      const value = read(name);
      if (typeof value !== "string" || !value) {
        throw new MissingValue(name);
      }
      return value;
    },
    number(name: string): string {
      const value = read(name);
      if (typeof value !== "number") {
        throw new MissingValue(name);
      }
      return formatNumber(value);
    },
    // An average that has no readings behind it is null.
    average(name: string, unit: string | null): string {
      if (read(name) === null) {
        return api.notAvailable;
      }
      return unit ? `${this.number(name)} ${unitLabel(unit)}` : this.number(name);
    },
    nullable: read,
  };
}

function orOriginal(original: string, translate: () => string | undefined): string {
  try {
    return translate() || original;
  } catch (reason) {
    if (reason instanceof MissingValue) {
      return original;
    }
    throw reason;
  }
}

export function codeLabel(table: Record<string, string>, code: string): string {
  return lookUp(table, code) ?? code;
}

// "Name (relationship)" in a list of people to choose from.
export function personOption(person: Pick<Person, "display_name" | "relationship">): string {
  return `${person.display_name}（${codeLabel(strings.people.relationships, person.relationship)}）`;
}

export function scoreComponentText(
  component: HealthScoreComponent,
  ruleVersion: string,
): { label: string; rationale: string } {
  const reasons = api.scoreReasons;
  const values = reader(component.rationale_params);
  return {
    label: lookUp(strings.score.components, component.kind) ?? component.label,
    rationale: orOriginal(component.rationale, () => {
      if (ruleVersion !== SCORE_RULE_VERSION) {
        return undefined;
      }
      switch (component.kind) {
        case "cardiovascular":
          return reasons.cardiovascular(
            values.average("avg_systolic", "mmHg"),
            values.average("avg_diastolic", "mmHg"),
            values.number("rule_penalty"),
          );
        case "metabolic":
          return reasons.metabolic(
            values.average("avg_glucose", "mg/dL"),
            values.number("rule_penalty"),
          );
        case "activity":
          return reasons.activity(
            values.average("avg_sleep_hours", "hours"),
            values.average("avg_steps", "steps"),
            values.number("rule_penalty"),
          );
        case "weight":
          return reasons.weight(values.average("bmi", null));
        case "overall":
          return reasons.overall(
            values.number("overall_penalty"),
            values.number("active_alert_count"),
            values.number("long_term_symptom_count"),
          );
        default:
          return undefined;
      }
    }),
  };
}

export function scoreLimitations(score: { limitations: string; rule_version: string }): string {
  return score.rule_version === SCORE_RULE_VERSION ? api.scoreLimits : score.limitations;
}

export function alertName(ruleCode: string): string {
  return codeLabel(api.alerts, ruleCode);
}

export function evidenceKind(kind: string): string {
  return codeLabel(api.evidenceKinds, kind);
}

export function recommendationText(
  recommendation: ActionRecommendation,
): Pick<ActionRecommendation, "title" | "rationale" | "suggested_action" | "limitations"> {
  const known = recommendation.rule_version === RECOMMENDATION_RULE_VERSION;
  const { evidence, source_rule_code: ruleCode } = recommendation;
  return {
    title: lookUp(api.recommendationTitles, ruleCode) ?? recommendation.title,
    rationale: known
      ? api.recommendationReason(ruleCode, evidenceKind(evidence.source_kind), evidence.source_id)
      : recommendation.rationale,
    suggested_action: known ? api.recommendationAction : recommendation.suggested_action,
    limitations: known ? api.recommendationLimits : recommendation.limitations,
  };
}

// An action made from a recommendation keeps the English title it was saved with.
export function actionTitle(title: string, sourceRuleCode: string | null | undefined): string {
  const signal = lookUp(api.recommendationTitles, sourceRuleCode);
  return signal ? strings.actions.review(signal) : title;
}

export function actionDescription(action: {
  description: string | null;
  recommendation_rule_version: string | null;
}): string | null {
  return action.description !== null &&
    action.recommendation_rule_version === RECOMMENDATION_RULE_VERSION
    ? api.recommendationAction
    : action.description;
}

export function attentionText(
  item: DailyAttentionItem,
): Pick<DailyAttentionItem, "title" | "rationale" | "limitations"> {
  const known =
    item.rule_version === ATTENTION_RULE_VERSION ? lookUp(api.attention, item.kind) : undefined;
  const reasons = api.attentionReasons;
  const values = reader(item.rationale_params);
  const time = (name: string) => formatDateTime(values.text(name));
  const action = () => {
    const ruleCode = values.nullable("action_source_rule_code");
    return actionTitle(
      values.text("action_title"),
      typeof ruleCode === "string" ? ruleCode : null,
    );
  };
  return {
    title: known?.title ?? item.title,
    limitations: known?.limits ?? item.limitations,
    rationale: orOriginal(item.rationale, () => {
      switch (item.rationale_code) {
        case "nothing_recorded":
          return reasons.nothing_recorded;
        case "confirmed_observations_recorded":
          return reasons.confirmed_observations_recorded(
            values.number("lookback_days"),
            values.number("count"),
            values.text("display_name"),
            time("observed_at"),
          );
        case "symptoms_recorded":
          return reasons.symptoms_recorded(
            values.number("lookback_days"),
            values.number("count"),
            values.text("symptom"),
            time("occurred_at"),
          );
        case "no_metric_recorded":
          return reasons.no_metric_recorded(values.number("lookback_days"));
        case "actions_overdue":
          return reasons.actions_overdue(
            values.number("open_count"),
            values.number("overdue_count"),
            action(),
            time("due_at"),
          );
        case "actions_next_due":
          return reasons.actions_next_due(values.number("open_count"), action(), time("due_at"));
        case "actions_without_due_date":
          return reasons.actions_without_due_date(values.number("open_count"));
        case "outcomes_recorded":
          return reasons.outcomes_recorded(values.number("lookback_days"), values.number("count"));
        default:
          return undefined;
      }
    }),
  };
}

const insightUnits: Record<string, string> = {
  systolic_bp_mm_hg: "mmHg",
  diastolic_bp_mm_hg: "mmHg",
  heart_rate_bpm: "bpm",
  weight_kg: "kg",
  blood_glucose_mg_dl: "mg/dL",
};

export function insightHeadline(insight: Insight): string {
  const values = reader(insight.headline_params);
  return orOriginal(insight.headline, () => {
    switch (insight.insight_type) {
      case "metric_change": {
        const metric = values.text("metric");
        const name = lookUp(strings.metrics.names, metric);
        const unit = lookUp(insightUnits, metric);
        if (!name || !unit) {
          return undefined;
        }
        return api.insights.metric_change(
          name,
          `${values.text("previous_value")} ${unitLabel(unit)}`,
          `${values.text("latest_value")} ${unitLabel(unit)}`,
        );
      }
      case "symptom_pattern":
        return api.insights.symptom_pattern(values.text("symptom"), values.number("count"));
      case "report_observation_update":
        return api.insights.report_observation_update(
          values.text("display_name"),
          values.text("value"),
        );
      default:
        return undefined;
    }
  });
}

export function historyText(
  item: HealthHistoryItem,
): Pick<HealthHistoryItem, "title" | "primary_value" | "detail"> {
  const values = reader(item.text_params);
  const kinds = strings.history.kinds;
  const text = (original: string | null, translate: () => string) =>
    original === null ? null : orOriginal(original, translate);
  switch (item.kind) {
    case "metric":
      return {
        title: kinds.metric,
        primary_value: text(item.primary_value, () => {
          const number = (name: string) => {
            const value = values.nullable(name);
            return typeof value === "number" ? value : null;
          };
          return metricReadings({
            systolic_bp_mm_hg: number("systolic_bp_mm_hg"),
            diastolic_bp_mm_hg: number("diastolic_bp_mm_hg"),
            heart_rate_bpm: number("heart_rate_bpm"),
            steps: number("steps"),
            weight_kg: number("weight_kg"),
            blood_glucose_mg_dl: number("blood_glucose_mg_dl"),
            sleep_hours: number("sleep_hours"),
          })
            .map((reading) => reading.value)
            .join(" · ");
        }),
        detail: item.detail,
      };
    case "symptom":
      return {
        title: kinds.symptom,
        primary_value: item.primary_value,
        detail: text(item.detail, () => {
          const severity = values.nullable("severity");
          if (typeof severity !== "number") {
            throw new MissingValue("severity");
          }
          return [
            strings.symptoms.severityValue(severity),
            values.nullable("duration_minutes") === null
              ? null
              : strings.symptoms.minutes(values.number("duration_minutes")),
            values.nullable("note"),
          ]
            .filter(Boolean)
            .join(" · ");
        }),
      };
    case "report_observation":
      return {
        title: item.title,
        primary_value: item.primary_value,
        detail: text(item.detail, () =>
          strings.history.reference(values.text("reference_range")),
        ),
      };
    case "action_outcome":
      return {
        title: kinds.action_outcome,
        primary_value: item.primary_value,
        detail: text(item.detail, () => {
          const ruleCode = values.nullable("action_source_rule_code");
          return strings.today.outcomeAction(
            actionTitle(
              values.text("action_title"),
              typeof ruleCode === "string" ? ruleCode : null,
            ),
          );
        }),
      };
    default:
      return { title: item.title, primary_value: item.primary_value, detail: item.detail };
  }
}

export function intakeError(
  intake: Pick<ReportIntake, "error_message" | "error_code" | "error_page">,
): string {
  const known = lookUp(api.intakeErrors, intake.error_code);
  if (!known) {
    return intake.error_message ?? strings.reports.extractFailed;
  }
  return intake.error_page ? `${api.intakePage(intake.error_page)}${known}` : known;
}

const provenancePattern = /^(digital_pdf|ocr_pdf|ocr_image|mixed_pdf)(?::page-(\d+)(:image-region)?:line-(\d+))?$/;

export function provenanceText(provenance: string): string {
  if (provenance === "human_added") {
    return strings.reports.humanAdded;
  }
  const match = provenancePattern.exec(provenance);
  if (!match) {
    return provenance;
  }
  const method = codeLabel(strings.reports.methods, match[1]);
  return match[2]
    ? strings.reports.provenance(method, match[2], match[4], Boolean(match[3]))
    : method;
}

export type ErrorDetail =
  | string
  | { message?: string; code?: string; row?: number | null; field?: string | null };

// The words for a failed request: the code's own sentence, or what the API wrote.
export function requestErrorText(
  status: number,
  code: string | null,
  detail: ErrorDetail | undefined,
): string {
  const known = lookUp(api.errors, code);
  if (known) {
    return known;
  }
  if (typeof detail === "string" && detail) {
    return detail;
  }
  if (typeof detail === "object" && detail !== null) {
    const place = [
      detail.row ? api.csvRow(detail.row) : null,
      detail.field ? api.csvField(detail.field) : null,
    ]
      .filter(Boolean)
      .join("");
    const reason = lookUp(api.csvErrors, detail.code) ?? detail.message;
    if (reason) {
      return detail.code
        ? api.csvError(place && api.csvPlace(place), reason, detail.code)
        : reason;
    }
  }
  return api.requestFailed(status);
}
