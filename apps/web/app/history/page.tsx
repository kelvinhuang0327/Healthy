"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  api,
  errorText,
  type HealthHistoryItem,
  type HealthHistoryKind,
  type Person,
  type SessionSummary,
} from "../../lib/api";
import { historyText } from "../../lib/api-text.ts";
import { formatDateTime } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import { ShowMore, useShownCount } from "../show-more";

type HistoryFilter = "all" | HealthHistoryKind;

const historyFilters: HistoryFilter[] = [
  "all",
  "symptom",
  "metric",
  "report_observation",
  "action_outcome",
];

const t = strings.history;

export default function HealthHistoryPage() {
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [selectedPerson, setSelectedPerson] = useState<Person | null>(null);
  const [history, setHistory] = useState<HealthHistoryItem[]>([]);
  const [filter, setFilter] = useState<HistoryFilter>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const { shown, showMore } = useShownCount(filter);

  useEffect(() => {
    let cancelled = false;

    async function loadHistory() {
      try {
        const [current, persons] = await Promise.all([
          api.session(),
          api.persons(),
        ]);
        const requestedPersonId = new URLSearchParams(window.location.search).get(
          "person_id",
        );
        const person =
          persons.find((candidate) => candidate.id === requestedPersonId) ??
          persons.find((candidate) => candidate.is_default) ??
          persons[0] ??
          null;
        if (cancelled) {
          return;
        }
        setSession(current);
        setSelectedPerson(person);
        if (!person) {
          setLoading(false);
          return;
        }
        const rows = await api.healthHistory(person.id);
        if (!cancelled) {
          setHistory(rows);
          setLoading(false);
        }
      } catch (reason) {
        if (!cancelled) {
          setError(errorText(reason, t.loadFailed));
          setLoading(false);
        }
      }
    }

    void loadHistory();
    return () => {
      cancelled = true;
    };
  }, []);

  const visibleHistory = useMemo(
    () =>
      filter === "all"
        ? history
        : history.filter((item) => item.kind === filter),
    [filter, history],
  );

  return (
    <main>
      <header>
        <Link className="back-link" href="/">
          {strings.app.backToToday}
        </Link>
        <h1>{t.title}</h1>
        <p className="lede">
          {t.lede}
        </p>
      </header>

      {error ? (
        <p className="error" role="alert" data-testid="history-error">
          {error}
        </p>
      ) : null}

      {loading ? (
        <p data-testid="history-loading">{t.loading}</p>
      ) : session && selectedPerson ? (
        <section className="history-page" data-testid="history-page">
          <div className="history-toolbar">
            <p>{t.forPerson(selectedPerson.display_name)}</p>
            <a className="history-link" href={api.summaryExportUrl(selectedPerson.id)}
              data-testid="summary-export-link">{strings.dataTab.summary}</a>
            <div className="history-filters" role="group" aria-label={t.filterLabel}>
              {historyFilters.map((option) => (
                <button
                  className="history-filter"
                  key={option}
                  type="button"
                  aria-pressed={filter === option}
                  data-testid={`history-filter-${option}`}
                  onClick={() => setFilter(option)}
                >
                  {t.filters[option]}
                </button>
              ))}
            </div>
          </div>

          {history.length === 0 ? (
            <p className="history-empty" data-testid="history-empty">
              {t.empty}
            </p>
          ) : visibleHistory.length === 0 ? (
            <p className="history-empty" data-testid="history-filter-empty">
              {t.filterEmpty(t.filters[filter])}
            </p>
          ) : (
            <ol className="history-list" data-testid="history-list">
              {visibleHistory.slice(0, shown).map((item) => {
                const text = historyText(item);
                return (
                  <li
                    className="history-item"
                    key={item.id}
                    data-testid="history-item"
                    data-history-kind={item.kind}
                    data-source-id={item.source.id}
                  >
                    <div className="history-item-heading">
                      <span className="history-kind">{t.kinds[item.kind]}</span>
                      <time dateTime={item.occurred_at}>{formatDateTime(item.occurred_at)}</time>
                    </div>
                    <h2>{text.title}</h2>
                    {text.primary_value ? (
                      <p className="history-value">
                        {text.primary_value}
                        {item.unit ? ` ${item.unit}` : ""}
                      </p>
                    ) : null}
                    {text.detail ? <p>{text.detail}</p> : null}
                    {item.source.report_source_name ? (
                      <p className="history-provenance">
                        {strings.common.source(item.source.report_source_name)}
                      </p>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          )}
          <ShowMore shown={shown} total={visibleHistory.length} onShowMore={showMore} />
        </section>
      ) : !error ? (
        <p data-testid="history-no-person">{t.noPerson}</p>
      ) : null}
    </main>
  );
}
