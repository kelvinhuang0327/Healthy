"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  api,
  type ActionRecommendations,
  type AssistantToday,
  type DueHealthActionReminder,
  type ExternalMetricCsvImportSummary,
  type HealthAction,
  type HealthActionReminder,
  type HealthMetric,
  type HealthScore,
  type NotificationCapabilities,
  type Person,
  type RiskAlerts,
  type SessionSummary,
  type SymptomLog,
  type VoidedRecords,
} from "../../lib/api";
import type { VoidableRecord } from "../voided-records";

// The one place that reads the home page's records. Every tab shows what this hook
// loaded, so opening another tab sends no request.
export function useHomeData() {
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [persons, setPersons] = useState<Person[]>([]);
  const [selectedPersonId, setSelectedPersonId] = useState<string | null>(
    null,
  );
  const [metrics, setMetrics] = useState<HealthMetric[]>([]);
  const [personLoadAttempt, setPersonLoadAttempt] = useState(0);
  const [completedPersonLoad, setCompletedPersonLoad] = useState<{
    personId: string;
    attempt: number;
  } | null>(null);
  const [failedPersonLoad, setFailedPersonLoad] = useState<{
    personId: string;
    attempt: number;
  } | null>(null);
  const [healthScore, setHealthScore] = useState<HealthScore | null>(null);
  const [symptomLogs, setSymptomLogs] = useState<SymptomLog[]>([]);
  const [healthActions, setHealthActions] = useState<HealthAction[]>([]);
  const [actionReminders, setActionReminders] = useState<
    Record<string, HealthActionReminder | null>
  >({});
  const [dueReminders, setDueReminders] = useState<DueHealthActionReminder[]>([]);
  const [notificationCapabilities, setNotificationCapabilities] =
    useState<NotificationCapabilities | null>(null);
  const [riskAlerts, setRiskAlerts] = useState<RiskAlerts | null>(null);
  const [actionRecommendations, setActionRecommendations] =
    useState<ActionRecommendations | null>(null);
  const [acceptingRecommendationKeys, setAcceptingRecommendationKeys] =
    useState<string[]>([]);
  const [assistantToday, setAssistantToday] = useState<AssistantToday | null>(
    null,
  );
  const [editingMetricId, setEditingMetricId] = useState<string | null>(null);
  const [editingSymptomId, setEditingSymptomId] = useState<string | null>(null);
  const [csvImportSummary, setCsvImportSummary] =
    useState<ExternalMetricCsvImportSummary | null>(null);
  const [voidedRecords, setVoidedRecords] = useState<VoidedRecords | null>(null);
  const [voidNotice, setVoidNotice] = useState<VoidableRecord | null>(null);
  const [error, setError] = useState("");
  const selectedPersonIdRef = useRef<string | null>(null);

  async function loadActionReminders(
    personId: string,
    actions: HealthAction[],
  ): Promise<Record<string, HealthActionReminder | null>> {
    const entries = await Promise.all(
      actions.map(async (action) => {
        try {
          return [action.id, await api.healthActionReminder(personId, action.id)] as const;
        } catch (reason) {
          if (reason instanceof ApiError && reason.status === 404) {
            return [action.id, null] as const;
          }
          throw reason;
        }
      }),
    );
    return Object.fromEntries(entries);
  }

  async function refresh() {
    try {
      const current = await api.session();
      setSession(current);
      const rows = await api.persons();
      setPersons(rows);
      try {
        setNotificationCapabilities(await api.notificationCapabilities());
      } catch {
        setNotificationCapabilities(null);
      }
      setError("");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        setSession(null);
        setPersons([]);
        setSelectedPersonId(null);
        setMetrics([]);
        setHealthScore(null);
        setSymptomLogs([]);
        setVoidedRecords(null);
        setVoidNotice(null);
        setHealthActions([]);
        setActionReminders({});
        setDueReminders([]);
        setNotificationCapabilities(null);
        setRiskAlerts(null);
        setActionRecommendations(null);
        setAssistantToday(null);
        setAcceptingRecommendationKeys([]);
        setError("");
      } else {
        setError("Could not refresh Healthy. Your saved records have not been changed.");
      }
    } finally {
      setAuthLoading(false);
    }
  }

  useEffect(() => {
    async function loadSession() {
      try {
        const current = await api.session();
        setSession(current);
        const rows = await api.persons();
        setPersons(rows);
        try {
          setNotificationCapabilities(await api.notificationCapabilities());
        } catch {
          setNotificationCapabilities(null);
        }
      } catch (reason: unknown) {
        if (reason instanceof ApiError && reason.status === 401) {
          setSession(null);
          setPersons([]);
          setNotificationCapabilities(null);
          setError("");
        } else {
          setError("Could not connect to Healthy. Check the server and try again.");
        }
      } finally {
        setAuthLoading(false);
      }
    }

    void loadSession();
  }, []);

  const selectedPerson =
    persons.find((person) => person.id === selectedPersonId) ??
    persons.find((person) => person.is_default) ??
    persons[0];
  const effectiveSelectedPersonId = selectedPerson?.id;
  const currentLoadMatches = (load: typeof completedPersonLoad) =>
    load !== null &&
    load.personId === effectiveSelectedPersonId &&
    load.attempt === personLoadAttempt;
  const personRecordsError = currentLoadMatches(failedPersonLoad);
  const personRecordsLoading = Boolean(
    effectiveSelectedPersonId &&
      !currentLoadMatches(completedPersonLoad) &&
      !personRecordsError,
  );

  useEffect(() => {
    selectedPersonIdRef.current = effectiveSelectedPersonId ?? null;
  }, [effectiveSelectedPersonId]);

  useEffect(() => {
    if (!effectiveSelectedPersonId) {
      return;
    }
    let cancelled = false;
    Promise.all([
      api.healthMetrics(effectiveSelectedPersonId),
      api.healthScore(effectiveSelectedPersonId),
      api.symptomLogs(effectiveSelectedPersonId),
      api.healthActions(effectiveSelectedPersonId),
      api.assistantToday(effectiveSelectedPersonId),
      api.riskAlerts(effectiveSelectedPersonId),
      api.actionRecommendations(effectiveSelectedPersonId),
      api.dueHealthActionReminders(effectiveSelectedPersonId),
      api.voidedRecords(effectiveSelectedPersonId),
    ])
      .then(async ([
          metricRows,
          score,
          symptomRows,
          actionRows,
          today,
          alerts,
          recommendations,
          due,
          voided,
        ]) => {
          const reminderEntries = await loadActionReminders(
            effectiveSelectedPersonId,
            actionRows,
          );
          if (!cancelled) {
            setMetrics(metricRows);
            setHealthScore(score);
            setSymptomLogs(symptomRows);
            setVoidedRecords(voided);
            setHealthActions(actionRows);
            setAssistantToday(today);
            setRiskAlerts(alerts);
            setActionRecommendations(recommendations);
            setActionReminders(reminderEntries);
            setDueReminders(due);
            setAcceptingRecommendationKeys([]);
            setCompletedPersonLoad({
              personId: effectiveSelectedPersonId,
              attempt: personLoadAttempt,
            });
            setFailedPersonLoad(null);
            setError("");
          }
        })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setFailedPersonLoad({
            personId: effectiveSelectedPersonId,
            attempt: personLoadAttempt,
          });
          if (reason instanceof ApiError && reason.status === 401) {
            selectedPersonIdRef.current = null;
            setSession(null);
            setPersons([]);
            setSelectedPersonId(null);
            setMetrics([]);
            setHealthScore(null);
            setSymptomLogs([]);
            setVoidedRecords(null);
            setVoidNotice(null);
            setHealthActions([]);
            setActionReminders({});
            setDueReminders([]);
            setAssistantToday(null);
            setRiskAlerts(null);
            setActionRecommendations(null);
            setAcceptingRecommendationKeys([]);
            setCompletedPersonLoad(null);
            setFailedPersonLoad(null);
            setError("Your session has expired. Sign in again to view saved records.");
          } else {
            setError(
              "Could not load this person’s records. Your saved data is unchanged; retry when the server is available.",
            );
          }
        }
      });
    return () => {
      cancelled = true;
    };
  }, [effectiveSelectedPersonId, personLoadAttempt]);

  async function refreshAssistantToday(personId = selectedPerson?.id) {
    if (!personId) {
      return;
    }
    try {
      const today = await api.assistantToday(personId);
      if (selectedPersonIdRef.current === personId) {
        setAssistantToday(today);
      }
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(
          reason instanceof Error ? reason.message : "Could not refresh Today",
        );
      }
    }
  }

  async function refreshDueReminders(personId = selectedPerson?.id) {
    if (!personId) {
      return;
    }
    try {
      const reminders = await api.dueHealthActionReminders(personId);
      if (selectedPersonIdRef.current === personId) {
        setDueReminders(reminders);
      }
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(
          reason instanceof Error ? reason.message : "Could not refresh reminders",
        );
      }
    }
  }

  async function refreshRiskSignals(personId = selectedPerson?.id) {
    if (!personId) {
      return;
    }
    try {
      const [alerts, recommendations] = await Promise.all([
        api.riskAlerts(personId),
        api.actionRecommendations(personId),
      ]);
      if (selectedPersonIdRef.current === personId) {
        setRiskAlerts(alerts);
        setActionRecommendations(recommendations);
      }
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not refresh Risk Alerts",
        );
      }
    }
  }

  async function refreshToday(personId = selectedPerson?.id) {
    if (!personId) {
      return;
    }
    await Promise.all([
      refreshAssistantToday(personId),
      refreshRiskSignals(personId),
      refreshDueReminders(personId),
    ]);
  }

  async function refreshHealthScore(personId = selectedPerson?.id) {
    if (!personId) {
      return;
    }
    try {
      const score = await api.healthScore(personId);
      if (selectedPersonIdRef.current === personId) {
        setHealthScore(score);
      }
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(
          reason instanceof Error ? reason.message : "Could not refresh health score",
        );
      }
    }
  }

  async function register(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      await api.register({
        email: String(form.get("email")),
        password: String(form.get("password")),
        display_name: String(form.get("display_name")),
      });
      formElement.reset();
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Registration failed");
    }
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      const current = await api.login({
        email: String(form.get("email")),
        password: String(form.get("password")),
      });
      setSession(current);
      formElement.reset();
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Login failed");
    }
  }

  async function createPerson(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      await api.createPerson({
        display_name: String(form.get("display_name")),
        relationship: String(form.get("relationship")),
      });
      formElement.reset();
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Person creation failed");
    }
  }

  async function logout() {
    try {
      await api.logout();
      selectedPersonIdRef.current = null;
      setSession(null);
      setPersons([]);
      setSelectedPersonId(null);
      setCompletedPersonLoad(null);
      setFailedPersonLoad(null);
      setMetrics([]);
      setHealthScore(null);
      setSymptomLogs([]);
      setVoidedRecords(null);
      setVoidNotice(null);
      setHealthActions([]);
      setActionReminders({});
      setDueReminders([]);
      setNotificationCapabilities(null);
      setRiskAlerts(null);
      setActionRecommendations(null);
      setAssistantToday(null);
      setAcceptingRecommendationKeys([]);
      setEditingMetricId(null);
      setEditingSymptomId(null);
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Logout failed");
    }
  }
  async function refreshRecordSummaries(personId: string) {
    await Promise.all([
      refreshHealthScore(personId),
      refreshAssistantToday(personId),
      refreshRiskSignals(personId),
    ]);
  }

  function selectPerson(personId: string) {
    const changed = selectedPersonIdRef.current !== personId;
    selectedPersonIdRef.current = personId;
    setSelectedPersonId(personId);
    setEditingMetricId(null);
    setEditingSymptomId(null);
    if (changed) {
      setMetrics([]);
      setHealthScore(null);
      setSymptomLogs([]);
      setVoidedRecords(null);
      setVoidNotice(null);
      setHealthActions([]);
      setAssistantToday(null);
      setCsvImportSummary(null);
      setError("");
      setRiskAlerts(null);
      setActionRecommendations(null);
      setActionReminders({});
      setDueReminders([]);
    }
  }

  return {
    session,
    authLoading,
    persons,
    selectedPerson,
    selectedPersonId,
    effectiveSelectedPersonId,
    selectedPersonIdRef,
    personRecordsLoading,
    personRecordsError,
    setPersons,
    setPersonLoadAttempt,
    metrics,
    setMetrics,
    healthScore,
    symptomLogs,
    setSymptomLogs,
    healthActions,
    setHealthActions,
    actionReminders,
    setActionReminders,
    dueReminders,
    notificationCapabilities,
    riskAlerts,
    actionRecommendations,
    acceptingRecommendationKeys,
    setAcceptingRecommendationKeys,
    assistantToday,
    setAssistantToday,
    editingMetricId,
    setEditingMetricId,
    editingSymptomId,
    setEditingSymptomId,
    csvImportSummary,
    setCsvImportSummary,
    voidedRecords,
    setVoidedRecords,
    voidNotice,
    setVoidNotice,
    error,
    setError,
    loadActionReminders,
    refreshAssistantToday,
    refreshDueReminders,
    refreshRiskSignals,
    refreshToday,
    refreshHealthScore,
    refreshRecordSummaries,
    register,
    login,
    createPerson,
    logout,
    selectPerson,
  };
}

export type HomeData = ReturnType<typeof useHomeData>;
