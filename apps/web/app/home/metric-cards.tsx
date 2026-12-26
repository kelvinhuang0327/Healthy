import type { HealthMetric, Person } from "../../lib/api";
import {
  formatDateTime,
  localDateTimeInputValue,
  metricReadings,
  metricSource,
} from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import { ShowMore, useShownCount } from "../show-more";
import { metricLabel, VoidNotice } from "../voided-records";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

const t = strings.metrics;

export function RecordLinks({ person }: { person: Person }) {
  const query = `person_id=${encodeURIComponent(person.id)}`;
  return (
    <p className="tab-links">
      <a className="back-link" data-testid="history-link" href={`/history?${query}`}>
        {strings.recordsTab.history}
      </a>
      <a className="back-link" data-testid="analytics-link" href={`/analytics?${query}`}>
        {strings.recordsTab.analytics}
      </a>
    </p>
  );
}

// The same fields for a new measurement and for editing a saved one.
function MetricFields({ metric }: { metric?: HealthMetric }) {
  return (
    <>
      <label>
        {t.recordedAt}
        <input
          name="recorded_at"
          type="datetime-local"
          defaultValue={metric ? localDateTimeInputValue(metric.recorded_at) : undefined}
          required={Boolean(metric)}
        />
      </label>
      <label>
        {t.systolic}
        <input
          name="systolic_bp_mm_hg"
          type="number"
          min={30}
          max={300}
          defaultValue={metric?.systolic_bp_mm_hg ?? ""}
        />
      </label>
      <label>
        {t.diastolic}
        <input
          name="diastolic_bp_mm_hg"
          type="number"
          min={20}
          max={200}
          defaultValue={metric?.diastolic_bp_mm_hg ?? ""}
        />
      </label>
      <label>
        {t.heartRate}
        <input
          name="heart_rate_bpm"
          type="number"
          min={20}
          max={300}
          defaultValue={metric?.heart_rate_bpm ?? ""}
        />
      </label>
      <label>
        {t.steps}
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
        {t.weight}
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
        {t.glucose}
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
        {t.sleep}
        <input
          name="sleep_hours"
          type="number"
          step="0.01"
          defaultValue={metric?.sleep_hours ?? ""}
        />
      </label>
      <label>
        {strings.common.note}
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
      <h2>{t.logTitle(person.display_name)}</h2>
      <form
        id="log-metric"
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
            ? t.saving
            : personRecordsLoading
              ? strings.common.loadingRecords
              : t.save}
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
  const { shown, showMore } = useShownCount(person.id);
  return (
    <article className="card">
      <h2>{t.listTitle(person.display_name)}</h2>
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
          <li data-testid="metric-loading">{t.loading}</li>
        ) : personRecordsError ? (
          <li data-testid="metric-load-error">
            {t.loadFailed}
          </li>
        ) : metrics.length === 0 ? (
          <li className="metric" data-testid="metric-empty-state">
            {t.empty}
          </li>
        ) : null}
        {metrics.slice(0, shown).map((metric) => (
          <li
            className="metric"
            key={metric.id}
            data-testid="metric-card"
            data-metric-id={metric.id}
          >
            <div className="metric-header">
              <span>{formatDateTime(metric.recorded_at)}</span>
              <span
                className={`source-badge ${
                  metric.source_type === "external_csv"
                    ? "source-imported"
                    : "source-manual"
                }`}
                data-testid="metric-source-badge"
              >
                {metricSource(metric)}
              </span>
            </div>
            <ul className="metric-values">
              {metricReadings(metric).map((reading) => (
                <li key={reading.name}>{reading.value}</li>
              ))}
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
                    {metricSaving ? strings.common.saving : strings.common.saveChanges}
                  </button>
                  <button
                    className="secondary"
                    type="button"
                    disabled={metricSaving}
                    onClick={() => setEditingMetricId(null)}
                  >
                    {strings.common.cancel}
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
                  {t.edit}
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
                  {t.void}
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <ShowMore shown={shown} total={metrics.length} onShowMore={showMore} />
    </article>
  );
}
