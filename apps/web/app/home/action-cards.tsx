import { useState } from "react";
import type { HealthAction, Person } from "../../lib/api";
import { actionDescription, actionTitle, codeLabel } from "../../lib/api-text.ts";
import { formatDateTime } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import type { ActionEntry } from "./use-action-entry";
import type { HomeData } from "./use-home-data";

const t = strings.actions;
const reminder = strings.reminders;

function titleOf(action: HealthAction): string {
  return actionTitle(action.title, action.source_rule_code);
}

export function CreateActionCard({ person, actions }: {
  person: Person;
  actions: ActionEntry;
}) {
  const { createHealthAction } = actions;
  return (
    <article className="card">
      <h2>{t.createTitle(person.display_name)}</h2>
      <form onSubmit={createHealthAction} data-testid="action-form">
        <label>
          {t.title}
          <input name="title" maxLength={240} required />
        </label>
        <label>
          {t.description}
          <input name="description" maxLength={2000} />
        </label>
        <label>
          {t.dueAt}
          <input name="due_at" type="datetime-local" />
        </label>
        <button type="submit">{t.create}</button>
      </form>
    </article>
  );
}

export function ActionListCard({ person, home, actions }: {
  person: Person;
  home: HomeData;
  actions: ActionEntry;
}) {
  const { healthActions, actionReminders, notificationCapabilities } = home;
  const {
    completeHealthAction,
    saveHealthActionReminder,
    removeHealthActionReminder,
    setEmailNotification,
  } = actions;
  const [browserTimeZone] = useState(
    () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  return (
    <article className="card">
      <h2>{t.listTitle(person.display_name)}</h2>
      <ul className="metrics" data-testid="action-list">
        {healthActions.length === 0 ? (
          <li className="metric" data-testid="action-empty-state">
            {t.empty}
          </li>
        ) : null}
        {healthActions.map((action) => (
          <li
            className="metric"
            key={action.id}
            data-testid="action-card"
            data-action-id={action.id}
            data-action-status={action.status}
            data-completed-at={action.completed_at ?? ""}
          >
            <strong>{titleOf(action)}</strong>
            <span>{t.status(codeLabel(t.statuses, action.status))}</span>
            {action.description ? <p>{actionDescription(action)}</p> : null}
            {action.due_at ? (
              <span>{t.due(formatDateTime(action.due_at))}</span>
            ) : null}
            {action.completed_at ? (
              <span>{t.completed(formatDateTime(action.completed_at))}</span>
            ) : null}
            {action.status === "todo" ? (
              <form
                key={`${action.id}-${actionReminders[action.id]?.id ?? "none"}-${actionReminders[action.id]?.timezone_name ?? browserTimeZone}-${actionReminders[action.id]?.local_time ?? ""}`}
                onSubmit={(event) => saveHealthActionReminder(event, action.id)}
                data-testid="reminder-form"
              >
                <strong>{reminder.title}</strong>
                <label>
                  {reminder.time}
                  <input
                    name="local_time"
                    type="time"
                    step={60}
                    defaultValue={actionReminders[action.id]?.local_time.slice(0, 5) ?? "09:00"}
                    required
                  />
                </label>
                <label>
                  {reminder.timezone}
                  <input
                    name="timezone_name"
                    defaultValue={
                      actionReminders[action.id]?.timezone_name ?? browserTimeZone
                    }
                    maxLength={128}
                    required
                  />
                </label>
                <button type="submit">{reminder.save}</button>
                {actionReminders[action.id] ? (
                  <>
                    <label>
                      <input
                        type="checkbox"
                        checked={actionReminders[action.id]?.email_enabled ?? false}
                        disabled={!notificationCapabilities?.email_available}
                        onChange={(event) =>
                          setEmailNotification(action.id, event.target.checked)
                        }
                      />
                      {reminder.email}
                    </label>
                    <p>{reminder.emailHelp}</p>
                    <button
                      className="secondary"
                      type="button"
                      onClick={() => removeHealthActionReminder(action.id)}
                    >
                      {reminder.remove}
                    </button>
                  </>
                ) : null}
              </form>
            ) : actionReminders[action.id] ? (
              <p>{reminder.kept}</p>
            ) : null}
            <button
              className="secondary"
              type="button"
              onClick={() => completeHealthAction(action.id)}
            >
              {action.status === "done" ? t.completeAgain : t.complete}
            </button>
          </li>
        ))}
      </ul>
    </article>
  );
}

export function OutcomeCard({ person, home, actions }: {
  person: Person;
  home: HomeData;
  actions: ActionEntry;
}) {
  const { healthActions } = home;
  const { createHealthActionOutcome } = actions;
  return (
    <article className="card">
      <h2>{strings.outcomes.title(person.display_name)}</h2>
      <form onSubmit={createHealthActionOutcome} data-testid="outcome-form">
        <label>
          {strings.outcomes.action}
          <select name="action_id" required>
            {healthActions
              .filter((action) => action.status === "done")
              .map((action) => (
                <option key={action.id} value={action.id}>
                  {titleOf(action)}
                </option>
              ))}
          </select>
        </label>
        <label>
          {strings.outcomes.observedAt}
          <input name="observed_at" type="datetime-local" />
        </label>
        <label>
          {strings.common.note}
          <input name="note" maxLength={2000} required />
        </label>
        <button type="submit">{strings.outcomes.save}</button>
      </form>
    </article>
  );
}
