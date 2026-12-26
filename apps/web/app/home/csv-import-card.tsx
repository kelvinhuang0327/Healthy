import type { Person } from "../../lib/api";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

export function CsvImportCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const { csvImportSummary } = home;
  const { csvImporting, importMetricCsv } = records;
  return (
    <article className="card" data-testid="metric-csv-import-card">
      <h2>Import health metrics CSV for {person.display_name}</h2>
      <p className="muted">
        Mandatory column: <code>recorded_at</code>. Supported metric columns:{" "}
        <code>systolic_bp_mm_hg</code>, <code>diastolic_bp_mm_hg</code>, <code>heart_rate_bpm</code>,{" "}
        <code>steps</code>, <code>weight_kg</code>, <code>blood_glucose_mg_dl</code>, <code>sleep_hours</code>, <code>note</code>.
      </p>
      <form
        key={person.id}
        onSubmit={importMetricCsv}
        data-testid="metric-csv-import-form"
      >
        <label>
          CSV file
          <input
            name="csv_file"
            type="file"
            accept=".csv,text/csv"
            data-testid="metric-csv-file-input"
          />
        </label>
        <label>
          Or paste CSV text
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
          {csvImporting ? "Importing..." : "Import CSV"}
        </button>
      </form>
      {csvImportSummary ? (
        <div className="import-summary" data-testid="metric-csv-summary">
          <p>
            Import complete: <strong>{csvImportSummary.imported_count}</strong> imported,{" "}
            <strong>{csvImportSummary.duplicate_count}</strong> duplicate/existing (total {csvImportSummary.total_rows} rows).
          </p>
          {csvImportSummary.voided_skipped_count > 0 ? (
            <p data-testid="metric-csv-voided">
              <strong>{csvImportSummary.voided_skipped_count}</strong> skipped because
              you voided them. To use them again, restore them under Voided records.
            </p>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
