import { api, type Person } from "../../lib/api";
import { strings } from "../../lib/strings.ts";

const t = strings.dataTab;

export function ReportLinksCard({ person }: { person: Person }) {
  return (
    <article className="card">
      <h2>{t.title(person.display_name)}</h2>
      <div className="link-list">
        <a
          className="history-link"
          data-testid="reports-link"
          href={`/reports?person_id=${encodeURIComponent(person.id)}`}
        >
          {t.reports}
        </a>
        <a
          className="history-link"
          href={api.summaryExportUrl(person.id)}
          data-testid="summary-export-link"
        >
          {t.summary}
        </a>
      </div>
    </article>
  );
}
