import { useEffect, useRef } from "react";
import type {
  HealthMetric,
  RecordCollection,
  SymptomLog,
  VoidedRecords,
} from "../lib/api";

export type VoidableRecord = {
  collection: RecordCollection;
  id: string;
  label: string;
};

export function metricLabel(metric: HealthMetric): string {
  return [
    metric.systolic_bp_mm_hg !== null && metric.diastolic_bp_mm_hg !== null
      ? `${metric.systolic_bp_mm_hg}/${metric.diastolic_bp_mm_hg} mmHg`
      : null,
    metric.heart_rate_bpm !== null ? `${metric.heart_rate_bpm} bpm` : null,
    metric.steps !== null ? `${metric.steps} steps` : null,
    metric.weight_kg !== null ? `${metric.weight_kg} kg` : null,
    metric.blood_glucose_mg_dl !== null ? `${metric.blood_glucose_mg_dl} mg/dL` : null,
    metric.sleep_hours !== null ? `${metric.sleep_hours} hours` : null,
  ]
    .filter((value) => value !== null)
    .join(", ");
}

export function symptomLabel(symptom: SymptomLog): string {
  return `${symptom.symptom}, severity ${symptom.severity}/5`;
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
      <p role="status">
        Voided <strong>{record.label}</strong>. It is still saved but no longer counts.
      </p>
      <button
        ref={undoButton}
        className="secondary"
        type="button"
        data-testid="void-undo-button"
        disabled={busy}
        onClick={() => onUndo(record)}
      >
        Undo
      </button>
    </div>
  );
}

const typeLabels: Record<RecordCollection, string> = {
  metrics: "Measurement",
  symptoms: "Symptom",
  reports: "Health report",
};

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
      <h2>Voided records for {personName}</h2>
      <p className="muted">
        These records are still saved but do not count in Health History, trends, the health
        signal, alerts, recommended steps, Today, or the downloaded summary. Importing the
        same file again keeps them voided.
      </p>
      <ul className="metrics" data-testid="voided-list">
        {loading ? (
          <li>Loading voided records…</li>
        ) : failed ? (
          <li>Voided records could not be loaded.</li>
        ) : rows.length === 0 ? (
          <li className="metric" data-testid="voided-empty-state">
            No voided records.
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
              {typeLabels[row.collection]} from {new Date(row.recordedAt).toLocaleString()}
            </span>
            <span className="muted">Voided {new Date(row.voidedAt).toLocaleString()}</span>
            <button
              className="secondary"
              type="button"
              data-testid="restore-record-button"
              disabled={busy}
              onClick={() => onRestore(row)}
            >
              Restore
            </button>
          </li>
        ))}
      </ul>
    </article>
  );
}
