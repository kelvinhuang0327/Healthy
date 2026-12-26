import type { ReactNode } from "react";
import type { ActionRecommendation, HealthMetric, Person, RiskAlert } from "../../lib/api";
import {
  actionTitle,
  alertName,
  attentionText,
  codeLabel,
  evidenceKind,
  insightHeadline,
  recommendationText,
} from "../../lib/api-text.ts";
import { formatDateTime, formatNumber, metricReadings } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import {
  acceptedActionIdentityKey,
  compareRiskAlerts,
  recommendationIdentityKey,
} from "./helpers";
import type { ActionEntry } from "./use-action-entry";
import type { HomeData } from "./use-home-data";

const t = strings.today;

type TodayProps = { person: Person; home: HomeData; actions: ActionEntry };

export function TodayCard({
  person,
  home,
  actions,
  openRecordForm,
}: TodayProps & { openRecordForm: (formId: string) => void }) {
  const { assistantToday, refreshToday } = home;
  return (
    <article className="card" data-testid="today-section">
      <div className="session">
        <h2>{t.title(person.display_name)}</h2>
        <button
          className="secondary"
          type="button"
          data-testid="today-refresh-button"
          onClick={() => void refreshToday()}
        >
          {strings.common.refresh}
        </button>
      </div>
      <div className="quick-add">
        <button type="button" data-testid="quick-metric" onClick={() => openRecordForm("log-metric")}>
          {strings.metrics.quickAdd}
        </button>
        <button
          type="button"
          data-testid="quick-symptom"
          onClick={() => openRecordForm("log-symptom")}
        >
          {strings.symptoms.quickAdd}
        </button>
      </div>
      {assistantToday ? (
        <>
          <p className="muted" data-testid="today-updated">
            {t.updated(
              formatDateTime(assistantToday.generated_at),
              formatNumber(assistantToday.lookback_days),
            )}
          </p>
          <DueReminders home={home} actions={actions} />
          <Attention home={home} />
          <Alerts home={home} />
          <Recommendations home={home} actions={actions} />
          <h3>{t.latestMetricTitle}</h3>
          <LatestMetric metric={assistantToday.latest_metric} />
          <Insights person={person} home={home} />
          <RecentRecords home={home} />
        </>
      ) : (
        <p>{t.loading}</p>
      )}
    </article>
  );
}

