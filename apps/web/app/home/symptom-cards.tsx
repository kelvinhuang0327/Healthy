import type { Person, SymptomLog } from "../../lib/api";
import { formatDateTime, formatNumber, localDateTimeInputValue } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import { symptomLabel, VoidNotice } from "../voided-records";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

const t = strings.symptoms;

// The same fields for a new symptom and for editing a saved one.
function SymptomFields({ symptomLog }: { symptomLog?: SymptomLog }) {
  return (
    <>
      <label>
        {t.symptom}
        <input
          name="symptom"
          maxLength={120}
          defaultValue={symptomLog?.symptom}
          required
        />
      </label>
      <label>
        {t.occurredAt}
        <input
          name="occurred_at"
          type="datetime-local"
          defaultValue={symptomLog ? localDateTimeInputValue(symptomLog.occurred_at) : undefined}
          required
        />
      </label>
      <label>
        {t.severity}
        <input
          name="severity"
          type="number"
          min={1}
          max={5}
          defaultValue={symptomLog?.severity}
          required
        />
      </label>
      <label>
        {t.duration}
        <input
          name="duration_minutes"
          type="number"
          min={1}
          defaultValue={symptomLog?.duration_minutes ?? ""}
        />
      </label>
      <label>
        {t.startDate}
        <input
          name="estimated_start_date"
          type="date"
          defaultValue={symptomLog?.estimated_start_date ?? ""}
        />
      </label>
      <label>
        {t.durationDays}
        <input
          name="estimated_duration_days"
          type="number"
          min={1}
          max={36500}
          defaultValue={symptomLog?.estimated_duration_days ?? ""}
        />
      </label>
      <label>
        {strings.common.note}
        <input
          name="note"
          maxLength={2000}
          defaultValue={symptomLog?.note ?? ""}
        />
      </label>
    </>
  );
}

export function LogSymptomCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const { personRecordsLoading } = home;
  const { createSymptomLog, symptomSaving } = records;
  return (
    <article className="card">
      <h2>{t.logTitle(person.display_name)}</h2>
      <form
        id="log-symptom"
        key={person.id}
        onSubmit={createSymptomLog}
        data-testid="symptom-form"
      >
        <SymptomFields />
        <button
          type="submit"
          disabled={symptomSaving || personRecordsLoading}
        >
          {symptomSaving
            ? t.saving
            : personRecordsLoading
              ? strings.common.loadingRecords
              : t.save}
        </button>
      </form>
    </article>
  );
}

export function SymptomListCard({ person, home, records }: {
  person: Person;
  home: HomeData;
  records: RecordEntry;
}) {
  const {
    symptomLogs,
    personRecordsLoading,
    personRecordsError,
    voidNotice,
    editingSymptomId,
    setEditingSymptomId,
  } = home;
  const { symptomSaving, voidSaving, setRecordVoided, updateSymptomLog } = records;
  return (
    <article className="card">
      <h2>{t.listTitle(person.display_name)}</h2>
      {voidNotice?.collection === "symptoms" ? (
        <VoidNotice
          key={voidNotice.id}
          record={voidNotice}
          busy={voidSaving}
          onUndo={(record) => void setRecordVoided(record, false)}
        />
      ) : null}
      <ul className="metrics" data-testid="symptom-list">
        {personRecordsLoading ? (
          <li data-testid="symptom-loading">{t.loading}</li>
        ) : personRecordsError ? (
          <li data-testid="symptom-load-error">{t.loadFailed}</li>
        ) : symptomLogs.length === 0 ? (
          <li className="metric" data-testid="symptom-empty-state">
            {t.empty}
          </li>
        ) : null}
        {symptomLogs.map((symptomLog) => (
          <li
            className="metric"
            key={symptomLog.id}
            data-testid="symptom-card"
            data-symptom-id={symptomLog.id}
          >
            <strong>{symptomLog.symptom}</strong>
            <span>
              {formatDateTime(symptomLog.occurred_at)}
            </span>
            <ul className="metric-values">
              <li>{t.severityValue(symptomLog.severity)}</li>
              {symptomLog.duration_minutes !== null ? (
                <li>{t.minutes(formatNumber(symptomLog.duration_minutes))}</li>
              ) : null}
              {symptomLog.estimated_duration_days !== null ? (
                <li>{t.estimatedDays(formatNumber(symptomLog.estimated_duration_days))}</li>
              ) : null}
            </ul>
            {symptomLog.note ? <p>{symptomLog.note}</p> : null}
            {editingSymptomId === symptomLog.id ? (
              <form
                onSubmit={(event) => updateSymptomLog(event, symptomLog.id)}
                data-testid="symptom-edit-form"
              >
                <SymptomFields symptomLog={symptomLog} />
                <div className="edit-actions">
                  <button type="submit" disabled={symptomSaving}>
                    {symptomSaving ? strings.common.saving : strings.common.saveChanges}
                  </button>
                  <button
                    className="secondary"
                    type="button"
                    disabled={symptomSaving}
                    onClick={() => setEditingSymptomId(null)}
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
                  data-testid="edit-symptom-button"
                  disabled={symptomSaving}
                  onClick={() => setEditingSymptomId(symptomLog.id)}
                >
                  {t.edit}
                </button>
                <button
                  className="secondary"
                  type="button"
                  data-testid="void-symptom-button"
                  disabled={symptomSaving || voidSaving}
                  onClick={() =>
                    void setRecordVoided(
                      {
                        collection: "symptoms",
                        id: symptomLog.id,
                        label: symptomLabel(symptomLog),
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
    </article>
  );
}
