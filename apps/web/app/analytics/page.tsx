"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  api,
  errorText,
  type HealthAnalytics,
  type HealthAnalyticsMetric,
  type HealthAnalyticsSeries,
  type Person,
  type SessionSummary,
} from "../../lib/api";
import { codeLabel, personOption } from "../../lib/api-text.ts";
import { formatNumber, unitLabel } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import { formatReading, TrendChart } from "./trend-chart";

const t = strings.analytics;

const periods = [30, 90, 180, 365, 1826] as const;

function metricName(code: string, label: string): string {
  const name = codeLabel(strings.metrics.names, code);
  return name === code ? label : name;
}

function formatPercent(value: number | null): string {
  return value === null
    ? t.notAvailable
    : `${value > 0 ? "+" : ""}${formatNumber(Number(value.toFixed(1)))}%`;
}

function directionLabel(direction: HealthAnalyticsSeries["direction"]): string {
  return codeLabel(t.directions, direction);
}

function groupByChart(summaries: HealthAnalyticsMetric[]): HealthAnalyticsMetric[][] {
  const charts = new Map<string, HealthAnalyticsMetric[]>();
  for (const summary of summaries) {
    charts.set(summary.chart, [...(charts.get(summary.chart) ?? []), summary]);
  }
  return [...charts.values()];
}

function labUnitLabel(unit: string | null): string {
  return unit ?? t.noUnit;
}

function SeriesStatistics({ series, unit }: { series: HealthAnalyticsSeries; unit: string | null }) {
  const suffix = unit === null ? "" : ` ${unitLabel(unit)}`;
  const withUnit = (value: number | null) =>
    value === null ? t.notAvailable : `${formatReading(value)}${suffix}`;

  return (
    <>
      {series.points >= 2 ? (
        <p className="history-value">{t.first(withUnit(series.first_value))}</p>
      ) : null}
      <p className="history-value">{t.latest(withUnit(series.last_value))}</p>
      <p className="history-provenance">
        {t.medianAndRange(
          withUnit(series.median_value),
          withUnit(series.min_value),
          withUnit(series.max_value),
        )}
      </p>
      <p className="history-provenance">{t.points(formatNumber(series.points))}</p>
      <p className="history-provenance">{t.change(formatPercent(series.change_percent))}</p>
      <p className="history-provenance">{t.dailyChange(withUnit(series.slope_per_day))}</p>
      {series.direction === "insufficient_data" ? (
        <p className="history-provenance">
          {t.trendNeeds}
        </p>
      ) : null}
      {series.direction === "unclear" ? (
        <p className="history-provenance" data-testid="analytics-unclear-note">
          {t.unclearNote}
        </p>
      ) : null}
    </>
  );
}

function MetricCard({ summaries }: { summaries: HealthAnalyticsMetric[] }) {
  const [first] = summaries;
  const isGroup = summaries.length > 1;
  const title = metricName(first.chart, first.label);
  const hasData = summaries.some((summary) => summary.points > 0);

  return (
    <article
      className="card"
      data-testid="analytics-card"
      data-analytics-metric={isGroup ? first.chart : first.metric}
    >
      <div className="session">
        <h2>{title}</h2>
        {isGroup && hasData ? null : (
          <span className="pill">{directionLabel(first.direction)}</span>
        )}
      </div>
      {hasData ? (
        <>
          <TrendChart
            title={title}
            unit={first.unit}
            series={summaries.map((summary) => ({
              label: metricName(summary.metric, summary.label),
              points: summary.series,
            }))}
          />
          {summaries.map((summary) =>
            isGroup ? (
              <section
                className="trend-series"
                key={summary.metric}
                data-testid="analytics-series"
                data-analytics-metric={summary.metric}
              >
                <div className="session">
                  <h3>{metricName(summary.metric, summary.label)}</h3>
                  <span className="pill">{directionLabel(summary.direction)}</span>
                </div>
                <SeriesStatistics series={summary} unit={summary.unit} />
              </section>
            ) : (
              <SeriesStatistics key={summary.metric} series={summary} unit={summary.unit} />
            ),
          )}
        </>
      ) : (
        <p className="history-empty" data-testid="analytics-no-data">
          {t.empty}
        </p>
      )}
    </article>
  );
}

