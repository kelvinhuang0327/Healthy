import { useEffect, useRef } from "react";
import type {
  HealthMetric,
  RecordCollection,
  SymptomLog,
  VoidedRecords,
} from "../lib/api";
import { formatDateTime, metricReadings } from "../lib/format.ts";
import { strings } from "../lib/strings.ts";

const t = strings.voided;

export type VoidableRecord = {
  collection: RecordCollection;
  id: string;
  label: string;
};

export function metricLabel(metric: HealthMetric): string {
  return metricReadings(metric)
    .map((reading) => reading.value)
    .join("、");
}

export function symptomLabel(symptom: SymptomLog): string {
  return strings.symptoms.voidLabel(symptom.symptom, symptom.severity);
}

export function VoidNotice({
  record,
  busy,
  onUndo,
}: {
  record: VoidableRecord;
  busy: boolean;
  onUndo: (record: VoidableRecord) => void;
}) {
  const undoButton = useRef<HTMLButtonElement>(null);
  // The pressed Void button is gone, so move keyboard focus to the way back.
  useEffect(() => {
    if (!busy) {
      undoButton.current?.focus();
    }
  }, [busy]);
  return (
    <div className="void-notice" data-testid="void-notice">
      <p role="status">{t.notice(record.label)}</p>
      <button
        ref={undoButton}
        className="secondary"
        type="button"
        data-testid="void-undo-button"
        disabled={busy}
        onClick={() => onUndo(record)}
      >
        {t.undo}
      </button>
    </div>
  );
}

export function VoidedRecordsCard({
  personName,
  records,
  loading,
  failed,
  busy,
  onRestore,
}: {
  personName: string;
  records: VoidedRecords | null;
  loading: boolean;
  failed: boolean;
  busy: boolean;
  onRestore: (record: VoidableRecord) => void;
}) {
  const rows = records
    ? [
        ...records.metrics.map((metric) => ({
          collection: "metrics" as const,
          id: metric.id,
          label: metricLabel(metric),
          recordedAt: metric.recorded_at,
          voidedAt: metric.voided_at,
        })),
        ...records.symptoms.map((symptom) => ({
          collection: "symptoms" as const,
          id: symptom.id,
          label: symptomLabel(symptom),
          recordedAt: symptom.occurred_at,
          voidedAt: symptom.voided_at,
        })),
        ...records.reports.map((report) => ({
          collection: "reports" as const,
          id: report.id,
          label: report.source_name,
          recordedAt: report.reported_at,
          voidedAt: report.voided_at ?? "",
        })),
      ].sort((left, right) => right.voidedAt.localeCompare(left.voidedAt))
    : [];

  return (
    <article className="card" data-testid="voided-records-card">
      <h2>{t.title(personName)}</h2>
      <p className="muted">{t.help}</p>
      <ul className="metrics" data-testid="voided-list">
        {loading ? (
          <li>{t.loading}</li>
        ) : failed ? (
          <li>{t.loadFailed}</li>
        ) : rows.length === 0 ? (
          <li className="metric" data-testid="voided-empty-state">
            {t.empty}
          </li>
        ) : null}
        {rows.map((row) => (
          <li
            className="metric"
            key={row.id}
            data-testid="voided-record"
            data-record-collection={row.collection}
            data-record-id={row.id}
          >
            <strong>{row.label}</strong>
            <span>
              {t.recordedAt(t.types[row.collection], formatDateTime(row.recordedAt))}
            </span>
            <span className="muted">{t.voidedAt(formatDateTime(row.voidedAt))}</span>
            <button
              className="secondary"
              type="button"
              data-testid="restore-record-button"
              disabled={busy}
              onClick={() => onRestore(row)}
            >
              {t.restore}
            </button>
          </li>
        ))}
      </ul>
    </article>
  );
}