function DueReminders({ home, actions }: Omit<TodayProps, "person">) {
  const { dueReminders, healthActions } = home;
  const { acknowledgeReminder, snoozeReminder } = actions;
  return (
    <>
      <h3>{t.remindersTitle}</h3>
      {dueReminders.length === 0 ? (
        <p data-testid="today-reminders-empty">{t.remindersEmpty}</p>
      ) : (
        <ul data-testid="today-reminder-list">
          {dueReminders.map((reminder) => (
            <li
              key={reminder.reminder_id}
              data-testid="today-reminder-card"
              data-reminder-action-id={reminder.action_id}
            >
              <strong>
                {actionTitle(
                  reminder.action_title,
                  healthActions.find((action) => action.id === reminder.action_id)
                    ?.source_rule_code,
                )}
              </strong>
              <p>{t.reminderHelp}</p>
              <span>{t.everyDay(reminder.local_time.slice(0, 5), reminder.timezone_name)}</span>
              <button
                type="button"
                data-testid="acknowledge-reminder-button"
                onClick={() => acknowledgeReminder(reminder.action_id)}
              >
                {t.doneToday}
              </button>
              <form
                onSubmit={(event) => snoozeReminder(event, reminder.action_id)}
                data-testid="snooze-reminder-form"
              >
                <label>
                  {t.snoozeUntil}
                  <input name="snooze_until" type="datetime-local" required />
                </label>
                <button type="submit">{t.snooze}</button>
              </form>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Attention({ home }: { home: HomeData }) {
  return (
    <>
      <h3>{t.attentionTitle}</h3>
      <ul data-testid="daily-attention-list">
        {home.assistantToday?.daily_attention.map((item) => {
          const text = attentionText(item);
          return (
            <li
              key={item.kind}
              data-testid="daily-attention-item"
              data-attention-kind={item.kind}
              data-attention-confidence={item.confidence}
            >
              <strong>{text.title}</strong>
              <p>{text.rationale}</p>
              <span>{t.confidence(codeLabel(t.confidences, item.confidence))}</span>
              <p>{text.limitations}</p>
              <span data-testid="daily-attention-evidence-count">
                {item.evidence_ids.length}
              </span>{" "}
              {t.evidenceCount(item.rule_version)}
            </li>
          );
        })}
      </ul>
    </>
  );
}

// Where an alert or a recommendation comes from.
function Evidence({ evidence }: { evidence: RiskAlert["evidence"] }) {
  return (
    <>
      <span>{t.evidence(evidenceKind(evidence.source_kind), evidence.source_id)}</span>
      {evidence.report_source_name ? (
        <span>{t.reportSource(evidence.report_source_name)}</span>
      ) : null}
      <time dateTime={evidence.observed_at}>
        {t.observedAt(formatDateTime(evidence.observed_at))}
      </time>
    </>
  );
}

function Alerts({ home }: { home: HomeData }) {
  const { riskAlerts } = home;
  return (
    <>
      <h3>{t.alertsTitle}</h3>
      <p data-testid="today-risk-alerts-disclaimer">{t.alertsDisclaimer}</p>
      {riskAlerts ? (
        <>
          <p data-testid="today-risk-alert-count">
            {t.alertCount(formatNumber(riskAlerts.active_count))}
          </p>
          {riskAlerts.alerts.length === 0 ? (
            <p data-testid="today-risk-alerts-empty">{t.alertsEmpty}</p>
          ) : (
            <ul className="fact-list" data-testid="today-risk-alert-list">
              {[...riskAlerts.alerts].sort(compareRiskAlerts).map((alert) => (
                <li
                  key={`${alert.rule_code}-${alert.evidence.source_id}-${alert.evidence.observation_id ?? ""}`}
                  data-testid="today-risk-alert-card"
                  data-risk-alert-severity={alert.severity}
                >
                  <strong>{alertName(alert.rule_code)}</strong>
                  <span>{t.ruleCode(alert.rule_code)}</span>
                  <span>{t.severity(codeLabel(t.severities, alert.severity))}</span>
                  <span>{t.alertStatus(codeLabel(t.alertStatuses, alert.status))}</span>
                  <Evidence evidence={alert.evidence} />
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p>{t.alertsLoading}</p>
      )}
    </>
  );
}

function Recommendations({ home, actions }: Omit<TodayProps, "person">) {
  const { actionRecommendations, healthActions } = home;
  const acceptedKeys = new Set(
    healthActions
      .map(acceptedActionIdentityKey)
      .filter((key): key is string => key !== null),
  );
  return (
    <>
      <h3>{t.recommendationsTitle}</h3>
      <p data-testid="today-action-recommendations-disclaimer">{t.recommendationsDisclaimer}</p>
      {!actionRecommendations ? (
        <p>{t.recommendationsLoading}</p>
      ) : actionRecommendations.recommendations.length === 0 ? (
        <p data-testid="today-action-recommendations-empty">{t.recommendationsEmpty}</p>
      ) : (
        <ul className="fact-list" data-testid="today-action-recommendation-list">
          {actionRecommendations.recommendations.map((recommendation) => {
            const key = recommendationIdentityKey(recommendation);
            return (
              <Recommendation
                key={`${recommendation.recommendation_code}-${recommendation.evidence.source_id}`}
                recommendation={recommendation}
                accepted={acceptedKeys.has(key)}
                accepting={home.acceptingRecommendationKeys.includes(key)}
                onAccept={() => actions.acceptActionRecommendation(recommendation)}
              />
            );
          })}
        </ul>
      )}
    </>
  );
}

function Recommendation({
  recommendation,
  accepted,
  accepting,
  onAccept,
}: {
  recommendation: ActionRecommendation;
  accepted: boolean;
  accepting: boolean;
  onAccept: () => void;
}) {
  const text = recommendationText(recommendation);
  const { source_rule_code: ruleCode, source_severity: severity } = recommendation;
  return (
    <li data-testid="today-action-recommendation-card">
      <strong>{text.title}</strong>
      <p>{text.suggested_action}</p>
      <p>{t.why(text.rationale)}</p>
      <span>
        {t.sourceAlert(alertName(ruleCode), ruleCode, codeLabel(t.severities, severity))}
      </span>
      <span>{t.matchingAlerts(formatNumber(recommendation.matching_alert_count))}</span>
      <Evidence evidence={recommendation.evidence} />
      <p>{text.limitations}</p>
      <span>{t.ruleVersion(recommendation.rule_version)}</span>
      <button
        type="button"
        data-testid="accept-recommendation-button"
        disabled={accepted || accepting}
        onClick={onAccept}
      >
        {accepted ? t.accepted : accepting ? t.accepting : t.accept}
      </button>
    </li>
  );
}

function LatestMetric({ metric }: { metric: HealthMetric | null }) {
  if (!metric) {
    return <p data-testid="today-latest-metric-empty">{t.latestMetricEmpty}</p>;
  }
  return (
    <div data-testid="today-latest-metric">
      <p data-testid="today-latest-metric-recorded-at">{formatDateTime(metric.recorded_at)}</p>
      <p data-testid="today-latest-metric-source">
        {strings.common.source(
          metric.source_type === "external_csv"
            ? strings.metrics.importedCsv
            : strings.metrics.manual,
        )}
      </p>
      <ul className="metric-values" data-testid="today-latest-metric-values">
        {metricReadings(metric).map(({ name, value }) => (
          <li key={name}>{t.metricValue(strings.metrics.names[name], value)}</li>
        ))}
      </ul>
      {metric.note ? <p>{metric.note}</p> : null}
    </div>
  );
}

function Insights({ person, home }: { person: Person; home: HomeData }) {
  const insights = home.assistantToday?.insights ?? [];
  return (
    <>
      <h3>{t.insightsTitle}</h3>
      {insights.length === 0 ? (
        <p data-testid="today-insights-empty">{t.insightsEmpty}</p>
      ) : (
        <ul className="fact-list" data-testid="today-insights-list">
          {insights.map((insight) => (
            <li
              key={insight.id}
              data-testid="today-insight-card"
              data-insight-type={insight.insight_type}
            >
              <strong>{insightHeadline(insight)}</strong>
              <time dateTime={insight.observed_at}>{formatDateTime(insight.observed_at)}</time>
              <span>
                {t.insightEvidence(
                  insight.evidence.map((item) => evidenceKind(item.source_kind)).join("、"),
                )}
              </span>
              {insight.evidence.some((item) => item.source_kind === "report_observation") ? (
                <span>
                  {strings.common.source(
                    insight.evidence[0]?.report_source_name ?? t.confirmedReport,
                  )}
                </span>
              ) : null}
              <a
                className="history-link"
                href={`/history?person_id=${encodeURIComponent(person.id)}`}
              >
                {t.openHistory}
              </a>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

// One line of facts, separated by dots.
function dotted(...facts: (string | null)[]): ReactNode {
  return facts.filter(Boolean).join(" · ");
}

function RecentRecords({ home }: { home: HomeData }) {
  const { assistantToday, healthActions } = home;
  if (!assistantToday) {
    return null;
  }
  const {
    recent_symptoms: symptoms,
    open_or_recent_actions: recentActions,
    recent_outcomes: outcomes,
  } = assistantToday;
  return (
    <>
      <h3>{t.symptomsTitle}</h3>
      {symptoms.length === 0 ? (
        <p data-testid="today-symptoms-empty">{t.symptomsEmpty}</p>
      ) : (
        <ul data-testid="today-symptom-list">
          {symptoms.map((symptom) => (
            <li key={symptom.id} data-testid="today-symptom-card">
              {dotted(
                symptom.symptom,
                strings.symptoms.severityValue(symptom.severity),
                symptom.duration_minutes === null
                  ? null
                  : t.symptomDuration(formatNumber(symptom.duration_minutes)),
                formatDateTime(symptom.occurred_at),
              )}
              {symptom.note ? (
                <>
                  <br />
                  {t.symptomNote(symptom.note)}
                </>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      <h3>{t.actionsTitle}</h3>
      {recentActions.length === 0 ? (
        <p data-testid="today-actions-empty">{t.actionsEmpty}</p>
      ) : (
        <ul data-testid="today-action-list">
          {recentActions.map((action) => (
            <li key={action.id} data-testid="today-action-card">
              {dotted(
                actionTitle(action.title, action.source_rule_code),
                codeLabel(strings.actions.statuses, action.status),
                action.status === "done" && action.completed_at
                  ? strings.actions.completed(formatDateTime(action.completed_at))
                  : null,
                action.status === "todo" && action.due_at
                  ? strings.actions.due(formatDateTime(action.due_at))
                  : null,
              )}
            </li>
          ))}
        </ul>
      )}

      <h3>{t.outcomesTitle}</h3>
      {outcomes.length === 0 ? (
        <p data-testid="today-outcomes-empty">{t.outcomesEmpty}</p>
      ) : (
        <ul data-testid="today-outcome-list">
          {outcomes.map((outcome) => {
            const action = healthActions.find((candidate) => candidate.id === outcome.action_id);
            return (
              <li key={outcome.id} data-testid="today-outcome-card">
                {action ? (
                  <>
                    <span>
                      {t.outcomeAction(actionTitle(action.title, action.source_rule_code))}
                    </span>
                    <br />
                  </>
                ) : null}
                {dotted(outcome.note, formatDateTime(outcome.observed_at))}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
