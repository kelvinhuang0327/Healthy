"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  api,
  type HealthAnalytics,
  type HealthAnalyticsMetric,
  type HealthAnalyticsSeries,
  type Person,
  type SessionSummary,
} from "../../lib/api";
import { formatNumber, TrendChart } from "./trend-chart";

const periodOptions = [
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
  { days: 180, label: "Last 180 days" },
  { days: 365, label: "Last 365 days" },
  { days: 1826, label: "Last 5 years" },
] as const;

function formatPercent(value: number | null): string {
  return value === null ? "Not available" : `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;
}

function directionLabel(direction: HealthAnalyticsSeries["direction"]): string {
  switch (direction) {
    case "up":
      return "Increasing";
    case "down":
      return "Decreasing";
    case "stable":
      return "Stable";
    case "unclear":
      return "No clear trend";
    case "insufficient_data":
      return "Not enough data for trend";
    default:
      return "No data";
  }
}

function groupByChart(summaries: HealthAnalyticsMetric[]): HealthAnalyticsMetric[][] {
  const charts = new Map<string, HealthAnalyticsMetric[]>();
  for (const summary of summaries) {
    charts.set(summary.chart, [...(charts.get(summary.chart) ?? []), summary]);
  }
  return [...charts.values()];
}

function unitLabel(unit: string | null): string {
  return unit ?? "no unit recorded";
}

function SeriesStatistics({ series, unit }: { series: HealthAnalyticsSeries; unit: string | null }) {
  const suffix = unit === null ? "" : ` ${unit}`;
  const withUnit = (value: number | null) =>
    value === null ? "Not available" : `${formatNumber(value)}${suffix}`;

  return (
    <>
      {series.points >= 2 ? (
        <p className="history-value">First: {withUnit(series.first_value)}</p>
      ) : null}
      <p className="history-value">Latest: {withUnit(series.last_value)}</p>
      <p className="history-provenance">
        Median: {withUnit(series.median_value)} &middot; Range: {withUnit(series.min_value)} to{" "}
        {withUnit(series.max_value)}
      </p>
      <p className="history-provenance">{series.points} data point(s)</p>
      <p className="history-provenance">
        Typical change over this period: {formatPercent(series.change_percent)}
      </p>
      <p className="history-provenance">
        Typical daily change: {series.slope_per_day === null
          ? "Not available"
          : `${formatNumber(series.slope_per_day)}${suffix}/day`}
      </p>
      {series.direction === "insufficient_data" ? (
        <p className="history-provenance">
          A trend needs at least 3 readings spread over a day or more.
        </p>
      ) : null}
      {series.direction === "unclear" ? (
        <p className="history-provenance" data-testid="analytics-unclear-note">
          The change depends on a single reading, so no direction is shown.
        </p>
      ) : null}
    </>
  );
}

function MetricCard({ summaries }: { summaries: HealthAnalyticsMetric[] }) {
  const [first] = summaries;
  const isGroup = summaries.length > 1;
  const title = first.chart === "blood_pressure" ? "Blood pressure" : first.label;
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
              label: summary.label,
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
                  <h3>{summary.label}</h3>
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
          No data recorded in the selected period.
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
        setError("Sign in to view Health Analytics.");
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
          setError(reason instanceof Error ? reason.message : "Could not load Health Analytics");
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
          Back to Today
        </Link>
        <h1>Health Analytics</h1>
        <p className="lede">
          Review deterministic changes in the health metrics you have recorded. These summaries
          describe the selected period and do not diagnose or predict health outcomes. Direction
          comes from the typical change between readings, so one unusual reading does not decide it.
        </p>
      </header>

      {authLoading ? <p data-testid="analytics-auth-loading">Loading Health Analytics&hellip;</p> : null}
      {!authLoading && !session ? (
        <p className="error" role="alert" data-testid="analytics-auth-error">
          {error}
        </p>
      ) : null}
      {!authLoading && session && !selectedPerson ? (
        <p data-testid="analytics-no-person">No Person is available for Health Analytics.</p>
      ) : null}

      {!authLoading && session && selectedPerson ? (
        <section className="history-page" data-testid="analytics-page">
          <div className="history-toolbar">
            <label>
              Person
              <select
                value={effectiveSelectedPersonId}
                onChange={(event) => setSelectedPersonId(event.target.value)}
                data-testid="analytics-person-select"
              >
                {persons.map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.display_name} ({person.relationship})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Period
              <select
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
                data-testid="analytics-period"
              >
                {periodOptions.map((option) => (
                  <option key={option.days} value={option.days}>
                    {option.label}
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
          {analyticsLoading ? <p data-testid="analytics-loading">Loading trends&hellip;</p> : null}

          {analytics && !analyticsLoading ? (
            <>
              <section className="trend-grid" data-testid="analytics-grid">
                {groupByChart(analytics.summaries).map((summaries) => (
                  <MetricCard key={`${analyticsKey}:${summaries[0].chart}`} summaries={summaries} />
                ))}
              </section>
              <section className="history-page" data-testid="analytics-labs">
                <h2 className="trend-section-heading">Lab results from confirmed reports</h2>
                {analytics.lab_trends.length === 0 ? (
                  <p className="history-empty" data-testid="analytics-labs-empty">
                    No numeric lab results from confirmed reports in the selected period.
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
                          <h3>
                            {lab.label} ({unitLabel(lab.unit)})
                          </h3>
                          <span className="pill">{directionLabel(lab.direction)}</span>
                        </div>
                        {lab.other_units.length > 0 ? (
                          <p className="history-provenance" data-testid="analytics-lab-unit-note">
                            Also reported as: {lab.other_units.map(unitLabel).join(", ")}. Different
                            units are charted and calculated separately.
                          </p>
                        ) : null}
                        <TrendChart
                          title={`${lab.label} (${unitLabel(lab.unit)})`}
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
    <Suspense fallback={<main><p data-testid="analytics-auth-loading">Loading Health Analytics&hellip;</p></main>}>
      <HealthAnalyticsContent />
    </Suspense>
  );
}
