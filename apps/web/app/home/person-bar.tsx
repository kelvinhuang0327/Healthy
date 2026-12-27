import type { SessionSummary } from "../../lib/api";
import { codeLabel } from "../../lib/api-text.ts";
import { strings } from "../../lib/strings.ts";
import type { HomeData } from "./use-home-data";

const t = strings.people;

export function AccountBar({ home, session }: { home: HomeData; session: SessionSummary }) {
  return (
    <div className="account-bar">
      <span className="pill">{strings.account.active}</span>
      <span className="account-email" data-testid="session-email">
        {session.account.normalized_email}
      </span>
      <a className="back-link" href="/account" data-testid="account-settings-link">
        {strings.account.settings}
      </a>
      <button className="secondary" type="button" onClick={home.logout}>
        {strings.auth.logout}
      </button>
    </div>
  );
}

// Above the tabs, so the person can be changed from any of them.
export function PersonBar({ home }: { home: HomeData }) {
  const { persons, selectedPersonId, effectiveSelectedPersonId, selectPerson, createPerson } =
    home;
  return (
    <article className="card person-bar" aria-label={t.label}>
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
              {codeLabel(t.relationships, person.relationship)}
            </span>
            {person.is_default ? <span className="pill">{t.isDefault}</span> : null}
            {person.id === selectedPersonId ? (
              <span className="pill" data-testid="selected-person-pill">
                {t.selected}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <details>
        <summary data-testid="add-person-toggle">{t.add}</summary>
        <form onSubmit={createPerson} data-testid="person-form">
          <label>
            {t.displayName}
            <input name="display_name" maxLength={120} required />
          </label>
          <label>
            {t.relationship}
            <select name="relationship" defaultValue="family">
              {(["family", "child", "parent", "spouse", "caregiver"] as const).map((value) => (
                <option key={value} value={value}>
                  {t.relationships[value]}
                </option>
              ))}
            </select>
          </label>
          <button type="submit">{t.create}</button>
        </form>
      </details>
    </article>
  );
}
