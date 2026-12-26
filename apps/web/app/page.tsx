"use client";

import { ActionListCard, CreateActionCard, OutcomeCard } from "./home/action-cards";
import { AuthForms } from "./home/auth-forms";
import { CsvImportCard } from "./home/csv-import-card";
import { HealthScoreCard } from "./home/health-score-card";
import { HeightCard } from "./home/height-card";
import { LogMetricCard, MetricListCard } from "./home/metric-cards";
import { AccountCard, AddPersonCard } from "./home/person-cards";
import { LogSymptomCard, SymptomListCard } from "./home/symptom-cards";
import { TodayCard } from "./home/today-card";
import { useActionEntry } from "./home/use-action-entry";
import { useHomeData } from "./home/use-home-data";
import { useRecordEntry } from "./home/use-record-entry";
import { VoidedRecordsCard } from "./voided-records";

export default function Home() {
  const home = useHomeData();
  const records = useRecordEntry(home);
  const actions = useActionEntry(home);
  const { session, selectedPerson: person, personRecordsLoading, personRecordsError } = home;

  return (
    <main>
      <header>
        <h1>Healthy</h1>
        <p className="lede">
          Keep a private record of health measurements, symptoms, daily actions, and reminders.
        </p>
      </header>

      <p className="error" role="alert">
        {home.error}
      </p>

      {session && personRecordsLoading ? (
        <p role="status" data-testid="person-data-loading">
          Loading records for {person?.display_name}…
        </p>
      ) : null}
      {session && personRecordsError ? (
        <button
          className="secondary"
          type="button"
          data-testid="retry-person-data-button"
          onClick={() => home.setPersonLoadAttempt((current) => current + 1)}
        >
          Retry loading records
        </button>
      ) : null}

      {home.authLoading ? (
        <p data-testid="auth-loading">Checking your saved session…</p>
      ) : !session ? (
        <AuthForms home={home} />
      ) : (
        <section className="grid" aria-label="Authenticated account">
          <AccountCard home={home} session={session} />
          {person ? <HealthScoreCard person={person} home={home} /> : null}
          <AddPersonCard home={home} />
          {person ? (
            <>
              <HeightCard person={person} records={records} />
              <CreateActionCard person={person} actions={actions} />
              <ActionListCard person={person} home={home} actions={actions} />
              {home.healthActions.some((action) => action.status === "done") ? (
                <OutcomeCard person={person} home={home} actions={actions} />
              ) : null}
              <LogSymptomCard person={person} home={home} records={records} />
              <SymptomListCard person={person} home={home} records={records} />
              <LogMetricCard person={person} home={home} records={records} />
              <CsvImportCard person={person} home={home} records={records} />
              <MetricListCard person={person} home={home} records={records} />
              <VoidedRecordsCard
                personName={person.display_name}
                records={home.voidedRecords}
                loading={personRecordsLoading}
                failed={personRecordsError}
                busy={records.voidSaving}
                onRestore={(record) => void records.setRecordVoided(record, false)}
              />
              <TodayCard person={person} home={home} actions={actions} />
            </>
          ) : null}
        </section>
      )}
    </main>
  );
}