function HealthAnalyticsContent() {
  const searchParams = useSearchParams();
  const requestedPersonId = searchParams.get("person_id");
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [persons, setPersons] = useState<Person[]>([]);
  const [selectedPersonId, setSelectedPersonId] = useState<string | null>(null);
  const [days, setDays] = useState(90);
  const [analytics, setAnalytics] = useState<HealthAnalytics | null>(null);
  const [loadedAnalyticsKey, setLoadedAnalyticsKey] = useState<string | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.session(), api.persons()])
      .then(([current, rows]) => {
        setSession(current);
        setPersons(rows);
        const requested = rows.find((person) => person.id === requestedPersonId);
        setSelectedPersonId(
          requested?.id ?? rows.find((person) => person.is_default)?.id ?? rows[0]?.id ?? null,
        );
        setError("");
      })
      .catch(() => {
        setSession(null);
        setPersons([]);
        setSelectedPersonId(null);
        setError(t.signIn);
      })
      .finally(() => setAuthLoading(false));
  }, [requestedPersonId]);

  const selectedPerson =
    persons.find((person) => person.id === selectedPersonId) ??
    persons.find((person) => person.is_default) ??
    persons[0];
  const effectiveSelectedPersonId = selectedPerson?.id;
  const analyticsKey = effectiveSelectedPersonId
    ? `${effectiveSelectedPersonId}:${days}`
    : null;
  const analyticsLoading = Boolean(analyticsKey && loadedAnalyticsKey !== analyticsKey);

  useEffect(() => {
    if (!effectiveSelectedPersonId) {
      return;
    }
    let cancelled = false;
    api
      .healthAnalytics(effectiveSelectedPersonId, days)
      .then((result) => {
        if (!cancelled) {
          setAnalytics(result);
          setLoadedAnalyticsKey(analyticsKey);
          setError("");
        }
      })
      .catch((reason) => {
        if (!cancelled) {
          setAnalytics(null);
          setLoadedAnalyticsKey(analyticsKey);
          setError(errorText(reason, t.loadFailed));
        }
      })
      ;
    return () => {
      cancelled = true;
    };
  }, [analyticsKey, days, effectiveSelectedPersonId]);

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

      {authLoading ? <p data-testid="analytics-auth-loading">{t.loading}</p> : null}
      {!authLoading && !session ? (
        <p className="error" role="alert" data-testid="analytics-auth-error">
          {error}
        </p>
      ) : null}
      {!authLoading && session && !selectedPerson ? (
        <p data-testid="analytics-no-person">{t.noPerson}</p>
      ) : null}

      {!authLoading && session && selectedPerson ? (
        <section className="history-page" data-testid="analytics-page">
          <div className="history-toolbar">
            <label>
              {strings.common.person}
              <select
                value={effectiveSelectedPersonId}
                onChange={(event) => setSelectedPersonId(event.target.value)}
                data-testid="analytics-person-select"
              >
                {persons.map((person) => (
                  <option key={person.id} value={person.id}>
                    {personOption(person)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t.period}
              <select
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
                data-testid="analytics-period"
              >
                {periods.map((period) => (
                  <option key={period} value={period}>
                    {t.periods[period]}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {error ? (
            <p className="error" role="alert" data-testid="analytics-error">
              {error}
            </p>
          ) : null}
          {analyticsLoading ? <p data-testid="analytics-loading">{t.loadingTrends}</p> : null}

          {analytics && !analyticsLoading ? (
            <>
              <section className="trend-grid" data-testid="analytics-grid">
                {groupByChart(analytics.summaries).map((summaries) => (
                  <MetricCard key={`${analyticsKey}:${summaries[0].chart}`} summaries={summaries} />
                ))}
              </section>
              <section className="history-page" data-testid="analytics-labs">
                <h2 className="trend-section-heading">{t.labsTitle}</h2>
                {analytics.lab_trends.length === 0 ? (
                  <p className="history-empty" data-testid="analytics-labs-empty">
                    {t.labsEmpty}
                  </p>
                ) : (
                  <div className="trend-grid">
                    {analytics.lab_trends.map((lab) => (
                      <article
                        className="card"
                        key={`${analyticsKey}:${lab.code}:${lab.unit ?? ""}`}
                        data-testid="analytics-lab-card"
                        data-analytics-lab-code={lab.code}
                        data-analytics-lab-unit={lab.unit ?? ""}
                      >
                        <div className="session">
                          <h3>{t.labTitle(lab.label, labUnitLabel(lab.unit))}</h3>
                          <span className="pill">{directionLabel(lab.direction)}</span>
                        </div>
                        {lab.other_units.length > 0 ? (
                          <p className="history-provenance" data-testid="analytics-lab-unit-note">
                            {t.otherUnits(lab.other_units.map(labUnitLabel).join("、"))}
                          </p>
                        ) : null}
                        <TrendChart
                          title={t.labTitle(lab.label, labUnitLabel(lab.unit))}
                          unit={lab.unit}
                          series={[{ label: lab.label, points: lab.series }]}
                        />
                        <SeriesStatistics series={lab} unit={lab.unit} />
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </>
          ) : null}
        </section>
      ) : null}
    </main>
  );
}

export default function HealthAnalyticsPage() {
  return (
    <Suspense fallback={<main><p data-testid="analytics-auth-loading">{t.loading}</p></main>}>
      <HealthAnalyticsContent />
    </Suspense>
  );
}
