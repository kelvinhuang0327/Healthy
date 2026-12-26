import { useState } from "react";
import type { Person } from "../../lib/api";
import type { ActionEntry } from "./use-action-entry";
import type { HomeData } from "./use-home-data";

export function CreateActionCard({ person, actions }: {
  person: Person;
  actions: ActionEntry;
}) {
  const { createHealthAction } = actions;
  return (
    <article className="card">
      <h2>Create an action for {person.display_name}</h2>
      <form onSubmit={createHealthAction} data-testid="action-form">
        <label>
          Title
          <input name="title" maxLength={240} required />
        </label>
        <label>
          Description
          <input name="description" maxLength={2000} />
        </label>
        <label>
          Due at
          <input name="due_at" type="datetime-local" />
        </label>
        <button type="submit">Create action</button>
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
      <h2>Actions for {person.display_name}</h2>
      <ul className="metrics" data-testid="action-list">
        {healthActions.length === 0 ? (
          <li className="metric" data-testid="action-empty-state">
            No actions recorded yet.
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
            <strong>{action.title}</strong>
            <span>Status: {action.status}</span>
            {action.description ? <p>{action.description}</p> : null}
            {action.due_at ? (
              <span>Due {new Date(action.due_at).toLocaleString()}</span>
            ) : null}
            {action.completed_at ? (
              <span>
                Completed {new Date(action.completed_at).toLocaleString()}
              </span>
            ) : null}
            {action.status === "todo" ? (
              <form
                key={`${action.id}-${actionReminders[action.id]?.id ?? "none"}-${actionReminders[action.id]?.timezone_name ?? browserTimeZone}-${actionReminders[action.id]?.local_time ?? ""}`}
                onSubmit={(event) => saveHealthActionReminder(event, action.id)}
                data-testid="reminder-form"
              >
                <strong>Daily in-app reminder</strong>
                <label>
                  Local reminder time
                  <input
                    name="local_time"
                    type="time"
                    step={60}
                    defaultValue={actionReminders[action.id]?.local_time.slice(0, 5) ?? "09:00"}
                    required
                  />
                </label>
                <label>
                  IANA timezone
                  <input
                    name="timezone_name"
                    defaultValue={
                      actionReminders[action.id]?.timezone_name ?? browserTimeZone
                    }
                    maxLength={128}
                    required
                  />
                </label>
                <button type="submit">Save reminder</button>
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
                      Email me a generic reminder
                    </label>
                    <p>
                      Email reminders are a convenience notification. Uses your
                      account email; messages do not include health details.
                    </p>
                    <button
                      className="secondary"
                      type="button"
                      onClick={() => removeHealthActionReminder(action.id)}
                    >
                      Remove reminder
                    </button>
                  </>
                ) : null}
              </form>
            ) : actionReminders[action.id] ? (
              <p>Reminder you scheduled for this action is preserved while it is completed.</p>
            ) : null}
            <button
              className="secondary"
              type="button"
              onClick={() => completeHealthAction(action.id)}
            >
              {action.status === "done"
                ? "Complete again"
                : "Complete action"}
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
      <h2>Record an outcome for {person.display_name}</h2>
      <form onSubmit={createHealthActionOutcome} data-testid="outcome-form">
        <label>
          Action
          <select name="action_id" required>
            {healthActions
              .filter((action) => action.status === "done")
              .map((action) => (
                <option key={action.id} value={action.id}>
                  {action.title}
                </option>
              ))}
          </select>
        </label>
        <label>
          Observed at
          <input name="observed_at" type="datetime-local" />
        </label>
        <label>
          Note
          <input name="note" maxLength={2000} required />
        </label>
        <button type="submit">Save outcome</button>
      </form>
    </article>
  );
}
