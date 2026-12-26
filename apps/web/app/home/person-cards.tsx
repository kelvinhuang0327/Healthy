import { api, type SessionSummary } from "../../lib/api";
import type { HomeData } from "./use-home-data";

export function AccountCard({ home, session }: {
  home: HomeData;
  session: SessionSummary;
}) {
  const {
    persons,
    selectedPerson,
    selectedPersonId,
    effectiveSelectedPersonId,
    logout,
    selectPerson,
  } = home;
  return (
    <article className="card">
      <div className="session">
        <div>
          <span className="pill">Session active</span>
          <h2 data-testid="session-email">
            {session.account.normalized_email}
          </h2>
        </div>
        <button className="secondary" type="button" onClick={logout}>
          Log out
        </button>
      </div>
      <a className="history-link" href="/account" data-testid="account-settings-link">
        Account settings
      </a>
      <ul className="persons" data-testid="person-list">
        {persons.map((person) => (
          <li
            className="person"
            key={person.id}
            data-testid="person-card"
            data-person-id={person.id}
            aria-pressed={person.id === effectiveSelectedPersonId}
            onClick={() => selectPerson(person.id)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                selectPerson(person.id);
              }
            }}
            role="button"
            tabIndex={0}
          >
            <span>
              <strong>{person.display_name}</strong>
              <br />
              {person.relationship}
            </span>
            {person.is_default ? (
              <span className="pill">Default Person</span>
            ) : null}
            {person.id === selectedPersonId ? (
              <span className="pill" data-testid="selected-person-pill">
                Selected
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      {selectedPerson ? (
        <div>
          <a className="history-link" href={api.summaryExportUrl(selectedPerson.id)}
            data-testid="summary-export-link">
            Download health summary
          </a>
          <a
            className="history-link"
            data-testid="history-link"
            href={`/history?person_id=${encodeURIComponent(selectedPerson.id)}`}
          >
            View Health History
          </a>
          <a
            className="history-link"
            data-testid="analytics-link"
            href={`/analytics?person_id=${encodeURIComponent(selectedPerson.id)}`}
          >
            View Health Analytics
          </a>
          <a
            className="history-link"
            data-testid="reports-link"
            href={`/reports?person_id=${encodeURIComponent(selectedPerson.id)}`}
          >
            Review Health Report Files
          </a>
        </div>
      ) : null}
    </article>
  );
}

export function AddPersonCard({ home }: {
  home: HomeData;
}) {
  const { createPerson } = home;
  return (
    <article className="card">
      <h2>Add a Person</h2>
      <form onSubmit={createPerson} data-testid="person-form">
        <label>
          Display name
          <input name="display_name" maxLength={120} required />
        </label>
        <label>
          Relationship
          <select name="relationship" defaultValue="family">
            <option value="family">Family</option>
            <option value="child">Child</option>
            <option value="parent">Parent</option>
            <option value="spouse">Spouse</option>
            <option value="caregiver">Caregiver</option>
          </select>
        </label>
        <button type="submit">Create Person</button>
      </form>
    </article>
  );
}
