"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  api,
  type ActionRecommendation,
  type ActionRecommendations,
  type AssistantToday,
  type DueHealthActionReminder,
  type ExternalMetricCsvImportSummary,
  type HealthAction,
  type HealthActionReminder,
  type HealthMetric,
  type HealthMetricInput,
  type HealthScore,
  type Person,
  type RiskAlert,
  type RiskAlerts,
  type SessionSummary,
  type SymptomLog,
  type SymptomLogInput,
  type NotificationCapabilities,
  type VoidedRecords,
} from "../lib/api";
import {
  metricLabel,
  symptomLabel,
  VoidedRecordsCard,
  VoidNotice,
  type VoidableRecord,
} from "./voided-records";

function localDateTimeInputValue(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function sortMetrics(rows: HealthMetric[]): HealthMetric[] {
  return [...rows].sort(
    (left, right) =>
      new Date(right.recorded_at).getTime() - new Date(left.recorded_at).getTime() ||
      new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
  );
}

function sortSymptoms(rows: SymptomLog[]): SymptomLog[] {
  return [...rows].sort(
    (left, right) =>
      new Date(right.occurred_at).getTime() - new Date(left.occurred_at).getTime() ||
      new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
  );
}

function compareRiskAlerts(left: RiskAlert, right: RiskAlert): number {
  const severityRank = { high: 0, medium: 1 } as const;
  const severityDifference =
    severityRank[left.severity] - severityRank[right.severity];
  if (severityDifference !== 0) {
    return severityDifference;
  }

  const observedAtDifference =
    new Date(right.evidence.observed_at).getTime() -
    new Date(left.evidence.observed_at).getTime();
  if (observedAtDifference !== 0) {
    return observedAtDifference;
  }

  if (left.rule_code !== right.rule_code) {
    return left.rule_code < right.rule_code ? -1 : 1;
  }
  if (left.evidence.source_id !== right.evidence.source_id) {
    return left.evidence.source_id < right.evidence.source_id ? -1 : 1;
  }
  return 0;
}

function recommendationIdentityKey(recommendation: ActionRecommendation): string {
  return JSON.stringify([
    recommendation.evidence.person_id,
    recommendation.recommendation_code,
    recommendation.rule_version,
    recommendation.evidence.source_kind,
    recommendation.evidence.source_id,
    recommendation.evidence.observation_id,
    recommendation.evidence.report_id,
  ]);
}

function acceptedActionIdentityKey(action: HealthAction): string | null {
  if (
    action.origin_type !== "action_recommendation" ||
    action.recommendation_code === null ||
    action.recommendation_rule_version === null ||
    action.source_evidence_kind === null ||
    action.source_evidence_id === null
  ) {
    return null;
  }
  return JSON.stringify([
    action.person_id,
    action.recommendation_code,
    action.recommendation_rule_version,
    action.source_evidence_kind,
    action.source_evidence_id,
    action.source_observation_id,
    action.source_report_id,
  ]);
}

export default function Home() {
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
  const [browserTimeZone] = useState(
    () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  const [heightSaving, setHeightSaving] = useState(false);
  const [metricSaving, setMetricSaving] = useState(false);
  const [symptomSaving, setSymptomSaving] = useState(false);
  const [editingMetricId, setEditingMetricId] = useState<string | null>(null);
  const [editingSymptomId, setEditingSymptomId] = useState<string | null>(null);
  const [csvImportSummary, setCsvImportSummary] =
    useState<ExternalMetricCsvImportSummary | null>(null);
  const [csvImporting, setCsvImporting] = useState(false);
  const [voidedRecords, setVoidedRecords] = useState<VoidedRecords | null>(null);
  const [voidNotice, setVoidNotice] = useState<VoidableRecord | null>(null);
  const [voidSaving, setVoidSaving] = useState(false);
  const [error, setError] = useState("");
  const selectedPersonIdRef = useRef<string | null>(null);
  const latestMetric = assistantToday?.latest_metric ?? null;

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

  async function saveHeight(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const rawHeight = String(form.get("height_cm") ?? "").trim();
    const heightCm = rawHeight ? Number(rawHeight) : null;
    if (
      heightCm !== null &&
      (!Number.isFinite(heightCm) || heightCm <= 0)
    ) {
      setError("Height must be a finite number greater than zero.");
      return;
    }
    setHeightSaving(true);
    try {
      const updated = await api.updatePersonHeight(personId, heightCm);
      setPersons((current) =>
        current.map((person) => (person.id === updated.id ? updated : person)),
      );
      await refreshRiskSignals();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Height update failed");
    } finally {
      setHeightSaving(false);
    }
  }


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

  function numberFieldOrNull(form: FormData, name: string): number | null {
    const raw = form.get(name);
    if (raw === null || raw === "") {
      return null;
    }
    return Number(raw);
  }

  function healthMetricInputFromForm(form: FormData): HealthMetricInput {
    const recordedAtLocal = String(form.get("recorded_at") ?? "");
    const recordedAt = recordedAtLocal ? new Date(recordedAtLocal) : new Date();
    if (Number.isNaN(recordedAt.getTime())) {
      throw new Error("Enter a valid date and time for this measurement.");
    }
    const note = String(form.get("note") ?? "").trim();
    return {
      recorded_at: recordedAt.toISOString(),
      systolic_bp_mm_hg: numberFieldOrNull(form, "systolic_bp_mm_hg"),
      diastolic_bp_mm_hg: numberFieldOrNull(form, "diastolic_bp_mm_hg"),
      heart_rate_bpm: numberFieldOrNull(form, "heart_rate_bpm"),
      steps: numberFieldOrNull(form, "steps"),
      weight_kg: numberFieldOrNull(form, "weight_kg"),
      blood_glucose_mg_dl: numberFieldOrNull(form, "blood_glucose_mg_dl"),
      sleep_hours: numberFieldOrNull(form, "sleep_hours"),
      note: note || null,
    };
  }

  function symptomLogInputFromForm(form: FormData): SymptomLogInput {
    const occurredAtLocal = String(form.get("occurred_at") ?? "");
    const occurredAt = new Date(occurredAtLocal);
    if (Number.isNaN(occurredAt.getTime())) {
      throw new Error("Enter a valid date and time for this symptom.");
    }
    const estimatedStartDate = String(form.get("estimated_start_date") ?? "").trim();
    const note = String(form.get("note") ?? "").trim();
    return {
      symptom: String(form.get("symptom") ?? "").trim(),
      occurred_at: occurredAt.toISOString(),
      severity: Number(form.get("severity")),
      duration_minutes: numberFieldOrNull(form, "duration_minutes"),
      estimated_start_date: estimatedStartDate || null,
      estimated_duration_days: numberFieldOrNull(form, "estimated_duration_days"),
      note: note || null,
    };
  }

  async function refreshRecordSummaries(personId: string) {
    await Promise.all([
      refreshHealthScore(personId),
      refreshAssistantToday(personId),
      refreshRiskSignals(personId),
    ]);
  }

  async function createHealthMetric(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || metricSaving) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setMetricSaving(true);
    try {
      const created = await api.createHealthMetric(
        personId,
        healthMetricInputFromForm(form),
      );
      if (selectedPersonIdRef.current === personId) {
        setMetrics((current) =>
          sortMetrics([created, ...current.filter((row) => row.id !== created.id)]),
        );
        formElement.reset();
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Metric entry failed",
      );
    } finally {
      setMetricSaving(false);
    }
  }

  async function updateHealthMetric(
    event: FormEvent<HTMLFormElement>,
    metricId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || metricSaving) {
      return;
    }
    setMetricSaving(true);
    try {
      const updated = await api.updateHealthMetric(
        personId,
        metricId,
        healthMetricInputFromForm(new FormData(event.currentTarget)),
      );
      if (selectedPersonIdRef.current === personId) {
        setMetrics((current) =>
          sortMetrics([updated, ...current.filter((row) => row.id !== updated.id)]),
        );
        setEditingMetricId(null);
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not update this measurement. The saved value is unchanged.",
      );
    } finally {
      setMetricSaving(false);
    }
  }

  async function setRecordVoided(record: VoidableRecord, voided: boolean) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || voidSaving) {
      return;
    }
    setVoidSaving(true);
    try {
      const change = voided ? api.voidRecord : api.restoreRecord;
      await change(personId, record.collection, record.id);
      if (selectedPersonIdRef.current !== personId) {
        return;
      }
      setVoidNotice((current) =>
        voided ? record : current?.id === record.id ? null : current,
      );
      try {
        const [metricRows, symptomRows, voidedRows] = await Promise.all([
          api.healthMetrics(personId),
          api.symptomLogs(personId),
          api.voidedRecords(personId),
        ]);
        if (selectedPersonIdRef.current === personId) {
          setMetrics(metricRows);
          setSymptomLogs(symptomRows);
          setVoidedRecords(voidedRows);
        }
      } catch {
        setError(
          `The record was ${voided ? "voided" : "restored"}, but this page could not refresh. Reload to see the change.`,
        );
      }
      await refreshRecordSummaries(personId);
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(
          reason instanceof Error
            ? reason.message
            : `Could not ${voided ? "void" : "restore"} this record. Nothing was changed.`,
        );
      }
    } finally {
      setVoidSaving(false);
    }
  }

  async function importMetricCsv(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setCsvImportSummary(null);
    const personId = selectedPerson?.id;
    if (!personId || csvImporting) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setCsvImporting(true);
    try {
      const file = form.get("csv_file") as File | null;
      const rawText = String(form.get("csv_text") ?? "").trim();
      let payload = "";
      if (file && file.size > 0) {
        payload = await file.text();
      } else if (rawText) {
        payload = rawText;
      } else {
        setError("Choose a CSV file or paste CSV content before importing.");
        return;
      }

      const summary = await api.importMetricCsv(personId, payload);
      if (selectedPersonIdRef.current === personId) {
        setCsvImportSummary(summary);
        formElement.reset();
        try {
          const rows = await api.healthMetrics(personId);
          if (selectedPersonIdRef.current === personId) {
            setMetrics(rows);
          }
        } catch {
          setError(
            "CSV import completed, but the list could not refresh. Retry loading records; importing the same file again is safe.",
          );
        }
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "CSV import failed",
      );
    } finally {
      setCsvImporting(false);
    }
  }

  async function createSymptomLog(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || symptomSaving) {
      return;
    }
    const formElement = event.currentTarget;
    setSymptomSaving(true);
    try {
      const created = await api.createSymptomLog(
        personId,
        symptomLogInputFromForm(new FormData(formElement)),
      );
      if (selectedPersonIdRef.current === personId) {
        setSymptomLogs((current) =>
          sortSymptoms([created, ...current.filter((row) => row.id !== created.id)]),
        );
        formElement.reset();
        await Promise.all([
          refreshHealthScore(personId),
          refreshAssistantToday(personId),
        ]);
      }
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Symptom entry failed",
      );
    } finally {
      setSymptomSaving(false);
    }
  }

  async function updateSymptomLog(
    event: FormEvent<HTMLFormElement>,
    symptomId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || symptomSaving) {
      return;
    }
    setSymptomSaving(true);
    try {
      const updated = await api.updateSymptomLog(
        personId,
        symptomId,
        symptomLogInputFromForm(new FormData(event.currentTarget)),
      );
      if (selectedPersonIdRef.current === personId) {
        setSymptomLogs((current) =>
          sortSymptoms([updated, ...current.filter((row) => row.id !== updated.id)]),
        );
        setEditingSymptomId(null);
        await Promise.all([
          refreshHealthScore(personId),
          refreshAssistantToday(personId),
        ]);
      }
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not update this symptom. The saved value is unchanged.",
      );
    } finally {
      setSymptomSaving(false);
    }
  }

  async function createHealthAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const dueAtLocal = String(form.get("due_at") ?? "");
    const description = String(form.get("description") ?? "").trim();
    try {
      await api.createHealthAction(personId, {
        title: String(form.get("title") ?? "").trim(),
        description: description || null,
        due_at: dueAtLocal ? new Date(dueAtLocal).toISOString() : null,
      });
      formElement.reset();
      const actions = await api.healthActions(personId);
      setHealthActions(actions);
      setActionReminders(await loadActionReminders(personId, actions));
      await Promise.all([refreshAssistantToday(), refreshDueReminders()]);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Action creation failed",
      );
    }
  }

  async function completeHealthAction(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      await api.completeHealthAction(personId, actionId);
      const actions = await api.healthActions(personId);
      setHealthActions(actions);
      setActionReminders(await loadActionReminders(personId, actions));
      await Promise.all([refreshAssistantToday(), refreshDueReminders()]);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Action completion failed",
      );
    }
  }

  async function saveHealthActionReminder(
    event: FormEvent<HTMLFormElement>,
    actionId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    try {
      const reminder = await api.upsertHealthActionReminder(personId, actionId, {
        timezone_name: String(form.get("timezone_name") ?? "").trim(),
        local_time: String(form.get("local_time") ?? ""),
      });
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder schedule failed",
      );
    }
  }

  async function removeHealthActionReminder(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      await api.deleteHealthActionReminder(personId, actionId);
      setActionReminders((current) => ({ ...current, [actionId]: null }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder removal failed",
      );
    }
  }

  async function setEmailNotification(actionId: string, enabled: boolean) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      const reminder = await api.setHealthActionEmailNotification(
        personId,
        actionId,
        enabled,
      );
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Email reminder update failed",
      );
    }
  }

  async function acknowledgeReminder(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      const reminder = await api.acknowledgeHealthActionReminder(personId, actionId);
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder acknowledgement failed",
      );
    }
  }

  async function snoozeReminder(
    event: FormEvent<HTMLFormElement>,
    actionId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const untilLocal = String(form.get("snooze_until") ?? "");
    if (!untilLocal) {
      setError("Choose a future time to snooze this reminder.");
      return;
    }
    try {
      const reminder = await api.snoozeHealthActionReminder(
        personId,
        actionId,
        new Date(untilLocal).toISOString(),
      );
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Reminder snooze failed");
    }
  }

  async function acceptActionRecommendation(recommendation: ActionRecommendation) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const identityKey = recommendationIdentityKey(recommendation);
    const accepted = healthActions.some(
      (action) => acceptedActionIdentityKey(action) === identityKey,
    );
    if (accepted || acceptingRecommendationKeys.includes(identityKey)) {
      return;
    }
    setAcceptingRecommendationKeys((current) => [...current, identityKey]);
    try {
      await api.acceptActionRecommendation(personId, recommendation.recommendation_code, {
        rule_version: recommendation.rule_version,
        source_kind: recommendation.evidence.source_kind,
        source_id: recommendation.evidence.source_id,
        observation_id: recommendation.evidence.observation_id,
        report_id: recommendation.evidence.report_id,
        observed_at: recommendation.evidence.observed_at,
      });
      const [actions, today] = await Promise.all([
        api.healthActions(personId),
        api.assistantToday(personId),
      ]);
      setHealthActions(actions);
      setAssistantToday(today);
      setActionReminders(await loadActionReminders(personId, actions));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Could not add recommendation to actions",
      );
    } finally {
      setAcceptingRecommendationKeys((current) =>
        current.filter((key) => key !== identityKey),
      );
    }
  }

  async function createHealthActionOutcome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const actionId = String(form.get("action_id") ?? "");
    const observedAtLocal = String(form.get("observed_at") ?? "");
    if (!actionId) {
      return;
    }
    try {
      await api.createHealthActionOutcome(personId, actionId, {
        note: String(form.get("note") ?? "").trim(),
        observed_at: observedAtLocal
          ? new Date(observedAtLocal).toISOString()
          : new Date().toISOString(),
      });
      formElement.reset();
      await refreshAssistantToday();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Outcome entry failed",
      );
    }
  }

  const displayedRiskAlerts = riskAlerts
    ? [...riskAlerts.alerts].sort(compareRiskAlerts)
    : [];
  const displayedActionRecommendations: ActionRecommendation[] =
    actionRecommendations?.recommendations ?? [];
  const acceptedRecommendationKeys = new Set(
    healthActions
      .map(acceptedActionIdentityKey)
      .filter((key): key is string => key !== null),
  );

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

  return (

    <main>
      <header>
        <h1>Healthy</h1>
        <p className="lede">
          Keep a private record of health measurements, symptoms, daily actions, and reminders.
        </p>
      </header>

      <p className="error" role="alert">
        {error}
      </p>

      {session && personRecordsLoading ? (
        <p role="status" data-testid="person-data-loading">
          Loading records for {selectedPerson?.display_name}…
        </p>
      ) : null}
      {session && personRecordsError ? (
        <button
          className="secondary"
          type="button"
          data-testid="retry-person-data-button"
          onClick={() => setPersonLoadAttempt((current) => current + 1)}
        >
          Retry loading records
        </button>
      ) : null}

      {authLoading ? (
        <p data-testid="auth-loading">Checking your saved session…</p>
      ) : !session ? (
        <section className="grid" aria-label="Authentication">
          <article className="card">
            <h2>Create account</h2>
            <form onSubmit={register} data-testid="register-form">
              <label>
                Email
                <input name="email" type="email" autoComplete="email" required />
              </label>
              <label>
                Password
                <input
                  name="password"
                  type="password"
                  minLength={12}
                  autoComplete="new-password"
                  required
                />
              </label>
              <label>
                Your display name
                <input name="display_name" maxLength={120} required />
              </label>
              <button type="submit">Register securely</button>
            </form>
          </article>

          <article className="card">
            <h2>Sign in</h2>
            <form onSubmit={login} data-testid="login-form">
              <label>
                Email
                <input name="email" type="email" autoComplete="email" required />
              </label>
              <label>
                Password
                <input
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                />
              </label>
              <button type="submit">Sign in</button>
            </form>
          </article>
        </section>
      ) : (
        <section className="grid" aria-label="Authenticated account">
          <article className="card">
            <div className="session">
              <div>
                <span className="pill">Session active</span>
                <h2 data-testid="session-email">
                  {session.account.normalized_email}
                </h2>
              </div>
              <button className="secondary" type="button" onClick={logout}>
                Log out
              </button>
            </div>
            <a className="history-link" href="/account" data-testid="account-settings-link">
              Account settings
            </a>
            <ul className="persons" data-testid="person-list">
              {persons.map((person) => (
                <li
                  className="person"
                  key={person.id}
                  data-testid="person-card"
                  data-person-id={person.id}
                  aria-pressed={person.id === effectiveSelectedPersonId}
                  onClick={() => selectPerson(person.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      selectPerson(person.id);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                >
                  <span>
                    <strong>{person.display_name}</strong>
                    <br />
                    {person.relationship}
                  </span>
                  {person.is_default ? (
                    <span className="pill">Default Person</span>
                  ) : null}
                  {person.id === selectedPersonId ? (
                    <span className="pill" data-testid="selected-person-pill">
                      Selected
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
            {selectedPerson ? (
              <div>
                <a className="history-link" href={api.summaryExportUrl(selectedPerson.id)}
                  data-testid="summary-export-link">
                  Download health summary
                </a>
                <a
                  className="history-link"
                  data-testid="history-link"
                  href={`/history?person_id=${encodeURIComponent(selectedPerson.id)}`}
                >
                  View Health History
                </a>
                <a
                  className="history-link"
                  data-testid="analytics-link"
                  href={`/analytics?person_id=${encodeURIComponent(selectedPerson.id)}`}
                >
                  View Health Analytics
                </a>
                <a
                  className="history-link"
                  data-testid="reports-link"
                  href={`/reports?person_id=${encodeURIComponent(selectedPerson.id)}`}
                >
                  Review Health Report Files
                </a>
              </div>
            ) : null}
          </article>

          {selectedPerson ? (
            <article className="card" data-testid="health-score-card">
              <div className="session">
                <div>
                  <span className="pill">Deterministic V1</span>
                  <h2>Health signal for {selectedPerson.display_name}</h2>
                </div>
                <button
                  className="secondary"
                  type="button"
                  data-testid="health-score-refresh-button"
                  onClick={() => void refreshHealthScore()}
                >
                  Refresh
                </button>
              </div>
              {healthScore ? (
                <>
                  <p className={`score score-${healthScore.status}`}>
                    <strong data-testid="health-score-value">
                      {healthScore.score ?? "—"}
                    </strong>
                    <span data-testid="health-score-status">
                      {healthScore.status.replace("_", " ")}
                    </span>
                  </p>
                  <p>
                    Based on {healthScore.data_points} data point
                    {healthScore.data_points === 1 ? "" : "s"} · rule{" "}
                    {healthScore.rule_version}
                  </p>
                  {healthScore.components.length ? (
                    <ul className="score-components">
                      {healthScore.components.map((component) => (
                        <li key={component.kind}>
                          <span>
                            <strong>{component.label}</strong>
                            <br />
                            {component.rationale}
                          </span>
                          <span>{component.points}/100</span>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  <div className="muted" data-testid="health-score-coverage">
                    <strong>Coverage</strong>
                    <p>
                      Evaluated: {healthScore.coverage.evaluated_inputs.join(", ") || "none"}
                    </p>
                    <p>
                      Missing ordinary data: {healthScore.coverage.missing_inputs.join(", ") || "none"}
                    </p>
                    <p>
                      Unavailable / not evaluated: {healthScore.coverage.unsupported_sources.join(", ")}
                    </p>
                  </div>
                  <p className="muted">{healthScore.limitations}</p>
                  <p className="muted" data-testid="health-score-disclaimer">
                    This score is a limited rules-based summary, not a medical diagnosis or a
                    substitute for advice from a qualified clinician.
                  </p>
                </>
              ) : (
                <p>Health signal unavailable.</p>
              )}
            </article>
          ) : null}

          <article className="card">
            <h2>Add a Person</h2>
            <form onSubmit={createPerson} data-testid="person-form">
              <label>
                Display name
                <input name="display_name" maxLength={120} required />
              </label>
              <label>
                Relationship
                <select name="relationship" defaultValue="family">
                  <option value="family">Family</option>
                  <option value="child">Child</option>
                  <option value="parent">Parent</option>
                  <option value="spouse">Spouse</option>
                  <option value="caregiver">Caregiver</option>
                </select>
              </label>
              <button type="submit">Create Person</button>
            </form>
          </article>

          {selectedPerson ? (
            <article className="card" data-testid="height-profile">
              <h2>Height for {selectedPerson.display_name}</h2>
              {selectedPerson.height_cm == null ? (
                <p data-testid="height-empty">No height recorded yet.</p>
              ) : (
                <p data-testid="height-value">
                  Current height: {selectedPerson.height_cm} cm
                </p>
              )}
              <form
                key={`${selectedPerson.id}-${selectedPerson.height_cm ?? "empty"}`}
                onSubmit={saveHeight}
              >
                <label>
                  Height (cm)
                  <input
                    name="height_cm"
                    type="number"
                    step="0.01"
                    defaultValue={
                      selectedPerson.height_cm == null
                        ? ""
                        : String(selectedPerson.height_cm)
                    }
                    aria-describedby="height-help"
                  />
                </label>
                <p id="height-help">Use centimeters. Leave blank to clear.</p>
                <button type="submit" disabled={heightSaving}>
                  {heightSaving ? "Saving height…" : "Save height"}
                </button>
              </form>
            </article>
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Create an action for {selectedPerson.display_name}</h2>
              <form onSubmit={createHealthAction} data-testid="action-form">
                <label>
                  Title
                  <input name="title" maxLength={240} required />
                </label>
                <label>
                  Description
                  <input name="description" maxLength={2000} />
                </label>
                <label>
                  Due at
                  <input name="due_at" type="datetime-local" />
                </label>
                <button type="submit">Create action</button>
              </form>
            </article>
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Actions for {selectedPerson.display_name}</h2>
              <ul className="metrics" data-testid="action-list">
                {healthActions.length === 0 ? (
                  <li className="metric" data-testid="action-empty-state">
                    No actions recorded yet.
                  </li>
                ) : null}
                {healthActions.map((action) => (
                  <li
                    className="metric"
                    key={action.id}
                    data-testid="action-card"
                    data-action-id={action.id}
                    data-action-status={action.status}
                    data-completed-at={action.completed_at ?? ""}
                  >
                    <strong>{action.title}</strong>
                    <span>Status: {action.status}</span>
                    {action.description ? <p>{action.description}</p> : null}
                    {action.due_at ? (
                      <span>Due {new Date(action.due_at).toLocaleString()}</span>
                    ) : null}
                    {action.completed_at ? (
                      <span>
                        Completed {new Date(action.completed_at).toLocaleString()}
                      </span>
                    ) : null}
                    {action.status === "todo" ? (
                      <form
                        key={`${action.id}-${actionReminders[action.id]?.id ?? "none"}-${actionReminders[action.id]?.timezone_name ?? browserTimeZone}-${actionReminders[action.id]?.local_time ?? ""}`}
                        onSubmit={(event) => saveHealthActionReminder(event, action.id)}
                        data-testid="reminder-form"
                      >
                        <strong>Daily in-app reminder</strong>
                        <label>
                          Local reminder time
                          <input
                            name="local_time"
                            type="time"
                            step={60}
                            defaultValue={actionReminders[action.id]?.local_time.slice(0, 5) ?? "09:00"}
                            required
                          />
                        </label>
                        <label>
                          IANA timezone
                          <input
                            name="timezone_name"
                            defaultValue={
                              actionReminders[action.id]?.timezone_name ?? browserTimeZone
                            }
                            maxLength={128}
                            required
                          />
                        </label>
                        <button type="submit">Save reminder</button>
                        {actionReminders[action.id] ? (
                          <>
                            <label>
                              <input
                                type="checkbox"
                                checked={actionReminders[action.id]?.email_enabled ?? false}
                                disabled={!notificationCapabilities?.email_available}
                                onChange={(event) =>
                                  setEmailNotification(action.id, event.target.checked)
                                }
                              />
                              Email me a generic reminder
                            </label>
                            <p>
                              Email reminders are a convenience notification. Uses your
                              account email; messages do not include health details.
                            </p>
                            <button
                              className="secondary"
                              type="button"
                              onClick={() => removeHealthActionReminder(action.id)}
                            >
                              Remove reminder
                            </button>
                          </>
                        ) : null}
                      </form>
                    ) : actionReminders[action.id] ? (
                      <p>Reminder you scheduled for this action is preserved while it is completed.</p>
                    ) : null}
                    <button
                      className="secondary"
                      type="button"
                      onClick={() => completeHealthAction(action.id)}
                    >
                      {action.status === "done"
                        ? "Complete again"
                        : "Complete action"}
                    </button>
                  </li>
                ))}
              </ul>
            </article>
          ) : null}

          {selectedPerson && healthActions.some((action) => action.status === "done") ? (
            <article className="card">
              <h2>Record an outcome for {selectedPerson.display_name}</h2>
              <form onSubmit={createHealthActionOutcome} data-testid="outcome-form">
                <label>
                  Action
                  <select name="action_id" required>
                    {healthActions
                      .filter((action) => action.status === "done")
                      .map((action) => (
                        <option key={action.id} value={action.id}>
                          {action.title}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Observed at
                  <input name="observed_at" type="datetime-local" />
                </label>
                <label>
                  Note
                  <input name="note" maxLength={2000} required />
                </label>
                <button type="submit">Save outcome</button>
              </form>
            </article>
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Log a symptom for {selectedPerson.display_name}</h2>
              <form
                key={selectedPerson.id}
                onSubmit={createSymptomLog}
                data-testid="symptom-form"
              >
                <label>
                  Symptom
                  <input name="symptom" maxLength={120} required />
                </label>
                <label>
                  Occurred at
                  <input name="occurred_at" type="datetime-local" required />
                </label>
                <label>
                  Severity (1-5)
                  <input
                    name="severity"
                    type="number"
                    min={1}
                    max={5}
                    required
                  />
                </label>
                <label>
                  Duration (minutes, optional)
                  <input
                    name="duration_minutes"
                    type="number"
                    min={1}
                  />
                </label>
                <label>
                  Estimated start date (optional)
                  <input name="estimated_start_date" type="date" />
                </label>
                <label>
                  Estimated duration (days, optional)
                  <input
                    name="estimated_duration_days"
                    type="number"
                    min={1}
                    max={36500}
                  />
                </label>
                <label>
                  Note
                  <input name="note" maxLength={2000} />
                </label>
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
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Symptom timeline for {selectedPerson.display_name}</h2>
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
                        <label>
                          Symptom
                          <input
                            name="symptom"
                            maxLength={120}
                            defaultValue={symptomLog.symptom}
                            required
                          />
                        </label>
                        <label>
                          Occurred at
                          <input
                            name="occurred_at"
                            type="datetime-local"
                            defaultValue={localDateTimeInputValue(symptomLog.occurred_at)}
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
                            defaultValue={symptomLog.severity}
                            required
                          />
                        </label>
                        <label>
                          Duration (minutes, optional)
                          <input
                            name="duration_minutes"
                            type="number"
                            min={1}
                            defaultValue={symptomLog.duration_minutes ?? ""}
                          />
                        </label>
                        <label>
                          Estimated start date (optional)
                          <input
                            name="estimated_start_date"
                            type="date"
                            defaultValue={symptomLog.estimated_start_date ?? ""}
                          />
                        </label>
                        <label>
                          Estimated duration (days, optional)
                          <input
                            name="estimated_duration_days"
                            type="number"
                            min={1}
                            max={36500}
                            defaultValue={symptomLog.estimated_duration_days ?? ""}
                          />
                        </label>
                        <label>
                          Note
                          <input
                            name="note"
                            maxLength={2000}
                            defaultValue={symptomLog.note ?? ""}
                          />
                        </label>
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
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Log a health metric for {selectedPerson.display_name}</h2>
              <form
                key={selectedPerson.id}
                onSubmit={createHealthMetric}
                data-testid="metric-form"
              >
                <label>
                  Recorded at
                  <input name="recorded_at" type="datetime-local" />
                </label>
                <label>
                  Systolic blood pressure (mmHg)
                  <input
                    name="systolic_bp_mm_hg"
                    type="number"
                    min={30}
                    max={300}
                  />
                </label>
                <label>
                  Diastolic blood pressure (mmHg)
                  <input
                    name="diastolic_bp_mm_hg"
                    type="number"
                    min={20}
                    max={200}
                  />
                </label>
                <label>
                  Heart rate (bpm)
                  <input name="heart_rate_bpm" type="number" min={20} max={300} />
                </label>
                <label>
                  Steps (count)
                  <input name="steps" type="number" min={0} max={200000} step={1} />
                </label>
                <label>
                  Weight (kg)
                  <input
                    name="weight_kg"
                    type="number"
                    step="0.01"
                    min={1}
                    max={500}
                  />
                </label>
                <label>
                  Blood glucose (mg/dL)
                  <input
                    name="blood_glucose_mg_dl"
                    type="number"
                    step="0.01"
                    min={10}
                    max={1000}
                  />
                </label>
                <label>
                  Sleep duration (hours)
                  <input
                    name="sleep_hours"
                    type="number"
                    step="0.01"
                  />
                </label>
                <label>
                  Note
                  <input name="note" maxLength={2000} />
                </label>
                <button
                  type="submit"
                  disabled={metricSaving || personRecordsLoading}
                >
                  {metricSaving
                    ? "Saving metric…"
                    : personRecordsLoading
                      ? "Loading records…"
                      : "Save metric"}
                </button>
              </form>
            </article>
          ) : null}

          {selectedPerson ? (
            <article className="card" data-testid="metric-csv-import-card">
              <h2>Import health metrics CSV for {selectedPerson.display_name}</h2>
              <p className="muted">
                Mandatory column: <code>recorded_at</code>. Supported metric columns:{" "}
                <code>systolic_bp_mm_hg</code>, <code>diastolic_bp_mm_hg</code>, <code>heart_rate_bpm</code>,{" "}
                <code>steps</code>, <code>weight_kg</code>, <code>blood_glucose_mg_dl</code>, <code>sleep_hours</code>, <code>note</code>.
              </p>
              <form
                key={selectedPerson.id}
                onSubmit={importMetricCsv}
                data-testid="metric-csv-import-form"
              >
                <label>
                  CSV file
                  <input
                    name="csv_file"
                    type="file"
                    accept=".csv,text/csv"
                    data-testid="metric-csv-file-input"
                  />
                </label>
                <label>
                  Or paste CSV text
                  <textarea
                    name="csv_text"
                    rows={4}
                    placeholder={"recorded_at,heart_rate_bpm,steps\n2026-08-01T08:00:00Z,72,8000"}
                    data-testid="metric-csv-text-input"
                  />
                </label>
                <button
                  type="submit"
                  disabled={csvImporting}
                  data-testid="metric-csv-submit-button"
                >
                  {csvImporting ? "Importing..." : "Import CSV"}
                </button>
              </form>
              {csvImportSummary ? (
                <div className="import-summary" data-testid="metric-csv-summary">
                  <p>
                    Import complete: <strong>{csvImportSummary.imported_count}</strong> imported,{" "}
                    <strong>{csvImportSummary.duplicate_count}</strong> duplicate/existing (total {csvImportSummary.total_rows} rows).
                  </p>
                  {csvImportSummary.voided_skipped_count > 0 ? (
                    <p data-testid="metric-csv-voided">
                      <strong>{csvImportSummary.voided_skipped_count}</strong> skipped because
                      you voided them. To use them again, restore them under Voided records.
                    </p>
                  ) : null}
                </div>
              ) : null}
            </article>
          ) : null}

          {selectedPerson ? (
            <article className="card">
              <h2>Health metric history for {selectedPerson.display_name}</h2>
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
                  <li data-testid="metric-loading">Loading measurements…</li>
                ) : personRecordsError ? (
                  <li data-testid="metric-load-error">
                    Measurements could not be loaded.
                  </li>
                ) : metrics.length === 0 ? (
                  <li className="metric" data-testid="metric-empty-state">
                    No health metrics recorded yet.
                  </li>
                ) : null}
                {metrics.map((metric) => (
                  <li
                    className="metric"
                    key={metric.id}
                    data-testid="metric-card"
                    data-metric-id={metric.id}
                  >
                    <div className="metric-header">
                      <span>{new Date(metric.recorded_at).toLocaleString()}</span>
                      <span
                        className={`source-badge ${
                          metric.source_type === "external_csv"
                            ? "source-imported"
                            : "source-manual"
                        }`}
                        data-testid="metric-source-badge"
                      >
                        {metric.source_type === "external_csv" ? "Imported CSV" : "Manual"}
                      </span>
                    </div>
                    <ul className="metric-values">
                      {metric.systolic_bp_mm_hg !== null &&
                      metric.diastolic_bp_mm_hg !== null ? (
                        <li>
                          {metric.systolic_bp_mm_hg}/{metric.diastolic_bp_mm_hg}{" "}
                          mmHg
                        </li>
                      ) : null}
                      {metric.heart_rate_bpm !== null ? (
                        <li>{metric.heart_rate_bpm} bpm</li>
                      ) : null}
                      {metric.steps !== null ? <li>{metric.steps} steps</li> : null}
                      {metric.weight_kg !== null ? (
                        <li>{metric.weight_kg} kg</li>
                      ) : null}
                      {metric.blood_glucose_mg_dl !== null ? (
                        <li>{metric.blood_glucose_mg_dl} mg/dL</li>
                      ) : null}
                      {metric.sleep_hours !== null ? (
                        <li>{metric.sleep_hours} hours</li>
                      ) : null}
                    </ul>
                    {metric.note ? <p>{metric.note}</p> : null}
                    {editingMetricId === metric.id ? (
                      <form
                        onSubmit={(event) => updateHealthMetric(event, metric.id)}
                        data-testid="metric-edit-form"
                      >
                        <label>
                          Recorded at
                          <input
                            name="recorded_at"
                            type="datetime-local"
                            defaultValue={localDateTimeInputValue(metric.recorded_at)}
                            required
                          />
                        </label>
                        <label>
                          Systolic blood pressure (mmHg)
                          <input
                            name="systolic_bp_mm_hg"
                            type="number"
                            min={30}
                            max={300}
                            defaultValue={metric.systolic_bp_mm_hg ?? ""}
                          />
                        </label>
                        <label>
                          Diastolic blood pressure (mmHg)
                          <input
                            name="diastolic_bp_mm_hg"
                            type="number"
                            min={20}
                            max={200}
                            defaultValue={metric.diastolic_bp_mm_hg ?? ""}
                          />
                        </label>
                        <label>
                          Heart rate (bpm)
                          <input
                            name="heart_rate_bpm"
                            type="number"
                            min={20}
                            max={300}
                            defaultValue={metric.heart_rate_bpm ?? ""}
                          />
                        </label>
                        <label>
                          Steps (count)
                          <input
                            name="steps"
                            type="number"
                            min={0}
                            max={200000}
                            step={1}
                            defaultValue={metric.steps ?? ""}
                          />
                        </label>
                        <label>
                          Weight (kg)
                          <input
                            name="weight_kg"
                            type="number"
                            step="0.01"
                            min={1}
                            max={500}
                            defaultValue={metric.weight_kg ?? ""}
                          />
                        </label>
                        <label>
                          Blood glucose (mg/dL)
                          <input
                            name="blood_glucose_mg_dl"
                            type="number"
                            step="0.01"
                            min={10}
                            max={1000}
                            defaultValue={metric.blood_glucose_mg_dl ?? ""}
                          />
                        </label>
                        <label>
                          Sleep duration (hours)
                          <input
                            name="sleep_hours"
                            type="number"
                            step="0.01"
                            defaultValue={metric.sleep_hours ?? ""}
                          />
                        </label>
                        <label>
                          Note
                          <input
                            name="note"
                            maxLength={2000}
                            defaultValue={metric.note ?? ""}
                          />
                        </label>
                        <div className="edit-actions">
                          <button type="submit" disabled={metricSaving}>
                            {metricSaving ? "Saving…" : "Save changes"}
                          </button>
                          <button
                            className="secondary"
                            type="button"
                            disabled={metricSaving}
                            onClick={() => setEditingMetricId(null)}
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
                          data-testid="edit-metric-button"
                          disabled={metricSaving}
                          onClick={() => setEditingMetricId(metric.id)}
                        >
                          Edit measurement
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
                          Void measurement
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </article>
          ) : null}

          {selectedPerson ? (
            <VoidedRecordsCard
              personName={selectedPerson.display_name}
              records={voidedRecords}
              loading={personRecordsLoading}
              failed={personRecordsError}
              busy={voidSaving}
              onRestore={(record) => void setRecordVoided(record, false)}
            />
          ) : null}

          {selectedPerson ? (
            <article className="card" data-testid="today-section">
              <div className="session">
                <h2>Today for {selectedPerson.display_name}</h2>
                <button
                  className="secondary"
                  type="button"
                  data-testid="today-refresh-button"
                  onClick={() => void refreshToday()}
                >
                  Refresh
                </button>
              </div>
              {assistantToday ? (
                <>
                  <p>
                    Generated{" "}
                    <span data-testid="today-generated-at">
                      {new Date(assistantToday.generated_at).toLocaleString()}
                    </span>{" "}
                    &middot; last{" "}
                    <span data-testid="today-lookback-days">
                      {assistantToday.lookback_days}
                    </span>{" "}
                    days
                  </p>

                  <h3>Reminders due</h3>
                  {dueReminders.length === 0 ? (
                    <p data-testid="today-reminders-empty">No reminders are due.</p>
                  ) : (
                    <ul data-testid="today-reminder-list">
                      {dueReminders.map((reminder) => (
                        <li
                          key={reminder.reminder_id}
                          data-testid="today-reminder-card"
                          data-reminder-action-id={reminder.action_id}
                        >
                          <strong>{reminder.action_title}</strong>
                          <p>Reminder you scheduled for this action.</p>
                          <span>
                            Every day at {reminder.local_time.slice(0, 5)} · {reminder.timezone_name}
                          </span>
                          <button
                            type="button"
                            data-testid="acknowledge-reminder-button"
                            onClick={() => acknowledgeReminder(reminder.action_id)}
                          >
                            Done for today
                          </button>
                          <form
                            onSubmit={(event) => snoozeReminder(event, reminder.action_id)}
                            data-testid="snooze-reminder-form"
                          >
                            <label>
                              Snooze until
                              <input name="snooze_until" type="datetime-local" required />
                            </label>
                            <button type="submit">Snooze reminder</button>
                          </form>
                        </li>
                      ))}
                    </ul>
                  )}

                  <h3>Latest metric</h3>
                  {latestMetric ? (
                    <div data-testid="today-latest-metric">
                      <p data-testid="today-latest-metric-recorded-at">
                        {new Date(latestMetric.recorded_at).toLocaleString()}
                      </p>
                      <p data-testid="today-latest-metric-source">
                        Source: {latestMetric.source_type === "external_csv" ? "Imported CSV" : "Manual"}
                      </p>
                      <ul
                        className="metric-values"
                        data-testid="today-latest-metric-values"
                      >
                        {typeof latestMetric.systolic_bp_mm_hg === "number" &&
                        typeof latestMetric.diastolic_bp_mm_hg === "number" ? (
                          <li>
                            Blood pressure: {latestMetric.systolic_bp_mm_hg}/
                            {latestMetric.diastolic_bp_mm_hg} mmHg
                          </li>
                        ) : (
                          <>
                            {typeof latestMetric.systolic_bp_mm_hg === "number" ? (
                              <li>
                                Systolic blood pressure: {latestMetric.systolic_bp_mm_hg} mmHg
                              </li>
                            ) : null}
                            {typeof latestMetric.diastolic_bp_mm_hg === "number" ? (
                              <li>
                                Diastolic blood pressure: {latestMetric.diastolic_bp_mm_hg} mmHg
                              </li>
                            ) : null}
                          </>
                        )}
                        {typeof latestMetric.heart_rate_bpm === "number" ? (
                          <li>
                            Heart rate: {latestMetric.heart_rate_bpm} bpm
                          </li>
                        ) : null}
                        {typeof latestMetric.steps === "number" ? (
                          <li>Steps: {latestMetric.steps} steps</li>
                        ) : null}
                        {typeof latestMetric.weight_kg === "number" ? (
                          <li>
                            Weight: {latestMetric.weight_kg} kg
                          </li>
                        ) : null}
                        {typeof latestMetric.blood_glucose_mg_dl === "number" ? (
                          <li>
                            Blood glucose: {latestMetric.blood_glucose_mg_dl} mg/dL
                          </li>
                        ) : null}
                        {typeof latestMetric.sleep_hours === "number" ? (
                          <li>
                            Sleep duration: {latestMetric.sleep_hours} hours
                          </li>
                        ) : null}
                      </ul>
                      {latestMetric.note ? <p>{latestMetric.note}</p> : null}
                    </div>
                  ) : (
                    <p data-testid="today-latest-metric-empty">
                      No health metric recorded yet.
                    </p>
                  )}

                  <h3>Risk alerts</h3>
                  <p data-testid="today-risk-alerts-disclaimer">
                    These are deterministic signals from recorded health data,
                    not a diagnosis or comprehensive medical risk assessment.
                  </p>
                  {riskAlerts ? (
                    <>
                      <p data-testid="today-risk-alert-count">
                        Active alerts: {riskAlerts.active_count}
                      </p>
                      {displayedRiskAlerts.length === 0 ? (
                        <p data-testid="today-risk-alerts-empty">
                          No deterministic risk alerts were found in the health
                          measurements and confirmed lab observations currently
                          supported by Healthy.
                        </p>
                      ) : (
                        <ul data-testid="today-risk-alert-list">
                          {displayedRiskAlerts.map((alert) => (
                            <li
                              key={`${alert.rule_code}-${alert.evidence.source_id}-${alert.evidence.observation_id ?? ""}`}
                              data-testid="today-risk-alert-card"
                              data-risk-alert-severity={alert.severity}
                            >
                              <strong>{alert.rule_code}</strong>
                              <span>Risk: {alert.risk_type}</span>
                              <span>Severity: {alert.severity}</span>
                              <span>Status: {alert.status}</span>
                              <span>
                                Evidence: {alert.evidence.source_kind} ·{" "}
                                {alert.evidence.source_id}
                              </span>
                              {alert.evidence.report_source_name ? (
                                <span>
                                  Report source: {alert.evidence.report_source_name}
                                </span>
                              ) : null}
                              <time dateTime={alert.evidence.observed_at}>
                                Observed: {new Date(alert.evidence.observed_at).toLocaleString()}
                              </time>
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  ) : (
                    <p>Loading risk alerts&hellip;</p>
                  )}

                  <h3>Recommended next steps</h3>
                  <p data-testid="today-action-recommendations-disclaimer">
                    These are deterministic follow-up suggestions based on Risk
                    Alerts, not a diagnosis, treatment plan, or clinical
                    urgency assessment.
                  </p>
                  {actionRecommendations ? (
                    displayedActionRecommendations.length === 0 ? (
                      <p data-testid="today-action-recommendations-empty">
                        No action recommendations are available from the
                        deterministic risk signals currently supported by
                        Healthy.
                      </p>
                    ) : (
                      <ul data-testid="today-action-recommendation-list">
                        {displayedActionRecommendations.map((recommendation) => {
                          const identityKey = recommendationIdentityKey(recommendation);
                          const isAccepted = acceptedRecommendationKeys.has(identityKey);
                          const isAccepting = acceptingRecommendationKeys.includes(identityKey);
                          return (
                            <li
                              key={`${recommendation.recommendation_code}-${recommendation.evidence.source_id}`}
                              data-testid="today-action-recommendation-card"
                            >
                              <strong>{recommendation.title}</strong>
                              <p>{recommendation.suggested_action}</p>
                              <p>Why it was suggested: {recommendation.rationale}</p>
                              <span>
                                Source Risk Alert: {recommendation.source_rule_code} ·
                                {" "}internal severity: {recommendation.source_severity}
                              </span>
                              <span>
                                Matching alerts for this rule: {recommendation.matching_alert_count}
                              </span>
                              <span>
                                Evidence: {recommendation.evidence.source_kind} ·{" "}
                                {recommendation.evidence.source_id}
                              </span>
                              {recommendation.evidence.report_source_name ? (
                                <span>
                                  Report source: {recommendation.evidence.report_source_name}
                                </span>
                              ) : null}
                              <time dateTime={recommendation.evidence.observed_at}>
                                Observed: {new Date(
                                  recommendation.evidence.observed_at,
                                ).toLocaleString()}
                              </time>
                              <p>{recommendation.limitations}</p>
                              <span>Rule version: {recommendation.rule_version}</span>
                              <button
                                type="button"
                                data-testid="accept-recommendation-button"
                                disabled={isAccepted || isAccepting}
                                onClick={() => acceptActionRecommendation(recommendation)}
                              >
                                {isAccepted
                                  ? "Added to actions"
                                  : isAccepting
                                    ? "Adding…"
                                    : "Add to my actions"}
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    )
                  ) : (
                    <p>Loading action recommendations&hellip;</p>
                  )}

                  <h3>Evidence-linked insights</h3>
                  {assistantToday.insights.length === 0 ? (
                    <p data-testid="today-insights-empty">
                      No evidence-linked insights yet.
                    </p>
                  ) : (
                    <ul data-testid="today-insights-list">
                      {assistantToday.insights.map((insight) => (
                        <li
                          key={insight.id}
                          data-testid="today-insight-card"
                          data-insight-type={insight.insight_type}
                        >
                          <strong>{insight.headline}</strong>
                          <time dateTime={insight.observed_at}>
                            {new Date(insight.observed_at).toLocaleString()}
                          </time>
                          <span>
                            Evidence: {insight.evidence.map((item) => item.source_kind).join(", ")}
                          </span>
                          {insight.evidence.some(
                            (item) => item.source_kind === "report_observation",
                          ) && (
                            <span>
                              Source: {insight.evidence[0]?.report_source_name ?? "Confirmed report"}
                            </span>
                          )}
                          <a
                            className="history-link"
                            href={`/history?person_id=${encodeURIComponent(selectedPerson.id)}`}
                          >
                            View evidence in Health History
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}

                  <h3>Recent symptoms</h3>
                  {assistantToday.recent_symptoms.length === 0 ? (
                    <p data-testid="today-symptoms-empty">
                      No recent symptoms recorded.
                    </p>
                  ) : (
                    <ul data-testid="today-symptom-list">
                      {assistantToday.recent_symptoms.map((symptom) => (
                        <li key={symptom.id} data-testid="today-symptom-card">
                          {symptom.symptom} &middot; Severity: {symptom.severity}/5
                          {symptom.duration_minutes !== null && (
                            <>
                              {" "}
                              &middot; Duration: {symptom.duration_minutes} minutes
                            </>
                          )}
                          {" "}&middot;{" "}
                          {new Date(symptom.occurred_at).toLocaleString()}
                          {symptom.note ? (
                            <>
                              <br />
                              Note: {symptom.note}
                            </>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}

                  <h3>Open or recently completed actions</h3>
                  {assistantToday.open_or_recent_actions.length === 0 ? (
                    <p data-testid="today-actions-empty">
                      No open or recently completed actions.
                    </p>
                  ) : (
                    <ul data-testid="today-action-list">
                      {assistantToday.open_or_recent_actions.map((action) => (
                        <li key={action.id} data-testid="today-action-card">
                          {action.title} &middot; {action.status}
                          {action.status === "done" && action.completed_at ? (
                            <span>
                              {" "}&middot; Completed{" "}
                              {new Date(action.completed_at).toLocaleString()}
                            </span>
                          ) : null}
                          {action.status === "todo" && action.due_at ? (
                            <span>
                              {" "}&middot; Due{" "}
                              {new Date(action.due_at).toLocaleString()}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}

                  <h3>Recent outcomes</h3>
                  {assistantToday.recent_outcomes.length === 0 ? (
                    <p data-testid="today-outcomes-empty">
                      No recent outcomes recorded.
                    </p>
                  ) : (
                    <ul data-testid="today-outcome-list">
                      {assistantToday.recent_outcomes.map((outcome) => {
                        const actionTitle = healthActions.find(
                          (action) => action.id === outcome.action_id,
                        )?.title;
                        return (
                          <li key={outcome.id} data-testid="today-outcome-card">
                            {actionTitle ? (
                              <>
                                <span>Action: {actionTitle}</span>
                                <br />
                              </>
                            ) : null}
                            {outcome.note} &middot;{" "}
                            {new Date(outcome.observed_at).toLocaleString()}
                          </li>
                        );
                      })}
                    </ul>
                  )}

                  <h3>Daily Attention Guidance</h3>
                  <ul data-testid="daily-attention-list">
                    {assistantToday.daily_attention.map((item) => (
                      <li
                        key={item.kind}
                        data-testid="daily-attention-item"
                        data-attention-kind={item.kind}
                        data-attention-confidence={item.confidence}
                      >
                        <strong>{item.title}</strong>
                        <p>{item.rationale}</p>
                        <span>Confidence: {item.confidence}</span>
                        <p>{item.limitations}</p>
                        <span data-testid="daily-attention-evidence-count">
                          {item.evidence_ids.length}
                        </span>{" "}
                        evidence record(s) &middot; rule {item.rule_version}
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p>Loading today&apos;s view&hellip;</p>
              )}
            </article>
          ) : null}
        </section>
      )}
    </main>
  );
}
