import type { ActionRecommendation, Person } from "../../lib/api";
import {
  acceptedActionIdentityKey,
  compareRiskAlerts,
  recommendationIdentityKey,
} from "./helpers";
import type { ActionEntry } from "./use-action-entry";
import type { HomeData } from "./use-home-data";

export function TodayCard({ person, home, actions }: {
  person: Person;
  home: HomeData;
  actions: ActionEntry;
}) {
  const {
    assistantToday,
    healthActions,
    dueReminders,
    riskAlerts,
    actionRecommendations,
    acceptingRecommendationKeys,
    refreshToday,
  } = home;
  const { acknowledgeReminder, snoozeReminder, acceptActionRecommendation } = actions;
  const latestMetric = assistantToday?.latest_metric ?? null;
  const displayedRiskAlerts = riskAlerts
    ? [...riskAlerts.alerts].sort(compareRiskAlerts)
    : [];
  const displayedActionRecommendations: ActionRecommendation[] =
    actionRecommendations?.recommendations ?? [];
  const acceptedRecommendationKeys = new Set(
    healthActions
      .map(acceptedActionIdentityKey)
      .filter((key): key is string => key !== null),
  );

  return (
    <article className="card" data-testid="today-section">
      <div className="session">
        <h2>Today for {person.display_name}</h2>
        <button
          className="secondary"
          type="button"
          data-testid="today-refresh-button"
          onClick={() => void refreshToday()}
        >
          Refresh
        </button>
      </div>
      {assistantToday ? (
        <>
          <p>
            Generated{" "}
            <span data-testid="today-generated-at">
              {new Date(assistantToday.generated_at).toLocaleString()}
            </span>{" "}
            &middot; last{" "}
            <span data-testid="today-lookback-days">
              {assistantToday.lookback_days}
            </span>{" "}
            days
          </p>

          <h3>Reminders due</h3>
          {dueReminders.length === 0 ? (
            <p data-testid="today-reminders-empty">No reminders are due.</p>
          ) : (
            <ul data-testid="today-reminder-list">
              {dueReminders.map((reminder) => (
                <li
                  key={reminder.reminder_id}
                  data-testid="today-reminder-card"
                  data-reminder-action-id={reminder.action_id}
                >
                  <strong>{reminder.action_title}</strong>
                  <p>Reminder you scheduled for this action.</p>
                  <span>
                    Every day at {reminder.local_time.slice(0, 5)} · {reminder.timezone_name}
                  </span>
                  <button
                    type="button"
                    data-testid="acknowledge-reminder-button"
                    onClick={() => acknowledgeReminder(reminder.action_id)}
                  >
                    Done for today
                  </button>
                  <form
                    onSubmit={(event) => snoozeReminder(event, reminder.action_id)}
                    data-testid="snooze-reminder-form"
                  >
                    <label>
                      Snooze until
                      <input name="snooze_until" type="datetime-local" required />
                    </label>
                    <button type="submit">Snooze reminder</button>
                  </form>
                </li>
              ))}
            </ul>
          )}

          <h3>Latest metric</h3>
          {latestMetric ? (
            <div data-testid="today-latest-metric">
              <p data-testid="today-latest-metric-recorded-at">
                {new Date(latestMetric.recorded_at).toLocaleString()}
              </p>
              <p data-testid="today-latest-metric-source">
                Source: {latestMetric.source_type === "external_csv" ? "Imported CSV" : "Manual"}
              </p>
              <ul
                className="metric-values"
                data-testid="today-latest-metric-values"
              >
                {typeof latestMetric.systolic_bp_mm_hg === "number" &&
                typeof latestMetric.diastolic_bp_mm_hg === "number" ? (
                  <li>
                    Blood pressure: {latestMetric.systolic_bp_mm_hg}/
                    {latestMetric.diastolic_bp_mm_hg} mmHg
                  </li>
                ) : (
                  <>
                    {typeof latestMetric.systolic_bp_mm_hg === "number" ? (
                      <li>
                        Systolic blood pressure: {latestMetric.systolic_bp_mm_hg} mmHg
                      </li>
                    ) : null}
                    {typeof latestMetric.diastolic_bp_mm_hg === "number" ? (
                      <li>
                        Diastolic blood pressure: {latestMetric.diastolic_bp_mm_hg} mmHg
                      </li>
                    ) : null}
                  </>
                )}
                {typeof latestMetric.heart_rate_bpm === "number" ? (
                  <li>
                    Heart rate: {latestMetric.heart_rate_bpm} bpm
                  </li>
                ) : null}
                {typeof latestMetric.steps === "number" ? (
                  <li>Steps: {latestMetric.steps} steps</li>
                ) : null}
                {typeof latestMetric.weight_kg === "number" ? (
                  <li>
                    Weight: {latestMetric.weight_kg} kg
                  </li>
                ) : null}
                {typeof latestMetric.blood_glucose_mg_dl === "number" ? (
                  <li>
                    Blood glucose: {latestMetric.blood_glucose_mg_dl} mg/dL
                  </li>
                ) : null}
                {typeof latestMetric.sleep_hours === "number" ? (
                  <li>
                    Sleep duration: {latestMetric.sleep_hours} hours
                  </li>
                ) : null}
              </ul>
              {latestMetric.note ? <p>{latestMetric.note}</p> : null}
            </div>
          ) : (
            <p data-testid="today-latest-metric-empty">
              No health metric recorded yet.
            </p>
          )}

          <h3>Risk alerts</h3>
          <p data-testid="today-risk-alerts-disclaimer">
            These are deterministic signals from recorded health data,
            not a diagnosis or comprehensive medical risk assessment.
          </p>
          {riskAlerts ? (
            <>
              <p data-testid="today-risk-alert-count">
                Active alerts: {riskAlerts.active_count}
              </p>
              {displayedRiskAlerts.length === 0 ? (
                <p data-testid="today-risk-alerts-empty">
                  No deterministic risk alerts were found in the health
                  measurements and confirmed lab observations currently
                  supported by Healthy.
                </p>
              ) : (
                <ul data-testid="today-risk-alert-list">
                  {displayedRiskAlerts.map((alert) => (
                    <li
                      key={`${alert.rule_code}-${alert.evidence.source_id}-${alert.evidence.observation_id ?? ""}`}
                      data-testid="today-risk-alert-card"
                      data-risk-alert-severity={alert.severity}
                    >
                      <strong>{alert.rule_code}</strong>
                      <span>Risk: {alert.risk_type}</span>
                      <span>Severity: {alert.severity}</span>
                      <span>Status: {alert.status}</span>
                      <span>
                        Evidence: {alert.evidence.source_kind} ·{" "}
                        {alert.evidence.source_id}
                      </span>
                      {alert.evidence.report_source_name ? (
                        <span>
                          Report source: {alert.evidence.report_source_name}
                        </span>
                      ) : null}
                      <time dateTime={alert.evidence.observed_at}>
                        Observed: {new Date(alert.evidence.observed_at).toLocaleString()}
                      </time>
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <p>Loading risk alerts&hellip;</p>
          )}

          <h3>Recommended next steps</h3>
          <p data-testid="today-action-recommendations-disclaimer">
            These are deterministic follow-up suggestions based on Risk
            Alerts, not a diagnosis, treatment plan, or clinical
            urgency assessment.
          </p>
          {actionRecommendations ? (
            displayedActionRecommendations.length === 0 ? (
              <p data-testid="today-action-recommendations-empty">
                No action recommendations are available from the
                deterministic risk signals currently supported by
                Healthy.
              </p>
            ) : (
              <ul data-testid="today-action-recommendation-list">
                {displayedActionRecommendations.map((recommendation) => {
                  const identityKey = recommendationIdentityKey(recommendation);
                  const isAccepted = acceptedRecommendationKeys.has(identityKey);
                  const isAccepting = acceptingRecommendationKeys.includes(identityKey);
                  return (
                    <li
                      key={`${recommendation.recommendation_code}-${recommendation.evidence.source_id}`}
                      data-testid="today-action-recommendation-card"
                    >
                      <strong>{recommendation.title}</strong>
                      <p>{recommendation.suggested_action}</p>
                      <p>Why it was suggested: {recommendation.rationale}</p>
                      <span>
                        Source Risk Alert: {recommendation.source_rule_code} ·
                        {" "}internal severity: {recommendation.source_severity}
                      </span>
                      <span>
                        Matching alerts for this rule: {recommendation.matching_alert_count}
                      </span>
                      <span>
                        Evidence: {recommendation.evidence.source_kind} ·{" "}
                        {recommendation.evidence.source_id}
                      </span>
                      {recommendation.evidence.report_source_name ? (
                        <span>
                          Report source: {recommendation.evidence.report_source_name}
                        </span>
                      ) : null}
                      <time dateTime={recommendation.evidence.observed_at}>
                        Observed: {new Date(
                          recommendation.evidence.observed_at,
                        ).toLocaleString()}
                      </time>
                      <p>{recommendation.limitations}</p>
                      <span>Rule version: {recommendation.rule_version}</span>
                      <button
                        type="button"
                        data-testid="accept-recommendation-button"
                        disabled={isAccepted || isAccepting}
                        onClick={() => acceptActionRecommendation(recommendation)}
                      >
                        {isAccepted
                          ? "Added to actions"
                          : isAccepting
                            ? "Adding…"
                            : "Add to my actions"}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )
          ) : (
            <p>Loading action recommendations&hellip;</p>
          )}

          <h3>Evidence-linked insights</h3>
          {assistantToday.insights.length === 0 ? (
            <p data-testid="today-insights-empty">
              No evidence-linked insights yet.
            </p>
          ) : (
            <ul data-testid="today-insights-list">
              {assistantToday.insights.map((insight) => (
                <li
                  key={insight.id}
                  data-testid="today-insight-card"
                  data-insight-type={insight.insight_type}
                >
                  <strong>{insight.headline}</strong>
                  <time dateTime={insight.observed_at}>
                    {new Date(insight.observed_at).toLocaleString()}
                  </time>
                  <span>
                    Evidence: {insight.evidence.map((item) => item.source_kind).join(", ")}
                  </span>
                  {insight.evidence.some(
                    (item) => item.source_kind === "report_observation",
                  ) && (
                    <span>
                      Source: {insight.evidence[0]?.report_source_name ?? "Confirmed report"}
                    </span>
                  )}
                  <a
                    className="history-link"
                    href={`/history?person_id=${encodeURIComponent(person.id)}`}
                  >
                    View evidence in Health History
                  </a>
                </li>
              ))}
            </ul>
          )}

          <h3>Recent symptoms</h3>
          {assistantToday.recent_symptoms.length === 0 ? (
            <p data-testid="today-symptoms-empty">
              No recent symptoms recorded.
            </p>
          ) : (
            <ul data-testid="today-symptom-list">
              {assistantToday.recent_symptoms.map((symptom) => (
                <li key={symptom.id} data-testid="today-symptom-card">
                  {symptom.symptom} &middot; Severity: {symptom.severity}/5
                  {symptom.duration_minutes !== null && (
                    <>
                      {" "}
                      &middot; Duration: {symptom.duration_minutes} minutes
                    </>
                  )}
                  {" "}&middot;{" "}
                  {new Date(symptom.occurred_at).toLocaleString()}
                  {symptom.note ? (
                    <>
                      <br />
                      Note: {symptom.note}
                    </>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          <h3>Open or recently completed actions</h3>
          {assistantToday.open_or_recent_actions.length === 0 ? (
            <p data-testid="today-actions-empty">
              No open or recently completed actions.
            </p>
          ) : (
            <ul data-testid="today-action-list">
              {assistantToday.open_or_recent_actions.map((action) => (
                <li key={action.id} data-testid="today-action-card">
                  {action.title} &middot; {action.status}
                  {action.status === "done" && action.completed_at ? (
                    <span>
                      {" "}&middot; Completed{" "}
                      {new Date(action.completed_at).toLocaleString()}
                    </span>
                  ) : null}
                  {action.status === "todo" && action.due_at ? (
                    <span>
                      {" "}&middot; Due{" "}
                      {new Date(action.due_at).toLocaleString()}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          <h3>Recent outcomes</h3>
          {assistantToday.recent_outcomes.length === 0 ? (
            <p data-testid="today-outcomes-empty">
              No recent outcomes recorded.
            </p>
          ) : (
            <ul data-testid="today-outcome-list">
              {assistantToday.recent_outcomes.map((outcome) => {
                const actionTitle = healthActions.find(
                  (action) => action.id === outcome.action_id,
                )?.title;
                return (
                  <li key={outcome.id} data-testid="today-outcome-card">
                    {actionTitle ? (
                      <>
                        <span>Action: {actionTitle}</span>
                        <br />
                      </>
                    ) : null}
                    {outcome.note} &middot;{" "}
                    {new Date(outcome.observed_at).toLocaleString()}
                  </li>
                );
              })}
            </ul>
          )}

          <h3>Daily Attention Guidance</h3>
          <ul data-testid="daily-attention-list">
            {assistantToday.daily_attention.map((item) => (
              <li
                key={item.kind}
                data-testid="daily-attention-item"
                data-attention-kind={item.kind}
                data-attention-confidence={item.confidence}
              >
                <strong>{item.title}</strong>
                <p>{item.rationale}</p>
                <span>Confidence: {item.confidence}</span>
                <p>{item.limitations}</p>
                <span data-testid="daily-attention-evidence-count">
                  {item.evidence_ids.length}
                </span>{" "}
                evidence record(s) &middot; rule {item.rule_version}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>Loading today&apos;s view&hellip;</p>
      )}
    </article>
  );
}
