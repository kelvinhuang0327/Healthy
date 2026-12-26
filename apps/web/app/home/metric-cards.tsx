import type { HealthMetric, Person } from "../../lib/api";
import { localDateTimeInputValue } from "../../lib/format";
import { metricLabel, VoidNotice } from "../voided-records";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

// The same fields for a new measurement and for editing a saved one.
function MetricFields({ metric }: { metric?: HealthMetric }) {
  return (
    <>
      <label>
        Recorded at
        <input
          name="recorded_at"
          type="datetime-local"
          defaultValue={metric ? localDateTimeInputValue(metric.recorded_at) : undefined}
          required={Boolean(metric)}
        />
      </label>
      <label>
        Systolic blood pressure (mmHg)
        <input
          name="systolic_bp_mm_hg"
          type="number"
          min={30}
          max={300}
          defaultValue={metric?.systolic_bp_mm_hg ?? ""}
        />
      </label>
      <label>
        Diastolic blood pressure (mmHg)
        <input
          name="diastolic_bp_mm_hg"
          type="number"
          min={20}
          max={200}
          defaultValue={metric?.diastolic_bp_mm_hg ?? ""}
        />
      </label>
      <label>
        Heart rate (bpm)
        <input
          name="heart_rate_bpm"
          type="number"
          min={20}
          max={300}
          defaultValue={metric?.heart_rate_bpm ?? ""}
        />
      </label>
      <label>
        Steps (count)
        <input
          name="steps"
          type="number"
          min={0}
          max={200000}
          step={1}
          defaultValue={metric?.steps ?? ""}
        />
      </label>
      <label>
        Weight (kg)
        <input
          name="weight_kg"
          type="number"
          step="0.01"
          min={1}
          max={500}
          defaultValue={metric?.weight_kg ?? ""}
        />
      </label>
      <label>
        Blood glucose (mg/dL)
        <input
          name="blood_glucose_mg_dl"
          type="number"
          step="0.01"
          min={10}
          max={1000}
          defaultValue={metric?.blood_glucose_mg_dl ?? ""}
        />
      </label>
      <label>
        Sleep duration (hours)
        <input
          name="sleep_hours"
          type="number"
          step="0.01"
          defaultValue={metric?.sleep_hours ?? ""}
        />
      </label>
      <label>
        Note
        <input
          name="note"
          maxLength={2000}
          defaultValue={metric?.note ?? ""}
        />
      </label>
    </>
  );
}

export function LogMetricCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const { personRecordsLoading } = home;
  const { createHealthMetric, metricSaving } = records;
  return (
    <article className="card">
      <h2>Log a health metric for {person.display_name}</h2>
      <form
        key={person.id}
        onSubmit={createHealthMetric}
        data-testid="metric-form"
      >
        <MetricFields />
        <button
          type="submit"
          disabled={metricSaving || personRecordsLoading}
        >
          {metricSaving
            ? "Saving metric…"
            : personRecordsLoading
              ? "Loading records…"
              : "Save metric"}
        </button>
      </form>
    </article>
  );
}

export function MetricListCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const {
    metrics,
    personRecordsLoading,
    personRecordsError,
    voidNotice,
    editingMetricId,
    setEditingMetricId,
  } = home;
  const { metricSaving, voidSaving, setRecordVoided, updateHealthMetric } = records;
  return (
    <article className="card">
      <h2>Health metric history for {person.display_name}</h2>
      {voidNotice?.collection === "metrics" ? (
        <VoidNotice
          key={voidNotice.id}
          record={voidNotice}
          busy={voidSaving}
          onUndo={(record) => void setRecordVoided(record, false)}
        />
      ) : null}
      <ul className="metrics" data-testid="metric-list">
        {personRecordsLoading ? (
          <li data-testid="metric-loading">Loading measurements…</li>
        ) : personRecordsError ? (
          <li data-testid="metric-load-error">
            Measurements could not be loaded.
          </li>
        ) : metrics.length === 0 ? (
          <li className="metric" data-testid="metric-empty-state">
            No health metrics recorded yet.
          </li>
        ) : null}
        {metrics.map((metric) => (
          <li
            className="metric"
            key={metric.id}
            data-testid="metric-card"
            data-metric-id={metric.id}
          >
            <div className="metric-header">
              <span>{new Date(metric.recorded_at).toLocaleString()}</span>
              <span
                className={`source-badge ${
                  metric.source_type === "external_csv"
                    ? "source-imported"
                    : "source-manual"
                }`}
                data-testid="metric-source-badge"
              >
                {metric.source_type === "external_csv" ? "Imported CSV" : "Manual"}
              </span>
            </div>
            <ul className="metric-values">
              {metric.systolic_bp_mm_hg !== null &&
              metric.diastolic_bp_mm_hg !== null ? (
                <li>
                  {metric.systolic_bp_mm_hg}/{metric.diastolic_bp_mm_hg}{" "}
                  mmHg
                </li>
              ) : null}
              {metric.heart_rate_bpm !== null ? (
                <li>{metric.heart_rate_bpm} bpm</li>
              ) : null}
              {metric.steps !== null ? <li>{metric.steps} steps</li> : null}
              {metric.weight_kg !== null ? (
                <li>{metric.weight_kg} kg</li>
              ) : null}
              {metric.blood_glucose_mg_dl !== null ? (
                <li>{metric.blood_glucose_mg_dl} mg/dL</li>
              ) : null}
              {metric.sleep_hours !== null ? (
                <li>{metric.sleep_hours} hours</li>
              ) : null}
            </ul>
            {metric.note ? <p>{metric.note}</p> : null}
            {editingMetricId === metric.id ? (
              <form
                onSubmit={(event) => updateHealthMetric(event, metric.id)}
                data-testid="metric-edit-form"
              >
                <MetricFields metric={metric} />
                <div className="edit-actions">
                  <button type="submit" disabled={metricSaving}>
                    {metricSaving ? "Saving…" : "Save changes"}
                  </button>
                  <button
                    className="secondary"
                    type="button"
                    disabled={metricSaving}
                    onClick={() => setEditingMetricId(null)}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : (
              <div className="edit-actions">
                <button
                  className="secondary"
                  type="button"
                  data-testid="edit-metric-button"
                  disabled={metricSaving}
                  onClick={() => setEditingMetricId(metric.id)}
                >
                  Edit measurement
                </button>
                <button
                  className="secondary"
                  type="button"
                  data-testid="void-metric-button"
                  disabled={metricSaving || voidSaving}
                  onClick={() =>
                    void setRecordVoided(
                      {
                        collection: "metrics",
                        id: metric.id,
                        label: metricLabel(metric),
                      },
                      true,
                    )
                  }
                >
                  Void measurement
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </article>
  );
}
