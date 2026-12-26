import type { Person, SymptomLog } from "../../lib/api";
import { localDateTimeInputValue } from "../../lib/format";
import { symptomLabel, VoidNotice } from "../voided-records";
import type { HomeData } from "./use-home-data";
import type { RecordEntry } from "./use-record-entry";

// The same fields for a new symptom and for editing a saved one.
function SymptomFields({ symptomLog }: { symptomLog?: SymptomLog }) {
  return (
    <>
      <label>
        Symptom
        <input
          name="symptom"
          maxLength={120}
          defaultValue={symptomLog?.symptom}
          required
        />
      </label>
      <label>
        Occurred at
        <input
          name="occurred_at"
          type="datetime-local"
          defaultValue={symptomLog ? localDateTimeInputValue(symptomLog.occurred_at) : undefined}
          required
        />
      </label>
      <label>
        Severity (1-5)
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
        Duration (minutes, optional)
        <input
          name="duration_minutes"
          type="number"
          min={1}
          defaultValue={symptomLog?.duration_minutes ?? ""}
        />
      </label>
      <label>
        Estimated start date (optional)
        <input
          name="estimated_start_date"
          type="date"
          defaultValue={symptomLog?.estimated_start_date ?? ""}
        />
      </label>
      <label>
        Estimated duration (days, optional)
        <input
          name="estimated_duration_days"
          type="number"
          min={1}
          max={36500}
          defaultValue={symptomLog?.estimated_duration_days ?? ""}
        />
      </label>
      <label>
        Note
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
      <h2>Log a symptom for {person.display_name}</h2>
      <form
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
            ? "Saving symptom…"
            : personRecordsLoading
              ? "Loading records…"
              : "Save symptom"}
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
      <h2>Symptom timeline for {person.display_name}</h2>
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
          <li data-testid="symptom-loading">Loading symptoms…</li>
        ) : personRecordsError ? (
          <li data-testid="symptom-load-error">Symptoms could not be loaded.</li>
        ) : symptomLogs.length === 0 ? (
          <li className="metric" data-testid="symptom-empty-state">
            No symptoms recorded yet.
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
              {new Date(symptomLog.occurred_at).toLocaleString()}
            </span>
            <ul className="metric-values">
              <li>Severity {symptomLog.severity}/5</li>
              {symptomLog.duration_minutes !== null ? (
                <li>{symptomLog.duration_minutes} minutes</li>
              ) : null}
              {symptomLog.estimated_duration_days !== null ? (
                <li>Estimated {symptomLog.estimated_duration_days} days</li>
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
                    {symptomSaving ? "Saving…" : "Save changes"}
                  </button>
                  <button
                    className="secondary"
                    type="button"
                    disabled={symptomSaving}
                    onClick={() => setEditingSymptomId(null)}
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
                  data-testid="edit-symptom-button"
                  disabled={symptomSaving}
                  onClick={() => setEditingSymptomId(symptomLog.id)}
                >
                  Edit symptom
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
                  Void symptom
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </article>
  );
}
