import type { Person } from "../../lib/api";
import { formatNumber } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

const t = strings.csv;

const metricColumns = [
  "systolic_bp_mm_hg",
  "diastolic_bp_mm_hg",
  "heart_rate_bpm",
  "steps",
  "weight_kg",
  "blood_glucose_mg_dl",
  "sleep_hours",
  "note",
];

export function CsvImportCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const { csvImportSummary } = home;
  const { csvImporting, importMetricCsv } = records;
  return (
    <article className="card" data-testid="metric-csv-import-card">
      <h2>{t.title(person.display_name)}</h2>
      <p className="muted">
        {t.requiredColumn}
        <code>recorded_at</code>
        <br />
        {t.metricColumns}
        {metricColumns.map((column) => (
          <span key={column}>
            {" "}
            <code>{column}</code>
          </span>
        ))}
      </p>
      <form
        key={person.id}
        onSubmit={importMetricCsv}
        data-testid="metric-csv-import-form"
      >
        <label>
          {t.file}
          <input
            name="csv_file"
            type="file"
            accept=".csv,text/csv"
            data-testid="metric-csv-file-input"
          />
        </label>
        <label>
          {t.text}
          <textarea
            name="csv_text"
            rows={4}
            placeholder={"recorded_at,heart_rate_bpm,steps\n2026-08-01T08:00:00Z,72,8000"}
            data-testid="metric-csv-text-input"
          />
        </label>
        <button
          type="submit"
          disabled={csvImporting}
          data-testid="metric-csv-submit-button"
        >
          {csvImporting ? t.importing : t.submit}
        </button>
      </form>
      {csvImportSummary ? (
        <div className="import-summary" data-testid="metric-csv-summary">
          <p>
            {t.done(
              formatNumber(csvImportSummary.imported_count),
              formatNumber(csvImportSummary.duplicate_count),
              formatNumber(csvImportSummary.total_rows),
            )}
          </p>
          {csvImportSummary.voided_skipped_count > 0 ? (
            <p data-testid="metric-csv-voided">
              {t.voidedSkipped(formatNumber(csvImportSummary.voided_skipped_count))}
            </p>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
