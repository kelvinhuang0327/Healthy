import { type FormEvent, useState } from "react";
import {
  api,
  errorText,
  type AppleHealthImportSummary,
  type Person,
} from "../../lib/api";
import { codeLabel } from "../../lib/api-text.ts";
import { formatDate, formatNumber } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import type { HomeData } from "./use-home-data";

const t = strings.appleHealth;
const MAX_FILE_BYTES = 500 * 1024 * 1024;

// A plain date is a calendar day, so it must not move with the browser's timezone.
function day(value: string): string {
  return formatDate(`${value}T00:00:00`);
}

function KindSummary({ item }: { item: AppleHealthImportSummary["kinds"][number] }) {
  return (
    <li className="metric" data-testid={`apple-health-kind-${item.kind}`}>
      <strong>{codeLabel(t.kinds, item.kind)}</strong>
      <span>
        {item.first_date === null || item.last_date === null
          ? t.noDays
          : item.first_date === item.last_date
            ? t.oneDay(day(item.first_date))
            : t.days(formatNumber(item.day_count), day(item.first_date), day(item.last_date))}
      </span>
      {item.new_count + item.duplicate_count > 0 ? (
        <span>{t.counts(formatNumber(item.new_count), formatNumber(item.duplicate_count))}</span>
      ) : null}
      {item.skipped.map(({ reason, count }) => (
        <span className="muted" key={reason}>
          {t.skipped(formatNumber(count), codeLabel(t.reasons, reason))}
        </span>
      ))}
    </li>
  );
}

// Choose a file, look at what it would add, then confirm. The page gives this card the
// person's id as its key, so a file chosen for one person is never sent for another.
export function AppleHealthCard({ person, home }: { person: Person; home: HomeData }) {
  const { selectedPersonIdRef, setError, setMetrics, refreshRecordSummaries } = home;
  const [file, setFile] = useState<File | null>(null);
  const [summary, setSummary] = useState<AppleHealthImportSummary | null>(null);
  const [busy, setBusy] = useState<"reading" | "importing" | null>(null);

  async function send(confirmed: boolean) {
    setError("");
    if (busy) {
      return;
    }
    if (!file) {
      setError(t.fileRequired);
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setError(t.fileTooLarge);
      return;
    }
    setSummary(null);
    setBusy(confirmed ? "importing" : "reading");
    try {
      const result = await api.importAppleHealth(person.id, file, confirmed);
      setSummary(result);
      if (confirmed && selectedPersonIdRef.current === person.id) {
        try {
          const rows = await api.healthMetrics(person.id);
          if (selectedPersonIdRef.current === person.id) {
            setMetrics(rows);
          }
        } catch {
          setError(t.refreshFailed);
        }
        await refreshRecordSummaries(person.id);
      }
    } catch (reason) {
      if (selectedPersonIdRef.current === person.id) {
        setError(errorText(reason, t.failed));
      }
    } finally {
      setBusy(null);
    }
  }

  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send(false);
  }

  const totals = summary
    ? ([summary.new_count, summary.duplicate_count, summary.skipped_count].map(formatNumber) as [
        string,
        string,
        string,
      ])
    : null;
  return (
    <article className="card" data-testid="apple-health-card">
      <h2>{t.title(person.display_name)}</h2>
      <p className="muted">{t.intro}</p>
      <details className="help" data-testid="apple-health-export-steps">
        <summary>{t.exportTitle}</summary>
        <ol>
          {t.exportSteps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </details>
      <details className="help" data-testid="apple-health-methods">
        <summary>{t.methodTitle}</summary>
        <ul>
          {t.methods.map((method) => (
            <li key={method}>{method}</li>
          ))}
        </ul>
      </details>
      <form onSubmit={preview} data-testid="apple-health-form">
        <label>
          {t.file}
          <input
            type="file"
            accept=".zip,.xml,application/zip,text/xml"
            disabled={busy !== null}
            data-testid="apple-health-file-input"
            onChange={(event) => {
              setFile(event.currentTarget.files?.[0] ?? null);
              setSummary(null);
              setError("");
            }}
          />
        </label>
        <p className="muted">{t.privacy}</p>
        <button
          type="submit"
          disabled={busy !== null}
          data-testid="apple-health-preview-button"
        >
          {t.preview}
        </button>
      </form>
      <p role="status" data-testid="apple-health-status">
        {busy ? t[busy] : null}
      </p>
      {summary && totals ? (
        <div className="import-summary" data-testid="apple-health-summary">
          <h3>{summary.imported ? t.doneTitle : t.previewTitle}</h3>
          <p data-testid="apple-health-total">
            {summary.imported ? t.done(...totals) : t.total(...totals)}
          </p>
          <ul className="metrics">
            {summary.kinds.map((item) => (
              <KindSummary key={item.kind} item={item} />
            ))}
          </ul>
          {summary.ignored_record_count > 0 ? (
            <p className="muted" data-testid="apple-health-ignored">
              {t.ignored(formatNumber(summary.ignored_record_count))}
            </p>
          ) : null}
          {summary.imported ? null : summary.new_count > 0 ? (
            <div className="edit-actions">
              <button
                type="button"
                data-testid="apple-health-confirm-button"
                onClick={() => void send(true)}
              >
                {t.confirm(formatNumber(summary.new_count))}
              </button>
              <button
                className="secondary"
                type="button"
                data-testid="apple-health-cancel-button"
                onClick={() => setSummary(null)}
              >
                {strings.common.cancel}
              </button>
            </div>
          ) : (
            <p data-testid="apple-health-nothing-new">{t.nothingNew}</p>
          )}
        </div>
      ) : null}
    </article>
  );
}
