"use client";

import { Suspense, useEffect, useRef } from "react";
import { strings } from "../lib/strings.ts";
import { ActionListCard, CreateActionCard, OutcomeCard } from "./home/action-cards";
import { AppleHealthCard } from "./home/apple-health-card";
import { AuthForms } from "./home/auth-forms";
import { CsvImportCard } from "./home/csv-import-card";
import { HealthScoreCard } from "./home/health-score-card";
import { HeightCard } from "./home/height-card";
import { LogMetricCard, MetricListCard, RecordLinks } from "./home/metric-cards";
import { AccountBar, PersonBar } from "./home/person-bar";
import { ReportLinksCard } from "./home/report-links-card";
import { LogSymptomCard, SymptomListCard } from "./home/symptom-cards";
import { HomeTabs, TabPanel, useHomeTab } from "./home/tabs";
import { TodayCard } from "./home/today-card";
import { useActionEntry } from "./home/use-action-entry";
import { useHomeData } from "./home/use-home-data";
import { useRecordEntry } from "./home/use-record-entry";
import { VoidedRecordsCard } from "./voided-records";

function HomeContent() {
  const home = useHomeData();
  const records = useRecordEntry(home);
  const actions = useActionEntry(home);
  const { tab, openTab } = useHomeTab();
  const formToOpen = useRef<string | null>(null);
  const { session, selectedPerson: person, personRecordsLoading, personRecordsError } = home;

  // The form is hidden until its tab is open, so focus it afterwards.
  useEffect(() => {
    if (tab === "records" && formToOpen.current) {
      document.querySelector<HTMLInputElement>(`#${formToOpen.current} input`)?.focus();
      formToOpen.current = null;
    }
  }, [tab]);

  function openRecordForm(formId: string) {
    formToOpen.current = formId;
    openTab("records");
  }

  return (
    <main>
      <header className={session ? "home-header" : undefined}>
        <h1>{strings.app.name}</h1>
        {session ? (
          <AccountBar home={home} session={session} />
        ) : (
          <p className="lede">{strings.app.lede}</p>
        )}
      </header>

      <p className="error" role="alert">
        {home.error}
      </p>

      {home.authLoading ? (
        <p data-testid="auth-loading">{strings.auth.checking}</p>
      ) : !session ? (
        <AuthForms home={home} />
      ) : (
        <div className="home">
          <PersonBar home={home} />
          {personRecordsLoading && person ? (
            <p role="status" data-testid="person-data-loading">
              {strings.home.loadingPerson(person.display_name)}
            </p>
          ) : null}
          {personRecordsError ? (
            <button
              className="secondary"
              type="button"
              data-testid="retry-person-data-button"
              onClick={() => home.setPersonLoadAttempt((current) => current + 1)}
            >
              {strings.home.retry}
            </button>
          ) : null}
          {person ? (
            <>
              <HomeTabs tab={tab} openTab={openTab} />
              <TabPanel name="today" tab={tab}>
                <TodayCard
                  person={person}
                  home={home}
                  actions={actions}
                  openRecordForm={openRecordForm}
                />
                <HealthScoreCard person={person} home={home} />
              </TabPanel>
              <TabPanel name="records" tab={tab}>
                <RecordLinks person={person} />
                <LogMetricCard person={person} home={home} records={records} />
                <LogSymptomCard person={person} home={home} records={records} />
                <MetricListCard person={person} home={home} records={records} />
                <SymptomListCard person={person} home={home} records={records} />
                <HeightCard person={person} records={records} />
              </TabPanel>
              <TabPanel name="actions" tab={tab}>
                <CreateActionCard person={person} actions={actions} />
                <ActionListCard person={person} home={home} actions={actions} />
                {home.healthActions.some((action) => action.status === "done") ? (
                  <OutcomeCard person={person} home={home} actions={actions} />
                ) : null}
              </TabPanel>
              <TabPanel name="data" tab={tab}>
                <ReportLinksCard person={person} />
                <AppleHealthCard key={person.id} person={person} home={home} />
                <CsvImportCard person={person} home={home} records={records} />
                <VoidedRecordsCard
                  personName={person.display_name}
                  records={home.voidedRecords}
                  loading={personRecordsLoading}
                  failed={personRecordsError}
                  busy={records.voidSaving}
                  onRestore={(record) => void records.setRecordVoided(record, false)}
                />
              </TabPanel>
            </>
          ) : null}
        </div>
      )}
    </main>
  );
}

export default function Home() {
  return (
    <Suspense
      fallback={
        <main>
          <p data-testid="auth-loading">{strings.auth.checking}</p>
        </main>
      }
    >
      <HomeContent />
    </Suspense>
  );
}
